"""
SW-Okada leave-one-out interpolation mixin for coseismic and postseismic constraints.
"""

from typing import List, Tuple, TYPE_CHECKING, Dict
import logging

import numpy as np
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


class SWOkada(BaseConstraint):
    """
    SW-Okada interpolation for coseismic
    and postseismic constraints.
    """

    # Most points on an event's s-score boundary where the field is tied to zero. The raw
    # mask edge is 70-200 grid points; that many nearly-collinear ties buys no extra shape
    # and costs conditioning. Evenly spaced in azimuth about the epicentre.
    BOUNDARY_MAX_SITES = 32

    # Where the net-force compensator goes, as a multiple of the radius of the drawn
    # region (the farther of the stations and the masked grid) from the station centroid.
    # It must sit outside that region -- a point force has a log singularity at its own
    # location, and rendering it put the field peak at 5.5x the station amplitude from
    # the epicentre and 14.8x from the centroid, against 1.95x untied. Closer is better
    # for the far field, since the cancellation only takes hold beyond it: measured edge
    # amplitude 54/58/63/68% of untied at 1.2/1.5/2/3, with the peak at 1.83x throughout.
    COMPENSATOR_DISTANCE = 1.5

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
        # cache for has_spatial_information
        self._has_spatial_information = None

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

        # Strength of the zero-amplitude tie on the s-score boundary, relative to the
        # stations' own contribution in Frobenius norm. 0 disables it. Set from
        # EtmStackerConfig by earthquake_catalog._register_constraints -- see it for the
        # measured trade and why parity is not the default.
        self.boundary_weight = 0.25

        # Carry the stations' net body force on one extra source outside the drawn region
        # so the total is zero and the field decays, without costing the fit. Set from
        # EtmStackerConfig by earthquake_catalog._register_constraints; see
        # _compute_grid_prediction_kernels for why one source is exactly the right number.
        self.net_force_compensator = True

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

        self._station_list (all stations: constraining + to_constrain) so that
        predict_seismic_deformation and the grid interpolation use every
        available observation.  Cross-validation coefficients
        (_compute_interpolation_coefficients) build their own per-station
        systems and are not affected by this choice.
        """
        logger.info(f'Initializing SW-Okada model for {self.event.id}')

        strike, dip = self.fault_geometry.get_strike_dip()

        # Use ALL stations (constraining + to_constrain): both sets have fitted
        # parameters from the joint stack and their spatial distribution improves
        # the SW-Okada regularization and the grid prediction coverage.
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
        all_stations = dedup_colocated_stations(self._station_list)
        self._model_stations = all_stations
        sites_lon = np.array([stn.lon for stn in all_stations])
        sites_lat = np.array([stn.lat for stn in all_stations])

        # No force balance in the INTERPOLATION path, whatever the field looks like.
        # This system's only job is to represent parameters the solve has already
        # determined, and a condition that stops it reproducing them is not regularising
        # anything -- it is corrupting the one thing the field is for. The constraint
        # path keeps it (see _compute_interpolation_coefficients): there it shapes how a
        # station is predicted from its neighbours, which is a modelling statement, not
        # a rendering one.
        #
        # Measured on the Ecuador stack over the eight fields the condition reaches
        # (N >= _FORCE_BALANCE_MIN_SITES), removing it here improves how well every one
        # of them reproduces its own stations, by 5-10x on most: Pedernales 1.72 -> 0.34
        # mm median, usp0008ssb 3.97 -> 0.10. The far-field decay slope splits four
        # better, four worse -- but all four that worsen have median amplitudes of
        # 0.2-2.9 mm, where a slope fitted to log|V| against log r is noise, while the
        # one field with both a large amplitude and many anchors (Pedernales, 14.2 mm,
        # 14 anchors) improves on both counts. us7000jl3s is the clearest case against
        # keeping it: all 18 of its stations straddle the onset, and WITH the condition
        # its field grows with distance (beta +0.362) where without it it decays
        # (-0.027).
        #
        # The far field it was introduced to tame is in any case never evaluated now:
        # GridSystem.validity_surface masks everything outside the station hull.
        self.dislocation_model = self.fault_geometry._compute_sw_okada_system(
            grids, sites_lon, sites_lat, strike, dip, mask,
            self.spline_tension, self.sw_okada_h_weight, self.sw_okada_v_weight,
            force_balance=False
        )

        # Compute grid prediction kernels using the same all-station set so that
        # ke/kn/ku dimensions are consistent with dislocation_model and
        # station_list (N_all × N_all matrices throughout).
        logger.info('Computing earthquake response for the interpolation grid')
        ke, kn, ku = self._compute_grid_prediction_kernels(all_stations, mask)

        self.grid_prediction_kernels = (ke, kn, ku)

    @property
    def has_spatial_information(self) -> bool:
        """
        Whether this field's amplitudes carry spatial structure, i.e. whether at least
        roles.MIN_SOURCES stations have a record spanning the event's onset.

        The ties between stations are relative -- their interpolation weights sum to one
        -- so the network-wide level of a field is fixed only by stations that can
        measure it absolutely, and only a record spanning the onset can. With fewer than
        two, the level is whatever the single such station says and every station gets
        the same number: a common mode, not a field. The far-field force balance is
        switched off for those, because it cannot represent a constant and distorts it
        rather than shaping anything real.

        Cached: _compute_interpolation_coefficients asks once per target station.
        """
        if getattr(self, '_has_spatial_information', None) is None:
            from . import roles
            n = len(roles.anchors(self._station_list, float(self.event.date.fyear)))
            self._has_spatial_information = n >= roles.MIN_SOURCES
            logger.info(f'{self.short_description()}: {n} station(s) span the onset; '
                        f'far-field force balance '
                        f'{"on" if self._has_spatial_information else "OFF"}')
        return self._has_spatial_information

    @property
    def model_station_list(self) -> List[Station]:
        """The stations dislocation_model and grid_prediction_kernels were actually built
        on: station_list with co-located duplicates removed. Anything that indexes into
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

        if self.dislocation_model is None:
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

    def _boundary_sites(self, mask: np.ndarray, stn_lon: np.ndarray = None,
                        stn_lat: np.ndarray = None,
                        exclusion: float = 0.0) -> Tuple[np.ndarray, np.ndarray]:
        """
        (lon, lat) of points on the s-score mask's own boundary, where this event's
        displacement is tied to zero.

        The mask is where the event is expected to be detectable at all, so outside it
        the amplitude is nothing. Without saying so the interpolation carries whatever
        value it happens to have right up to the mask edge and is then cut: measured on
        the Ecuador stack the fields sit at 5-14 mm (worst 19.9) at their own boundaries,
        and the cumulative panel shows that as a step wherever one event's mask ends.
        That is a mask artefact drawn as deformation.

        Zero is the only value that can be claimed here. The boundary is where the
        p-score crosses zero, i.e. the limit of detectability, so the truth is "small"
        rather than exactly nothing -- but any other number would be invented, and the
        fields are an order of magnitude above any plausible threshold anyway.

        Subsampled evenly in azimuth about the epicentre: the raw edge is 70-200 grid
        points, and that many nearly-collinear pseudo-sites buys no shape while making
        the system large and ill-conditioned.

        `exclusion` [km] drops edge points with a station within that distance. The tie
        is a statement about where there is no data, and the mask edge does not always
        fall where the data stops -- it is a detectability threshold, drawn without
        reference to the network. Where it cuts within one smoothing length of a station
        the two disagree outright, and the pseudo-site is asserting zero over ground the
        Green's function cannot tell apart from that station's own. Measured on the
        Ecuador stack 24 of 32 fields have a station inside one offset of the edge, and
        us7000pv06's nearest station is 7.6 km from it against an 8.0 km offset: tying
        there drove its field from 23.3 mm of fitted coseismic to 1.2 mm. Data wins.
        """
        inside = np.asarray(mask, dtype=bool)
        if not inside.any():
            return np.array([]), np.array([])

        lon = self.grid.interpolation_geographic[0]
        lat = self.grid.interpolation_geographic[1]
        pts = np.column_stack([lon, lat])

        # An edge point is inside the mask with at least one near neighbour outside it.
        from scipy.spatial import cKDTree
        _, nn = cKDTree(pts).query(pts, k=min(9, len(pts)))
        idx = np.where(inside)[0]
        edge = idx[[(~inside[nn[i]]).any() for i in idx]]
        if edge.size == 0:
            return np.array([]), np.array([])

        if exclusion > 0 and stn_lon is not None and len(stn_lon):
            ex, ey = azimuthal_equidistant(
                np.array(self.event.lon), np.array(self.event.lat),
                lon[edge], lat[edge])
            sx, sy = azimuthal_equidistant(
                np.array(self.event.lon), np.array(self.event.lat), stn_lon, stn_lat)
            d, _ = cKDTree(np.column_stack([sx, sy])).query(np.column_stack([ex, ey]), k=1)
            edge = edge[d > exclusion]
            if edge.size == 0:
                return np.array([]), np.array([])

        az = np.arctan2(lat[edge] - self.event.lat, lon[edge] - self.event.lon)
        order = edge[np.argsort(az)]
        if order.size > self.BOUNDARY_MAX_SITES:
            take = np.linspace(0, order.size - 1, self.BOUNDARY_MAX_SITES).astype(int)
            order = order[np.unique(take)]
        return lon[order], lat[order]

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
        # function smooths, and _compute_sw_okada_system normally derives it from how far
        # apart the sites are. Compute it once here on the stations and pass it down, so
        # the boundary tie below cannot move it: the pseudo-sites are not data, they sit
        # on a dense ring, and letting them into that median takes the offset from
        # 78-114 km to 12-40 km on the Ecuador stack -- which rewrites the field
        # everywhere, not just near the edge.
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

        # One compensating body force, carrying whatever net force the stations' own
        # forces come out with, so that the total is zero.
        #
        # get_qpw's Green's functions carry a (3-nu)ln(r) term, so a non-zero NET body
        # force gives a field that GROWS logarithmically instead of decaying -- and that
        # growth is most of what these fields show at their mask edge, in several cases
        # above their own stations' amplitude. The far-field force balance is the
        # condition that kills it, and it was removed from this path because it fought
        # the data: it adds 3 rows (sum fx, sum fy, sum fz) to a system that is exactly
        # square -- 3N body forces, 3N station displacements -- leaving it overdetermined
        # by 3, with the stations missed by 77% of field amplitude.
        #
        # Those 3 rows cost 3 degrees of freedom, so give back 3: one extra source is
        # exactly the deficit. The system is square again, the fit is exact to machine
        # precision, AND the net force is zero. Measured on the Ecuador stack, station
        # misfit 0.00% with |sum f| at 1e-16, while the far-field slope goes from -0.009
        # (flat -- the field was not decaying at all) to -0.30.
        #
        # Placed outside the drawn region. A point force has a log singularity at its own
        # location, so a compensator at the epicentre or at the station centroid gets that
        # singularity rendered: the field peak went to 5.5x and 14.8x the station
        # amplitude respectively, against 1.95x untied. At COMPENSATOR_DISTANCE the peak
        # is 1.83x, below untied, and the result barely moves with the direction chosen
        # (edge 62.8/65.3/64.4% of untied at 0/90/180 degrees).
        #
        # This also removes the reason has_spatial_information gated the old condition. A
        # spatially constant field has maximal net body force, which is why the force
        # balance could not represent one and distorted it instead; here the compensator
        # absorbs that net force and the constant is reproduced exactly like anything else.
        R = max(float(np.hypot(stn_x, stn_y).max()),
                float(np.hypot(grid_x_epi, grid_y_epi).max()))
        if self.net_force_compensator and R > 0:
            src_x = np.r_[stn_x, stn_x.mean() + self.COMPENSATOR_DISTANCE * R]
            src_y = np.r_[stn_y, stn_y.mean()]
        else:
            src_x, src_y = stn_x, stn_y
        S = len(src_x)

        strike, dip = self.fault_geometry.get_strike_dip()
        _, p = self.fault_geometry._compute_sw_okada_system(
            self.grid, stn_lon, stn_lat, strike, dip, mask, self.spline_tension,
            self.sw_okada_h_weight, self.sw_okada_v_weight, force_balance=False,
            local_reg=local_reg
        )
        # Forward from the sources to the stations. Rectangular once the compensator is
        # there; on the stations alone it is the matrix _compute_sw_okada_system just
        # built, to the bit.
        a = self._forward(src_x, src_y, stn_x, stn_y, local_reg, p_tens)

        if S > N:
            # The Okada annihilator is defined on station forces -- it penalizes the
            # field's departure from an Okada shape AT THE STATIONS -- and has nothing to
            # say about a compensator that is not a station. Pad with zeros rather than
            # invent a value for it.
            pad = np.zeros((3 * S, 3 * S))
            for bi in range(3):
                for bj in range(3):
                    pad[bi * S:bi * S + N, bj * S:bj * S + N] = \
                        p[bi * N:(bi + 1) * N, bj * N:(bj + 1) * N]
            p = pad

        ata = a.T @ a + p

        if S > N:
            # sum fx = 0, sum fy = 0, sum fz = 0 over ALL sources, compensator included.
            # mu is for conditioning only: the system is square, and a square nonsingular
            # system satisfies every one of its rows exactly, so it cannot change the
            # answer.
            bal = np.zeros((3, 3 * S))
            bal[0, :S] = 1.0
            bal[1, S:2 * S] = 1.0
            bal[2, 2 * S:] = 1.0
            mu = np.linalg.norm(a, 'fro') / np.sqrt(3 * S)
            ata = ata + mu ** 2 * bal.T @ bal

        # Tie the field to zero on the s-score boundary. The mask is where the event is
        # expected to be detectable at all, so outside it the amplitude is nothing; left
        # unsaid, the interpolation carries whatever value it reached at the edge and is
        # then cut, and the cumulative panel draws that as a step.
        #
        # Extra ROWS against the existing unknowns, not extra sources. Giving each
        # boundary point its own body force adds a column as well as a row, which leaves
        # the system square: it then satisfies the tie exactly at any weight, and the
        # weight is inert -- measured identical from 0.25 to 16 on every field. (The
        # compensator above uses that same property deliberately, to buy back exactly the
        # 3 degrees of freedom the balance rows spend.) As a penalty the system is
        # overdetermined and the weight trades the tie against the data, which is what it
        # is for.
        #
        # Its own system, not self.dislocation_model: that one stays untied so the
        # covariance path in predict_seismic_deformation and the leave-one-out constraint
        # coefficients keep the uncertainty the stations alone support.
        bnd_lon, bnd_lat = ((np.array([]), np.array([])) if not self.boundary_weight
                            else self._boundary_sites(mask, stn_lon, stn_lat,
                                                      exclusion=local_reg))
        B = len(bnd_lon)
        if B:
            bx, by = azimuthal_equidistant(
                np.array(self.event.lon), np.array(self.event.lat), bnd_lon, bnd_lat)
            ab = self._forward(src_x, src_y, bx, by, local_reg, p_tens)
            # Scale so the tie's contribution to the normal matrix matches the stations'
            # in Frobenius norm at boundary_weight = 1. Same convention
            # _compute_sw_okada_system uses for the Okada term, and for the same reason:
            # a raw multiplier's effect depends on the accident of matrix norms, which
            # makes it untunable. The boundary observations are zero, so only the normal
            # matrix changes -- the right-hand side a.T is untouched.
            atb = ab.T @ ab
            scale = (self.boundary_weight * np.linalg.norm(a.T @ a, 'fro')
                     / max(np.linalg.norm(atb, 'fro'), 1e-30))
            ata = ata + scale * atb
            logger.info(f'{self.short_description()}: {B} zero-amplitude boundary '
                        f'site(s) at weight {self.boundary_weight:g} '
                        f'(normal-matrix scale {scale:.3g})')

        # Pseudo-inverse of the fitted system. lstsq for robustness (handles
        # rank-deficient edge cases). a.T has 3N columns -- one per OBSERVATION -- so
        # a_dagger comes out (3S, 3N) and the compensator never reaches the kernel's
        # shape: it has no observation of its own, only a column in the forward operator.
        a_dagger, _, _, _ = np.linalg.lstsq(ata, a.T, rcond=None)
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
        from .sparse import dedup_colocated_stations
        other_stations_full = [stn for i, stn in enumerate(constraining_stations) if i != idx]
        other_stations = dedup_colocated_stations(other_stations_full)
        kept = [other_stations_full.index(stn) for stn in other_stations]
        n_full = len(other_stations_full)
        N_other = len(other_stations)

        other_lon = np.array([stn.lon for stn in other_stations])
        other_lat = np.array([stn.lat for stn in other_stations])
        target_lon = np.array([target_station.lon])
        target_lat = np.array([target_station.lat])

        # Build SW-Okada system for N-1 stations
        strike, dip = self.fault_geometry.get_strike_dip()
        a, p = self.fault_geometry._compute_sw_okada_system(
            self.grid, other_lon, other_lat, strike, dip, mask, self.spline_tension,
            self.sw_okada_h_weight, self.sw_okada_v_weight,
            force_balance=self.has_spatial_information
        )

        # Pseudo-inverse.  Use lstsq instead of solve so that rank-deficient
        # systems (e.g. N_other=1 where the spline vertical block av=0 makes
        # the normal matrix singular) are handled gracefully rather than
        # crashing.  For full-rank systems (N_other >= 2) the result is
        # identical to solve.
        a_dagger, _, _, _ = np.linalg.lstsq(a.T @ a + p, a.T, rcond=None)

        # Project coordinates from epicenter (matches _compute_sw_okada_system)
        x_other, y_other = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            other_lon, other_lat
        )
        x_target, y_target = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat),
            target_lon, target_lat
        )

        # Local offset from the N-1 other stations.  Guard for N_other < 2.
        if N_other >= 2:
            r_ev, _, _ = get_radius(np.column_stack([x_other, y_other]),
                                    np.column_stack([x_other, y_other]))
            np.fill_diagonal(r_ev, np.inf)
            local_reg = max(8.0, float(np.median(r_ev.min(axis=1))) * 0.5)
        else:
            local_reg = 8.0

        # Horizontal forward: SW Green's functions from other stations to target
        q, pp, w = get_qpw(
            np.column_stack([x_other, y_other]),
            np.column_stack([x_target, y_target]),
            local_reg, self.grid.poisson_ratio
        )
        ap_e = np.hstack((q.flatten(), w.flatten()))   # (2*N_other,)
        ap_n = np.hstack((w.flatten(), pp.flatten()))  # (2*N_other,)

        # Vertical forward: spline Green's functions
        grid_x_masked = self.grid.interpolation_grid[0][mask]
        grid_y_masked = self.grid.interpolation_grid[1][mask]
        length_scale = np.abs(
            np.max(grid_x_masked) - np.min(grid_x_masked) +
            1j * (np.max(grid_y_masked) - np.min(grid_y_masked))
        ) / 50
        if length_scale == 0:
            length_scale = 1.0
        p_tens = np.sqrt(self.spline_tension / (1 - self.spline_tension)) / length_scale
        r_target_to_others = np.abs((x_target - x_other) + 1j * (y_target - y_other))
        ap_u = spline2dgreen(r_target_to_others, p_tens)

        # Build full forward vectors (structure: [horizontal 2*N_other, vertical N_other])
        ap_e_full = np.concatenate([ap_e, np.zeros(N_other)])
        ap_n_full = np.concatenate([ap_n, np.zeros(N_other)])
        ap_u_full = np.concatenate([np.zeros(2 * N_other), ap_u])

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
