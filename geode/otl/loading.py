"""
Ocean tide loading displacement at a station: the tide convolved with the load Green's function on
a polar grid centred at the station, and its BLQ representation.
"""

import re

import numpy as np

from .greens import LoadGreens

SEAWATER_DENSITY = 1030.0       # kg/m^3, the value of the OSO service
E2 = 0.00669438002290           # GRS80


def ring_edges(first=1e-6, ratio=1.03, widest=0.2):
    """Ring edges in radians: from the station (first ring is a disk of ~6 m) growing by ratio, up to widest degrees."""
    widest = np.radians(widest)
    n = int(np.ceil(np.log(widest / (ratio - 1) / first) / np.log(ratio)))
    near = first * ratio ** np.arange(n + 1)
    far = np.linspace(near[-1], np.pi, int(np.ceil((np.pi - near[-1]) / widest)) + 1)
    return np.concatenate([[0.0], near, far[1:]])


class OceanTideLoading:

    def __init__(self, tides, mask, greens=None, azimuths=720, edges=None):
        self.tides = tides
        self.mask = mask
        self.greens = greens or LoadGreens()
        edges = ring_edges() if edges is None else edges
        self.centres = 0.5 * (edges[1:] + edges[:-1])
        self.up, self.away = self.greens.ring(edges)
        self.azimuth = (np.arange(azimuths) + 0.5) * 2 * np.pi / azimuths

    def displacement(self, lat, lon):
        """
        Complex up, east and north displacement in metres, shape (constituents, 3), for the geodetic
        position in degrees. Amplitude is the modulus, Greenwich phase lag the argument.
        """
        lat, lon = float(lat), float(lon)       # the database returns Decimal
        # distances are taken on the sphere of geocentric latitudes, the grids are geodetic
        lat0 = np.arctan((1 - E2) * np.tan(np.radians(lat)))
        t, a = self.centres[:, None], self.azimuth[None, :]
        sin_lat = np.clip(np.sin(lat0) * np.cos(t) + np.cos(lat0) * np.sin(t) * np.cos(a), -1, 1)
        dlon = np.arctan2(np.sin(a) * np.sin(t) * np.cos(lat0), np.cos(t) - np.sin(lat0) * sin_lat)
        plat = np.degrees(np.arctan2(sin_lat, (1 - E2) * np.sqrt(1 - sin_lat ** 2))).ravel()
        plon = (lon + np.degrees(dlon)).ravel()

        wet = np.flatnonzero(self.mask.is_ocean(plat, plon))
        ring, az = np.divmod(wet, len(self.azimuth))
        load = self.tides.sample(plat[wet], plon[wet]) * SEAWATER_DENSITY * 2 * np.pi / len(self.azimuth)
        # 'away' points from the load to the station
        weights = np.stack([self.up[ring],
                            -self.away[ring] * np.sin(self.azimuth[az]),
                            -self.away[ring] * np.cos(self.azimuth[az])])
        return load @ weights.T


def format_blq(station, lat, lon, height, displacement, constituents, model, frame='CE'):
    """BLQ record, header included, as stored in stations."Harpos_coeff_otl"."""
    from .grids import CONSTITUENTS

    order = [list(constituents).index(c) for c in CONSTITUENTS]
    z = displacement[order].T * np.array([[1], [-1], [-1]])        # up, west, south
    amp, pha = np.abs(z), np.degrees(np.angle(z))
    lines = ['$$ Ocean loading displacement', '$$', '$$ Computed by GeoDE (geode.otl)', '$$',
             '$$ COLUMN ORDER:  M2  S2  N2  K2  K1  O1  P1  Q1  MF  MM SSA', '$$',
             '$$ ROW ORDER:', '$$ AMPLITUDES (m)', '$$   RADIAL', '$$   TANGENTL    EW', '$$   TANGENTL    NS',
             '$$ PHASES (degrees)', '$$   RADIAL', '$$   TANGENTL    EW', '$$   TANGENTL    NS', '$$',
             '$$ Displacement is defined positive in upwards, South and West direction.',
             '$$ The phase lag is relative to Greenwich and lags positive.', '$$',
             '$$ CMC:  %s (corr.tide centre of mass)' % ('NO' if frame == 'CE' else 'YES'), '$$',
             '$$ A constant seawater density of %.0f kg/m^3 is used.' % SEAWATER_DENSITY, '$$',
             '$$ Ocean tide model: %s' % model, '$$', '$$ END HEADER', '$$',
             # import_blq takes a bare $$ for the end of a record, so the third line must have text
             '  %s' % station, '$$ %s' % model, '$$ Computed by GeoDE',
             '$$ %-8s                RADI TANG  lon/lat:%10.4f%10.4f%10.3f' % (station, lon, lat, height)]
    lines += [' ' + ''.join('%7s' % ('%.5f' % v).replace('0.', '.', 1) for v in row) for row in amp]
    lines += [' ' + ''.join('%7.1f' % v for v in row) for row in pha]
    return '\n'.join(lines + ['$$'])


def parse_blq(text):
    """Inverse of format_blq for one record: complex up, east, north in metres, shape (11, 3)."""
    lines = text.splitlines()
    at = next((i for i, line in enumerate(lines) if re.search(r'lon/lat:', line)), None)
    if at is None:
        raise ValueError('no BLQ coefficients found')
    rows = np.array([[float(line[1 + 7 * i:8 + 7 * i]) for i in range(11)] for line in lines[at + 1:at + 7]])
    return (rows[:3] * np.exp(1j * np.radians(rows[3:]))).T * np.array([1, -1, -1])
