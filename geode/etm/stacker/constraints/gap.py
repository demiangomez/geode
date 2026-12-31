"""
Data-gap constraint: across a gap in a station's record, the coseismic offsets inside it
must add up to what their fields predict.

A step column is 0 before its date and 1 after, so over a station's epochs every jump
inside one data gap has the same column. The stacker keeps all of them (collision checks
are off in its ETMs, so each station carries a parameter for every event), and the station's
data then fix only their sum: its displacement across the gap, net of everything else the
ETM models. It cannot say how that sum splits among the events -- the offsets are in the
null space of its own normal equations (roles.own_sigmas), so none of them is an
interpolation source -- but it does say what the total is.

Each offset is tied to its own event's field by CoseismicConstraint, all at the same sigma.
The data fix the sum, and whatever part of it the fields do not predict is shared among the
offsets in equal parts, unrelated to their events; changing the coseismic sigma scales every
tie together and leaves that split as it is. On the Ecuador stack col.popa's 2008.7-2021.0 gap holds three
events, and each offset came out as its field prediction plus the same (9.3, -9.9, -14.9) mm.
That remainder is the data saying that some model -- a field, the station's velocity over the
gap, its decays -- is wrong; spreading it over the offsets hides it.

This constraint adds one equation per component and gap:

    sum_i offset_i  -  sum_i prediction_i  =  0    (+/- the gap sigma)

where prediction_i is the same leave-one-out interpolation from event i's sources that the
individual tie uses. It is the sum of the individual tie rows. The station's own normal
equations already tie sum_i offset_i to its data, so through this equation the data pull on
the sources of those fields and on the station's other parameters, weighted by how well each
is determined. The individual ties stay at their own sigma and only decide the split, which
the fields alone determine: each offset lands on its own prediction plus an equal share of
whatever the gap equation leaves unresolved.

Only gaps with two or more such offsets get an equation. A single offset in a gap is
determined by the data on either side and is an ordinary source; a gap that also holds a free
(non-geophysical) step has a parameter that absorbs any total, so its sum says nothing.
"""

from typing import Dict, List, Tuple, TYPE_CHECKING
import numpy as np

from .base import BaseConstraint
from ..data_classes import Station, ConstraintEquation
from ..types import ConstraintType
from ...core.type_declarations import JumpType
from ....Utils import stationID

if TYPE_CHECKING:
    from ..grid_system import GridSystem
    from .coseismic import CoseismicConstraint


def step_groups(stn: Station) -> List[Tuple[float, float, List]]:
    """
    The station's data gaps holding two or more fitted coseismic steps and no free step:
    (last epoch before the gap, first epoch after it, [jumps]) for each.

    Two dates share a step column exactly when no epoch falls between them, i.e. when the
    count of epochs at or before each is the same.
    """
    t = np.asarray(stn.etm.solution_data.time_vector, dtype=float)
    if t.size < 2:
        return []

    steps: Dict[int, List] = {}
    free: set = set()
    for jump in stn.etm.jump_manager.jumps:
        if not jump.fit:
            continue
        geophysical = jump.is_geophysical()
        if geophysical and jump.p.jump_type == JumpType.POSTSEISMIC_ONLY:
            continue  # a decay only, no step column
        k = int(np.searchsorted(t, jump.date.fyear, side='right'))
        if not 0 < k < t.size:
            continue  # constant over the data: no column
        if geophysical and jump.earthquake is not None:
            steps.setdefault(k, []).append(jump)
        else:
            free.add(k)

    return [(float(t[k - 1]), float(t[k]), jumps) for k, jumps in sorted(steps.items())
            if len(jumps) >= 2 and k not in free]


class GapConstraint(BaseConstraint):
    """One equation per component for each station data gap holding several coseismic
    offsets: their sum equals the sum of their fields' predictions. See the module
    docstring."""

    def __init__(self, stations: List[Station], coseismic: List['CoseismicConstraint'],
                 h_sigma: float = 0.003, v_sigma: float = 0.009):
        super().__init__(ConstraintType.GAP, h_sigma, v_sigma)
        self._station_list = stations
        # The registry's own list of coseismic constraints, not a copy, so an event added
        # or removed later (add_earthquake / remove_earthquake) is seen at collection.
        self.coseismic = coseismic
        # (station id, gap start, gap end, event ids) per equation, for reporting
        self.gaps: List[Tuple[str, float, float, List[str]]] = []

    def select_stations(self, all_stations: List[Station],
                        **kwargs) -> Tuple[List[Station], List[Station]]:
        """Nothing constrains; the full stations with a qualifying gap are constrained."""
        return [], [stn for stn in all_stations
                    if stn.normal_equations is not None and step_groups(stn)]

    def collect_constraints(self, all_stations: List[Station], total_parameters: int,
                            grids: 'GridSystem', **kwargs):
        """Sum the coseismic tie rows of the offsets in each gap. Must run after the
        coseismic constraints are collected: it reuses their leave-one-out coefficients
        and their zero-tie flag."""
        by_event = {c.event.id: c for c in self.coseismic}
        sources: Dict[str, List[Station]] = {}
        _, to_constrain = self.select_stations(all_stations)
        self._station_list = to_constrain
        self.n_constraining = 0
        self.n_to_constrain = len(to_constrain)
        self.gaps = []

        for stn in to_constrain:
            for start, end, jumps in step_groups(stn):
                coseismic = [by_event.get(j.earthquake.id) for j in jumps]
                # An offset with no tie is free and absorbs any total: nothing to say.
                if any(c is None for c in coseismic):
                    continue
                rows = [np.zeros((1, total_parameters * 3)) for _ in range(3)]
                for c in coseismic:
                    if c.event.id not in sources:
                        sources[c.event.id] = c.select_stations(all_stations)[0]
                    for k, row in enumerate(self._offset_minus_prediction(
                            c, stn, sources[c.event.id], grids, total_parameters)):
                        rows[k] += row
                self.equations.append(ConstraintEquation(
                    station=stn,
                    constraint_design=tuple(rows),
                    constraint_sigma=np.array([self.h_sigma, self.h_sigma, self.v_sigma])))
                self.gaps.append((stationID(stn), start, end, [c.event.id for c in coseismic]))

        self._is_collected = True

    @staticmethod
    def _offset_minus_prediction(c: 'CoseismicConstraint', stn: Station,
                                 sources: List[Station], grids: 'GridSystem',
                                 total_parameters: int) -> Tuple[np.ndarray, ...]:
        """Rows of (offset - prediction) for one event at this station: its coseismic tie
        row with the offset's coefficient made +1. A zero-tied or collided event predicts
        zero, so its row is the offset alone."""
        col = stn.get_coseismic_column(c.event.id)
        if c.is_collision or c.is_zero_tied or len(sources) < 2:
            rows = [np.zeros((1, total_parameters * 3)) for _ in range(3)]
            for k in range(3):
                rows[k][0, col + k * total_parameters] = 1.0
            return tuple(rows)
        ke, kn, ku = c._build_k_matrix(stn, sources, grids, total_parameters)
        return tuple(-row for row in (ke, kn, ku))

    def residuals(self, solution: np.ndarray) -> List[Tuple[Tuple, np.ndarray]]:
        """Per gap, sum of offsets minus sum of predictions [m] (E, N, U) in a solution."""
        x = solution.ravel()
        return [(gap, np.array([float((eq.constraint_design[k] @ x)[0]) for k in range(3)]))
                for gap, eq in zip(self.gaps, self.equations)]

    def get_parameters_and_covariance(self, solution: np.ndarray, covariance: np.ndarray):
        """No field: a sum over events at one station."""
        return np.array([]), np.array([])

    def _build_k_matrix(self, station: Station, constraining: List[Station],
                        grids: 'GridSystem', total_parameters: int):
        raise NotImplementedError('GapConstraint builds its rows in collect_constraints')

    def _get_target_cols(self, station: Station, constraining: List[Station]):
        raise NotImplementedError('GapConstraint builds its rows in collect_constraints')

    def short_description(self) -> str:
        return 'GapConstraint()'

    def __repr__(self) -> str:
        return (f'GapConstraint(eq count: {len(self.equations)}; '
                f'h_sig: {self.h_sigma:.6f}; v_sig: {self.v_sigma:.6f})')
