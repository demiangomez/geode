"""
Main field visualizer orchestrator.
"""

import numpy as np
import logging
import warnings

warnings.filterwarnings('ignore', message='Starting a Matplotlib GUI outside')

import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.transforms import Affine2D, ScaledTranslation
import cartopy.crs as ccrs
from obspy.imaging.beachball import beach
from scipy.interpolate import griddata, CloughTocher2DInterpolator
from scipy.spatial import Delaunay, cKDTree, QhullError
from scipy import ndimage
from matplotlib.path import Path
from typing import List, Optional, Callable, Tuple

from .data_classes import FieldPlotConfig, PlotState, ViewState, FocalMechanism
from .map_renderer import CartopyRenderer
from .widget_manager import WidgetManager
from .interaction_handler import InteractionHandler

logger = logging.getLogger(__name__)


# Upper bound on how many field arrows a single panel draws; _draw_quivers decimates the
# grid to stay under it. Nothing below this is about accuracy -- the full grid is still
# contoured, and the field itself is unchanged -- only about how many artists matplotlib
# has to re-render on each interaction.
_MAX_GRID_ARROWS = 700


# Upper bounds on the grid contour_grid builds for the contours: total cells, and the
# factor it divides the display grid spacing by. The cell bound keeps a field spanning the
# whole map from costing more to contour than it gains in smoothness; the factor bound
# stops a small patch from being refined past what the eye can see.
_MAX_CONTOUR_CELLS = 250_000
_MAX_CONTOUR_UPSAMPLE = 8


# Colour map for the non-negative magnitude panel, where a diverging map is wrong.
_SEQUENTIAL_CMAP = 'viridis'

# Length of a unit-mode arrow, as a fraction of the field's largest vector, so the
# arrows stay comparable to the scale slider's other settings.
_UNIT_ARROW_FRACTION = 0.45

# Focal-mechanism beachball at the selected event's epicentre. Sized in points, not map
# units, so it keeps the same size on screen at every zoom level.
_BEACHBALL_DIAMETER_PT = 26
_BEACHBALL_EDGE_PT = 0.6
# The nodal plane the stacker uses as the fault, drawn over the ball
_FAULT_PLANE_PT = 2.4
# The station report's colours (reports/station_report.py): red for an event whose
# coseismic offset was recorded, orange for one seen only through its decay.
_BEACHBALL_COSEISMIC_COLOR = '#c0392b'
_BEACHBALL_POSTSEISMIC_COLOR = '#e67e22'
_FAULT_PLANE_STYLE = {'usgs': ('-', 'fault plane (USGS finite fault)'),
                      'fit': ('-', 'fault plane (fit)'),
                      'default': ((0, (2, 1.2)), 'fault plane (default: plane 0)')}


def _nodal_plane_trace(strike: float, dip: float, diameter: float):
    """One nodal plane's trace on a beachball of `diameter`, centred on (0, 0).

    The curve obspy's plot_dc draws for the plane it is given (it follows bb.m, which is
    not an exact equal-area projection), so a ball drawn with beach() from this same
    plane has its boundary exactly under the line.
    """
    dip = min(dip, 89.9999)
    phi = np.linspace(0., np.pi, 181)
    r = np.sqrt((90. - dip) ** 2 /
                (np.sin(phi) ** 2 + np.cos(phi) ** 2 * (90. - dip) ** 2 / 90. ** 2))
    theta = phi + np.radians(strike)
    # r runs from 0 at the centre to 90 on the rim; azimuth is clockwise from north
    return r * np.sin(theta) * diameter / 180., r * np.cos(theta) * diameter / 180.



def local_spacing(pts: np.ndarray, tree: Optional[cKDTree] = None) -> np.ndarray:
    """
    Each point's own data spacing: the distance to its third-nearest neighbour, which on a
    regular grid of cells dx by dy is max(dx, dy) -- the four nearest are two at dx and two
    at dy. A single spacing for the whole field does not fit it on the map: the field grid
    is regular in lon/lat, and the Mercator display stretches its north-south spacing by
    sec(lat), so towards the pole the cells grow taller than a median taken over the whole
    field. A point at a corner of the field has a diagonal for its third-nearest neighbour,
    so each point takes the median of that distance over itself and its eight nearest
    points, which are mostly not corners.
    """
    if tree is None:
        tree = cKDTree(pts)
    d, _ = tree.query(pts, k=min(4, len(pts)))
    third = d[:, -1]
    _, around = tree.query(pts, k=min(9, len(pts)))
    return np.median(third[np.atleast_2d(around.T).T], axis=1)


def coverage_mask(x: np.ndarray, y: np.ndarray, xi_grid: np.ndarray, yi_grid: np.ndarray,
                  reach: float = 0.75) -> np.ndarray:
    """
    True for every display cell within `reach` times the nearest data point's own spacing
    (local_spacing) of that point: where the field has values. The interpolation
    triangulates the data points, and a triangulation covers their convex hull, so without
    this a field defined on two separate patches (or with a hole) is painted across the gap
    as if it had values there. 0.75 of the spacing fills the inside of a square of four
    points (0.71 of it from its corners) and adds less than one cell around the edge.
    """
    pts = np.column_stack([x, y])
    if len(pts) < 2:
        return np.ones(xi_grid.shape, dtype=bool)
    tree = cKDTree(pts)
    spacing = local_spacing(pts, tree)
    d, idx = tree.query(np.column_stack([xi_grid.ravel(), yi_grid.ravel()]))
    return (d <= reach * spacing[idx]).reshape(xi_grid.shape)


def coverage_shape(x: np.ndarray, y: np.ndarray, reach: float = 1.5, pad: float = 0.5,
                   straighten: float = 0.7):
    """
    Where the field has values, as a shapely geometry: the triangles of the data points'
    Delaunay triangulation whose longest edge is at most `reach` data spacings -- the
    smallest local_spacing of the triangle's corners, so a field whose cells change size
    across the map is not cut where they are larger than its median -- joined,
    straightened and padded by `pad` spacings with round corners. A triangulation spans the
    convex hull of the points, so its longer triangles bridge gaps the field has no values
    in; on a regular grid every triangle between neighbours has edges of one spacing and a
    diagonal of 1.41. The outline through the outermost grid points steps by one spacing
    along any edge not aligned with the grid; simplifying it with a tolerance of
    `straighten` spacings (Douglas-Peucker, topology preserved, so separate patches stay
    separate) straightens those steps before the padding rounds the corners. None for fewer
    than three points or a degenerate set.
    """
    import shapely

    pts = np.column_stack([x, y]).astype(float)
    if len(pts) < 3:
        return None
    try:
        tri = Delaunay(pts)
    except QhullError:
        return None
    point_spacing = local_spacing(pts)
    spacing = float(np.median(point_spacing))
    corners = pts[tri.simplices]                                   # (n, 3, 2)
    edges = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2)
    keep = edges.max(axis=1) <= reach * point_spacing[tri.simplices].min(axis=1)
    if not keep.any():
        return None
    shape = shapely.union_all(shapely.polygons(corners[keep]))
    shape = shape.simplify(straighten * spacing, preserve_topology=True)
    return shape.buffer(pad * spacing, quad_segs=8)


def contour_grid(xi_grid: np.ndarray, yi_grid: np.ndarray, mask: np.ndarray,
                 max_cells: int = _MAX_CONTOUR_CELLS,
                 max_factor: int = _MAX_CONTOUR_UPSAMPLE
                 ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    A finer grid for the filled contours only, and which of its cells to paint. contourf
    draws straight segments across each cell, and the display cells are about as large as
    the field's own grid spacing, so on the display grid the contours came out as
    polygons. This grid covers the display cells `mask` keeps (plus one around them) at up
    to `max_factor` times their resolution, within `max_cells` cells -- so a small
    coseismic patch is refined further than a field spanning the whole map. The field is
    evaluated on it with the same interpolant as on the display grid, so the contours are
    that interpolant's, not a resampling of the display cells. A fine cell is painted when
    its nearest display cell in the mask dilated by one is: the steps that leaves lie
    outside the outline the contours are clipped to. Arrows, ellipses and the masks stay on
    the display grid.
    """
    mask = np.asarray(mask, dtype=bool).reshape(xi_grid.shape)
    if not mask.any():
        return xi_grid, yi_grid, mask
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    r0, r1 = max(rows[0] - 1, 0), min(rows[-1] + 2, mask.shape[0])
    c0, c1 = max(cols[0] - 1, 0), min(cols[-1] + 2, mask.shape[1])
    ny, nx = r1 - r0, c1 - c0
    paint = ndimage.binary_dilation(mask, structure=np.ones((3, 3), dtype=bool))[r0:r1, c0:c1]
    factor = int(min(max_factor, np.sqrt(max_cells / (ny * nx))))
    if factor < 2 or ny < 2 or nx < 2:
        return xi_grid[r0:r1, c0:c1], yi_grid[r0:r1, c0:c1], paint
    fy = np.linspace(0, ny - 1, (ny - 1) * factor + 1)
    fx = np.linspace(0, nx - 1, (nx - 1) * factor + 1)
    x_grid, y_grid = np.meshgrid(np.interp(fx, np.arange(nx), xi_grid[0, c0:c1]),
                                 np.interp(fy, np.arange(ny), yi_grid[r0:r1, 0]))
    fine_paint = paint[np.rint(fy).astype(int)[:, None], np.rint(fx).astype(int)[None, :]]
    return x_grid, y_grid, fine_paint


def cells_inside(shape, cells: np.ndarray) -> np.ndarray:
    """Which (x, y) cells lie inside a shapely geometry, holes excluded (matplotlib's
    Path.contains_points ignores holes, so it cannot answer this for the clip path)."""
    import shapely

    if shape is None or shape.is_empty:
        return np.ones(len(cells), dtype=bool)
    return shapely.contains_xy(shape, cells[:, 0], cells[:, 1])


def shape_to_path(shape) -> Optional[Path]:
    """A shapely (Multi)Polygon as a matplotlib Path for clipping, holes included: exteriors
    counter-clockwise and holes clockwise, so the non-zero fill rule of the renderer leaves
    the holes out."""
    from shapely.geometry.polygon import orient

    if shape is None or shape.is_empty:
        return None
    vertices, codes = [], []
    for poly in getattr(shape, 'geoms', [shape]):
        if poly.geom_type != 'Polygon' or poly.is_empty:
            continue
        poly = orient(poly, 1.0)              # exterior counter-clockwise, holes clockwise
        for ring in (poly.exterior, *poly.interiors):
            xy = np.asarray(ring.coords)
            vertices.append(xy)
            codes.append([Path.MOVETO] + [Path.LINETO] * (len(xy) - 2) + [Path.CLOSEPOLY])
    if not vertices:
        return None
    return Path(np.vstack(vertices), np.concatenate(codes))


class FieldVisualizer:
    """
    Main orchestrator for field visualization.

    Handles figure creation, field switching with view preservation,
    and coordinates between renderer, widgets, and interactions.
    """

    def __init__(self, config: Optional[FieldPlotConfig] = None):
        """
        Initialize the field visualizer.

        Parameters
        ----------
        config : FieldPlotConfig, optional
            Configuration for the visualization. Uses defaults if not provided.
        """
        self.config = config or FieldPlotConfig()
        self.renderer = CartopyRenderer(
            resolution=self.config.coastline_resolution,
            show_plate_boundaries=self.config.show_plate_boundaries,
            plate_boundary_color=self.config.plate_boundary_color,
            plate_boundary_width=self.config.plate_boundary_width,
            show_volcanoes=self.config.show_volcanoes,
            volcano_color=self.config.volcano_color,
            volcano_size=self.config.volcano_size
        )
        self.state = PlotState()

        self.fig = None
        self.axes = None
        self.widgets = None
        self.interaction = None

        # For linked zoom
        self._syncing_views = False
        self._xlim_cids = []
        self._ylim_cids = []

        # Store original view limits for reset view button
        self._original_xlim = None
        self._original_ylim = None

        # Data storage
        self._lon = None
        self._lat = None
        self._data = None
        self._stations_lon = None
        self._stations_lat = None
        self._stations_data = None
        self._stations_names = None
        self._sparse_lon = None
        self._sparse_lat = None
        self._sparse_data = None
        self._sparse_names = None
        self._covar = None
        self._on_station_click = None
        self._field_names = None

    def plot(
            self,
            lon: List[np.ndarray],
            lat: List[np.ndarray],
            data: List[np.ndarray],
            stations_lon: np.ndarray,
            stations_lat: np.ndarray,
            stations_data: List[np.ndarray],
            stations_names: List[str],
            on_station_click: Optional[Callable[[int], None]] = None,
            available_fields: Optional[List[str]] = None,
            covar: Optional[List[np.ndarray]] = None,
            sparse_lon: np.ndarray = None,
            sparse_lat: np.ndarray = None,
            sparse_data: List[np.ndarray] = None,
            sparse_names: List[str] = None,
            on_sparse_click: Optional[Callable[[int], None]] = None,
            field_notes: Optional[List[Optional[str]]] = None,
            epoch_callback: Optional[Callable[[int, float], tuple]] = None,
            epoch_limits: Optional[Tuple[float, float]] = None,
            epoch_indices: Optional[List[int]] = None,
            sigma_data: Optional[List[Optional[np.ndarray]]] = None,
            epoch_marks: Optional[List[float]] = None,
            field_units: Optional[List[str]] = None,
            focal_mechanisms: Optional[List[Optional[FocalMechanism]]] = None,
            station_vectors: Optional[List[bool]] = None,
            station_sources: Optional[List[Optional[Tuple[np.ndarray, str]]]] = None,
            field_groups: Optional[List[Optional[Tuple[str, str]]]] = None
    ) -> plt.Figure:
        """
        Create the field visualization.

        Parameters
        ----------
        lon : List[np.ndarray]
            Grid longitude coordinates for each field
        lat : List[np.ndarray]
            Grid latitude coordinates for each field
        data : List[np.ndarray]
            Field data arrays, each (3, n) for East, North, Up
        stations_lon, stations_lat : np.ndarray
            Station coordinates
        stations_data : List[np.ndarray]
            Station data for each field, each (3, n_stations)
        stations_names : List[str]
            Station names
        on_station_click : Callable, optional
            Callback when station is clicked
        available_fields : List[str], optional
            Names for each field
        covar : List[np.ndarray], optional
            Covariance data for uncertainty ellipses
        sparse_lon, sparse_lat : np.ndarray, optional
            Sparse station coordinates
        sparse_data : List[np.ndarray], optional
            Sparse station data for each field, each (3, n_sparse)
        sparse_names : List[str], optional
            Sparse station names
        focal_mechanisms : List[Optional[FocalMechanism]], optional
            Parallel to `data`: the mechanism to draw at the epicentre while that field is
            shown, or None for a field that belongs to no single event
        station_vectors : List[bool], optional
            Parallel to `data`: False for a field whose arrows at the full stations should
            not be drawn. Missing entries mean True.
        station_sources : List[Optional[Tuple[np.ndarray, str]]], optional
            Parallel to `data`: (boolean mask over the full stations, legend label) of the
            stations that define the field, coloured while it is shown; None, or a missing
            entry, for a field that marks none.
        field_groups : List[Optional[Tuple[str, str]]], optional
            Parallel to `data`: (group label, member label) for a field reached through
            its group's event list rather than its own entry in the selector, None
            for a field listed on its own. See WidgetManager.create_field_selector.

        Returns
        -------
        fig : matplotlib.figure.Figure
            The created figure
        """
        plt.ion()

        # Store data
        self._lon = lon
        self._lat = lat
        self._data = data
        self._stations_lon = stations_lon
        self._stations_lat = stations_lat
        self._stations_data = stations_data
        self._stations_names = stations_names
        self._sparse_lon = sparse_lon
        self._sparse_lat = sparse_lat
        self._sparse_data = sparse_data
        self._sparse_names = sparse_names
        self._on_sparse_click = on_sparse_click
        self._covar = covar
        self._field_notes = field_notes or []
        self._interp_cache = {}
        self._locked_levels = {}
        self._locked_magnitude = {}
        # The same locks for an epoch panel's uncertainty view: (0, peak) per panel, and
        # the magnitude-mode pair
        self._locked_sigma = {}
        self._locked_sigma_magnitude = {}
        self._magnitude = False
        self._unit_vectors = False
        self._sigma_data = sigma_data or []
        self._epoch_marks = epoch_marks or []
        self._field_units = field_units or []
        self._focal_mechanisms = focal_mechanisms or []
        self._station_vectors = station_vectors or []
        self._station_sources = station_sources or []
        self._field_groups = field_groups or []
        self._show_sigmas = bool(self.config.plot_sigmas)
        self._epoch_callback = epoch_callback
        self._epoch_limits = epoch_limits
        self._epoch_indices = set(epoch_indices or [])
        # Arrow scale for the epoch-dependent panels, frozen on first render. See
        # _process_data: re-deriving it per epoch makes the arrows the same length at
        # every epoch and hides the thing the slider exists to show.
        self._epoch_reference: dict = {}
        self._on_station_click = on_station_click
        self._field_names = available_fields or [f"Field {i}" for i in range(len(data))]

        # Set up projection using first field (most extensive)
        self.renderer.get_projection(lon[0], lat[0])

        # Create figure with fixed layout
        self._create_figure()

        # Set up the maps
        for ax in self.axes:
            self.renderer.setup(ax, lon[0], lat[0])

        # Transform station coordinates
        self.state.x_stn, self.state.y_stn = self.renderer.transform(stations_lon, stations_lat)

        # Transform sparse station coordinates
        if sparse_lon is not None and len(sparse_lon) > 0:
            self.state.x_sparse, self.state.y_sparse = self.renderer.transform(sparse_lon, sparse_lat)

        # Process and display first field
        self._process_data(0)
        self._draw_all_subplots()

        # Set up widgets
        self._setup_widgets()

        # Set up interaction on first axis only
        self._setup_interaction()

        # Set up linked zoom across all axes
        self._setup_linked_zoom()

        # Store original view limits and initialize navigation stack for Home button
        self._store_original_view()

        # Save if requested
        if self.config.output_file:
            plt.savefig(self.config.output_file, dpi=self.config.dpi, bbox_inches='tight')
            print(f"Figure saved to {self.config.output_file}")

        plt.show()
        return self.fig

    def _create_figure(self) -> None:
        """Create the figure with fixed layout using GridSpec."""
        self.fig = plt.figure(
            figsize=self.config.figsize,
            dpi=self.config.dpi,
            constrained_layout=False
        )

        # Create GridSpec with fixed margins (never use tight_layout)
        gs = GridSpec(
            1, 3,
            figure=self.fig,
            left=0.18,
            right=0.98,
            bottom=0.12,
            top=0.90,
            wspace=0.08
        )

        # Create axes with Cartopy projection
        self.axes = []
        for i in range(3):
            ax = self.fig.add_subplot(gs[0, i], projection=self.renderer.projection)
            # Keep geographic aspect ratio but adjust data limits instead of box size
            # This prevents axis resizing on zoom while maintaining map proportions
            ax.set_adjustable('datalim')
            self.axes.append(ax)

        # Dedicated colorbar axes, created once at fixed positions.
        #
        # plt.colorbar(cs, ax=ax) steals space from its parent to make room, and removing
        # it does not hand all of that space back. Every redraw therefore left the map
        # axes a little smaller -- and these axes are adjustable='datalim' with a fixed
        # aspect, so matplotlib absorbs a smaller box by WIDENING the data limits. The
        # result was a map that zoomed out a little on every draw, with no interaction at
        # all, compounding without limit. Giving the colorbars their own axes means the
        # map boxes are never touched.
        # The map axes have to give up the space themselves now, since the colorbars no
        # longer take it: the gridspec cell is split into the map and, below it, a strip
        # for the bar. The 0.8 reproduces the height the axes used to settle at once
        # plt.colorbar had taken its cut, so the layout is unchanged from before.
        self._cbar_axes = []
        self._cbar_rects = []
        for ax in self.axes:
            cell = ax.get_position()
            map_height = 0.8 * cell.height
            ax.set_position([cell.x0, cell.y0 + cell.height - map_height,
                             cell.width, map_height])
            rect = [cell.x0, cell.y0 + cell.height - map_height - 0.055,
                    cell.width, 0.022]
            self._cbar_rects.append(rect)
            self._cbar_axes.append(self.fig.add_axes(list(rect)))


        self.fig.suptitle(self.config.title, fontsize=16, fontweight='bold')

        # One-line caption for the selected field, empty for most of them. Lives on the
        # figure rather than in the field selector: the selector is already as wide as
        # its longest event label, while there is a full figure width going spare here.
        # In the strip between the colorbar labels and the slider row -- the only band of
        # full figure width that is reliably free. Above it collides with the subplot
        # titles, below it with the Vector Scale slider.
        self._note_text = self.fig.text(
            0.5, 0.128, '', ha='center', va='center', fontsize=9,
            color='firebrick', style='italic')
        self._update_field_note(self.state.current_field_index)

    def _process_data(self, field_index: int) -> None:
        """
        Process field data for display.

        Parameters
        ----------
        field_index : int
            Index of the field to process
        """
        lon = self._lon[field_index]
        lat = self._lat[field_index]
        data = self._sigma_source(field_index)

        # Transform coordinates to projection
        x, y = self.renderer.transform(lon, lat)

        # Extract components (convert to mm)
        ve = data[0, :] * 1000.0  # East
        vn = data[1, :] * 1000.0  # North
        vu = data[2, :] * 1000.0  # Up

        # Station data
        stn_data = self._stations_data[field_index]
        self.state.ve_stn = stn_data[0, :] * 1000.0
        self.state.vn_stn = stn_data[1, :] * 1000.0

        # Sparse station data
        if self._sparse_data is not None and len(self._sparse_data) > field_index:
            sp_data = self._sparse_data[field_index]
            self.state.ve_sparse = sp_data[0, :] * 1000.0
            self.state.vn_sparse = sp_data[1, :] * 1000.0

        # Everything here that does not depend on the field VALUES is cached: the display
        # grid, the Delaunay triangulation griddata would otherwise rebuild three times
        # per call, and the ocean mask. The epoch slider re-enters this method with the
        # same geometry and different values on every move, and without the cache that is
        # three triangulations and a point-in-polygon pass over the whole display grid
        # each time.
        valid = ~np.isnan(ve)
        key = (field_index, valid.tobytes())
        cached = self._interp_cache.get(key)

        if cached is None:
            grid_spacing = self.config.grid_spacing_m
            xi = np.linspace(x.min(), x.max(), int((x.max() - x.min()) / grid_spacing))
            yi = np.linspace(y.min(), y.max(), int((y.max() - y.min()) / grid_spacing))
            xi_grid, yi_grid = np.meshgrid(xi, yi)

            points = np.column_stack([x[valid], y[valid]])
            tri = Delaunay(points)
            glon, glat = self.renderer.inverse_transform_grid(xi_grid, yi_grid)
            mask = CartopyRenderer.mask_ocean_points(glon.flatten(), glat.flatten(), 25)
            # Paint only where the field has values, not across the hull of its points.
            # Cells within one data spacing get a value -- enough to cover the outline --
            # and the filled contours are clipped to the outline itself, so the edge is
            # smooth rather than the staircase of the display cells.
            mask = np.asarray(mask, dtype=bool).ravel() & coverage_mask(
                x[valid], y[valid], xi_grid, yi_grid, reach=1.0).ravel()
            # Outline of the field's values, cut at the coastline: the ocean mask keeps
            # display cells up to 25 km offshore so the colour reaches the coast, and the
            # clip ends it on the coastline itself.
            outline = coverage_shape(x[valid], y[valid])
            if outline is not None:
                land = self.renderer.land_in_projection(np.asarray(lon)[valid],
                                                        np.asarray(lat)[valid])
                on_land = outline.intersection(land) if land is not None else None
                if on_land is not None and not on_land.is_empty:
                    outline = on_land
            clip_path = shape_to_path(outline)
            cells = np.column_stack([xi_grid.ravel(), yi_grid.ravel()])
            inside = cells_inside(outline, cells).reshape(xi_grid.shape)
            # A cell between the outermost data points and the outline lies outside the
            # triangulation, where the interpolator gives nothing; it takes its nearest
            # point's value so the colour reaches the edge.
            tree = cKDTree(points)
            _, nearest = tree.query(cells)
            xf_grid, yf_grid, fine_mask = contour_grid(xi_grid, yi_grid, mask)
            _, fine_nearest = tree.query(np.column_stack([xf_grid.ravel(), yf_grid.ravel()]))
            fine = (xf_grid, yf_grid, fine_mask.ravel(), fine_nearest)

            cached = (xi_grid, yi_grid, tri, mask, clip_path, inside, nearest, fine)
            self._interp_cache[key] = cached

        xi_grid, yi_grid, tri, mask, clip_path, inside, nearest, fine = cached

        def interpolate(values, grid=(xi_grid, yi_grid, mask, nearest)):
            gx, gy, keep, near = grid
            out = CloughTocher2DInterpolator(tri, values[valid])(gx, gy)
            gap = np.isnan(out.ravel())
            out.flat[gap] = values[valid][near[gap]]
            out.flat[~keep] = np.nan
            return out

        ve_grid = interpolate(ve)
        vn_grid = interpolate(vn)
        vu_grid = interpolate(vu)

        # Store in state
        self.state.clip_path = clip_path
        self.state.inside_grid = inside
        self.state.xi_grid = xi_grid
        self.state.yi_grid = yi_grid
        self.state.ve_grid = ve_grid
        self.state.vn_grid = vn_grid
        self.state.vu_grid = vu_grid
        # The same interpolant on the finer grid the filled contours are drawn on
        self.state.contour_x, self.state.contour_y = fine[0], fine[1]
        self.state.contour_ve = interpolate(ve, fine)
        self.state.contour_vn = interpolate(vn, fine)
        self.state.contour_vu = interpolate(vu, fine)

        # Process covariance if available
        if self._show_sigmas and self._covar is not None and self._covar[field_index] is not None:
            cov_en = self._covar[field_index][0, :] * (1000.0 ** 2)
            self.state.cov_grid = interpolate(cov_en)
            self.state.contour_cov = interpolate(cov_en, fine)
        else:
            self.state.cov_grid = None
            self.state.contour_cov = None

        # Reference vector for the arrow scale, taken from the FIELD even when the
        # uncertainty is the thing being contoured. The arrows always show the field, so
        # deriving their scale from whatever is on the colour map made them jump by the
        # ratio of the two -- about 15x here, since a velocity of 15 mm/yr has a sigma
        # near 1 mm/yr -- the moment the uncertainty box was ticked.
        field = self._data[field_index]
        reference = np.nanmax(np.hypot(field[0, :], field[1, :])) * 1000.0
        if not np.isfinite(reference) or reference <= 0:
            reference = float(np.nanmax(np.hypot(ve_grid, vn_grid)))

        # An epoch-dependent panel keeps the scale it was first drawn at, which is the
        # last epoch -- the largest the field gets. Re-deriving it per epoch normalises
        # the arrows to whatever is on screen, so they come out the same length at every
        # epoch however much the field has actually accumulated, and the only cue that
        # anything changed is the number on the quiver key. That reads as the field
        # jumping to a constant the moment the slider leaves its start, when in fact it
        # is 0.004 mm there and growing smoothly. The colour scale is already fixed
        # across epochs; this makes the arrows agree with it.
        if field_index in self._epoch_indices:
            if field_index in self._epoch_reference:
                reference = self._epoch_reference[field_index]
            elif np.isfinite(reference) and reference > 0:
                self._epoch_reference[field_index] = float(reference)
        # Final backstop. The arrow scale is reference_vector * scale_factor and goes
        # straight into quiver's `scale`, which divides by it -- so a field whose
        # horizontal part is identically zero or all-NaN takes the entire figure down
        # with a ZeroDivisionError from inside the draw, nowhere near the cause. That is
        # not hypothetical: a zero-tied event has exactly zero horizontal parameters.
        # A nominal 1 mm reference draws such a field as arrows of no length, which is
        # the honest rendering of a field that is zero.
        if not np.isfinite(reference) or reference <= 0:
            logger.warning(f'field {field_index} has no finite, non-zero horizontal '
                           f'magnitude; drawing it at a nominal 1 mm arrow scale')
            reference = 1.0
        self.state.reference_vector = float(reference)
        self.state.current_field_index = field_index

    def _panel_specs(self) -> List[dict]:
        """What each of the three panels shows, as (label, field, vectors, contours,
        visible).

        Component mode is the long-standing East / North / Up. Magnitude mode replaces
        the first two with one horizontal-magnitude panel and hides the third: the
        separate E and N colour fields are hard to read as one vector field, and the
        arrows already carry the direction.
        """
        st = self.state
        if not self._magnitude:
            return [
                dict(label='East', field=st.ve_grid, contour_field=st.contour_ve,
                     vectors=True, contours=False, visible=True),
                dict(label='North', field=st.vn_grid, contour_field=st.contour_vn,
                     vectors=True, contours=False, visible=True),
                dict(label='Up', field=st.vu_grid, contour_field=st.contour_vu,
                     vectors=False, contours=True, visible=True),
            ]

        horizontal, kind = self._horizontal_scalar(st.ve_grid, st.vn_grid, st.cov_grid)
        contour_horizontal, _ = self._horizontal_scalar(st.contour_ve, st.contour_vn,
                                                        st.contour_cov)
        return [
            dict(label='Horizontal magnitude', field=horizontal,
                 contour_field=contour_horizontal, vectors=True,
                 contours=False, visible=True, sequential=True, sigma_kind=kind),
            dict(label='Up', field=st.vu_grid, contour_field=st.contour_vu, vectors=False,
                 contours=True, visible=True),
            dict(label=None, field=None, vectors=False, contours=False, visible=False),
        ]

    def _showing_sigma(self) -> bool:
        """Whether the panels are currently contouring an uncertainty rather than a
        field. Not the same as the toggle being on: a panel without an uncertainty keeps
        showing its field, so it stays signed."""
        return self._show_sigmas and self.has_sigma(self.state.current_field_index)

    def _horizontal_scalar(self, east, north, covar):
        """The scalar the magnitude panel contours from the east, north and E-N covariance
        grids given (the display grid's or the contour grid's), and which definition was
        used.

        Showing the field: the vector magnitude, hypot(E, N).

        Showing the uncertainty: the SEMI-MAJOR AXIS of the error ellipse, so the colour
        and the ellipses drawn over it are the same quantity. For the 2x2
        [[sE^2, c], [c, sN^2]] that is sqrt of the larger eigenvalue,

            lambda+ = (a + b) / 2 + sqrt(((a - b) / 2)^2 + c^2)

        which is not hypot(sE, sN): the quadrature sum ignores the E-N correlation and is
        the ellipse's RMS radius rather than its longest axis. It falls back to the
        quadrature sum when the field carries no E-N covariance.
        """
        if not self._show_sigmas or covar is None:
            return np.hypot(east, north), 'magnitude'

        var_e, var_n = east ** 2, north ** 2
        mean = (var_e + var_n) / 2.0
        spread = np.sqrt(((var_e - var_n) / 2.0) ** 2 + covar ** 2)
        return np.sqrt(np.clip(mean + spread, 0.0, None)), 'semi-major'

    def _draw_all_subplots(self) -> None:
        """Draw all three subplots."""
        for i, (ax, spec) in enumerate(zip(self.axes, self._panel_specs())):
            ax.set_visible(spec['visible'])
            self._cbar_axes[i].set_visible(spec['visible'])
            if not spec['visible']:
                continue
            self._draw_subplot(ax, i, spec, connect_interaction=(i == 0))

    def _draw_subplot(self, ax, index: int, spec: dict, connect_interaction: bool = False) -> None:
        """
        Draw a single subplot.

        Parameters
        ----------
        ax : matplotlib.axes.Axes
            The axis to draw on
        index : int
            Component index (0=East, 1=North, 2=Up)
        label : str
            Component label
        connect_interaction : bool
            Whether to set up interaction handlers on this axis
        """
        field = spec['field']
        label = self._panel_label(spec)

        # A sigma is non-negative, whichever panel it is on. Without this the range was
        # forced symmetric about zero, so an uncertainty colourbar ran from -1.925 to
        # 1.925 mm/yr and half of it described values that cannot occur.
        non_negative = bool(spec.get('sequential')) or self._showing_sigma()
        vmin, vmax = self._colour_range(index, field, non_negative=non_negative)

        levels = np.linspace(vmin, vmax, self.config.n_contour_levels)

        # Draw contours
        # A magnitude is non-negative, so the diverging map would put its midpoint at
        # half the maximum and render everything below that as saturated colour.
        smooth = ((self.state.contour_x, self.state.contour_y, spec['contour_field'])
                  if spec.get('contour_field') is not None
                  else (self.state.xi_grid, self.state.yi_grid, field))
        cs = ax.contourf(
            *smooth,
            levels=levels,
            cmap=_SEQUENTIAL_CMAP if non_negative else self.config.cmap,
            extend=self.config.colorbar_extend,
            transform=self.renderer.projection
        )
        self._clip_to_outline(cs, ax)
        self.state.contours[index] = cs

        # Rebuilt on its own fixed axes, not with ax=... . Recreating is what gives the
        # correct ticks for a new field -- update_normal leaves a contour colorbar's
        # boundaries stale, so the bar kept the previous field's numbers. Doing it on a
        # dedicated cax is harmless; it was plt.colorbar(ax=ax) stealing from the map
        # axis that used to shrink the box on every redraw.
        cax = self._cbar_axes[index]
        cax.set_visible(True)
        cax.clear()
        # clear() keeps the aspect the previous Colorbar set on this axis, which would
        # squeeze the rebuilt bar down to a stub
        cax.set_aspect('auto')
        cbar = self.fig.colorbar(cs, cax=cax, orientation='horizontal')
        # Colorbar() installs an axes locator that re-derives the cax position at DRAW
        # time to honour its aspect, so the bar narrowed on every redraw -- the same
        # creep the map axes had, moved onto the cax. Dropping the locator and pinning
        # the rect is what actually holds it; set_position alone does not, because the
        # locator runs afterwards.
        cax.set_axes_locator(None)
        cax.set_aspect('auto')
        cax.set_position(list(self._cbar_rects[index]))
        cbar.set_label(label, fontsize=9)
        self.state.colorbars[index] = cbar

        # Calculate scale
        scale = self.state.reference_vector * self.state.scale_factor

        # Draw vectors (only for East and North)
        if spec['vectors']:
            if self._show_sigmas and self.state.cov_grid is not None:
                self._draw_ellipses(ax, index, scale)
            else:
                self._draw_quivers(ax, index, scale)

        # Draw station markers and vectors
        scatter = ax.scatter(
            self.state.x_stn, self.state.y_stn,
            s=10, c='black', marker='o',
            zorder=10,
            label='full station',
            transform=self.renderer.projection
        )
        self.state.scatter_artists[index] = scatter
        self.state.scatter_sources[index] = self._draw_station_sources(ax)

        if spec['vectors'] and self._station_vectors_shown():
            q_stn = ax.quiver(
                self.state.x_stn, self.state.y_stn,
                *self._arrows(self.state.ve_stn, self.state.vn_stn),
                scale=scale,
                color=self.config.vector_color,
                width=self.config.vector_width,
                edgecolor=self.config.vector_edge_color,
                linewidth=self.config.vector_edge_width,
                zorder=6,
                transform=self.renderer.projection
            )
            self.state.quivers_stn[index] = q_stn

        # Draw sparse station markers and vectors
        if self.state.x_sparse is not None and len(self.state.x_sparse) > 0:
            scatter_sp = ax.scatter(
                self.state.x_sparse, self.state.y_sparse,
                s=20, c='lime', marker='o',
                zorder=10,
                label='sparse station',
                transform=self.renderer.projection
            )
            self.state.scatter_sparse[index] = scatter_sp

            if spec['vectors'] and self.state.ve_sparse is not None:
                q_sp = ax.quiver(
                    self.state.x_sparse, self.state.y_sparse,
                    *self._arrows(self.state.ve_sparse, self.state.vn_sparse),
                    scale=scale,
                    color=self.config.vector_color,
                    width=self.config.vector_width,
                    edgecolor=self.config.vector_edge_color,
                    linewidth=self.config.vector_edge_width,
                    zorder=6,
                    transform=self.renderer.projection
                )
                self.state.quivers_sparse[index] = q_sp

        plane_handle = self._draw_beachball(ax, index)

        # Which marker is which. The two station classes are not interchangeable -- a full
        # station owns the parameters the field is built from, a sparse one is only
        # predicted by it -- and nothing on the figure said so. Re-created rather than
        # updated on every _draw_subplot: ax.legend() replaces the axes' existing legend,
        # and switch_field removes and redraws these artists.
        station_handles = [scatter]
        if self.state.scatter_sources[index] is not None:
            station_handles.append(self.state.scatter_sources[index])
        if self.state.scatter_sparse[index] is not None:
            station_handles.append(self.state.scatter_sparse[index])
        if plane_handle is not None:
            station_handles.append(plane_handle)
        volcano_handle = self.renderer.volcano_legend_handle()
        if volcano_handle is not None:
            station_handles.append(volcano_handle)
        ax.legend(handles=station_handles, loc='lower left', fontsize=7,
                  framealpha=0.85, borderpad=0.4, handletextpad=0.3).set_zorder(20)

        ax.set_title(label, fontsize=12, fontweight='bold')

        # Add contour lines for the vertical panel
        if spec['contours']:
            cs_lines = ax.contour(
                *smooth,
                levels=10, colors='black',
                linewidths=0.5, alpha=0.4,
                transform=self.renderer.projection
            )
            self._clip_to_outline(cs_lines, ax)
            self.state.contour_lines[index] = cs_lines
            labels = ax.clabel(cs_lines, inline=True, fontsize=7, fmt='%1.1f')
            self.state.contour_labels[index] = labels

    def _clip_to_outline(self, artist, ax) -> None:
        """Clip a contour set to the outline of where the shown field has values, and to
        the map axes.

        An artist has one clip path. Setting the outline replaces the axes patch that
        add_collection clipped it to, so without the clip box a zoomed-in map drew the
        field across the axes frame and over the neighbouring panel. The Mercator axes are
        rectangular, so their bounding box is the whole of that patch.
        """
        if self.state.clip_path is not None:
            artist.set_clip_path(self.state.clip_path, ax.transData)
            artist.set_clip_box(ax.bbox)

    def _inside_only(self, grid: np.ndarray) -> np.ndarray:
        """The grid with every cell outside the field's outline blanked, for the arrows and
        ellipses, which are drawn per cell and are not clipped."""
        if self.state.inside_grid is None:
            return grid
        return np.where(self.state.inside_grid, grid, np.nan)

    def _draw_station_sources(self, ax):
        """Colour the dots of the full stations that define the shown field
        (station_sources), drawn over their black dots at the same size; None when the
        field marks none. Violet (#8e5bd6), white-edged: clear of viridis's dark purple
        and of RdBu, and not the white of the arrows, the black of the other station dots
        or the lime of the sparse ones."""
        index = self.state.current_field_index
        if index >= len(self._station_sources) or self._station_sources[index] is None:
            return None
        mask, label = self._station_sources[index]
        mask = np.asarray(mask, dtype=bool)
        if not mask.any():
            return None
        return ax.scatter(
            self.state.x_stn[mask], self.state.y_stn[mask],
            s=10, c='#8e5bd6', marker='o', edgecolors='white', linewidths=0.4,
            zorder=11, label=label,
            transform=self.renderer.projection
        )

    def _station_vectors_shown(self) -> bool:
        """Whether the shown field draws arrows at the full stations."""
        index = self.state.current_field_index
        return index >= len(self._station_vectors) or bool(self._station_vectors[index])

    def _draw_beachball(self, ax, index: int) -> Optional[Line2D]:
        """Draw the shown field's focal mechanism at its epicentre, if it has one.

        Returns the fault-plane line for the legend, or None when nothing was highlighted.
        """
        field_index = self.state.current_field_index
        if field_index >= len(self._focal_mechanisms):
            return None
        fm = self._focal_mechanisms[field_index]
        if fm is None:
            return None

        x, y = self.renderer.transform(np.array([fm.lon]), np.array([fm.lat]))
        # Points -> inches -> pixels, then moved to wherever the epicentre is on screen.
        # ScaledTranslation re-reads transData at draw time, so the ball follows every
        # pan and zoom while its size stays fixed.
        anchor = (Affine2D().scale(1. / 72.) + self.fig.dpi_scale_trans +
                  ScaledTranslation(float(x[0]), float(y[0]), ax.transData))

        # Below the station markers (zorder 10), so a station under the ball stays visible
        ball = beach([fm.strike, fm.dip, fm.rake], xy=(0, 0), width=_BEACHBALL_DIAMETER_PT,
                     linewidth=_BEACHBALL_EDGE_PT, edgecolor='black', zorder=8,
                     facecolor=(_BEACHBALL_COSEISMIC_COLOR if fm.coseismic
                                else _BEACHBALL_POSTSEISMIC_COLOR))
        ball.set_transform(anchor)
        # add_artist, not add_collection: the ball has no extent in map units and must
        # not take part in autoscaling
        ax.add_artist(ball)
        self.state.beachballs[index].append(ball)

        if fm.plane_source not in _FAULT_PLANE_STYLE:
            return None
        style, label = _FAULT_PLANE_STYLE[fm.plane_source]
        px, py = _nodal_plane_trace(fm.strike, fm.dip, _BEACHBALL_DIAMETER_PT)
        plane = Line2D(px, py, transform=anchor, color='black', lw=_FAULT_PLANE_PT,
                       ls=style, solid_capstyle='butt', zorder=9, label=label)
        ax.add_artist(plane)
        self.state.beachballs[index].append(plane)
        return plane

    @staticmethod
    def _nice_number(value: float) -> float:
        """
        Round a value to a 'nice' number (1, 2, 5, 10, 20, 50, etc.).

        Parameters
        ----------
        value : float
            The value to round

        Returns
        -------
        float
            The nearest nice number
        """
        if value <= 0:
            return 1.0

        import math
        exponent = math.floor(math.log10(value))
        fraction = value / (10 ** exponent)

        # Round to nearest nice fraction (1, 2, 5)
        if fraction < 1.5:
            nice_fraction = 1
        elif fraction < 3.5:
            nice_fraction = 2
        elif fraction < 7.5:
            nice_fraction = 5
        else:
            nice_fraction = 10

        return nice_fraction * (10 ** exponent)

    def _draw_quivers(self, ax, index: int, scale: float) -> None:
        """Draw quiver arrows for a subplot."""
        from matplotlib.offsetbox import AnchoredOffsetbox, HPacker, TextArea, DrawingArea
        from matplotlib.patches import FancyArrowPatch

        # Decimate, the way _draw_ellipses already does. Drawing one arrow per grid point
        # means 2909 arrows per panel at the default 25 km spacing, re-rendered on every
        # pan, zoom and scale-slider drag -- which is both slow and unreadable, since at
        # that density the arrows merge into a solid mass. The step is derived from the
        # grid size rather than fixed, so the display stays legible at any grid_spacing.
        step = max(1, int(np.ceil(np.sqrt(self.state.xi_grid.size / _MAX_GRID_ARROWS))))
        sl = (slice(None, None, step), slice(None, None, step))

        q = ax.quiver(
            self.state.xi_grid[sl], self.state.yi_grid[sl],
            *self._arrows(self._inside_only(self.state.ve_grid)[sl],
                          self._inside_only(self.state.vn_grid)[sl]),
            scale=scale,
            color=self.config.vector_color,
            width=self.config.vector_width,
            alpha=self.config.vector_alpha,
            edgecolor=self.config.vector_edge_color,
            linewidth=self.config.vector_edge_width,
            zorder=5,
            transform=self.renderer.projection
        )
        self.state.quivers_grid[index] = q

        if self._unit_vectors:
            # No reference arrow: in unit mode the arrow length carries no value, and a
            # key reading "20 mm/yr" next to arrows that all mean the same thing is worse
            # than no key at all.
            self.state.quiver_keys[index] = None
            return

        # Calculate a reference value that gives consistent visual arrow size
        # Target ~10% of axis width for the reference arrow visual length
        target_visual_length = 0.10
        raw_reference = target_visual_length * scale
        nice_reference = self._nice_number(raw_reference)

        # Format the label (integer if whole number, else one decimal)
        if nice_reference == int(nice_reference):
            label_text = f'{int(nice_reference)} mm[/yr]'
        else:
            label_text = f'{nice_reference:.1f} mm[/yr]'

        # Create a custom boxed reference with arrow and text
        # Fixed arrow length in pixels for consistent visual appearance
        arrow_length = 40
        arrow_height = 15

        # Drawing area for the arrow
        da = DrawingArea(arrow_length, arrow_height, 0, 0)
        arrow = FancyArrowPatch(
            (0, arrow_height / 2),
            (arrow_length - 2, arrow_height / 2),
            arrowstyle='-|>',
            mutation_scale=10,
            color='black',
            linewidth=1.5
        )
        da.add_artist(arrow)

        # Text area for the label
        txt = TextArea(label_text, textprops=dict(size=8, color='black'))

        # Pack arrow and text horizontally
        box = HPacker(children=[da, txt], align='center', pad=2, sep=5)

        # Create anchored box with white background
        anchored_box = AnchoredOffsetbox(
            loc='upper right',
            child=box,
            pad=0.3,
            frameon=True,
            bbox_to_anchor=(0.98, 0.98),
            bbox_transform=ax.transAxes,
            borderpad=0.5
        )
        anchored_box.patch.set_facecolor('white')
        anchored_box.patch.set_edgecolor('gray')
        anchored_box.patch.set_alpha(0.9)
        anchored_box.patch.set_boxstyle('round,pad=0.1')

        ax.add_artist(anchored_box)
        self.state.quiver_keys[index] = anchored_box

    def _draw_ellipses(self, ax, index: int, scale: float) -> None:
        """Draw uncertainty ellipses for a subplot."""
        step = 4
        xi_flat = self.state.xi_grid[::step, ::step].flatten()
        yi_flat = self.state.yi_grid[::step, ::step].flatten()
        ve_flat = self._inside_only(self.state.ve_grid)[::step, ::step].flatten()
        vn_flat = self._inside_only(self.state.vn_grid)[::step, ::step].flatten()
        cov_flat = self.state.cov_grid[::step, ::step].flatten()

        # Map a 3-sigma length through exactly the same transform the arrows use: quiver
        # draws a value v as v / scale of the axis width, so the equivalent length in
        # data units is v / scale * span. Previously this was an arbitrary constant,
        # which put a 0.5 mm sigma on screen as a 400 km ellipse against a 25 km grid --
        # every ellipse overlapping its neighbours. Tying it to `scale` also means the
        # ellipses follow the Vector Scale slider the way the arrows do.
        x0, x1 = ax.get_xlim()
        span = abs(x1 - x0)
        axis_per_unit = span / scale if scale else 0.0

        ellipses = []
        for j in range(ve_flat.size):
            if np.isnan(ve_flat[j]) or np.isnan(vn_flat[j]):
                continue

            # Build 2x2 covariance matrix
            cov_2x2 = np.array([
                [ve_flat[j] ** 2, cov_flat[j]],
                [cov_flat[j], vn_flat[j] ** 2]
            ])

            # Eigenvalue decomposition. The matrix is assembled from an interpolated
            # sigma field and an interpolated E-N covariance, which are gridded
            # independently, so nothing guarantees |cov| <= sigma_e * sigma_n and a
            # negative eigenvalue is entirely possible -- it produced a NaN axis and a
            # RuntimeWarning per grid point. Clip at zero and skip anything still not
            # finite rather than drawing a degenerate patch.
            eigenvalues, eigenvectors = np.linalg.eigh(cov_2x2)
            eigenvalues = np.clip(eigenvalues, 0.0, None)
            if not np.all(np.isfinite(eigenvalues)):
                continue

            # Sort by eigenvalue
            order = eigenvalues.argsort()[::-1]
            eigenvalues = eigenvalues[order]
            eigenvectors = eigenvectors[:, order]

            width = 2 * 3 * np.sqrt(eigenvalues[0]) * axis_per_unit
            height = 2 * 3 * np.sqrt(eigenvalues[1]) * axis_per_unit
            angle = np.degrees(np.arctan2(eigenvectors[1, 0], eigenvectors[0, 0]))

            ellipse = Ellipse(
                xy=(xi_flat[j], yi_flat[j]),
                width=width, height=height, angle=angle,
                edgecolor='black', facecolor='none', linewidth=1,
                transform=self.renderer.projection
            )
            ellipses.append(ax.add_patch(ellipse))

        self.state.ellipses[index] = ellipses

    def _remove_artists(self) -> None:
        """Remove all mutable artists from axes WITHOUT clearing."""
        for i in range(3):
            ax = self.axes[i]

            # Remove contours
            if self.state.contours[i] is not None:
                for coll in self.state.contours[i].collections:
                    coll.remove()
                self.state.contours[i] = None

            # Colorbars are NOT removed: they live on their own axes and are updated
            # in place by _draw_subplot. Recreating them is what used to shrink the map
            # axes a little on every redraw.

            # Remove grid quivers
            if self.state.quivers_grid[i] is not None:
                self.state.quivers_grid[i].remove()
                self.state.quivers_grid[i] = None

            # Remove quiver keys
            if self.state.quiver_keys[i] is not None:
                self.state.quiver_keys[i].remove()
                self.state.quiver_keys[i] = None

            # Remove station quivers
            if self.state.quivers_stn[i] is not None:
                self.state.quivers_stn[i].remove()
                self.state.quivers_stn[i] = None

            # Remove ellipses
            for ellipse in self.state.ellipses[i]:
                ellipse.remove()
            self.state.ellipses[i] = []

            # Remove scatter
            if self.state.scatter_artists[i] is not None:
                self.state.scatter_artists[i].remove()
                self.state.scatter_artists[i] = None

            # Remove source rings
            if self.state.scatter_sources[i] is not None:
                self.state.scatter_sources[i].remove()
                self.state.scatter_sources[i] = None

            # Remove sparse scatter
            if self.state.scatter_sparse[i] is not None:
                self.state.scatter_sparse[i].remove()
                self.state.scatter_sparse[i] = None

            # Remove sparse quivers
            if self.state.quivers_sparse[i] is not None:
                self.state.quivers_sparse[i].remove()
                self.state.quivers_sparse[i] = None

            # Remove contour lines
            if self.state.contour_lines[i] is not None:
                for coll in self.state.contour_lines[i].collections:
                    coll.remove()
                self.state.contour_lines[i] = None

            # Remove contour labels
            for label in self.state.contour_labels[i]:
                label.remove()
            self.state.contour_labels[i] = []

            # Remove the focal mechanism
            for artist in self.state.beachballs[i]:
                artist.remove()
            self.state.beachballs[i] = []

    def _update_field_note(self, field_index: int) -> None:
        """Show the caption for `field_index`, or clear it when that field has none."""
        note = ''
        if 0 <= field_index < len(self._field_notes):
            note = self._field_notes[field_index] or ''
        if self._show_sigmas and not self.has_sigma(field_index):
            note = ('no uncertainty for this panel -- it sums several events and the '
                    'cross-event covariance is not propagated to the grid')
        self._note_text.set_text(note)

    def switch_field(self, field_index: int) -> None:
        """
        Switch to a different field while preserving view state.

        Parameters
        ----------
        field_index : int
            Index of the field to switch to
        """
        if field_index == self.state.current_field_index:
            return

        self._render_field(field_index)

    def _render_field(self, field_index: int) -> None:
        """Redraw the figure for `field_index`, preserving the current view.

        Split out of switch_field, which early-returns when the index is unchanged --
        update_epoch needs exactly this work on the panel already being shown.
        """
        # 1. Capture view state from all axes
        for i, ax in enumerate(self.axes):
            self.state.view_states[i].capture(ax)

        # 2. Remove old artists (NOT ax.clear()!)
        self._remove_artists()

        # 3. Process new field data
        self._process_data(field_index)

        # 4. Draw new artists
        self._draw_all_subplots()

        # 5. Update interaction handler with new scatter artists
        if self.interaction is not None:
            self.interaction.update_scatters(self.state.scatter_artists,
                                            self.state.scatter_sparse)

        # 6. Restore view state
        for i, ax in enumerate(self.axes):
            self.state.view_states[i].restore(ax)

        # 7. Update the caption and display
        self._update_field_note(field_index)
        self.fig.canvas.draw_idle()

    def _colour_range(self, panel_index: int, field,
                      non_negative: bool = False) -> Tuple[float, float]:
        """Symmetric colour limits for one panel.

        Locked for the epoch-dependent panels: their values change by an order of
        magnitude across the slider's range, and rescaling the colourbar with every move
        makes two epochs impossible to compare by eye. The lock is set from the extremes
        of the epoch range, so the scale holds at the largest value the panel ever takes.
        """
        if self._showing_sigma():
            # an epoch panel's uncertainty has its own lock, set from its own peak across
            # the slider, so its growth with time is visible rather than rescaled away
            if self._magnitude:
                bounds = self._locked_sigma_magnitude.get(self.state.current_field_index)
                if bounds is not None and panel_index < 2:
                    return 0.0, bounds[panel_index]
            else:
                locked = self._locked_sigma.get((self.state.current_field_index, panel_index))
                if locked is not None:
                    return locked
        elif non_negative and not self._magnitude:
            pass  # fall through to the data-driven, zero-based range below
        elif self._magnitude:
            bounds = self._locked_magnitude.get(self.state.current_field_index)
            if bounds is not None and panel_index < 2:
                bound = bounds[panel_index]
                return (0.0, bound) if panel_index == 0 else (-bound, bound)
        else:
            locked = self._locked_levels.get((self.state.current_field_index, panel_index))
            if locked is not None:
                return locked

        vmin = float(np.nanmin(field))
        vmax = float(np.nanmax(field))

        # A magnitude starts at zero. Only a signed component wants the range made
        # symmetric so that the diverging colour map's midpoint lands on zero; doing it
        # to a magnitude put negative numbers on the bar for a quantity that cannot be
        # negative.
        if non_negative:
            vmin = 0.0
            if vmax <= 0.0:
                vmax = 1.0
            return vmin, vmax

        if abs(vmax) > abs(vmin):
            vmin = -vmax
        else:
            vmax = -vmin
        if vmin == vmax:
            vmin, vmax = -1.0, 1.0
        return vmin, vmax

    def _lock_epoch_levels(self) -> None:
        """Precompute the fixed colour limits of every epoch-dependent panel.

        Sampled across the epoch range rather than taken from the current epoch: the rate
        panel peaks at the earliest epoch and the cumulative one at the latest, so either
        end alone would clip the other.
        """
        if self._epoch_callback is None or self._epoch_limits is None:
            return

        lo, hi = self._epoch_limits
        epochs = np.linspace(lo, hi, 9)

        for field_index in self._epoch_indices:
            peak = np.zeros(3)
            sig_peak = np.zeros(3)
            sig_h_peak = 0.0
            for epoch in epochs:
                result = self._epoch_callback(field_index, float(epoch))
                peak = np.maximum(peak, np.nanmax(np.abs(result[0]), axis=1) * 1000.0)
                if len(result) > 3 and result[3] is not None:
                    sigma = result[3]
                    if np.isfinite(sigma).any():
                        sig_peak = np.maximum(sig_peak, np.nanmax(sigma, axis=1) * 1000.0)
                        sig_h_peak = max(sig_h_peak,
                                         float(np.nanmax(np.hypot(sigma[0], sigma[1]))) * 1000.0)

            horizontal = float(np.hypot(peak[0], peak[1]))
            for panel_index, bound in enumerate((peak[0], peak[1], peak[2])):
                bound = float(bound) or 1.0
                self._locked_levels[(field_index, panel_index)] = (-bound, bound)
                self._locked_sigma[(field_index, panel_index)] = (0.0, float(sig_peak[panel_index]) or 1.0)
            # magnitude mode: panel 0 carries |E,N| and panel 1 carries Up
            self._locked_magnitude[field_index] = (horizontal or 1.0, float(peak[2]) or 1.0)
            self._locked_sigma_magnitude[field_index] = (sig_h_peak or 1.0, float(sig_peak[2]) or 1.0)

    def _panel_label(self, spec: dict) -> str:
        """Colourbar label, saying what the quantity is and in what units.

        In uncertainty mode the magnitude panel shows sqrt(sigma_E^2 + sigma_N^2), which
        is not self-evident from the words "horizontal magnitude", so it is spelled out.
        """
        index = self.state.current_field_index
        unit = self._field_units[index] if index < len(self._field_units) else ''
        suffix = f' [{unit}]' if unit else ''

        base = spec['label']
        if self._show_sigmas and self.has_sigma(index):
            if spec.get('sequential'):
                base = ('Horizontal sigma, ellipse semi-major axis'
                        if spec.get('sigma_kind') == 'semi-major'
                        else 'Horizontal sigma = sqrt(sE^2 + sN^2)')
            else:
                base = f'{base} sigma'

        return base + suffix

    def _arrows(self, ve, vn):
        """Arrow components to draw: the vectors themselves, or all the same length.

        In unit-vector mode every arrow is normalised to the same length, so the arrows
        carry direction only and the contoured field carries magnitude. Normalised to a
        fraction of the field's largest vector rather than to 1, so the scale slider
        keeps working the way it does in the other mode.
        """
        if not self._unit_vectors:
            return ve, vn

        magnitude = np.hypot(ve, vn)
        with np.errstate(invalid='ignore', divide='ignore'):
            factor = np.where(magnitude > 0,
                              self.state.reference_vector * _UNIT_ARROW_FRACTION / magnitude,
                              0.0)
        factor = np.nan_to_num(factor, nan=0.0, posinf=0.0, neginf=0.0)
        return ve * factor, vn * factor

    def toggle_unit_vectors(self, show: bool) -> None:
        """Switch the arrows between true vectors and direction-only unit vectors."""
        self._unit_vectors = bool(show)
        self._render_field(self.state.current_field_index)
        self.fig.canvas.draw_idle()

    def _sigma_source(self, field_index: int):
        """The array to display for `field_index`: its uncertainty when the toggle is on
        and this panel has one, otherwise the field itself."""
        if self._show_sigmas and field_index < len(self._sigma_data):
            sigma = self._sigma_data[field_index]
            if sigma is not None:
                return sigma
        return self._data[field_index]

    def has_sigma(self, field_index: int) -> bool:
        """Whether `field_index` has an uncertainty view at all."""
        return (field_index < len(self._sigma_data)
                and self._sigma_data[field_index] is not None)

    def toggle_magnitude(self, show: bool) -> None:
        """Switch between East/North/Up panels and horizontal-magnitude + Up."""
        self._magnitude = bool(show)
        self._render_field(self.state.current_field_index)
        self.fig.canvas.draw_idle()

    def toggle_sigmas(self, show: bool) -> None:
        """Switch all panels between the field and its uncertainty."""
        self._show_sigmas = bool(show)
        self._interp_cache.clear()
        self._render_field(self.state.current_field_index)
        self._update_field_note(self.state.current_field_index)
        self.fig.canvas.draw_idle()

    def update_epoch(self, epoch: float) -> None:
        """Re-evaluate the epoch-dependent panels and redraw if one is on screen."""
        if self._epoch_callback is None:
            return

        for index in self._epoch_indices:
            result = self._epoch_callback(index, float(epoch))
            field, stations, sparse = result[:3]
            self._data[index] = field
            self._stations_data[index] = stations
            if self._sparse_data is not None:
                self._sparse_data[index] = sparse
            # a callback may also return (sigma, covariance) for the panel
            if len(result) > 3:
                if index < len(self._sigma_data):
                    self._sigma_data[index] = result[3]
                if self._covar is not None and index < len(self._covar):
                    self._covar[index] = result[4]

        if self.state.current_field_index in self._epoch_indices:
            self._render_field(self.state.current_field_index)

    def update_scale(self, slider_value: float) -> None:
        """
        Update vector scale based on slider value.

        Parameters
        ----------
        slider_value : float
            New slider value (1-100, higher = larger vectors)
        """
        # Invert the scale: higher slider value = larger vectors (lower quiver scale)
        # Map slider 1-100 to scale_factor that decreases with higher slider values
        inverted_value = 101 - slider_value  # 100->1, 1->100
        scale_factor = inverted_value * 10 / 50
        self.state.scale_factor = scale_factor
        scale = self.state.reference_vector * scale_factor

        # Update quivers on whichever panels carry them
        for i, spec in enumerate(self._panel_specs()):
            if not spec['vectors']:
                continue
            ax = self.axes[i]

            if self._show_sigmas and self.state.cov_grid is not None:
                # Remove old ellipses
                for ellipse in self.state.ellipses[i]:
                    ellipse.remove()
                self.state.ellipses[i] = []

                # Draw new ellipses
                self._draw_ellipses(ax, i, scale)
            else:
                # Remove old quivers
                if self.state.quivers_grid[i] is not None:
                    self.state.quivers_grid[i].remove()
                if self.state.quiver_keys[i] is not None:
                    self.state.quiver_keys[i].remove()

                # Draw new quivers
                self._draw_quivers(ax, i, scale)

            # Update station quivers
            if self.state.quivers_stn[i] is not None:
                self.state.quivers_stn[i].remove()
                self.state.quivers_stn[i] = None

            if self._station_vectors_shown():
                q_stn = ax.quiver(
                    self.state.x_stn, self.state.y_stn,
                    *self._arrows(self.state.ve_stn, self.state.vn_stn),
                    scale=scale,
                    color=self.config.vector_color,
                    width=self.config.vector_width,
                    edgecolor=self.config.vector_edge_color,
                    linewidth=self.config.vector_edge_width,
                    zorder=6,
                    transform=self.renderer.projection
                )
                self.state.quivers_stn[i] = q_stn

            # Update sparse station quivers
            if self.state.quivers_sparse[i] is not None:
                self.state.quivers_sparse[i].remove()
                self.state.quivers_sparse[i] = None

            if (self.state.x_sparse is not None and len(self.state.x_sparse) > 0
                    and self.state.ve_sparse is not None):
                q_sp = ax.quiver(
                    self.state.x_sparse, self.state.y_sparse,
                    *self._arrows(self.state.ve_sparse, self.state.vn_sparse),
                    scale=scale,
                    color=self.config.vector_color,
                    width=self.config.vector_width,
                    edgecolor=self.config.vector_edge_color,
                    linewidth=self.config.vector_edge_width,
                    zorder=6,
                    transform=self.renderer.projection
                )
                self.state.quivers_sparse[i] = q_sp

        self.fig.canvas.draw_idle()

    def _setup_widgets(self) -> None:
        """Set up UI widgets."""
        self.widgets = WidgetManager(self.fig)

        # Field selector
        self.widgets.create_field_selector(
            self._field_names,
            self.switch_field,
            initial_index=0,
            field_groups=self._field_groups
        )

        # Scale slider
        self.widgets.create_scale_slider(
            self.update_scale,
            initial_value=50.0
        )

        self._lock_epoch_levels()

        # Epoch slider, only when some panel actually depends on an epoch
        if self._epoch_callback is not None and self._epoch_limits is not None:
            self.widgets.create_epoch_slider(self.update_epoch, *self._epoch_limits,
                                             marks=self._epoch_marks)

        # Uncertainty toggle, only when some panel actually has an uncertainty
        if any(sigma is not None for sigma in self._sigma_data):
            self.widgets.create_sigma_toggle(self.toggle_sigmas, initial=self._show_sigmas)
        self.widgets.create_magnitude_toggle(self.toggle_magnitude, initial=self._magnitude)
        self.widgets.create_unit_vector_toggle(self.toggle_unit_vectors,
                                               initial=self._unit_vectors)

        # Reset view button
        self.widgets.create_reset_button(self.reset_view)

        # Keep references to prevent garbage collection
        self.fig._widgets = self.widgets

    def _setup_interaction(self) -> None:
        """Set up interaction handlers for station clicks on all axes."""
        self.interaction = InteractionHandler()
        self.interaction.setup(
            axes=self.axes,
            scatters=self.state.scatter_artists,
            x=self.state.x_stn,
            y=self.state.y_stn,
            names=self._stations_names,
            on_click=self._on_station_click,
            sparse_scatters=self.state.scatter_sparse,
            sparse_x=self.state.x_sparse,
            sparse_y=self.state.y_sparse,
            sparse_names=self._sparse_names,
            on_sparse_click=self._on_sparse_click,
            volcanoes=[self.renderer.volcano_artists.get(ax) for ax in self.axes]
        )

        # Keep reference
        self.fig._interaction = self.interaction

    def _setup_linked_zoom(self) -> None:
        """Set up linked zoom/pan across all axes."""

        def on_xlim_change(ax_changed):
            """Callback when x-limits change on any axis."""
            if self._syncing_views:
                return
            self._syncing_views = True
            try:
                new_xlim = ax_changed.get_xlim()
                for ax in self.axes:
                    if ax is not ax_changed:
                        ax.set_xlim(new_xlim)
                self.fig.canvas.draw_idle()
            finally:
                self._syncing_views = False

        def on_ylim_change(ax_changed):
            """Callback when y-limits change on any axis."""
            if self._syncing_views:
                return
            self._syncing_views = True
            try:
                new_ylim = ax_changed.get_ylim()
                for ax in self.axes:
                    if ax is not ax_changed:
                        ax.set_ylim(new_ylim)
                self.fig.canvas.draw_idle()
            finally:
                self._syncing_views = False

        # Connect callbacks for each axis
        for ax in self.axes:
            cid_x = ax.callbacks.connect('xlim_changed', on_xlim_change)
            cid_y = ax.callbacks.connect('ylim_changed', on_ylim_change)
            self._xlim_cids.append(cid_x)
            self._ylim_cids.append(cid_y)

    def _store_original_view(self) -> None:
        """Store original view limits for the Reset View button."""
        # Store original limits (use first axis as reference since they're linked)
        self._original_xlim = self.axes[0].get_xlim()
        self._original_ylim = self.axes[0].get_ylim()

        # Draw the canvas to ensure view is properly captured
        self.fig.canvas.draw()

    def reset_view(self) -> None:
        """Reset all axes to the original view (programmatic home button)."""
        if self._original_xlim is not None and self._original_ylim is not None:
            self._syncing_views = True
            try:
                for ax in self.axes:
                    ax.set_xlim(self._original_xlim)
                    ax.set_ylim(self._original_ylim)
                self.fig.canvas.draw_idle()
            finally:
                self._syncing_views = False
