"""
Postseismic constraint for ETM Stacker.

Uses SW-Okada methodology for interpolating postseismic relaxation amplitude fields:
- Sandwell-Wessel elastic Green's functions for horizontal components
- Biharmonic spline interpolation for vertical component
- Okada dislocation model as physics-based regularization (shared from coseismic constraint)
"""

from typing import List, Tuple, TYPE_CHECKING
import logging

import numpy as np

logger = logging.getLogger(__name__)

from .fault_geometry import FaultGeometry
from .sw_okada import SWOkada
from ..data_classes import Station, EtmStackerConfig
from ..types import ConstraintType
from ...core.data_classes import Earthquake
from ...core.type_declarations import JumpType
from ....Utils import stationID
if TYPE_CHECKING:
    from ..grid_system import GridSystem


def classify_station(stn: Station, event: Earthquake, relaxation: float) -> str:
    """
    'constraining', 'to_constrain', or '' for a station with no stake in this event's
    postseismic relaxation.

    A station constrains the field when its own record determines the decay amplitude,
    as scored by constraints/roles.py and stored on the station by
    earthquake_catalog.assign_postseismic_roles. Anything else carrying a decay column
    for the event is a target.

    Either answer only decides whether this station's parameter joins the interpolation
    basis. The station is a target in both cases, so a parameter its own data cannot
    determine is anchored by its neighbours through the constraint regardless -- that is
    the solve doing what it does with an uninvertible block, not a branch here.
    """
    jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
    if not (jump and jump.p.jump_type != JumpType.COSEISMIC_ONLY
            and jump.get_relaxation_cols(relaxation)):
        return ''

    resolved = (getattr(stn, 'postseismic_resolved', None) or {}).get(
        (event.id, float(relaxation)))
    if resolved is None:
        # A gap in the table. Treat it as not resolving: that is the choice that cannot
        # promote an unevaluated station to defining the field, and it changes nothing
        # about the station's own parameter, which the constraint anchors either way.
        logger.warning(f'{stationID(stn)}: no postseismic separability recorded for '
                       f'{event.id} at relaxation {relaxation:g}; treating it as not '
                       f'resolving')
        return 'to_constrain'
    return 'constraining' if resolved else 'to_constrain'


class PostseismicConstraint(SWOkada):
    """
    Constraints for postseismic relaxation using SW-Okada interpolation.

    Uses the same fault geometry as the corresponding CoseismicConstraint to
    regularize the spatial interpolation of relaxation amplitude fields.
    The FaultGeometry instance is shared (passed in) to avoid recomputing the
    plane determination.
    """

    # Sigma [m] of the non-source rows (ADR-0018). Class attributes as well as instance
    # ones, so a constraint pickled before they existed unpickles with the configured
    # defaults.
    nonsource_h_sigma: float = EtmStackerConfig.postseismic_nonsource_h_sigma
    nonsource_v_sigma: float = EtmStackerConfig.postseismic_nonsource_v_sigma

    def __init__(self, event: Earthquake, fault_geometry: FaultGeometry,
                stations: List[Station], relaxation: float, grid: 'GridSystem',
                 h_sigma: float = 0.003, v_sigma: float = 0.009,
                 spline_tension: float = 0.10, is_collision: bool = False,
                 nonsource_h_sigma: float = EtmStackerConfig.postseismic_nonsource_h_sigma,
                 nonsource_v_sigma: float = EtmStackerConfig.postseismic_nonsource_v_sigma):

        super().__init__(event, fault_geometry, stations, grid,
                         h_sigma, v_sigma, ConstraintType.POSTSEISMIC, spline_tension, is_collision)

        # postseismic-specific state variable
        self.relaxation = relaxation
        self.nonsource_h_sigma = nonsource_h_sigma
        self.nonsource_v_sigma = nonsource_v_sigma

    def row_sigma(self, station: Station) -> np.ndarray:
        """
        h_sigma / v_sigma for a source row; nonsource_h_sigma / _v_sigma for a station
        whose own data do not determine its decay amplitude for this event.

        A non-source station takes the amplitude from the field. The amplitude multiplies
        log(1 + dt/tau) from the event's onset, so the tolerance on it grows 3-4 times by
        the time a station that came online years later is evaluated; its own record sees
        only the trend and curvature of the decay, not where it started. A source row keeps
        the looser sigma: there the tie is the field's smoothing prior against the
        station's own estimate (2026-11-30 tie-sigma study), and tightening it would pull
        the sources onto their neighbours.
        """
        if classify_station(station, self.event, self.relaxation) == 'constraining':
            return super().row_sigma(station)
        return np.array([self.nonsource_h_sigma, self.nonsource_h_sigma,
                         self.nonsource_v_sigma])

    def select_stations(self, all_stations: List[Station],
                        **kwargs) -> Tuple[List[Station], List[Station]]:
        """
        All stations with this postseismic relaxation constrain each other (mutual
        constraint, same as coseismic). This ensures a leave-one-out cross-validation
        is applied uniformly, regardless of whether a station has early post-seismic
        data or not.

        When no coseismic constraint has already determined the fault plane AND no
        station has well-determined parameters (all three component sigmas >= 1 mm),
        FaultGeometry.determine_plane would fall back to noisy data and produce a
        meaningless constraint.  In that case the postseismic amplitudes are
        zero-tied instead, exactly as for collisions.
        """
        constraining = []
        to_constrain = []

        for stn in all_stations:
            role = classify_station(stn, self.event, self.relaxation)
            if role == 'constraining':
                constraining.append(stn)
            elif role == 'to_constrain':
                to_constrain.append(stn)

        if self.is_collision:
            return [], constraining + to_constrain

        # There is deliberately no further eligibility gate here. One used to exist --
        # requiring at least one constraining station with all three jump-offset sigmas
        # below 1 mm, on the theory that otherwise FaultGeometry.determine_plane would
        # anchor on noisy data. It was removed because when no station cleared that bar
        # it returned ([], constraining + to_constrain), which routes through
        # BaseConstraint.collect_constraints' "no constraining stations" branch, and
        # that branch hardcodes constraint_sigma = [1e-6, 1e-6, 1e-6] -- a one-micrometre
        # zero-tie that bypasses h_sigma/v_sigma, the sparse settings and
        # update_constraint alike, so nothing could reach it. Under
        # gls_for_all_stations, GLS honestly inflates parameter sigmas, which pushed
        # essentially every station over the 1 mm bar for essentially every event: the
        # gate fired network-wide at once and hard-zeroed every postseismic decay
        # parameter. That was the root cause of the field collapsing to ~1e-5 m with GLS
        # on. Re-introducing any gate here needs that zero-tie branch fixed first.

        # Targets are every station with a stake in the event, sources included, which is
        # what the docstring above describes and what CoseismicConstraint already does by
        # returning the same list twice. BaseConstraint.collect_constraints only builds an
        # equation for a station in the target list, and _get_target_cols drops the target
        # from its own source set, so including sources here is what makes the relation
        # mutual and the prediction leave-one-out.
        #
        # Returning the two sets disjoint (as this did) means a source station is never
        # predicted by its neighbours, and an event every station can resolve gets no
        # constraint equations at all: us7000jl3s on the Ecuador stack has 16 constraining
        # stations, no targets, and therefore no interpolation -- only the nearby-station
        # coupling below. Role selection makes that case the common one rather than the
        # exception, since it classifies far more stations as sources.
        return constraining, constraining + to_constrain

    @property
    def field_station_list(self) -> List[Station]:
        """
        The sources of this event's postseismic field: the stations classify_station calls
        'constraining' (own data separate the decay from a constant and a trend AND
        determine its amplitude). The same list select_stations hands the leave-one-out
        ties, so the ties, the gridded field and its covariance (K C K^T), the point
        operator and the sparse-station predictions all interpolate from one set of
        stations (ADR-0021).

        SWOkada.field_station_list tests determinability alone, which also admits a decay
        that is determined but not separable. Such a decay is a non-source row tied to
        the field at nonsource_h_sigma / _v_sigma, so its value is the field's own
        prediction; as a source of the drawn field it would re-assert that prediction.
        """
        return [stn for stn in self._station_list
                if classify_station(stn, self.event, self.relaxation) == 'constraining']

    def get_parameters_and_covariance(self, solution: np.ndarray, covariance: np.ndarray):
        """Return postseismic relaxation amplitudes and their covariance sub-matrix."""
        tp = solution.shape[1]
        idx = []
        relax_params = {}

        for stn in self._station_list:
            par, _ = stn.get_constrained_relax(self.event, self.relaxation, solution, covariance)
            if par is not None:
                idx.append(stn.get_postseismic_column(self.event, self.relaxation))
                relax_params[stn] = par

        if len(idx) > 1:
            v = np.array(list(relax_params.values())).T
            idx = np.array(idx).flatten()
            idx_ = np.concatenate((idx, idx + tp, idx + tp * 2))
            c = covariance[idx_][:, idx_]
            return v, c
        else:
            return np.array([]), np.array([])

    def _get_target_cols(self, station: Station, constraining: List[Station]):
        # target_idx is None when the station has no owned parameter (e.g. a sparse
        # station used only as a one-way prediction target via SWOkada._build_k_matrix,
        # not a mutually-constrained full station).
        target_idx = (station.get_postseismic_column(self.event.id, self.relaxation)
                      if station.normal_equations is not None else None)
        idx = np.array([stn.get_postseismic_column(self.event.id, self.relaxation)
                        for stn in constraining if stn != station]).flatten()

        return target_idx, idx

    def short_description(self):
        return f"PostseismicConstraint({self.event.id} {self.relaxation:.3f})"

    def __str__(self) -> str:
        """String representation for debugging."""
        out_str = [f"{self.event.id}",
                   f"plane: {self.plane}",
                   f"relax: {self.relaxation:.3f}",
                   f"equation count: {len(self.equations) * 3}",
                   f"h_sigma: {self.h_sigma:.6f}", f"v_sigma: {self.v_sigma:.6f}",
                   f"non-source h_sigma: {self.nonsource_h_sigma:.6f}",
                   f"non-source v_sigma: {self.nonsource_v_sigma:.6f}"]

        return '; '.join(out_str)

    def __repr__(self) -> str:
        return f"PostseismicConstraint({str(self)})"



class PostseismicSumConstraint:
    """
    Removed (ADR-0019). It tied, per station and over the station's record, the combined
    history of the decays the station does not resolve to the history their fields predict,
    one equation per eigen-direction of the decays' Gram matrix (ADR-0014). The non-source
    rows of PostseismicConstraint at postseismic_nonsource_h_sigma / _v_sigma (ADR-0018) hold
    each of those decays on its field from the event's onset, which holds the combination as
    well; re-solving the Ecuador stack without it moved no parameter by more than 0.44 of its
    sigma.

    The name remains only so that sessions pickled before the removal can be unpickled; it
    is a plain class because an abstract BaseConstraint cannot be instantiated by pickle.
    ConstraintRegistry.__setstate__ drops the instances such a session carries.
    """
