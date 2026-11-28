"""
Postseismic constraint for ETM Stacker.

Uses SW-Okada methodology for interpolating postseismic relaxation amplitude fields:
- Sandwell-Wessel elastic Green's functions for horizontal components
- Biharmonic spline interpolation for vertical component
- Okada dislocation model as physics-based regularization (shared from coseismic constraint)
"""

from datetime import datetime as _dt
from typing import List, Tuple, TYPE_CHECKING
import logging

import numpy as np

logger = logging.getLogger(__name__)

from .fault_geometry import FaultGeometry
from .sw_okada import SWOkada
from . import roles as roles_module
from ..data_classes import Station
from ..types import ConstraintType
from ...core.data_classes import Earthquake
from ...core.type_declarations import JumpType
from ....pyDate import Date
from ....Utils import stationID
if TYPE_CHECKING:
    from ..grid_system import GridSystem


MISSING_DAYS_TOLERANCE = 5
# Minimum years of post-event data required for a station to be classified as
# constraining.  Stations that started observing shortly after the earthquake
# but whose time series ended before this threshold are demoted to to_constrain
# because their relaxation amplitude estimate is poorly determined.
# Exception: if the earthquake itself is younger than this threshold (relative
# to today's date), no station can meet the bar yet, so all stations with early
# post-event data are kept as constraining.
MIN_CONSTRAINING_YEARS = 2.0


def classify_station(stn: Station, event: Earthquake, relaxation: float,
                     recent: bool) -> str:
    """
    'constraining', 'to_constrain', or '' for a station with no stake in this event's
    postseismic relaxation.

    A station constrains the field only if it caught the transient from the start (a
    solution within MISSING_DAYS_TOLERANCE of the event) and then ran long enough for
    the decay to be worth something (MIN_CONSTRAINING_YEARS, waived while the event is
    still younger than that and nobody could have met it). Anything else carrying a
    decay column for the event is a target.

    Module-level so earthquake_catalog.drop_unconstrainable_postseismic can ask the same
    question before any constraint exists: it decides whether a station anywhere can
    resolve an event, and must not answer differently from select_stations below.
    """
    jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
    if not (jump and jump.p.jump_type != JumpType.COSEISMIC_ONLY
            and jump.get_relaxation_cols(relaxation)):
        return ''

    # Role selection, when it is on, has already answered this from the station's own
    # design (constraints/roles.py). Prefer it: it asks whether this record determines
    # the decay AMPLITUDE, where the date rule below asks whether the record caught the
    # onset -- which decides whether the coseismic STEP is separable from the decay, a
    # different question. A station that came online a year after a great earthquake
    # fails the onset test and still has ample curvature.
    #
    # Either answer only decides whether this station's parameter joins the interpolation
    # basis. The station is a target in both cases, so a parameter its own data cannot
    # determine is anchored by its neighbours through the constraint regardless -- that
    # is the solve doing what it does with an uninvertible block, not a branch here.
    # getattr, not attribute access: a session pickled before this field existed
    # unpickles without it (pickle restores __dict__ directly and never calls the
    # dataclass __init__ that would apply the default), and -load has to keep working
    # across a version bump rather than dying on a lookup.
    assigned = getattr(stn, 'postseismic_resolved', None)
    if assigned:
        resolved = assigned.get((event.id, float(relaxation)))
        if resolved is not None:
            return 'constraining' if resolved else 'to_constrain'
        # A non-empty table means roles.assign ran over this station, so a missing entry
        # is a gap in it, not a signal to use the other rule. Falling through to the date
        # rule here would build one source set out of two different criteria -- the
        # failure mode this exists to remove. Treat it as not resolving: that is the
        # choice that cannot promote an unevaluated station to defining the field, and it
        # changes nothing about the station's own parameter, which the constraint anchors
        # either way.
        logger.warning(f'{stationID(stn)}: no postseismic separability recorded for '
                       f'{event.id} at relaxation {relaxation:g} though role selection '
                       f'ran; treating it as not resolving')
        return 'to_constrain'

    dates = np.array([date.mjd for date in stn.etm.solution_data.coordinates.dates])
    post_event = dates[dates >= jump.date.mjd]
    if not post_event.size:
        return ''

    if np.min(post_event - jump.date.mjd) > MISSING_DAYS_TOLERANCE:
        return 'to_constrain'

    span_years = (np.max(post_event) - jump.date.mjd) / 365.25
    if recent or span_years >= MIN_CONSTRAINING_YEARS:
        return 'constraining'

    logger.info(f'{stn.network_code}.{stn.station_code}: to_constrain for {event.id} '
                f'(post-event span {span_years:.1f} yr < {MIN_CONSTRAINING_YEARS:.1f})')
    return 'to_constrain'


def event_is_recent(event: Earthquake) -> bool:
    """True while the event is younger than MIN_CONSTRAINING_YEARS, so no station could
    yet have met that bar."""
    return (Date(datetime=_dt.now()).fyear - event.date.fyear) < MIN_CONSTRAINING_YEARS


class PostseismicConstraint(SWOkada):
    """
    Constraints for postseismic relaxation using SW-Okada interpolation.

    Uses the same fault geometry as the corresponding CoseismicConstraint to
    regularize the spatial interpolation of relaxation amplitude fields.
    The FaultGeometry instance is shared (passed in) to avoid recomputing the
    plane determination.
    """

    def __init__(self, event: Earthquake, fault_geometry: FaultGeometry,
                stations: List[Station], relaxation: float, grid: 'GridSystem',
                 h_sigma: float = 0.003, v_sigma: float = 0.009,
                 spline_tension: float = 0.10, is_collision: bool = False):

        super().__init__(event, fault_geometry, stations, grid,
                         h_sigma, v_sigma, ConstraintType.POSTSEISMIC, spline_tension, is_collision)

        # postseismic-specific state variable
        self.relaxation = relaxation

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
        recent = event_is_recent(self.event)

        for stn in all_stations:
            role = classify_station(stn, self.event, self.relaxation, recent)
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
        # zero-tie that bypasses h_sigma/v_sigma, adaptive_weight, the sparse settings
        # and update_constraint alike, so nothing could reach it. Under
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

    # Smallest |g| at the anchor, as a fraction of the largest |g| over the stations,
    # for the single-parameter model to be usable. The model divides by the anchor's own
    # predicted response, so an anchor sitting near a node of the Okada pattern turns its
    # noise into everyone else's amplitude. Below this the event has a datum in name only.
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
                   f"h_sigma: {self.h_sigma:.6f}", f"v_sigma: {self.v_sigma:.6f}"]

        return '; '.join(out_str)

    def __repr__(self) -> str:
        return f"PostseismicConstraint({str(self)})"
