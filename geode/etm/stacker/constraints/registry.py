import logging
"""
Constraint registry for ETM Stacker.
"""

from typing import List, Dict, Union, TYPE_CHECKING
import numpy as np

logger = logging.getLogger(__name__)

from .base import BaseConstraint
from .interseismic import InterseismicConstraint
from .coseismic import CoseismicConstraint
from .postseismic import PostseismicConstraint
from .vertical_velocity import VerticalVelocityConstraint
from .gap import GapConstraint

if TYPE_CHECKING:
    from ..data_classes import Station
    from ..grid_system import GridSystem


def constraint_rows(constraint: BaseConstraint) -> int:
    """Rows a constraint adds to the system: one per component with a finite sigma, over
    its active equations.

    Not three per equation. VerticalVelocityConstraint sets its East and North sigmas to
    infinity, so those rows carry no weight; counting them would add two degrees of
    freedom per station that nothing supplies.
    """
    return int(sum(np.isfinite(eq.constraint_sigma).sum()
                   for eq in constraint.equations if eq.is_active))


class ConstraintRegistry:
    """Manages all constraints for the stacking problem."""

    def __init__(self):
        self.constraints: Dict[str, List[Union[
            CoseismicConstraint,
            PostseismicConstraint,
            InterseismicConstraint,
            VerticalVelocityConstraint,
            GapConstraint,
            BaseConstraint
        ]]] = {
            'interseismic': [],
            'vertical_velocity': [],
            'coseismic': [],
            'postseismic': [],
            'gap': []
        }
        # 'gap' after 'coseismic': it reuses those constraints' coefficients and zero-tie
        # flags, set when they are collected.
        self._application_order = ['interseismic', 'vertical_velocity', 'coseismic',
                                   'postseismic', 'gap']

    def __setstate__(self, state):
        """A session pickled before ADR-0019 carries a 'postseismic_sum' entry
        (postseismic.PostseismicSumConstraint, removed). Drop it, so such a session solves
        the same system as one built now."""
        self.__dict__.update(state)
        self.constraints.pop('postseismic_sum', None)
        if '_application_order' in state:
            self._application_order = [k for k in state['_application_order']
                                       if k != 'postseismic_sum']

    def add_constraint(self, constraint: BaseConstraint):
        """Add a constraint to the registry."""
        key = constraint.constraint_type.value
        self.constraints[key].append(constraint)

    def clear(self) -> None:
        """Drop every registered constraint, keeping the type keys.

        Needed because EtmStacker.build_system can be called more than once (after a
        station is added or removed): _register_constraints builds a fresh constraint
        object per type and per event every time, so without this they would accumulate
        and every equation would be applied twice.

        Resets to the full set of constraint types this version knows, not only the ones
        the registry already has, so a session saved before a type existed can be rebuilt.
        """
        fresh = ConstraintRegistry()
        self.constraints = fresh.constraints
        self._application_order = fresh._application_order

    def collect_all_constraints(self, stations: List['Station'],
                                total_parameters: int, grids: 'GridSystem',
                                skip: tuple = (), quiet: bool = False, **kwargs):
        """Collect all registered constraints and report them as one table.

        Each constraint used to narrate its own collection -- a progress bar over one
        to sixteen stations, plus the SW-Okada setup lines, plus any zero-tie notice,
        interleaved per event. That is a lot of screen for a step whose whole result is
        "how many equations did each constraint produce, and against how many
        constraining stations". The mechanics are in the log; what comes out here is
        that answer.
        """
        from .. import console

        rows = []
        for constraint_type in self._application_order:
            if constraint_type in skip:
                continue
            logger.info(f'Collecting {constraint_type} constraints')
            for constraint in self.constraints[constraint_type]:
                # Reset equations and SW-Okada coefficient cache so that any change
                # to regularisation parameters takes effect on every solve() call,
                # including when the constraint object is reused after loading from
                # a pickle file or called a second time in the interactive shell.
                constraint.equations = []
                if hasattr(constraint, '_constraint_coefficients'):
                    constraint._constraint_coefficients = {}
                constraint.collect_constraints(stations, total_parameters, grids, **kwargs)

                notes = []
                if constraint.is_collision:
                    notes.append('collision')
                # getattr, not attribute access: a session pickled before a flag
                # existed unpickles without it (BaseConstraint sets these in __init__,
                # which pickle does not call), and -load must keep working across a
                # version bump rather than dying on a reporting detail.
                if getattr(constraint, 'is_zero_tied', False):
                    # Coseismic leaves a station that determines its offset untied
                    # (CoseismicConstraint.zero_tie_row_sigma); the equations column
                    # counts the rows that remain.
                    notes.append(f'ZERO-TIED at {constraint.zero_tie_sigma:g} m '
                                 f'(1 or no constraining station)')
                rows.append([
                    constraint_type,
                    constraint.event.id if constraint.event is not None else '-',
                    f'{constraint.relaxation:.3f}' if constraint.relaxation is not None else '-',
                    f'{constraint.n_constraining}',
                    f'{constraint.n_to_constrain}',
                    f'{constraint_rows(constraint)}',
                    f'{constraint.h_sigma * 1000.:g}/{constraint.v_sigma * 1000.:g}'
                    + (f' (non-source {constraint.nonsource_h_sigma * 1000.:g}/'
                       f'{constraint.nonsource_v_sigma * 1000.:g})'
                       if hasattr(constraint, 'nonsource_h_sigma') else ''),
                    ', '.join(notes)])

        if quiet:
            return

        console.step('constraint equations')
        console.table(['type', 'event', 'relax', 'from', 'tied', 'equations',
                       'h/v sigma', 'note'],
                      rows, align='lllrrrll')
        zero_tied = [r[1] for r in rows if 'ZERO-TIED' in r[6]]
        if zero_tied:
            console.warn(f'{len(zero_tied)} constraint(s) zero-tied for want of a second '
                         f'constraining station: {", ".join(zero_tied)}')

    def add_all_constraints(self, neq: np.ndarray,
                            total_parameters: int, skip: tuple = ()) -> int:
        """Add all constraints to normal equations."""
        total_constraints = 0
        for constraint_type in self._application_order:
            if constraint_type in skip:
                continue
            for constraint in self.constraints[constraint_type]:
                logger.info(f'Adding {repr(constraint)} to the system')
                neq += constraint.apply_to_normal_equations(total_parameters)
                total_constraints += constraint_rows(constraint)

        return total_constraints

    def get_constraint_summary(self) -> Dict:
        """Get summary of all constraints for reporting."""
        summary = {}
        for ctype, constraints in self.constraints.items():
            summary[ctype] = {
                'count': len(constraints),
                'total_equations': sum(len(c.equations) for c in constraints),
                'active_equations': sum(
                    sum(p.is_active for p in c.equations)
                    for c in constraints
                )
            }
        return summary
