"""
Inputs of the ocean loading convolution: the tide model and the ocean mask.

Both are converted once to files that every node can read quickly (build functions), and then
sampled at arbitrary points. The mask is part of GeoDE; the tide model is built by each user.
"""

import os
import subprocess
import tempfile

import numpy as np

CONSTITUENTS = ('m2', 's2', 'n2', 'k2', 'k1', 'o1', 'p1', 'q1', 'mf', 'mm', 'ssa')     # BLQ order


class TideModel:
    """
    Tide heights as complex numbers A exp(iG), in metres, G being the Greenwich phase lag.

    Regular global grid, latitudes -90..90 inclusive, longitudes 0..360 exclusive. There is
    water where the nearest node of the grid has a tide. Inlets that the tide model lacks are left
    out rather than extrapolated into, as OSO does (ADR-0028); the OceanMask refines the coast.
    """

    def __init__(self, path):
        with np.load(os.path.join(path, 'tides.npz')) as meta:
            self.constituents = tuple(str(c) for c in meta['constituents'])
            self.name = str(meta['name'])
            wet = meta['wet']
        self.grid = np.load(os.path.join(path, 'tides.npy'), mmap_mode='r')
        self.nlat, self.nlon = self.grid.shape[1:]
        self.wet = np.unpackbits(wet, count=self.nlat * self.nlon).astype(bool)

    def sample(self, lat, lon):
        """Bilinear heights, shape (constituents, points), zero where the tide model has no water."""
        y = (np.asarray(lat) + 90) / 180 * (self.nlat - 1)
        x = np.mod(lon, 360) / 360 * self.nlon
        j = np.clip(np.floor(y).astype(int), 0, self.nlat - 2)
        i = np.floor(x).astype(int)
        fy, fx = y - j, x - i
        i0, i1 = i % self.nlon, (i + 1) % self.nlon
        corners = ((j, i0, (1 - fy) * (1 - fx)), (j, i1, (1 - fy) * fx),
                   (j + 1, i0, fy * (1 - fx)), (j + 1, i1, fy * fx))
        out = np.zeros((len(self.grid), len(x)), complex)
        for c, plane in enumerate(self.grid):
            flat = plane.reshape(-1)
            for jj, ii, w in corners:
                out[c] += flat[jj * self.nlon + ii] * w
        nearest = np.rint(y).astype(int) * self.nlon + np.rint(x).astype(int) % self.nlon
        return out * self.wet[nearest]

    @staticmethod
    def build(path, name, heights):
        """
        Write the model files.

        :param heights: {constituent: complex array (nlat, nlon)}, NaN where there is no tide
        """
        from scipy.ndimage import distance_transform_edt

        os.makedirs(path, exist_ok=True)
        # tides.npz is written last, so an interrupted build does not pass for a complete model
        if os.path.exists(os.path.join(path, 'tides.npz')):
            os.remove(os.path.join(path, 'tides.npz'))
        shape = next(iter(heights.values())).shape
        out = np.lib.format.open_memmap(os.path.join(path, 'tides.npy'), mode='w+', dtype=np.complex64,
                                        shape=(len(heights),) + shape)
        lat = np.radians(np.linspace(-90, 90, shape[0]))
        wet = np.logical_and.reduce([np.isfinite(z) for z in heights.values()])
        # The interpolation next to the coast needs a tide on the dry corners of a cell, which are at most
        # a diagonal away from the wet one: that of the nearest wet node
        cells, pad = 1.5, 3
        wrapped = np.pad(wet, ((0, 0), (pad, pad)), mode='wrap')
        dist, (jj, ii) = distance_transform_edt(~wrapped, return_indices=True)
        area = np.cos(lat)[:, None] * wet
        for c, z in enumerate(heights.values()):
            # conserve the mass of the ocean: no net water in the tide
            z = np.where(wet, z, 0) - (np.where(wet, z, 0) * area).sum() / area.sum() * wet
            filled = z[jj, (ii - pad) % shape[1]] * (dist <= cells)
            out[c] = filled[:, pad:-pad]
        out.flush()
        np.savez(os.path.join(path, 'tides.npz'), constituents=list(heights), name=name, wet=np.packbits(wet))

    @staticmethod
    def read_fes(directory, constituent):
        """Heights of one constituent from the AVISO FES NetCDF files (amplitude in cm, phase lag in degrees)."""
        import h5py     # NetCDF-4 is HDF5; needed only to build the model

        with h5py.File(os.path.join(directory, constituent + '.nc'), 'r') as f:
            lat, lon = f['lat'][...], f['lon'][...]
            parts = []
            for var in ('amplitude', 'phase'):
                v = f[var][...].astype(float)
                fill = f[var].attrs.get('_FillValue')
                v[~np.isfinite(v) | (np.abs(v) > 1e6)] = np.nan
                if fill is not None:
                    v[v == np.ravel(fill)[0]] = np.nan
                parts.append(v)
            units = np.ravel(f['amplitude'].attrs.get('units', b'cm'))[0]       # an array in the AVISO files
        units = units.decode() if isinstance(units, bytes) else str(units)
        scale = {'cm': 0.01, 'm': 1.0}[units]
        z = parts[0] * scale * np.exp(1j * np.radians(parts[1]))
        if lat[0] > lat[-1]:
            lat, z = lat[::-1], z[::-1]
        if abs(lon[-1] - lon[0] - 360) < 1e-6:      # repeated meridian
            lon, z = lon[:-1], z[:, :-1]
        z = np.roll(z, -int(np.argmin(np.mod(lon, 360))), axis=1)
        step = 360 / z.shape[1]
        if (abs(lat[0] + 90) > 1e-6 or abs(lat[-1] - 90) > 1e-6
                or min(np.mod(lon, 360)) > 1e-6 or abs(lon[1] - lon[0] - step) > 1e-6):
            raise ValueError('%s: unexpected grid, expected global nodes at the poles and Greenwich' % constituent)
        return z


class OceanMask:
    """
    Ocean/land mask at 15 arc seconds (about 460 m) from GSHHG, in 10 degree tiles.

    Lakes count as land, so do floating ice shelves' grounded side: the Antarctic line is the
    grounding line, since tide models cover the cavities below the shelves.
    """
    TILE = 10
    PER_DEGREE = 240
    FILE = os.path.join(os.path.dirname(__file__), 'data', 'ocean_mask.npz')

    def __init__(self, path=FILE):
        self._path = path
        with np.load(path) as f:
            self._codes = f['codes']                # 0 all land, 1 all ocean, 2 mixed
        self._tiles = {}

    def _tile(self, r, c):
        if (r, c) not in self._tiles:
            n = self.TILE * self.PER_DEGREE
            with np.load(self._path) as f:          # not kept open: forked processes would share its position
                self._tiles[r, c] = np.unpackbits(f['t_%d_%d' % (r, c)]).reshape(n, n).astype(bool)
        return self._tiles[r, c]

    def is_ocean(self, lat, lon):
        n = self.TILE * self.PER_DEGREE
        y = np.clip(((np.asarray(lat) + 90) * self.PER_DEGREE).astype(int), 0, 180 * self.PER_DEGREE - 1)
        x = np.clip((np.mod(lon, 360) * self.PER_DEGREE).astype(int), 0, 360 * self.PER_DEGREE - 1)
        r, c = y // n, x // n
        code = self._codes[r, c]
        out = code == 1
        mixed = np.flatnonzero(code == 2)
        if len(mixed):
            keys = r[mixed] * self._codes.shape[1] + c[mixed]
            order = np.argsort(keys, kind='stable')
            mixed, keys = mixed[order], keys[order]
            for idx in np.split(mixed, np.flatnonzero(np.diff(keys)) + 1):
                out[idx] = self._tile(r[idx[0]], c[idx[0]])[y[idx] % n, x[idx] % n]
        return out

    @classmethod
    def build(cls, path=FILE, resolution='f', gmt='gmt'):
        """
        Rasterise GSHHG with GMT (gmt grdlandmask), which takes about 10 minutes. Only to regenerate
        the file shipped with GeoDE, for a new GSHHG version: users never need this, nor GMT.
        """
        from concurrent.futures import ThreadPoolExecutor
        from scipy.io import netcdf_file

        n, d = cls.TILE * cls.PER_DEGREE, cls.TILE

        with tempfile.TemporaryDirectory() as tmp:
            def tile(rc):
                r, c = rc
                name = 't_%d_%d.nc' % rc
                subprocess.run([gmt, 'grdlandmask', '-R%d/%d/%d/%d' % (c * d, (c + 1) * d, r * d - 90, (r + 1) * d - 90),
                                '-I15s', '-r', '-D' + resolution, '-A0/0/4+ag', '-N1/0/0/0/0', '-G%s=cb' % name],
                               cwd=tmp, check=True, capture_output=True)
                with netcdf_file(os.path.join(tmp, name), mmap=False) as f:
                    # =cb is GMT's one-dimensional NetCDF-3 layout, northernmost row first
                    z = f.variables['z'][:].reshape(n, n)[::-1] > 0
                os.remove(os.path.join(tmp, name))
                return rc, z.mean(), np.packbits(z)

            codes = np.zeros((180 // d, 360 // d), np.uint8)
            tiles = {}
            with ThreadPoolExecutor(4) as pool:
                for rc, mean, bits in pool.map(tile, np.ndindex(codes.shape)):
                    codes[rc] = 0 if mean == 0 else 1 if mean == 1 else 2
                    if codes[rc] == 2:
                        tiles['t_%d_%d' % rc] = bits
        np.savez_compressed(path, codes=codes, **tiles)
