"""
Coseismic constraint for ETM Stacker.

Uses SW-Okada methodology for interpolating coseismic displacement fields:
- Sandwell-Wessel elastic Green's functions for horizontal components
- Biharmonic spline interpolation for vertical component
- Okada dislocation model as physics-based regularization
"""

from typing import List, Optional, Tuple, TYPE_CHECKING
import numpy as np
from tqdm import tqdm

from .fault_geometry import FaultGeometry
from .sw_okada import SWOkada
from ..data_classes import Station
from ..types import ConstraintType
from ...core.data_classes import Earthquake
from ...core.type_declarations import JumpType
from ....Utils import stationID

if TYPE_CHECKING:
    from ..grid_system import GridSystem


class CoseismicConstraint(SWOkada):
    """
    Constraints for coseismic displacements using SW-Okada interpolation.

    This class handles:
    - Station selection based on coseismic jumps
    - Constraint coefficient computation (leave-one-out cross-validation)
    - K-matrix building for the stacker system
    - Grid prediction kernel computation

    Fault geometry and Okada physics are delegated to FaultGeometry.
    """

    def __init__(self, event: Earthquake, fault_geometry: FaultGeometry,
                 stations: List[Station], grid: 'GridSystem',
                 h_sigma: float = 0.020, v_sigma: float = 0.040,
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
        super().__init__(event, fault_geometry, stations, grid,
                         h_sigma, v_sigma, ConstraintType.COSEISMIC, spline_tension, is_collision)

    def select_stations(self, all_stations: List[Station],
                        **kwargs) -> Tuple[List[Station], List[Station]]:
        """
        Select stations with coseismic jump for this event.

        Every selected station is a target. The sources are the ones whose own data
        determine the offset (Station.determines; see constraints/roles.py): a station
        with a gap across the onset holding a second jump has no own estimate of it, so
        as a source it would hand the field whatever value the ties gave it. Sources are
        targets too, so the relation among them stays mutual and leave-one-out.

        Returns
        -------
        Tuple[List[Station], List[Station]]
            (constraining_stations, target_stations)
        """
        coseismic_stations = []
        for stn in all_stations:
            jump = stn.etm.jump_manager.get_geophysical_jump(self.event.id)
            if jump and jump.p.jump_type < JumpType.POSTSEISMIC_ONLY:
                if jump.fit:
                    coseismic_stations.append(stn)
                else:
                    tqdm.write(f'WARNING: station {stationID(stn)} is flagged as affected by '
                               f'{self.event.id} but the ETM jump is not activated. This may '
                               f'induce a bias in the model around this station.')

        if self.is_collision:
            return [], coseismic_stations

        return [stn for stn in coseismic_stations if stn.determines(self.event)], coseismic_stations

    def zero_tie_row_sigma(self, station: Station) -> Optional[np.ndarray]:
        """
        No row for a station whose own data determine its offset: with fewer than two
        sources there is no field to tie it to, and its coseismic-only jump absorbs the
        step from its own record. A zero tie there would only pull a measured offset
        towards zero. A station whose own data do not determine the offset
        (Station.determines) keeps the loose zero tie of BaseConstraint.zero_tie_sigma,
        the one thing that holds a parameter its record cannot see.
        """
        if station.determines(self.event):
            return None
        return super().zero_tie_row_sigma(station)

    def _get_target_cols(self, station: Station,
                         constraining: List[Station]) -> Tuple[int, np.ndarray]:
        """Get column indices for target and constraining stations.

        target_idx is None when the station has no owned parameter (e.g. a sparse
        station used only as a one-way prediction target via SWOkada._build_k_matrix,
        not a mutually-constrained full station).
        """
        target_idx = (station.get_coseismic_column(self.event.id)
                      if station.normal_equations is not None else None)
        idx = np.array([
            stn.get_coseismic_column(self.event.id)
            for stn in constraining if stn != station
        ])
        return target_idx, idx

    def short_description(self) -> str:
        return f"CoseismicConstraint({self.event.id})"

    def __str__(self) -> str:
        """String representation for debugging."""
        parts = [
            f"{self.event.id}",
            f"plane: {self.plane}",
            f"equations: {len(self.equations) * 3}",
            f"h_sigma: {self.h_sigma:.6f}",
            f"v_sigma: {self.v_sigma:.6f}"
        ]
        return '; '.join(parts)

    def __repr__(self) -> str:
        return f"CoseismicConstraint({str(self)})"
