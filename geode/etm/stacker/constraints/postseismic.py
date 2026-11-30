"""
Postseismic constraint for ETM Stacker.

Uses SW-Okada methodology for interpolating postseismic relaxation amplitude fields:
- Sandwell-Wessel elastic Green's functions for horizontal components
- Biharmonic spline interpolation for vertical component
- Okada dislocation model as physics-based regularization (shared from coseismic constraint)
"""

from typing import Dict, List, Tuple, TYPE_CHECKING
import logging

import numpy as np

logger = logging.getLogger(__name__)

from .base import BaseConstraint
from .fault_geometry import FaultGeometry
from .sw_okada import SWOkada
from ..data_classes import Station, ConstraintEquation, EtmStackerConfig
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



def decay_column(t: np.ndarray, eq_fyear: float, relaxation: float) -> np.ndarray:
    """An event's decay column over the epochs `t`, as the design matrix builds it: zero
    before the event, log(1 + dt/relaxation) after."""
    column = np.zeros(t.size)
    after = t > eq_fyear
    column[after] = np.log(1.0 + (t[after] - eq_fyear) / relaxation)
    return column


def borrowed_decays(stn: Station, events, relaxations) -> List[Tuple[str, float, np.ndarray]]:
    """(event id, relaxation, column over the station's epochs) of every decay the station
    models and borrows from its field -- every one it is not a source of
    (classify_station). Its record still sees what they do together, which is what the
    postseismic sum constraint ties. A station borrows a decay whatever the reason its own
    data leave it undetermined: a column nearly straight over the record (separability below
    the role cutoff), an onset before the record or inside a data gap, or another decay or
    step it cannot be told from. A source keeps its own data and never enters.
    """
    t = np.asarray(stn.etm.solution_data.time_vector, dtype=float)
    out = []
    for event in events:
        jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
        if jump is None or not jump.fit or jump.p.jump_type not in (
                JumpType.COSEISMIC_JUMP_DECAY, JumpType.POSTSEISMIC_ONLY):
            continue
        for relax in relaxations:
            if not jump.get_relaxation_cols(relax):
                continue
            if classify_station(stn, event, relax) == 'constraining':
                continue
            out.append((event.id, relax, decay_column(t, float(event.date.fyear), relax)))
    return out


# A direction of a station's decay-history Gram matrix weaker than this fraction of the
# strongest is not something its record measures: no equation for it.
_SUM_RCOND = 1e-6


class PostseismicSumConstraint(BaseConstraint):
    """
    The decays a station borrows must add up, over its record, to their fields: every decay
    it is not a source of (borrowed_decays, ADR-0014).

    A station borrows a decay amplitude from the event's field (PostseismicConstraint) when its
    own data leave it undetermined: the decay of an event long before its record is nearly a
    straight line over it, one starting in a data gap is seen only by its late part, two close
    events cannot be told apart. Its data still see what all those decays do together: their
    combined displacement over the record,

        sum_i A_i f_i(t),     f_i(t) = log(1 + (t - t_i) / tau),

    less its mean, which the station's own offset takes. Each A_i is tied to its own field
    separately by PostseismicConstraint's non-source rows. When those were as soft as the
    source rows (postseismic_h_sigma), whatever the data and the fields disagreed on was
    shared among them, unrelated to their events. On the Ecuador stack (2026-11-29)
    one shared trend explained 96-100% of the borrowed decays' departures from their
    fields at 30 of 36 stations: the station vectors pointed one way for every event,
    against the fields, with up to 2.3 mm/yr horizontal and 5.8 vertical hidden in them.

    This constraint is the missing equation, the counterpart for decays of the data-gap
    constraint (constraints/gap.py) for coseismic steps. Per station, the combined
    mismatch history over the record,

        m(t) = sum_i (f_i(t) - mean f_i) (A_i - pred_i),

    with pred_i the field's prediction (the tie's), has rms zero within
    postseismic_sum_h_sigma / _v_sigma. As least squares, mean_t m(t)^2 = d^T M d with M the
    Gram matrix of the centred columns over the epochs; each eigendirection of M is one
    equation, weighted by sqrt of its eigenvalue. For nearly straight columns M is close
    to rank one -- the trend -- with weak curvature directions besides.

    The individual ties stay and decide the split, which then follows the fields. Whatever
    the station's data and the fields disagree on goes where it belongs: into the velocity
    when common to all the fields, into the fields (through their sources) when each is off
    by a different amount. One equation set per station spans several events, which is why
    this is its own constraint rather than part of the per-event PostseismicConstraint.

    With the non-source rows at postseismic_nonsource_h_sigma / _v_sigma (ADR-0018, 0.3 /
    0.9 mm by default, the same as this constraint) every A_i already sits on its field,
    and this constraint's residual is small (30.2 -> 0.8 on the Ecuador stack). It is kept:
    with looser non-source rows it is again the equation that holds the combination.
    """

    def __init__(self, stations: List[Station], postseismic: List['PostseismicConstraint'],
                 events, relaxations,
                 h_sigma: float = 0.0003, v_sigma: float = 0.0009):
        super().__init__(ConstraintType.POSTSEISMIC_SUM, h_sigma, v_sigma)
        self._station_list = stations
        # The registry's own list, so constraints added later are seen at collection.
        self.postseismic = postseismic
        self.events = events
        self.relaxations = [float(r) for r in np.atleast_1d(relaxations)]
        # (station id, [event ids], [equation indices]) per station
        self.sums: List[Tuple[str, List[str], List[int]]] = []

    def select_stations(self, all_stations: List[Station],
                        **kwargs) -> Tuple[List[Station], List[Station]]:
        return [], [stn for stn in all_stations if stn.normal_equations is not None]

    def collect_constraints(self, all_stations: List[Station], total_parameters: int,
                            grids: 'GridSystem', **kwargs):
        """Must run after the postseismic constraints are collected: it reuses their
        coefficients and zero-tie flags."""
        tp = total_parameters
        post = {(c.event.id, float(c.relaxation)): c for c in self.postseismic}
        sources: Dict[Tuple[str, float], List[Station]] = {}

        _, candidates = self.select_stations(all_stations)
        self._station_list = []
        self.sums = []
        for stn in candidates:
            decays = [(eid, relax, col) for eid, relax, col
                      in borrowed_decays(stn, self.events, self.relaxations)
                      if (eid, relax) in post
                      and any(s is stn for s in post[(eid, relax)].station_list)]
            if not decays:
                continue

            # (amplitude - prediction) rows of each decay, per component
            deltas = []
            for eid, relax, _ in decays:
                c = post[(eid, relax)]
                if (eid, relax) not in sources:
                    sources[(eid, relax)] = c.select_stations(all_stations)[0]
                deltas.append(self._amplitude_minus_prediction(
                    c, stn, sources[(eid, relax)], grids, tp))

            centred = np.column_stack([col - col.mean() for _, _, col in decays])
            gram = centred.T @ centred / centred.shape[0]
            w, u = np.linalg.eigh(gram)
            keep = w > _SUM_RCOND * max(w.max(), 0.0)
            if not keep.any():
                continue

            indices = []
            for lam, vec in zip(w[keep], u[:, keep].T):
                rows = [np.zeros((1, tp * 3)) for _ in range(3)]
                for coef, delta in zip(vec, deltas):
                    for k in range(3):
                        rows[k] += np.sqrt(lam) * coef * delta[k]
                indices.append(len(self.equations))
                self.equations.append(ConstraintEquation(
                    station=stn, constraint_design=tuple(rows),
                    constraint_sigma=np.array([self.h_sigma, self.h_sigma, self.v_sigma])))
            self._station_list.append(stn)
            self.sums.append((stationID(stn), [d[0] for d in decays], indices))

        self.n_constraining = 0
        self.n_to_constrain = len(self._station_list)
        self._is_collected = True

    @staticmethod
    def _amplitude_minus_prediction(c: 'PostseismicConstraint', stn: Station,
                                    sources: List[Station], grids: 'GridSystem',
                                    total_parameters: int) -> Tuple[np.ndarray, ...]:
        """Rows of (amplitude - prediction) for one decay at this station: its postseismic
        tie row with the amplitude's coefficient made +1. A zero-tied or collided event
        predicts zero, so its row is the amplitude alone."""
        col = int(np.atleast_1d(stn.get_postseismic_column(c.event.id, c.relaxation))[0])
        if c.is_collision or c.is_zero_tied or len(sources) < 2:
            rows = [np.zeros((1, total_parameters * 3)) for _ in range(3)]
            for k in range(3):
                rows[k][0, col + k * total_parameters] = 1.0
            return tuple(rows)
        ke, kn, ku = c._build_k_matrix(stn, sources, grids, total_parameters)
        return tuple(-row for row in (ke, kn, ku))

    def residuals(self, solution: np.ndarray) -> List[Tuple[Tuple, np.ndarray]]:
        """Per station, the rms over its record of its borrowed decays' combined
        displacement minus their fields' [m] (E, N, U)."""
        x = solution.ravel()
        out = []
        for sid, events, indices in self.sums:
            sq = np.zeros(3)
            for i in indices:
                eq = self.equations[i]
                sq += np.array([float((eq.constraint_design[k] @ x)[0]) for k in range(3)]) ** 2
            out.append(((sid, events), np.sqrt(sq)))
        return out

    def get_parameters_and_covariance(self, solution: np.ndarray, covariance: np.ndarray):
        """No field: a combination of one station's decays."""
        return np.array([]), np.array([])

    def _build_k_matrix(self, station: Station, constraining: List[Station],
                        grids: 'GridSystem', total_parameters: int):
        raise NotImplementedError('PostseismicSumConstraint builds its rows in collect_constraints')

    def _get_target_cols(self, station: Station, constraining: List[Station]):
        raise NotImplementedError('PostseismicSumConstraint builds its rows in collect_constraints')

    def short_description(self) -> str:
        return 'PostseismicSumConstraint()'

    def __repr__(self) -> str:
        return (f'PostseismicSumConstraint(eq count: {len(self.equations)}; '
                f'h_sig: {self.h_sigma:.6f}; v_sig: {self.v_sigma:.6f})')
