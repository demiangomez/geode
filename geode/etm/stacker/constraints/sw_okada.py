"""
SW-Okada leave-one-out interpolation mixin for coseismic and postseismic constraints.
"""

from typing import List, Tuple, TYPE_CHECKING, Dict, Optional
import hashlib
import logging

import numpy as np
from scipy.spatial import cKDTree
from tqdm import tqdm

logger = logging.getLogger(__name__)

from ..data_classes import Station
from ...core.data_classes import Earthquake
from .fault_geometry import FaultGeometry
from .base import BaseConstraint
from ..types import ConstraintType
from ....Utils import stationID, azimuthal_equidistant
from ....elasticity.elastic_interpolation import get_qpw, get_radius, spline2dgreen

if TYPE_CHECKING:
    from ..grid_system import GridSystem



def point_kernels(operator: dict, lon, lat) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    (ke, kn, ku) at arbitrary points, the rows the grid kernels would have there: ke and kn
    (M, 2N) map the sources' [E..., N...] to East and North at the points, ku (M, N) their
    U to Up. `operator` is SWOkada.point_operator, a plain dict, so a pickled field can
    evaluate itself without its constraint.

    A field read at a point used to be interpolated between grid nodes, which near the
    edge of the event's region has nodes missing on one side (or none at all, so a station
    carrying the event got no field); this computes the field at the point itself.
    """
    lon = np.atleast_1d(np.asarray(lon, dtype=float))
    lat = np.atleast_1d(np.asarray(lat, dtype=float))
    x, y = azimuthal_equidistant(np.array(operator['event_lon']), np.array(operator['event_lat']),
                                 lon, lat)
    x = np.atleast_1d(x); y = np.atleast_1d(y)
    src = np.column_stack([operator['src_x'], operator['src_y']])
    q, pp, w = get_qpw(src, np.column_stack([x, y]), operator['local_reg'],
                       operator['poisson_ratio'])
    au = spline2dgreen(np.abs((x[:, None] - operator['src_x']) + 1j * (y[:, None] - operator['src_y'])),
                       operator['p_tens'])
    return (np.hstack((q, w)) @ operator['a_dagger_h'],
            np.hstack((w, pp)) @ operator['a_dagger_h'],
            au @ operator['a_dagger_v'])


def region_edge_nodes(grid_x: np.ndarray, grid_y: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """
    Indices of the grid nodes just outside a region: outside `mask`, with a direct (not
    diagonal) neighbour inside it. The interpolation grid is regular, so the direct
    neighbours are the nodes within 1.2 spacings (diagonals are at 1.41), the spacing being
    the median nearest-neighbour distance. Where the region runs off the grid -- past its
    rectangle or its cut 4 spacings offshore -- there is no node outside it and no anchor.
    These are the zero anchors of the region's fields (ADR-0016).
    """
    grid_x = np.asarray(grid_x, dtype=float)
    grid_y = np.asarray(grid_y, dtype=float)
    inside = np.asarray(mask, dtype=bool)
    if grid_x.size < 2 or inside.all() or not inside.any():
        return np.array([], dtype=int)
    xy = np.column_stack([grid_x, grid_y])
    tree = cKDTree(xy)
    spacing = float(np.median(tree.query(xy, k=2)[0][:, 1]))
    pairs = tree.query_pairs(1.2 * spacing, output_type='ndarray')
    if pairs.size == 0:
        return np.array([], dtype=int)
    i, j = pairs[:, 0], pairs[:, 1]
    ring = np.zeros(inside.size, dtype=bool)
    ring[i[inside[j] & ~inside[i]]] = True
    ring[j[inside[i] & ~inside[j]]] = True
    return np.flatnonzero(ring)


def _pad_regularization(p: np.ndarray, n: int, s: int) -> np.ndarray:
    """The (3n, 3n) Okada annihilator on n station forces, placed in a (3s, 3s) matrix over
    s >= n sources with zeros for the sources that are not stations."""
    out = np.zeros((3 * s, 3 * s))
    for bi in range(3):
        for bj in range(3):
            out[bi * s:bi * s + n, bj * s:bj * s + n] = p[bi * n:(bi + 1) * n, bj * n:(bj + 1) * n]
    return out

class SWOkada(BaseConstraint):
    """
    SW-Okada interpolation for coseismic
    and postseismic constraints.
    """


    # Where the net-force compensator goes when a region has no edge on the grid, and so no
    # zero anchors (_station_operator, ADR-0009), as a multiple of the radius of the drawn
    # region (the farther of the stations and the masked grid) from the station centroid.
    # It must sit outside that region -- a point force has a log singularity at its own
    # location, and rendering it put the field peak at 5.5x the station amplitude from
    # the epicentre and 14.8x from the centroid, against 1.95x untied. Closer is better
    # for the far field, since the cancellation only takes hold beyond it: measured edge
    # amplitude 54/58/63/68% of untied at 1.2/1.5/2/3, with the peak at 1.83x throughout.
    COMPENSATOR_DISTANCE = 1.5

    # A zero anchor closer than this to a station carrying the event is dropped: it would ask
    # the field to be the station's value and zero at almost the same point.
    ANCHOR_CLEARANCE_KM = 10.0

    # The interpolation operator's version. A constraint built under another version (a
    # pickled session) rebuilds its grid kernels on the next solve, so the drawn field and
    # the ties do not use different operators. 1: net-force compensator (ADR-0009).
    # 2: zero anchors on the region's edge (ADR-0016). 3: postseismic fields interpolate
    # from the leave-one-out sources only (PostseismicConstraint.field_station_list,
    # ADR-0021). 4: the leave-one-out ties place the compensator where the grid kernels do
    # (compensator_point), and the anchor cache is keyed on the mask's contents.
    OPERATOR_VERSION = 4

    def __init__(self, event: Earthquake,
                 fault_geometry: FaultGeometry,
                 stations: List[Station], grid: 'GridSystem',
                 h_sigma: float = 0.001, v_sigma: float = 0.001,
                 constraint_type: ConstraintType = ConstraintType.COSEISMIC,
                 spline_tension: float = 0.10,
                 is_collision: bool = False):
        """
        Initialize coseismic constraint.

        Parameters
        ----------
        event : Earthquake
            Earthquake with magnitude, location, and focal mechanism
        stations : List[Station]
            Stations with potential coseismic observations
        grid : GridSystem
            Grid system for interpolation
        h_sigma : float
            A priori sigma for horizontal constraints [m]
        v_sigma : float
            A priori sigma for vertical constraints [m]
        spline_tension : float
            Spline tension parameter for vertical interpolation (0 < t < 1)
        """
        super().__init__(constraint_type, h_sigma, v_sigma)

        self.event = event
        self.grid = grid
        self.spline_tension = spline_tension

        # Fault geometry handles patch grids, Okada responses, and plane selection
        self.fault_geometry = fault_geometry

        self.dislocation_model = None  # (a, p) design and regularization matrices

        # Snapshot of station_list at the time the dislocation model was built.
        # Frozen here so that a later call to fault_geometry.determine_plane
        # (from a shared PostseismicConstraint) cannot corrupt the N used in
        # predict_coseismic index arithmetic.
        self._station_list: list = stations

        # Cache for target-station constraint coefficients
        self._constraint_coefficients: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        # cache for prediction kernels
        self.grid_prediction_kernels = None

        # flag to set no constraining stations (add zero-tie)
        self.is_collision = is_collision

        # SWOkada configuration
        # With the normalized scaling (weight=1 → Okada term = data term),
        # the useful range is ~0.01 (data-dominated) to ~10 (Okada-dominated).
        # Values above ~10 are saturated: incremental changes have no effect.
        # Match EtmStackerConfig's defaults, so a constraint built without an explicit
        # weight behaves the same as one the stacker configured. These were 1.0 while the
        # config default was also 1.0; see the config for why 0 is now the measured
        # default.
        self.sw_okada_h_weight = 0.0
        self.sw_okada_v_weight = 0.0

        if constraint_type == ConstraintType.COSEISMIC:
            self._mask_index = 0
        else:
            self._mask_index = 1

    @property
    def plane(self):
        """Selected fault plane index (0 or 1)."""
        return self.fault_geometry.plane

    def get_parameters_and_covariance(self, solution: np.ndarray, covariance: np.ndarray):
        """retrieve solution parameters and covariance for this constraint"""

        # total parameters
        tp = solution.shape[1]

        idx = []
        seismic = {}

        # find stations affected by event
        for stn in self._station_list:
            par, _ = stn.get_constrained_jump(self.event, solution, covariance)
            if par is not None:
                if self.constraint_type == ConstraintType.COSEISMIC:
                    idx.append(stn.get_coseismic_column(self.event))
                else:
                    idx.append(stn.get_postseismic_column(self.event, self.relaxation))
                seismic[stn] = par

        # if there is something to process, add an EtmStackerField to the return list
        if len(idx) > 1:
            v = np.array(list(seismic.values())).T
            idx = np.array(idx).flatten()
            idx_ = np.concatenate((idx, idx + tp, idx + tp * 2))
            c = covariance[idx_][:, idx_]

            return v, c
        else:
            return np.array([]), np.array([])

    def _compute_dislocation_model(self, grids: 'GridSystem', mask: np.ndarray):
        """
        Initialize dislocation model: determine plane and compute grid kernels.

        Built on field_station_list -- the sources of the leave-one-out ties: for coseismic
        the stations whose own data determine the offset, for postseismic those that also
        separate the decay (PostseismicConstraint.field_station_list) -- so that
        predict_seismic_deformation, the grid interpolation and the ties use one set of
        sources.
        Cross-validation coefficients (_compute_interpolation_coefficients) build their
        own per-station systems and are not affected by this choice.
        """
        logger.info(f'Initializing SW-Okada model for {self.event.id}')

        strike, dip = self.fault_geometry.get_strike_dip()

        # The same sources as the leave-one-out ties -- see field_station_list.
        # Deduplicate co-located stations before building anything. Two stations at the
        # same point give identical rows in both the SW and the spline Green's function
        # matrices, so `a` is exactly singular and lstsq(a.T @ a + p, a.T) discards real
        # directions at its machine-precision cutoff. On the Ecuador stack igs.qui3 and
        # igs.qui4 are 0.000 km apart and every field whose station list contained both
        # had cond(a.T @ a) ~ 1e19, against 1e2-1e6 for the fields that did not. The
        # dropped station keeps its own parameters and is still predicted by the field;
        # it just stops acting as an interpolation source. constraints/sparse.py has
        # always done this for its own interpolation sources.
        from .sparse import dedup_colocated_stations
        all_stations = dedup_colocated_stations(self.field_station_list)
        self._model_stations = all_stations
        sites_lon = np.array([stn.lon for stn in all_stations])
        sites_lat = np.array([stn.lat for stn in all_stations])

        # Nothing reads this system's matrices any more: the field covariance is
        # propagated through the grid kernels (grid_system.propagate_field_covariance), and
        # the values come from the grid kernels and the leave-one-out coefficients, both
        # built by _station_operator (stations plus the region's zero anchors). It is
        # still what marks the constraint as having a model -- interpolate_fields_to_grid
        # skips a constraint whose dislocation_model is None.
        self.dislocation_model = self.fault_geometry._compute_sw_okada_system(
            grids, sites_lon, sites_lat, strike, dip, mask,
            self.spline_tension, self.sw_okada_h_weight, self.sw_okada_v_weight
        )

        # Compute grid prediction kernels using the same all-station set so that
        # ke/kn/ku dimensions are consistent with dislocation_model and
        # station_list (N_all × N_all matrices throughout).
        logger.info('Computing earthquake response for the interpolation grid')
        ke, kn, ku = self._compute_grid_prediction_kernels(all_stations, mask)

        self.grid_prediction_kernels = (ke, kn, ku)
        self._operator_version = self.OPERATOR_VERSION

    @property
    def field_station_list(self) -> List[Station]:
        """station_list without the stations whose own data do not determine this
        constraint's parameter (Station.determines; relaxation is None for coseismic).
        For a coseismic constraint this is exactly the sources CoseismicConstraint.
        select_stations returns; PostseismicConstraint overrides it with its own sources,
        which also require a separable decay.
        Those are set by the ties alone, a coseismic offset across a gap to within the
        coseismic sigma, so a field interpolated through them carries their posterior
        uncertainty -- on the Ecuador stack 0.4-0.9 m at ecu.qui1, col.popa and col.cali,
        which was the hotspot of the total displacement uncertainty. They are still
        targets and are still predicted by the field."""
        return [stn for stn in self._station_list if stn.determines(self.event, self.relaxation)]

    @property
    def model_station_list(self) -> List[Station]:
        """The stations dislocation_model and grid_prediction_kernels were actually built
        on: field_station_list with co-located duplicates removed. Anything that indexes into
        those matrices must use this list, not station_list. getattr for sessions pickled
        before the deduplication existed."""
        return getattr(self, '_model_stations', None) or self._station_list

    def compute_constraint_coefficients(self, target_station: Station,
                                        constraining_stations: List[Station],
                                        grids: 'GridSystem') -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Compute SW-Okada leave-one-out coefficients for predicting a target station.

        Returns (ke, kn, ku), each of length 3*N_other where
        N_other = len(constraining_stations) - 1.
        """
        mask = grids.earthquake_masks[self.event.id][self._mask_index]

        if (self.dislocation_model is None
                or getattr(self, '_operator_version', 1) != self.OPERATOR_VERSION):
            self._compute_dislocation_model(grids, mask)

        station_id = stationID(target_station)

        if station_id in self._constraint_coefficients:
            return self._constraint_coefficients[station_id]

        ke, kn, ku = self._compute_interpolation_coefficients(
            target_station, constraining_stations, mask
        )

        self._constraint_coefficients[station_id] = (ke, kn, ku)

        return ke, kn, ku

    def _local_reg(self, lon: np.ndarray, lat: np.ndarray) -> float:
        """
        SW regularization offset [km] for a set of sites: max(8, median nearest-neighbour
        separation / 2), the same formula fault_geometry._compute_sw_okada_system uses.
        Guards N < 2, where the nearest-neighbour distance is undefined and
        median([inf]) = inf would propagate as NaN through get_qpw.
        """
        if len(lon) < 2:
            return 8.0
        x, y = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat), lon, lat
        )
        r, _, _ = get_radius(np.column_stack([x, y]), np.column_stack([x, y]))
        np.fill_diagonal(r, np.inf)
        return max(8.0, float(np.median(r.min(axis=1))) * 0.5)

    def _spline_tension_parameter(self, mask: np.ndarray) -> float:
        """
        Tension parameter for the vertical spline Green's function, from the masked
        interpolation grid's extent in the grid's own frame -- the same length scale
        fault_geometry._compute_sw_okada_system derives for its own vertical block, so
        everything built here speaks about one operator.
        """
        gx = self.grid.interpolation_grid[0][mask]
        gy = self.grid.interpolation_grid[1][mask]
        length_scale = np.abs((gx.max() - gx.min()) + 1j * (gy.max() - gy.min())) / 50
        if length_scale == 0:
            length_scale = 1.0
        return np.sqrt(self.spline_tension / (1 - self.spline_tension)) / length_scale

    def _forward(self, src_x: np.ndarray, src_y: np.ndarray,
                 tgt_x: np.ndarray, tgt_y: np.ndarray,
                 local_reg: float, p_tens: float) -> np.ndarray:
        """
        (3M, 3S) forward operator from S source body forces to displacement at M targets,
        ordered [E, N, U] by row and [fx, fy, fz] by column.

        Square on the stations this is bit-identical to
        fault_geometry._compute_sw_okada_system's design matrix (verified on every field
        of the Ecuador stack), so anything built from it composes with that system's
        regularization. All coordinates are in the epicentre's azimuthal-equidistant frame.
        """
        from scipy.linalg import block_diag

        q, pp, w = get_qpw(np.column_stack([src_x, src_y]),
                           np.column_stack([tgt_x, tgt_y]),
                           local_reg, self.grid.poisson_ratio)
        ah = np.vstack((np.hstack((q, w)), np.hstack((w, pp))))  # (2M, 2S)
        av = spline2dgreen(
            np.abs((tgt_x[:, None] - src_x) + 1j * (tgt_y[:, None] - src_y)), p_tens)
        return block_diag(ah, av)

    def _edge_anchors(self, mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        Epicentre-frame coordinates of this constraint's zero anchors: the grid nodes just
        outside its region (region_edge_nodes), less those within ANCHOR_CLEARANCE_KM of a
        station carrying the event. Cached on the region (the mask's contents, not just its
        size: two regions with the same node count are different regions) and the station
        list, which is refreshed on every collect.
        """
        key = (hashlib.sha1(np.ascontiguousarray(mask, dtype=bool).tobytes()).hexdigest(),
               mask.shape, tuple(stationID(stn) for stn in self._station_list))
        cached = getattr(self, '_anchor_cache', None)
        if cached is not None and cached[0] == key:
            return cached[1]

        grid_x, grid_y = self.grid.interpolation_grid[0], self.grid.interpolation_grid[1]
        nodes = region_edge_nodes(grid_x, grid_y, mask)
        if nodes.size and self._station_list:
            stations_xy = np.array([stn.projected_coords for stn in self._station_list], dtype=float)
            clearance = cKDTree(stations_xy).query(np.column_stack([grid_x[nodes], grid_y[nodes]]))[0]
            nodes = nodes[clearance >= self.ANCHOR_CLEARANCE_KM]
        if nodes.size:
            ax, ay = azimuthal_equidistant(
                np.array(self.event.lon), np.array(self.event.lat),
                self.grid.interpolation_geographic[0][nodes],
                self.grid.interpolation_geographic[1][nodes])
            anchors = (np.atleast_1d(np.asarray(ax, dtype=float)),
                       np.atleast_1d(np.asarray(ay, dtype=float)))
        else:
            anchors = (np.array([]), np.array([]))
        self._anchor_cache = (key, anchors)
        return anchors

    def compensator_point(self, mask: np.ndarray) -> Optional[Tuple[float, float]]:
        """
        Epicentre-frame (x, y) of the net-force compensator (ADR-0009): the centroid of the
        field's sources (model_station_list) plus COMPENSATOR_DISTANCE times the radius of
        the drawn region -- the farther of those sources and the masked grid from the
        epicentre -- along +x. None when that radius is 0.

        One point for the field: the grid kernels and every leave-one-out tie use it, so a
        tie predicts a station from the same interpolant that is drawn. The ties had placed
        it from their own N-1 stations' centroid and distances, without the grid, so in a
        region with no anchors the two put it at different points.
        """
        stations = self.model_station_list
        if not stations:
            return None
        stn_x, stn_y = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            np.array([stn.lon for stn in stations]), np.array([stn.lat for stn in stations]))
        stn_x, stn_y = np.atleast_1d(stn_x), np.atleast_1d(stn_y)
        grid_x, grid_y = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            self.grid.interpolation_geographic[0][mask],
            self.grid.interpolation_geographic[1][mask])
        extent = float(np.hypot(stn_x, stn_y).max())
        if np.size(grid_x):
            extent = max(extent, float(np.hypot(grid_x, grid_y).max()))
        if extent <= 0:
            return None
        return (float(stn_x.mean() + self.COMPENSATOR_DISTANCE * extent), float(stn_y.mean()))

    def _station_operator(self, stn_x: np.ndarray, stn_y: np.ndarray,
                          anchors: Tuple[np.ndarray, np.ndarray],
                          local_reg: float, p_tens: float, p: np.ndarray,
                          compensator: Optional[Tuple[float, float]]
                          ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Interpolation operator from N station displacements to the sources' body forces.

        Returns (src_x, src_y, a_dagger): a_dagger is (3S, 3N) and maps the stations'
        [E..., N..., U...] to the sources' [fx..., fy..., fz...]. Anything the field is
        evaluated at is forward(sources -> points) @ a_dagger.

        With zero anchors (ADR-0016) the sources are the stations and the anchors, and the
        observations are the stations' displacements and zero at every anchor. With p = 0
        the system is square and the operator exact at both; the Okada regularization p
        (sw_okada_h_weight / _v_weight) makes it a damped least-squares fit, which no longer
        reproduces the stations exactly. The zero columns are dropped from a_dagger. The field reaches zero at
        the region's edge instead of being cut there, which is what removes the steps the
        summed panels showed between events' regions. On the Ecuador stack: the field at
        the region's inner edge went from a median 26% of the largest station value to
        2.5%, the stations still reproduced to 3e-8 mm, and neighbouring grid points of the
        cumulative postseismic panel more than 10 mm apart from 157 to 11.

        The anchors pin the field wherever the region has an edge on the grid, which is
        what the net-force compensator did (ADR-0009). A side where the region runs off the
        grid has no anchor and is held only by the stations: adding the compensator there
        changed the field by up to 0.29 of the largest station value (us60003sc0's decay,
        1 mm at the grid's eastern edge), 0.04-0.07 for three other large regions and at
        most 0.02 for the rest. The compensator is used only for a region with no edge on
        the grid at all, at `compensator` (compensator_point; None for none). A
        single-neighbour tie with anchors is a real interpolation, not the Green's-function
        ratio (usp0008ssb psto / riop: 3.06 -> 0.03). Without anchors that tie stays as it
        was (compensator=None), see known-issues.md.

        The Okada annihilator `p` is defined on station forces and is padded with zeros for
        any source that is not a station.
        """
        n = len(stn_x)
        anchor_x, anchor_y = anchors
        if anchor_x.size:
            src_x, src_y = np.r_[stn_x, anchor_x], np.r_[stn_y, anchor_y]
            m = src_x.size
            a = self._forward(src_x, src_y, src_x, src_y, local_reg, p_tens)
            ata = a.T @ a + _pad_regularization(p, n, m)
            a_dagger, _, _, _ = np.linalg.lstsq(ata, a.T, rcond=None)
            observed = np.r_[np.arange(n), m + np.arange(n), 2 * m + np.arange(n)]
            return src_x, src_y, a_dagger[:, observed]

        if compensator is not None:
            # One compensating body force outside the drawn region, carrying the stations'
            # net force, with sum fx = sum fy = sum fz = 0 over all sources: three rows for
            # the compensator's three unknowns, so the system stays square (exact when p is
            # 0). mu is for conditioning only. See ADR-0009 and compensator_point for the
            # placement.
            src_x = np.r_[stn_x, compensator[0]]
            src_y = np.r_[stn_y, compensator[1]]
            s = n + 1
            a = self._forward(src_x, src_y, stn_x, stn_y, local_reg, p_tens)
            ata = a.T @ a + _pad_regularization(p, n, s)
            bal = np.zeros((3, 3 * s))
            bal[0, :s] = 1.0
            bal[1, s:2 * s] = 1.0
            bal[2, 2 * s:] = 1.0
            mu = np.linalg.norm(a, 'fro') / np.sqrt(3 * s)
            ata = ata + mu ** 2 * bal.T @ bal
            a_dagger, _, _, _ = np.linalg.lstsq(ata, a.T, rcond=None)
            return src_x, src_y, a_dagger

        # lstsq rather than solve: a single source makes the vertical spline block singular
        # (the spline Green's function is 0 at zero distance).
        a = self._forward(stn_x, stn_y, stn_x, stn_y, local_reg, p_tens)
        a_dagger, _, _, _ = np.linalg.lstsq(a.T @ a + p, a.T, rcond=None)
        return stn_x, stn_y, a_dagger

    def _compute_grid_prediction_kernels(self, stations: List[Station],
                                          mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Compute kernels for predicting displacement at grid points from station observations.

        Returns
        -------
        Tuple[np.ndarray, np.ndarray, np.ndarray]
            (ke, kn, ku) where:
            - ke: (M_grid, 2*N) maps horizontal obs to grid east
            - kn: (M_grid, 2*N) maps horizontal obs to grid north
            - ku: (M_grid, N) maps vertical obs to grid up
        """
        N = len(stations)
        stn_lon = np.array([stn.lon for stn in stations])
        stn_lat = np.array([stn.lat for stn in stations])

        # The SW regularization offset is the length scale over which the Green's
        # function smooths, and _compute_sw_okada_system normally derives it from the
        # median spacing of whatever sites it is handed. Compute it once here on the
        # STATIONS and pass it down, so that the anchors and the compensator -- sources,
        # not sites with data -- cannot move it. Deriving it from a padded set rewrites
        # the field everywhere, not just near the added points.
        local_reg = self._local_reg(stn_lon, stn_lat)

        p_tens = self._spline_tension_parameter(mask)
        stn_x, stn_y = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat), stn_lon, stn_lat
        )

        # Project grid points from EPICENTER (grid.interpolation_geographic stores lon/lat)
        grid_lon = self.grid.interpolation_geographic[0][mask]
        grid_lat = self.grid.interpolation_geographic[1][mask]
        grid_x_epi, grid_y_epi = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat), grid_lon, grid_lat
        )

        strike, dip = self.fault_geometry.get_strike_dip()
        _, p = self.fault_geometry._compute_sw_okada_system(
            self.grid, stn_lon, stn_lat, strike, dip, mask, self.spline_tension,
            self.sw_okada_h_weight, self.sw_okada_v_weight,
            local_reg=local_reg
        )

        src_x, src_y, a_dagger = self._station_operator(
            stn_x, stn_y, self._edge_anchors(mask), local_reg, p_tens, p,
            self.compensator_point(mask))
        S = len(src_x)
        a_dagger_h = a_dagger[:2*S, :2*N]  # maps [E_obs, N_obs] -> horizontal coefficients
        a_dagger_v = a_dagger[2*S:, 2*N:]  # maps  U_obs         -> vertical coefficients

        # SW forward matrix: source body forces -> grid horizontal displacements
        q, pp, w = get_qpw(
            np.column_stack([src_x, src_y]),
            np.column_stack([grid_x_epi, grid_y_epi]),
            local_reg, self.grid.poisson_ratio
        )
        ae = np.hstack((q, w))   # (M_grid, 2*S)
        an = np.hstack((w, pp))  # (M_grid, 2*S)

        # Spline forward matrix: source body forces -> grid vertical displacements
        au = spline2dgreen(
            np.abs((grid_x_epi[:, None] - src_x) + 1j * (grid_y_epi[:, None] - src_y)),
            p_tens)  # (M_grid, S)

        # Kept so the field can be evaluated at any point with the same operator
        # (point_kernels), rather than interpolated between grid nodes.
        self.point_operator = dict(
            event_lon=float(self.event.lon), event_lat=float(self.event.lat),
            src_x=np.asarray(src_x, dtype=float), src_y=np.asarray(src_y, dtype=float),
            local_reg=local_reg, p_tens=p_tens, poisson_ratio=self.grid.poisson_ratio,
            a_dagger_h=a_dagger_h, a_dagger_v=a_dagger_v)

        # Compose: grid = forward @ pseudo_inverse @ observations
        ke = ae @ a_dagger_h
        kn = an @ a_dagger_h
        ku = au @ a_dagger_v

        # Check for NaN in grid kernels
        if np.any(np.isnan(ke)) or np.any(np.isnan(kn)) or np.any(np.isnan(ku)):
            tqdm.write(f'WARNING: NaN detected in grid prediction kernels for event {self.event.id}')

        return ke, kn, ku

    def _compute_interpolation_coefficients(self,
                                            target_station: Station,
                                            constraining_stations: List[Station],
                                            mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Compute SW-Okada interpolation coefficients for a target station.

        If the target is in constraining_stations (leave-one-out, coseismic case),
        it is excluded and the system is built for N-1 stations.
        If the target is not in constraining_stations (postseismic case where the
        target lacks early data), all N constraining stations are used.
        The operator is the field's own (_station_operator): the other stations plus the
        region's zero anchors, so a tie predicts the target from the same kind of field
        that is drawn.
        Returns (ke, kn, ku) each of length 3*N_other.
        """
        try:
            idx = constraining_stations.index(target_station)
        except ValueError:
            idx = -1

        # Full source list, and the deduplicated set the local system is actually built
        # on -- same singularity as in _compute_dislocation_model. The coefficients are
        # scattered back to full length at the end of this function so the (3 * N_other)
        # contract with _build_k_matrix and _get_target_cols is preserved; a dropped
        # duplicate simply gets a zero coefficient.
        #
        # A leave-one-out target's co-located twin is left out as well. The twin sits on
        # the target's own point, so an exact interpolant predicts the target as the twin's
        # value (weight 1.00 on the twin, 0 on every other station), and the pair's two
        # ties reduce to `A = B`, which any common value satisfies: the pair is tied to
        # nothing else in the network. On the Ecuador stack igs.qui3 / igs.qui4 split their
        # three 2016 decays, of which the data determine only the sum, however the rest of
        # the system happened to push them (Pedernales 42 -> 28 mm and us100062hg 1.5 -> 20
        # mm from a change elsewhere in the ties). Without the twin each is predicted from
        # the rest of the network; constrain_nearby_stations still ties the two together.
        # Only for a target that is itself a source: a target that is not one is predicted
        # by its twin's data, which is what its tie should say. If the twins are all the
        # sources there are, the tie stays between them.
        from .sparse import dedup_colocated_stations, drop_colocated_with
        other_stations_full = [stn for i, stn in enumerate(constraining_stations) if i != idx]
        candidates = other_stations_full
        if idx >= 0:
            candidates = drop_colocated_with(target_station, other_stations_full) or other_stations_full
        other_stations = dedup_colocated_stations(candidates)
        kept = [other_stations_full.index(stn) for stn in other_stations]
        n_full = len(other_stations_full)
        N_other = len(other_stations)

        other_lon = np.array([stn.lon for stn in other_stations])
        other_lat = np.array([stn.lat for stn in other_stations])
        target_lon = np.array([target_station.lon])
        target_lat = np.array([target_station.lat])

        # Project coordinates from epicenter (matches _compute_sw_okada_system)
        x_other, y_other = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            other_lon, other_lat
        )
        x_target, y_target = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            target_lon, target_lat
        )

        # Local offset from the N-1 other stations, computed here and passed down so the
        # anchors and the compensator -- sources, not stations with data -- cannot move it.
        local_reg = self._local_reg(other_lon, other_lat)
        p_tens = self._spline_tension_parameter(mask)

        strike, dip = self.fault_geometry.get_strike_dip()
        _, p = self.fault_geometry._compute_sw_okada_system(
            self.grid, other_lon, other_lat, strike, dip, mask, self.spline_tension,
            self.sw_okada_h_weight, self.sw_okada_v_weight,
            local_reg=local_reg
        )

        # compensate only with two or more neighbours: without anchors a single-neighbour
        # tie is left as it was (see _station_operator). The compensator is the field's own
        # (compensator_point), at the point the grid kernels put it.
        src_x, src_y, a_dagger = self._station_operator(
            x_other, y_other, self._edge_anchors(mask), local_reg, p_tens, p,
            self.compensator_point(mask) if N_other >= 2 else None)
        S = len(src_x)

        # Horizontal forward: SW Green's functions from the sources to the target
        q, pp, w = get_qpw(
            np.column_stack([src_x, src_y]),
            np.column_stack([x_target, y_target]),
            local_reg, self.grid.poisson_ratio
        )
        ap_e = np.hstack((q.flatten(), w.flatten()))   # (2*S,)
        ap_n = np.hstack((w.flatten(), pp.flatten()))  # (2*S,)

        # Vertical forward: spline Green's functions
        r_target_to_others = np.abs((x_target - src_x) + 1j * (y_target - src_y))
        ap_u = spline2dgreen(r_target_to_others, p_tens)

        # Build full forward vectors (structure: [horizontal 2*S, vertical S])
        ap_e_full = np.concatenate([ap_e, np.zeros(S)])
        ap_n_full = np.concatenate([ap_n, np.zeros(S)])
        ap_u_full = np.concatenate([np.zeros(2 * S), ap_u])

        # Compose: target = forward @ pseudo_inverse @ other_observations
        ke = ap_e_full @ a_dagger
        kn = ap_n_full @ a_dagger
        ku = ap_u_full @ a_dagger

        if N_other != n_full:
            cols = np.array(kept, dtype=int)
            def scatter(v):
                out = np.zeros(3 * n_full)
                out[cols] = v[:N_other]
                out[cols + n_full] = v[N_other:2 * N_other]
                out[cols + 2 * n_full] = v[2 * N_other:]
                return out
            ke, kn, ku = scatter(ke), scatter(kn), scatter(ku)

        return ke, kn, ku

    def _build_k_matrix(self, station: Station,
                        constraining: List[Station],
                        grids: 'GridSystem',
                        total_parameters: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Build K matrix rows for a single station constraint (SW-Okada Convention B).

        Coefficient structure: ke/kn/ku each have length 3*N_other.
        Layout: [E-from-E | E-from-N | zeros] for ke,
                [N-from-E | N-from-N | zeros] for kn,
                [zeros    | zeros    | U-from-U] for ku.
        Also doubles as a one-way prediction-row builder for a target with no owned
        parameter (station.normal_equations is None -- a sparse station being evaluated,
        not a mutually-constrained full station): _get_target_cols returns target_idx=None
        in that case, and the -1 self-term below is simply omitted.
        """
        _ke, _kn, _ku = self.compute_constraint_coefficients(station, constraining, grids)

        ke = np.zeros((1, total_parameters * 3))
        kn = np.zeros((1, total_parameters * 3))
        ku = np.zeros((1, total_parameters * 3))

        target_idx, idx = self._get_target_cols(station, constraining)
        N_other = len(idx)

        # Target station coefficient (-1), omitted when there is no owned parameter
        if target_idx is not None:
            ke[0, target_idx] = -1
            kn[0, target_idx + total_parameters] = -1
            ku[0, target_idx + total_parameters * 2] = -1

        # East prediction: from east and north observations (SW coupling)
        ke[0, idx] = _ke[:N_other]
        ke[0, idx + total_parameters] = _ke[N_other:2*N_other]

        # North prediction: from east and north observations (SW coupling)
        kn[0, idx] = _kn[:N_other]
        kn[0, idx + total_parameters] = _kn[N_other:2*N_other]

        # Up prediction: from up observations only
        ku[0, idx + total_parameters * 2] = _ku[2*N_other:]

        return ke, kn, ku
