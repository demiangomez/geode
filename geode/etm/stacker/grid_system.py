"""
ETM Stacker grid system for spatial interpolation.
"""

from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Union, TYPE_CHECKING
import logging
import os

import numpy as np

import matplotlib
# TkAgg only when an interactive session can actually use it. Forcing it at import time
# made this module unimportable wherever tk is unavailable -- a headless host, a worker
# process, a container -- and since the stacker package imports it eagerly, that took
# EtmStacker.py down with it, --help included. Agg is the right fallback: every figure
# the stacker writes to a file renders identically on it, and only interactive display
# needs a GUI backend. An explicit MPLBACKEND is always honoured.
if not os.environ.get('MPLBACKEND'):
    try:
        matplotlib.use('TkAgg')
    except Exception:
        matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Circle
from matplotlib.path import Path
from scipy.spatial import ConvexHull
from scipy.interpolate import griddata
from tqdm import tqdm

logger = logging.getLogger(__name__)

from shapely.geometry import Polygon

from ..core.data_classes import Earthquake
from ..visualization.plot_fields import mask_ocean_points
from ...elasticity.elastic_interpolation import get_qpw, get_radius, spline2dgreen
from ...elasticity.diskload import compute_diskload, load_love_numbers
from ...elasticity.rectloadhs import mrectloadhs_dif
from ...Utils import azimuthal_equidistant, inverse_azimuthal

if TYPE_CHECKING:
    from .data_classes import Station
    from .constraints.coseismic import CoseismicConstraint
    from .constraints.postseismic import PostseismicConstraint


# Fewest stations for the model to exist at all. Three, because that is what a convex
# hull needs to enclose any area: with two there is a line and nothing is inside it.
MODEL_MIN_STATIONS = 3


def model_start_date(stations, min_stations: int = MODEL_MIN_STATIONS):
    """
    The fyear from which the model exists, or None when the stack never has enough
    stations: the Nth-earliest first observation.

    Deliberately counts stations that have STARTED, not stations with data at that
    instant. A gap or a station that stops recording does not remove it from the model --
    its trajectory parameters are still estimated and still tied to its neighbours by the
    constraints, so it keeps contributing to the field. Coverage therefore only grows,
    which is what makes validity_surface below a single date per point rather than a set
    of intervals.
    """
    firsts = sorted(float(stn.first_obs.fyear) for stn in stations)
    if len(firsts) < min_stations:
        return None
    return firsts[min_stations - 1]


# Outward offset of every validity hull, in interpolation-grid spacings. One spacing puts
# the next grid row beyond any hull edge inside the validity area. The extra 10% absorbs
# the display grid not being exactly square in the projection the hull is measured in:
# fill_rectangular_region steps by grid_spacing/111 degrees (1.0017 spacings of
# projected km in latitude) and scales longitude by the extent's mean latitude only.
# Below 2 spacings, so an axis-aligned edge still gains exactly one row.
HULL_BUFFER_SPACINGS = 1.1


def _hull_contains(hull: ConvexHull, query: np.ndarray, buffer: float) -> np.ndarray:
    """
    True for each row of `query` (N x 2, same units as the hull) inside `hull` or within
    `buffer` of it. The distance is the exact Euclidean distance to the hull polygon
    (nearest point on any edge), so the inflated region has rounded corners -- the
    Minkowski sum of the hull and a disk of radius `buffer`, not a mitred offset that
    would reach far past the sharp vertices of a thin hull.
    """
    # ConvexHull.equations: outward unit normal n and offset c per edge, n.x + c <= 0
    # inside.
    signed = query @ hull.equations[:, :2].T + hull.equations[:, 2]
    inside = signed.max(axis=1) <= 1e-9
    if buffer <= 0 or inside.all():
        return inside

    # 2-D ConvexHull.vertices are in counterclockwise order: consecutive pairs are edges.
    a = hull.points[hull.vertices]
    ab = np.roll(a, -1, axis=0) - a
    q = query[~inside]
    ap = q[:, None, :] - a[None, :, :]
    t = np.clip((ap * ab).sum(axis=-1) / (ab * ab).sum(axis=-1), 0.0, 1.0)
    dist = np.linalg.norm(ap - t[..., None] * ab, axis=-1).min(axis=1)

    out = inside.copy()
    out[~inside] = dist <= buffer
    return out


def validity_for_points(stations, lon, lat,
                        min_stations: int = MODEL_MIN_STATIONS,
                        buffer_km: float = 0.0) -> np.ndarray:
    """
    For each (lon, lat), the fyear from which it is inside the convex hull of the
    stations active by then, inflated outward by `buffer_km`. NaN where it never is.

    Where the model may be USED at a given location, which is a different question from
    how precise it is there: a point just inside the hull but far from any station is
    interpolated badly, and saying so is the uncertainty field's job. The hull is the
    line between interpolation and extrapolation, and only that.

    buffer_km offsets every hull edge outward by that distance (see _hull_contains for
    the corner shape). GridSystem.validity_buffer gives the value the stacker uses:
    enough to bring the next row of the display grid inside the validity area, which
    the bare hull, drawn through station positions, would leave out.

    The hull is measured in kilometres, in an azimuthal-equidistant projection centred
    on the mean station position -- the same origin GridSystem.create_from_stations
    gives the grids -- so the buffer is the same distance in every direction.

    A single date per point rather than a set of intervals, because model_start_date
    counts stations that have started: coverage only ever grows. A station that stops
    recording keeps its trajectory parameters and its ties to its neighbours, so it keeps
    holding up its corner of the hull.
    """
    lon = np.atleast_1d(np.asarray(lon, dtype=float))
    lat = np.atleast_1d(np.asarray(lat, dtype=float))
    out = np.full(lon.size, np.nan)
    if len(stations) < min_stations:
        return out

    s_lon = np.array([stn.lon for stn in stations], dtype=float)
    s_lat = np.array([stn.lat for stn in stations], dtype=float)
    origin = (np.float64(s_lon.mean()), np.float64(s_lat.mean()))
    points = np.column_stack(azimuthal_equidistant(origin[0], origin[1], s_lon, s_lat))
    query = np.column_stack(azimuthal_equidistant(origin[0], origin[1], lon, lat))

    firsts = np.array([float(stn.first_obs.fyear) for stn in stations])
    order = np.argsort(firsts)
    points, firsts = points[order], firsts[order]

    hull = None
    for k in range(min_stations, len(points) + 1):
        # Only recompute when the new station actually extends the hull -- one inside it
        # changes nothing, and most stations in a dense network are inside by the time
        # they arrive.
        if hull is not None and _hull_contains(hull, points[k - 1:k], 0.0)[0]:
            continue
        try:
            hull = ConvexHull(points[:k])
        except Exception as exc:   # collinear stations enclose no area yet
            logger.debug(f'validity_for_points: no hull at {k} station(s): {exc}')
            continue
        pending = np.flatnonzero(np.isnan(out))
        fresh = pending[_hull_contains(hull, query[pending], buffer_km)]
        out[fresh] = firsts[k - 1]
        if fresh.size == pending.size:
            break
    return out


def fill_region_with_grid(x_points, y_points, radius, apply_buffer=True) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Fill the convex hull of scattered points with a square grid.
    Circles centered on these points with the given radius will just touch.

    Parameters:
    -----------
    x_points : array-like
        X coordinates of scattered points defining the region
    y_points : array-like
        Y coordinates of scattered points defining the region
    radius : float
        Radius of circles to be placed on grid points

    Returns:
    --------
    grid_x, grid_y : arrays
        Coordinates of grid points inside the region
    hull_x, hull_y : arrays
        X and Y coordinates of the convex hull boundary
    """

    # Convert to numpy arrays
    x_points = np.asarray(x_points)
    y_points = np.asarray(y_points)

    # Stack points for convex hull computation
    points = np.column_stack([x_points, y_points])

    # Compute convex hull
    hull = ConvexHull(points)
    hull_points = points[hull.vertices]

    if apply_buffer:
        poly = Polygon(hull_points)
        offset_distance = radius * 4
        expanded_poly = poly.buffer(offset_distance, join_style='mitre')
        expanded_hull_points = np.array(expanded_poly.exterior.coords[:-1])

        hull_x = expanded_hull_points[:, 0]
        hull_y = expanded_hull_points[:, 1]
        # Create a path from convex hull boundary
        boundary_path = Path(expanded_hull_points)
    else:
        hull_x = hull_points[:, 0]
        hull_y = hull_points[:, 1]
        # Create a path from convex hull boundary
        boundary_path = Path(hull_points)

    # Grid spacing = 2 * radius (so circles just touch)
    spacing = 2 * radius

    # Get bounding box
    x_min, x_max = np.min(hull_x), np.max(hull_x)
    y_min, y_max = np.min(hull_y), np.max(hull_y)

    # Create square grid
    x_grid = np.arange(x_min, x_max + spacing, spacing)
    y_grid = np.arange(y_min, y_max + spacing, spacing)

    # Create meshgrid
    X, Y = np.meshgrid(x_grid, y_grid)

    # Flatten to get all grid points
    grid_points = np.column_stack([X.ravel(), Y.ravel()])

    # Filter points inside the region
    inside = boundary_path.contains_points(grid_points)

    grid_x = grid_points[inside, 0]
    grid_y = grid_points[inside, 1]

    return grid_x, grid_y, hull_x, hull_y


def fill_rectangular_region(lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                            grid_spacing_km: float, origin_lon: float, origin_lat: float
                            ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Fill a rectangular lon/lat extent with a regular grid, spaced ~grid_spacing_km apart
    (converted to degrees using the extent's own mean latitude, so cells stay roughly
    square in km terms even though the grid is regular in lon/lat, not in the projection).

    Unlike fill_region_with_grid, this doesn't shape the grid to a convex hull around any
    particular set of points -- the caller controls the extent directly, then (for the
    interpolation/display grid) land/ocean masking is applied separately, so the region
    actually shown is cut at the coastline, not by what stations happen to surround.

    Returns (grid_x, grid_y, grid_lon, grid_lat): the first two in the azimuthal-
    equidistant projection centered at (origin_lon, origin_lat), the same
    projected-coordinate convention the rest of this module uses.
    """
    mean_lat = (lat_min + lat_max) / 2.0
    lat_step_deg = grid_spacing_km / 111.0
    lon_step_deg = grid_spacing_km / (111.0 * max(np.cos(np.deg2rad(mean_lat)), 0.1))

    lon_vals = np.arange(lon_min, lon_max + lon_step_deg, lon_step_deg)
    lat_vals = np.arange(lat_min, lat_max + lat_step_deg, lat_step_deg)
    grid_lon, grid_lat = np.meshgrid(lon_vals, lat_vals)
    grid_lon = grid_lon.ravel()
    grid_lat = grid_lat.ravel()

    grid_x, grid_y = azimuthal_equidistant(origin_lon, origin_lat, grid_lon, grid_lat)
    return grid_x, grid_y, grid_lon, grid_lat


def visualize_disks(x_points, y_points, hull_x, hull_y, grid_x, grid_y, radius):
    """
    Visualize the scattered points, convex hull, grid points, and circles.
    """
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))

    # Left plot: Scattered points, convex hull, and grid points
    ax1.plot(np.append(hull_x, hull_x[0]), np.append(hull_y, hull_y[0]),
             'b-', linewidth=2, label='Convex Hull')
    ax1.plot(grid_x, grid_y, 'ro', markersize=4, label='Grid Points')
    ax1.plot(x_points, y_points, 'bo', markersize=5, label='Scattered Points')
    ax1.set_aspect('equal')
    ax1.grid(True, alpha=0.3)
    ax1.legend()
    ax1.set_title('Region with Grid Points')
    ax1.set_xlabel('X')
    ax1.set_ylabel('Y')

    # Right plot: Convex hull with circles
    ax2.plot(np.append(hull_x, hull_x[0]), np.append(hull_y, hull_y[0]),
             'b-', linewidth=2, label='Convex Hull')

    # Draw circles at each grid point
    for x, y in zip(grid_x, grid_y):
        circle = Circle((x, y), radius, fill=False, edgecolor='red', alpha=0.6)
        ax2.add_patch(circle)

    # Plot centers
    ax2.plot(grid_x, grid_y, 'ko', markersize=2, alpha=0.5)
    ax2.set_aspect('equal')
    ax2.grid(True, alpha=0.3)
    ax2.legend()
    ax2.set_title(f'Circles with radius={radius:.3f} (just touching)')
    ax2.set_xlabel('X')
    ax2.set_ylabel('Y')

    # Set same limits for both plots
    x_margin = (np.max(hull_x) - np.min(hull_x)) * 0.1
    y_margin = (np.max(hull_y) - np.min(hull_y)) * 0.1
    ax1.set_xlim(np.min(hull_x) - x_margin, np.max(hull_x) + x_margin)
    ax1.set_ylim(np.min(hull_y) - y_margin, np.max(hull_y) + y_margin)
    ax2.set_xlim(np.min(hull_x) - x_margin, np.max(hull_x) + x_margin)
    ax2.set_ylim(np.min(hull_y) - y_margin, np.max(hull_y) + y_margin)

    plt.tight_layout()
    plt.show()
    return fig


def visualize_vectors(grid_x, grid_y, grid_vector):
    """
    Visualize the scattered points, convex hull, grid points, and circles.
    """
    fig = plt.figure(figsize=(14, 6))
    ax1 = fig.add_subplot(111)
    # Left plot: Scattered points, convex hull, and grid points
    ax1.plot(grid_x, grid_y, 'ro', markersize=4, label='Grid Points')
    ax1.quiver(grid_x, grid_y, grid_vector[0, :], grid_vector[1, :])
    ax1.set_aspect('equal')
    ax1.grid(True, alpha=0.3)
    ax1.legend()
    ax1.set_title('Region with Grid Points')
    ax1.set_xlabel('X')
    ax1.set_ylabel('Y')

    plt.tight_layout()
    plt.show()
    return fig


@dataclass
class GridSystem:
    """Encapsulates all grid-related computations."""
    origin: Tuple[float, float]  # (lon, lat)
    interpolation_grid: np.ndarray = field(
        default_factory=lambda: np.array([])
    )
    interpolation_geographic: np.ndarray = field(
        default_factory=lambda: np.array([])
    )
    grid_vertical_response: np.ndarray = field(
        default_factory=lambda: np.array([])
    )

    points: int = 0
    offset: float = 0.0
    poisson_ratio: float = 0.5
    # Spacing of interpolation_grid in km (create_from_stations' grid_spacing); 0 when
    # unknown, which leaves the validity hulls uninflated.
    grid_spacing: float = 0.0

    # to store the earthquake responses for the grid
    earthquake_responses: Dict = field(default_factory=dict)
    earthquake_masks: Dict = field(default_factory=dict)

    @classmethod
    def create_from_stations(cls, stations: List['Station'],
                             grid_spacing: float = 20,
                             grid_load_radius: float = 50,
                             method='rectload',
                             tension: float = 0.10,
                             extent_stations: List['Station'] = None) -> 'GridSystem':
        """Factory method to create grid system from stations.

        extent_stations, when given, are additional stations (typically sparse ones,
        which own no global parameter and so don't anchor grids_origin, the SW
        regularization offset, or the vertical-response/load grid below) whose
        coordinates widen the interpolation/display grid's rectangular lon/lat extent,
        so the field can be visually inspected around them too even though they don't
        otherwise participate in building this GridSystem.
        """
        lat = np.array([stn.lat for stn in stations])
        lon = np.array([stn.lon for stn in stations])

        logger.info(f'Creating interpolation grids, station count {len(lat)}')
        logger.info(f'lon {np.array(lon).min()} {np.array(lon).max()} '
                   f'lat {np.array(lat).min()} {np.array(lat).max()}')

        # find an origin for the grid system
        grids_origin = (np.array(lon).mean(), np.array(lat).mean())

        ################################################################################
        # project the stations coordinates
        x, y = azimuthal_equidistant(grids_origin[0], grids_origin[1], lon, lat)

        # Compute median nearest-neighbour station spacing to set the SW regularization offset.
        # Matches MATLAB: reg = max(8, median_NN * 0.5)
        # The full N×N matrix includes N zeros on the diagonal; filling them with inf
        # before taking the column-wise minimum isolates each station's nearest neighbour.
        r, _, _ = get_radius(np.column_stack([x, y]),
                             np.column_stack([x, y]))
        np.fill_diagonal(r, np.inf)
        nn_dist = r.min(axis=1)

        logger.info(f'Station spacing statistics -> mean NN: {np.mean(nn_dist):.1f} km, '
                   f'median NN: {np.median(nn_dist):.1f} km')
        offset = max(8.0, float(np.median(nn_dist)) * 0.5)

        stations_projected = np.array([x, y])

        # save the station projected coordinates in the station object for convenience
        for i, stn in enumerate(stations):
            stn.projected_coords = (stations_projected[0, i], stations_projected[1, i])

        ################################################################################
        # create the interpolation/display grid and save it: a rectangular lon/lat
        # extent covering `stations` and extent_stations (if given), cut only at the
        # coastline below -- not shaped to a convex hull around `stations`, so a station
        # outside that hull (e.g. a sparse one, now a real participant in the inversion
        # via the sparse-constraint mechanism) is still visible on the map.
        extent_lon = list(lon)
        extent_lat = list(lat)
        if extent_stations:
            extent_lon += [stn.lon for stn in extent_stations]
            extent_lat += [stn.lat for stn in extent_stations]
        # same 4x-radius padding fill_region_with_grid's hull buffer used, converted to degrees
        pad_deg = (grid_spacing / 2 * 4) / 111.0
        lon_min, lon_max = min(extent_lon) - pad_deg, max(extent_lon) + pad_deg
        lat_min, lat_max = min(extent_lat) - pad_deg, max(extent_lat) + pad_deg

        grid_x, grid_y, glon, glat = fill_rectangular_region(
            lon_min, lon_max, lat_min, lat_max, grid_spacing, grids_origin[0], grids_origin[1])

        # cut at the coastline
        mask = mask_ocean_points(glon, glat, grid_spacing * 4)
        grid_x = grid_x[mask]
        grid_y = grid_y[mask]

        points = grid_x.size
        # visualize_disks(x,y,hx,hy,grid_x,grid_y,grid_spacing / 2)
        interpolation_grid = np.array([grid_x, grid_y])
        interpolation_geographic = np.array(
            inverse_azimuthal(grids_origin[0], grids_origin[1], grid_x, grid_y))

        if method == 'diskload':
            # disk load as the preferred response
            disk_grid_x, disk_grid_y, _, _ = fill_region_with_grid(
                stations_projected[0], stations_projected[1], grid_load_radius
            )

            grid_vertical_response = cls._compute_disk_responses(
                stations, disk_grid_x, disk_grid_y, grid_load_radius, interpolation_grid
            )
        elif method == 'spline2d':

            logger.info(f'Computing spline grid response for interpolation '
                       f'grid (total points {grid_x.shape[0]})')

            grid_vertical_response, stations_vertical_response = cls._compute_spline_responses(
                stations_projected, grid_x, grid_y, tension
            )
            # assign the vertical response to each station
            for i, station in enumerate(stations):
                station.vertical_response = stations_vertical_response[i, :]

        elif method == 'rectload':
            disk_grid_x, disk_grid_y, _, _ = fill_region_with_grid(
                stations_projected[0], stations_projected[1], grid_load_radius
            )
            grid_vertical_response = cls._compute_rectload_responses(
                stations, stations_projected, disk_grid_x, disk_grid_y, grid_load_radius, interpolation_grid
            )
        else:
            raise ValueError(f'Method {method} not implemented')

        instance = GridSystem(grids_origin, interpolation_grid, interpolation_geographic,
                              grid_vertical_response, points, offset,
                              grid_spacing=float(grid_spacing))

        from . import console
        console.result('Interpolation grid points', f'{grid_x.shape[0]}')
        console.result('Station spacing, mean / median NN [km]',
                       f'{np.mean(nn_dist):.1f} / {np.median(nn_dist):.1f}')
        console.result('Extent lon / lat',
                       f'{np.min(lon):.2f}..{np.max(lon):.2f} / '
                       f'{np.min(lat):.2f}..{np.max(lat):.2f}')

        return instance

    @staticmethod
    def _compute_rectload_responses(stations: List['Station'], stations_projected: np.ndarray,
                                    disk_grid_x: np.ndarray, disk_grid_y: np.ndarray, disk_grid_spacing: float,
                                    interpolation_grid: np.ndarray):

        logger.info(f'Computing rectangular load grid response for interpolation '
                   f'grid (total points {interpolation_grid[0].shape[0]})')

        # average earth crust
        e = 50e6
        poisson_ratio = 0.27
        # get mu and lambda
        mu = e / (2 * (1 + poisson_ratio))
        lmb = e * poisson_ratio / ((1+poisson_ratio) * (1 - 2 * poisson_ratio))

        # Extract coordinates
        x, y = stations_projected

        [_, _, a] = mrectloadhs_dif(np.vstack((x, y, np.zeros_like(x))),
                                    np.vstack((disk_grid_x - disk_grid_spacing, disk_grid_x + disk_grid_spacing)).T,
                                    np.vstack((disk_grid_y - disk_grid_spacing, disk_grid_y + disk_grid_spacing)).T,
                                    lmb , mu)

        for i, station in enumerate(stations):
            station.vertical_response = a[i, :]

        grid_x, grid_y = interpolation_grid
        ########## now compute the response of the grid ##############
        [_, _, a] = mrectloadhs_dif(np.vstack((grid_x, grid_y, np.zeros_like(grid_x))),
                                    np.vstack((disk_grid_x - disk_grid_spacing, disk_grid_x + disk_grid_spacing)).T,
                                    np.vstack((disk_grid_y - disk_grid_spacing, disk_grid_y + disk_grid_spacing)).T,
                                    lmb, mu)

        logger.info(f'disk count: {disk_grid_x.shape} '
                   f'interpolation grid count: {interpolation_grid[0].shape} '
                   f'size of response matrix: {a.shape}')

        return a

    @staticmethod
    def _compute_spline_responses(stations_projected: np.ndarray,
                                  grid_x: np.ndarray, grid_y: np.ndarray, tension=0.10):

        length_scale = np.abs(np.max(grid_x.flatten()) - np.min(grid_x.flatten()) +
                              1j * (np.max(grid_y.flatten()) - np.min(grid_y.flatten()))) / 50

        p = np.sqrt(tension / (1 - tension))
        p = p / length_scale

        # Extract coordinates
        x, y = stations_projected

        # Compute all pairwise distances at once using broadcasting
        # Create n×n matrices of coordinate differences
        dx = x[:, np.newaxis] - x[np.newaxis, :]  # or: x[:, None] - x
        dy = y[:, np.newaxis] - y[np.newaxis, :]

        # Compute complex distances and take absolute value
        r = np.abs(dx + 1j * dy)

        # Apply spline2dgreen to entire distance matrix at once
        stations_vertical_response = spline2dgreen(r, p)

        ########## now compute the response of the grid ##############
        # Flatten and compute distances in fewer lines
        grid_x_flat = grid_x.ravel()
        grid_y_flat = grid_y.ravel()

        r = np.abs((grid_x_flat[:, None] - x) + 1j * (grid_y_flat[:, None] - y))
        grid_vertical_response = spline2dgreen(r, p)

        return grid_vertical_response, stations_vertical_response

    @staticmethod
    def _compute_disk_responses(stations, disk_grid_x, disk_grid_y, disk_radius,
                                interpolation_grid, nmax_max=2500):
        # read love numbers now to accelerate the process later
        h_love, l_love, k_love = load_love_numbers()

        grid_vertical_response = []
        logger.info(f'Computing disk grid response for interpolation '
                   f'grid (total points {interpolation_grid[0].shape[0]})')

        bar = tqdm(total=interpolation_grid[0].shape[0], ncols=120)
        # compute the responses for the interpolation grid
        for i, (x, y) in enumerate(interpolation_grid.T):
            r, _, _ = get_radius(np.column_stack([disk_grid_x, disk_grid_y]),
                                 np.column_stack([x, y]))
            # add an offset to avoid singularities
            r = r + 8
            response = compute_diskload(alpha=disk_radius, theta_range=r, nmax_max=nmax_max,
                                        h_love=h_love, l_love=l_love, k_love=k_love)

            grid_vertical_response.append(response['U'])
            bar.update()

        bar.close()
        grid_vertical_response = np.array(grid_vertical_response)

        # compute the response for each station
        logger.info(f'Computing disk grid response for {len(stations)} stations')
        bar = tqdm(total=len(stations), ncols=120)

        for i, stn in enumerate(stations):
            r, _, _ = get_radius(np.column_stack([disk_grid_x, disk_grid_y]),
                                 np.column_stack([stn.projected_coords[0],
                                                  stn.projected_coords[1]]))
            # add an offset to avoid singularities
            r = r + 8
            response = compute_diskload(alpha=disk_radius, theta_range=r, nmax_max=nmax_max,
                                        h_love=h_love, l_love=l_love, k_love=k_love)

            # response on the site to all disks
            stn.vertical_response = response['U'].flatten()
            bar.update()

        bar.close()
        logger.info(f'disk count: {disk_grid_x.shape} '
                   f'interpolation grid count: {interpolation_grid[0].shape} '
                   f'size of response matrix: {grid_vertical_response.shape}')

        return grid_vertical_response

    @property
    def validity_buffer(self) -> float:
        """
        Outward offset, in km, of every validity hull: HULL_BUFFER_SPACINGS grid
        spacings, so the display grid shows one more point beyond each hull edge. Every
        validity_for_points call made on behalf of a stacker passes this, so the area
        drawn as valid on the map and the validity date given to a sparse station at the
        same spot agree.
        """
        return HULL_BUFFER_SPACINGS * self.grid_spacing

    def validity_surface(self, stations,
                         min_stations: int = MODEL_MIN_STATIONS) -> np.ndarray:
        """
        validity_for_points evaluated on this grid's own interpolation points, with the
        hulls inflated by validity_buffer, cached.

        The epoch slider calls this on every move, so the result is kept against the
        station set that produced it.
        """
        key = (min_stations, self.validity_buffer,
               tuple(sorted(round(float(stn.first_obs.fyear), 6) for stn in stations)))
        if getattr(self, '_validity_cache', (None, None))[0] == key:
            return self._validity_cache[1]

        surface = validity_for_points(stations,
                                      self.interpolation_geographic[0],
                                      self.interpolation_geographic[1],
                                      min_stations,
                                      buffer_km=self.validity_buffer)
        covered = int(np.count_nonzero(~np.isnan(surface)))
        logger.info(f'validity surface: {covered} of {surface.size} grid point(s) ever '
                    f'fall inside the station hull (inflated by {self.validity_buffer:.1f} km); '
                    f'model starts at '
                    f'{model_start_date(stations, min_stations)}')
        self._validity_cache = (key, surface)
        return surface

    def transform_coordinate(self, lon: float, lat: float):
        return azimuthal_equidistant(np.array(self.origin[0]), np.array(self.origin[1]),
                                     np.array(lon), np.array(lat))

    def compute_vertical_response_at_point(self, lon: float, lat: float,
                                           reference_stations: List['Station'],
                                           method: str, tension: float = 0.10) -> np.ndarray:
        """
        Compute the vertical elastic/spline response at an arbitrary new point -- one
        that was not part of the station set this grid was built from (e.g. a sparse
        station being evaluated as a prediction target). The result is dimensioned and
        built the same way create_from_stations populated every Station.vertical_response,
        so it can be passed as target_station.vertical_response to
        compute_vertical_interpolant_at_point.

        reference_stations must be the SAME full station list (and order doesn't matter,
        but completeness does) that create_from_stations used -- every existing station's
        vertical_response is a fingerprint against that exact set, and this point's
        fingerprint has to be computed against the same set to be comparable. This is
        independent of whichever (possibly deduplicated) subset is later used as the
        constraining/source stations for the actual interpolation.
        """
        if method != 'spline2d':
            raise NotImplementedError(
                f"compute_vertical_response_at_point only supports vertical_method="
                f"'spline2d' so far (got '{method}'). diskload/rectload would need the "
                f"same disk/rect load-grid machinery create_from_stations uses, rebuilt "
                f"for an arbitrary point.")

        x, y = self.transform_coordinate(lon, lat)
        source_x = np.array([stn.projected_coords[0] for stn in reference_stations])
        source_y = np.array([stn.projected_coords[1] for stn in reference_stations])

        # Same length_scale/tension convention as _compute_spline_responses, but length_scale
        # is derived from the (already-built) interpolation grid extents, since that's all
        # that's left to query post-construction (tension isn't stored on self either).
        length_scale = np.abs(
            (np.max(self.interpolation_grid[0]) - np.min(self.interpolation_grid[0])) +
            1j * (np.max(self.interpolation_grid[1]) - np.min(self.interpolation_grid[1]))
        ) / 50
        if length_scale == 0:
            length_scale = 1.0
        p = np.sqrt(tension / (1 - tension)) / length_scale

        r = np.abs((x - source_x) + 1j * (y - source_y))
        return spline2dgreen(r, p)

    def compute_horizontal_interpolant_at_point(self, target_x: float, target_y: float,
                                                source_x: np.ndarray,
                                                source_y: np.ndarray,
                                                offset: float = None) -> Tuple[np.ndarray, np.ndarray]:
        """Sandwell-Wessel interpolation for a single point."""
        if offset is None:
            offset = self.offset

        # compute response between all stations
        a = self.compute_sw_design_matrix(source_x, source_y, offset)

        # compute response between current station (0, 0) and all stations
        q, p, w = get_qpw(np.column_stack([source_x, source_y]), np.array([[target_x, target_y]]),
                          offset, self.poisson_ratio)

        ke = np.linalg.solve(a, np.concatenate((q.flatten(), w.flatten())))
        kn = np.linalg.solve(a, np.concatenate((w.flatten(), p.flatten())))

        return ke, kn

    def compute_sw_design_matrix(self, source_x: np.ndarray, source_y: np.ndarray,
                                 offset: float = None) -> np.ndarray:
        """compute the design matrix of SW using provided coordinates."""
        if offset is None:
            offset = self.offset

        # compute response between all stations
        q, p, w = get_qpw(np.column_stack([source_x, source_y]),
                          np.column_stack([source_x, source_y]),
                          offset, self.poisson_ratio)

        return np.block([[q, w], [w, p]])  # type: ignore[arg-type]

    @staticmethod
    def compute_vertical_interpolant_at_point(target_response: np.ndarray,
                                              source_responses: List[np.ndarray]) -> np.ndarray:
        """Elastic load interpolation for a single point."""

        # get the SVD decomposition for the design matrix
        u, s, vt = np.linalg.svd(np.array(source_responses), full_matrices=True)
        v = vt.T
        k = GridSystem._determine_svd_truncation(s)

        u_k = u[:, :k]
        s_k = s[:k]
        v_k = v[:, :k]

        ku = target_response @ (v_k / s_k) @ u_k.T

        return ku

    def compute_horizontal_grid_interpolant(self, source_x: np.ndarray,
                                            source_y: np.ndarray,
                                            mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Interpolate to full grid (for visualization)."""
        # now create the influence matrix for each grid point to use in the horizontal interpolation
        # compute response between all stations participating
        a = self.compute_sw_design_matrix(source_x, source_y)

        # compute response between current station (0, 0) and all stations
        q, p, w = get_qpw(np.column_stack([source_x, source_y]),
                          np.column_stack([self.interpolation_grid[0][mask],
                                           self.interpolation_grid[1][mask]]),
                          self.offset, self.poisson_ratio)

        # here, we do (A^-1 * B^t)^t so that we can multiply by v and get the answer at the interp points
        ke = np.linalg.solve(a, np.hstack((q, w)).T).T
        kn = np.linalg.solve(a, np.hstack((w, p)).T).T

        return ke, kn

    def compute_vertical_grid_interpolant(self, source_responses: List[np.ndarray],
                                          grid_vertical_response: np.ndarray) -> np.ndarray:
        """Interpolate vertical to full grid."""
        a = np.array(source_responses)
        g = grid_vertical_response

        # get the SVD decomposition for the design matrix
        u, s, vt = np.linalg.svd(a, full_matrices=True)
        v = vt.T

        k = self._determine_svd_truncation(s)

        u_k = u[:, :k]
        s_k = s[:k]
        v_k = v[:, :k]

        ku = g @ (v_k / s_k) @ u_k.T

        return ku

    @staticmethod
    def propagate_field_covariance(ke: np.ndarray, kn: np.ndarray, ku: np.ndarray,
                                   covar: np.ndarray, source: str
                                   ) -> Tuple[np.ndarray, np.ndarray]:
        """
        Uncertainty of a field the kernels interpolate from station values.

        ke, kn map the stations' [E..., N...] to the grid's East and North, (M, 2N); ku maps
        their U to the grid's Up, (M, N). covar is the covariance of those station values,
        (3N, 3N), ordered [E..., N..., U...]. The field is K @ values, so its covariance is
        K @ covar @ K.T; only its per-point variances and the E-N, E-U, N-U covariances at
        each point are formed, never the (3M, 3M) matrix (600 MB on a 2900-point grid).

        Returns (enu_sigma, enu_cov), both (3, M); enu_cov rows are Cov(E,N), Cov(E,U),
        Cov(N,U).
        """
        M, N = ku.shape
        K = np.zeros((3 * M, 3 * N))
        K[:M, :2 * N] = ke
        K[M:2 * M, :2 * N] = kn
        K[2 * M:, 2 * N:] = ku
        B = K @ covar
        variance = np.einsum('ij,ij->i', B, K)
        negative = variance < 0
        if np.any(negative):
            # Round-off only: K C K^T is positive semi-definite whenever C is.
            tqdm.write(f'   ! {source}: clipping {np.sum(negative)}/{variance.size} negative '
                       f'variance entries to zero (min={variance[negative].min():.3e})')
            variance = np.where(negative, 0., variance)
        enu_sigma = np.sqrt(variance).reshape(3, M)
        enu_cov = np.vstack((np.einsum('ij,ij->i', B[:M], K[M:2 * M]),
                             np.einsum('ij,ij->i', B[:M], K[2 * M:]),
                             np.einsum('ij,ij->i', B[M:2 * M], K[2 * M:])))
        return enu_sigma, enu_cov

    @staticmethod
    def _determine_svd_truncation(s):
        """
        Determine the truncation to apply so that the answer has no more than 7 times more
        uncertainty than the input. This comes from the fact that
        uncertainty(solution) = Cond * uncertainty(data)
        """
        return int(len(s) * 4 / 5)

    def interpolate_field(self, stations: List['Station'],
                          enu: np.ndarray, covar: np.ndarray,
                          event: Earthquake = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray, tuple]:
        """Returns (values, enu_sigma, enu_cov, kernels). enu_cov rows are Cov(E,N), Cov(E,U),
        Cov(N,U); kernels is (ke, kn, ku) as propagate_field_covariance takes them."""
        # get the number of parameters for this interpolation

        x = np.array([stn.projected_coords[0] for stn in stations])
        y = np.array([stn.projected_coords[1] for stn in stations])

        if event is not None:
            _, p_mask, _ = self.earthquake_masks[event.id]
            active_points = int(np.sum(p_mask))
        else:
            p_mask = np.array([True] * self.points)
            active_points = self.points

        xg, yg = self.interpolation_grid[0][p_mask], self.interpolation_grid[1][p_mask]

        # compute the grid velocities
        ae, an = self.compute_horizontal_grid_interpolant(x, y, p_mask)

        ah = np.vstack((ae, an))

        # find the ideal tension for this field
        pv, av = self._find_tension(x, y, xg, yg, np.zeros_like(xg), enu[2, :].flatten(), enu[2, :].flatten())

        result = np.concatenate((ah @ enu[0:2, :].flatten(), pv))
        values = np.reshape(result, (3, active_points))
        enu_sigmas, enu_cov = self.propagate_field_covariance(ae, an, av, covar, 'interpolate_field')

        return values, enu_sigmas, enu_cov, (ae, an, av)

    def predict_seismic_deformation(self, event: Earthquake, stations: List['Station'],
                          observations: np.ndarray,
                          covar: np.ndarray,
                          constraint: Union['CoseismicConstraint',
                          'PostseismicConstraint']) -> Tuple[np.ndarray, np.ndarray, np.ndarray, tuple]:
        """Returns (values, enu_sigma, enu_cov, kernels). enu_cov rows are Cov(E,N), Cov(E,U),
        Cov(N,U); kernels is the constraint's (ke, kn, ku) grid prediction kernels."""
        logger.info(f'Predicting from {constraint.constraint_type} for event {event.id} {event.date.yyyyddd()}')

        # grab the grid response (already masked in CoseismicConstraint.compute_constraint_coefficients)
        ke, kn, ku = constraint.grid_prediction_kernels

        s_score = self.earthquake_masks[event.id][constraint._mask_index]

        # get how many points we actually need
        active_points = int(np.sum(s_score))

        c_field = np.full((3, active_points), np.nan)

        # ke, kn have shape (M_grid, 2*N) and expect horizontal observations [L_e, L_n]
        # ku has shape (M_grid, N) and expects vertical observations [L_u]
        obs_h = np.concatenate([observations[0], observations[1]])
        c_field[0, :] = ke @ obs_h
        c_field[1, :] = kn @ obs_h
        c_field[2, :] = ku @ observations[2]

        # The field is (ke, kn, ku) @ observations, so its covariance is K @ covar @ K.T.
        # This used to be K @ inv(a.T @ inv(covar) @ a) @ K.T, with a the dislocation
        # model's Green's-function matrix: that inner matrix is the covariance of the BODY
        # FORCES, but K maps station observations to the grid, not forces, so the two are in
        # different spaces. The result scaled with whatever a happened to do -- too small
        # where its norm is large, exploding where it is near-singular. On the Ecuador stack
        # it reported horizontal sigmas of 0.1-0.4 mm for fields built from stations at 1-5
        # mm, and vertical sigmas up to 75 m; propagated consistently, the sigma next to a
        # station is 0.8-0.95 of that station's own, as an exact interpolant requires.
        enu_sigma, enu_cov = self.propagate_field_covariance(
            ke, kn, ku, covar, 'predict_seismic_deformation')

        return c_field, enu_sigma, enu_cov, (ke, kn, ku)

    def _find_tension(self, xs, ys, xg, yg, f, vg, observations):
        i = 0
        rms_tension = np.zeros((99,))
        tensions = np.linspace(0.01, 0.99, 99)

        for tension in tensions:
            grid_response, stations_response = self._compute_spline_responses(
                np.array([xs, ys]), xg, yg, tension
            )
            # compute the interpolation matrix
            ar = self.compute_vertical_grid_interpolant(stations_response, grid_response)
            # compute residuals of this interpolation
            f_aux = griddata((xg, yg), f + ar @ vg, (xs, ys), method='cubic', fill_value=0)
            rms_tension[i] = np.sqrt(np.sum((observations - f_aux) ** 2) / len(observations))
            i += 1

        # choose the lowest rms
        tqdm.write(f'Lowest rms is {rms_tension[np.argmin(rms_tension)] * 1000.: 6.1f} mm '
                   f'tension={tensions[np.argmin(rms_tension)]}')

        grid_response, stations_response = self._compute_spline_responses(
            np.array([xs, ys]), xg, yg, tensions[np.argmin(rms_tension)]
        )
        # compute the interpolation matrix
        ar = self.compute_vertical_grid_interpolant(stations_response, grid_response)
        return ar @ vg, ar
