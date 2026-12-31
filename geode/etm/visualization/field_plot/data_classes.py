"""
Data classes for field plot visualization.
"""

import numpy as np
from dataclasses import dataclass, field
from typing import Tuple, Optional, List, Callable


@dataclass
class ViewState:
    """
    Stores the current view (zoom/pan) state of a matplotlib axis.
    Used to preserve view when switching between fields.
    """
    xlim: Optional[Tuple[float, float]] = None
    ylim: Optional[Tuple[float, float]] = None

    def capture(self, ax) -> None:
        """Capture the current view state from an axis."""
        self.xlim = ax.get_xlim()
        self.ylim = ax.get_ylim()

    def restore(self, ax) -> None:
        """Restore the saved view state to an axis, if it actually moved.

        The comparison is not a micro-optimisation. These are cartopy GeoAxes, and
        set_xlim/set_ylim re-project and re-clip every map feature on the axis --
        coastlines, borders, plate boundaries. Measured at 3.8 s for the three panels,
        against 0.1 s to redraw all the data artists. Redrawing a field does not move the
        view, so in the common case the limits already hold the values being restored and
        the whole cost is avoidable.
        """
        if self.xlim is None or self.ylim is None:
            return

        # Both or neither. These are cartopy GeoAxes with a fixed aspect and
        # adjustable='datalim', so set_xlim and set_ylim each re-derive the OTHER axis to
        # keep the aspect: setting just one of them moves the view instead of restoring
        # it, and the error compounds on every redraw. Skipping the pair entirely when it
        # already matches is what keeps this cheap -- set_xlim/set_ylim re-project and
        # re-clip every map feature on the axis, 3.8 s for the three panels against 0.1 s
        # to redraw all the data artists.
        if (tuple(ax.get_xlim()) == tuple(self.xlim)
                and tuple(ax.get_ylim()) == tuple(self.ylim)):
            return

        ax.set_xlim(self.xlim)
        ax.set_ylim(self.ylim)

    def is_captured(self) -> bool:
        """Check if a view state has been captured."""
        return self.xlim is not None and self.ylim is not None


@dataclass
class FieldPlotData:
    """
    Container for all data needed to plot a velocity/displacement field.
    """
    # Grid coordinates (for interpolated field)
    grid_lon: np.ndarray
    grid_lat: np.ndarray

    # Field data (3, n) array: East, North, Up components
    field_data: np.ndarray

    # Station data
    stations_lon: np.ndarray
    stations_lat: np.ndarray
    stations_data: np.ndarray  # (3, n_stations) array
    stations_names: List[str]

    # Optional covariance for uncertainty ellipses
    covariance: Optional[np.ndarray] = None

    # Field metadata
    field_name: str = ""
    field_index: int = 0


@dataclass
class FocalMechanism:
    """A focal mechanism drawn at an event's epicentre on that event's panels.

    strike/dip/rake describe one nodal plane. Either plane of a double couple draws the
    same beachball, so the ball alone cannot say which plane is the fault; that is what
    `plane_source` is for, and when it is set this plane is drawn heavier.
    """
    lon: float
    lat: float
    strike: float
    dip: float
    rake: float
    # How the stacker came by this plane: 'usgs' -- the event's USGS finite-fault model;
    # 'fit' -- FaultGeometry.determine_plane chose it
    # from the coseismic offsets; 'default' -- fewer than two stations recorded a
    # coseismic offset, so nothing was fit and the stacker uses plane 0; None -- not
    # highlighted.
    plane_source: Optional[str] = None
    # False when no station recorded the event's coseismic offset, only its decay.
    coseismic: bool = True


@dataclass
class FieldPlotConfig:
    """
    Configuration for field plot visualization.
    """
    # Figure settings
    figsize: Tuple[float, float] = (18, 6)
    dpi: int = 100

    # Map settings
    coastline_resolution: str = '50m'  # Cartopy resolution: '10m', '50m', '110m'
    land_color: str = 'wheat'
    ocean_color: str = 'lightblue'
    land_alpha: float = 0.3
    show_plate_boundaries: bool = True
    plate_boundary_color: str = 'darkred'
    plate_boundary_width: float = 0.8
    show_volcanoes: bool = True
    volcano_color: str = 'orangered'
    volcano_size: float = 18.0

    # Colormap settings
    cmap: str = 'RdBu_r'
    colorbar_extend: str = 'both'
    n_contour_levels: int = 21

    # Vector settings
    initial_scale_factor: float = 10.0
    vector_color: str = 'white'
    vector_width: float = 0.003
    vector_alpha: float = 0.6
    vector_edge_color: str = 'black'
    vector_edge_width: float = 0.25

    # Station marker settings
    station_marker: str = '^'
    station_color: str = 'red'
    station_size: int = 20
    station_alpha: float = 0.6

    # Plot uncertainty ellipses instead of vectors
    plot_sigmas: bool = False

    # Grid interpolation
    grid_spacing_m: float = 20000  # Grid spacing in meters

    # Output
    output_file: Optional[str] = None

    # Title
    title: str = "GeoDE Deformation Visualizer"


@dataclass
class PlotState:
    """
    Mutable state for the plot, used for updating artists.
    """
    # Artists per subplot (indexed 0=East, 1=North, 2=Up)
    contours: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    quivers_grid: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    quivers_stn: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    quiver_keys: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    colorbars: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    ellipses: List[List[object]] = field(default_factory=lambda: [[], [], []])
    scatter_artists: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    scatter_sparse: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    # Rings around the full stations that define the shown field (station_sources)
    scatter_sources: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    quivers_sparse: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    contour_lines: List[Optional[object]] = field(default_factory=lambda: [None, None, None])
    contour_labels: List[List[object]] = field(default_factory=lambda: [[], [], []])
    beachballs: List[List[object]] = field(default_factory=lambda: [[], [], []])

    # View states for each subplot
    view_states: List[ViewState] = field(default_factory=lambda: [ViewState(), ViewState(), ViewState()])

    # Current data
    scale_factor: float = 10.0
    reference_vector: float = 1.0
    current_field_index: int = 0

    # Processed grid data (cached after process_data)
    # Outline of where the shown field has values (matplotlib Path in the map projection)
    # and which display cells fall inside it; the filled contours are clipped to the first,
    # the grid arrows and ellipses drawn only on the second.
    clip_path: Optional[object] = None
    inside_grid: Optional[np.ndarray] = None
    xi_grid: Optional[np.ndarray] = None
    yi_grid: Optional[np.ndarray] = None
    ve_grid: Optional[np.ndarray] = None
    vn_grid: Optional[np.ndarray] = None
    vu_grid: Optional[np.ndarray] = None
    cov_grid: Optional[np.ndarray] = None
    # The same fields on the finer grid only the filled and line contours are drawn on
    # (field_visualizer.contour_grid)
    contour_x: Optional[np.ndarray] = None
    contour_y: Optional[np.ndarray] = None
    contour_ve: Optional[np.ndarray] = None
    contour_vn: Optional[np.ndarray] = None
    contour_vu: Optional[np.ndarray] = None
    contour_cov: Optional[np.ndarray] = None

    # Station projected coordinates
    x_stn: Optional[np.ndarray] = None
    y_stn: Optional[np.ndarray] = None
    ve_stn: Optional[np.ndarray] = None
    vn_stn: Optional[np.ndarray] = None

    # Sparse station projected coordinates
    x_sparse: Optional[np.ndarray] = None
    y_sparse: Optional[np.ndarray] = None
    ve_sparse: Optional[np.ndarray] = None
    vn_sparse: Optional[np.ndarray] = None
