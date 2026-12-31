"""
A priori constraint pulling every full station's vertical velocity towards zero.
"""

from typing import List, Tuple, TYPE_CHECKING
import numpy as np

from .base import BaseConstraint
from ..data_classes import Station, ConstraintEquation
from ..types import ConstraintType

if TYPE_CHECKING:
    from ..grid_system import GridSystem


class VerticalVelocityConstraint(BaseConstraint):
    """One pseudo-observation per full station: vertical velocity = 0 +/- v_sigma.

    The other constraints only tie parameters to one another. The interseismic tie pulls
    a station's vertical velocity towards its neighbours' interpolation, and the
    postseismic tie pulls each decay amplitude towards its field, but neither says
    anything about the level. A station whose record is short, or starts after an event,
    can then trade its vertical velocity against its postseismic decays almost freely.
    On the Ecuador stack that left half the stations above 3 mm/yr, with formal sigmas of
    1-3 mm/yr and correlations of -0.84 between the velocity and a decay amplitude
    (bra.amta, 2016 Pedernales). A zero-mean prior bounds that trade-off. A station whose
    own data determines its vertical rate much better than v_sigma is barely moved.

    Vertical only. Horizontal velocities carry plate motion and are not centred on zero,
    so the East and North rows have an infinite sigma: they put nothing into the normal
    equations and are not counted as constraint rows.
    """

    def __init__(self, stations: List[Station], v_sigma: float = 0.002):
        super().__init__(ConstraintType.VERTICAL_VELOCITY, np.inf, v_sigma)
        self._station_list = stations

    def select_stations(self, all_stations: List[Station],
                        **kwargs) -> Tuple[List[Station], List[Station]]:
        """Nothing constrains; every station that owns parameters is constrained."""
        return [], [stn for stn in all_stations if stn.normal_equations is not None]

    def collect_constraints(self, all_stations: List[Station], total_parameters: int,
                            grids: 'GridSystem', **kwargs):
        """One equation per station, on its own vertical velocity column alone.

        Replaces BaseConstraint's version, which interpolates from constraining stations
        and links stations closer than 5 km; a prior on each station's own parameter
        does neither.
        """
        _, to_constrain = self.select_stations(all_stations)
        self._station_list = to_constrain
        self.n_constraining = 0
        self.n_to_constrain = len(to_constrain)

        for station in to_constrain:
            self.equations.append(ConstraintEquation(
                station=station,
                constraint_design=self._build_k_matrix(station, [], grids, total_parameters),
                constraint_sigma=np.array([np.inf, np.inf, self.v_sigma])
            ))
        self._is_collected = True

    def update_weights(self, new_h_sigma: float = None, new_v_sigma: float = None):
        """Only the vertical sigma means anything here; the horizontal stays infinite."""
        super().update_weights(np.inf, new_v_sigma)

    def get_parameters_and_covariance(self, solution: np.ndarray, covariance: np.ndarray):
        """The constrained stations' velocities, as InterseismicConstraint returns them."""
        tp = solution.shape[1]
        idx = np.array([stn.get_velocity_column() for stn in self._station_list])
        idx_ = np.concatenate((idx, idx + tp, idx + tp * 2))
        return solution[:, idx], covariance[idx_][:, idx_]

    def _build_k_matrix(self, station: Station, constraining: List[Station],
                        grids: 'GridSystem', total_parameters: int
                        ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        ke = np.zeros((1, total_parameters * 3))
        kn = np.zeros((1, total_parameters * 3))
        ku = np.zeros((1, total_parameters * 3))
        target_idx, _ = self._get_target_cols(station, constraining)
        ku[0, target_idx + total_parameters * 2] = 1
        return ke, kn, ku

    def _get_target_cols(self, station: Station, constraining: List[Station]):
        return station.get_velocity_column(), None

    def short_description(self) -> str:
        return 'VerticalVelocityConstraint()'

    def __repr__(self) -> str:
        return (f'VerticalVelocityConstraint(eq count: {len(self.equations)}; '
                f'v_sig: {self.v_sigma:.6f})')
