"""
Fault geometry and Okada dislocation model for coseismic constraints.
"""

from dataclasses import dataclass
from typing import List, Tuple, TYPE_CHECKING
import logging

import numpy as np
from tqdm import tqdm

logger = logging.getLogger(__name__)

from ....Utils import stationID, azimuthal_equidistant, print_yellow
from ....elasticity.elastic_interpolation import get_qpw, get_radius
from ...core.data_classes import Earthquake

if TYPE_CHECKING:
    from ..grid_system import GridSystem
    from ..data_classes import Station


@dataclass
class PatchGrid:
    """Fault patch discretization."""
    grid_dd: np.ndarray       # downdip coordinates in fault system [km]
    grid_ss: np.ndarray       # along-strike coordinates in fault system [km]
    grid_dep: List[np.ndarray]  # depths for each dip angle [km]
    radius_W: float           # half-size along down-dip direction [km]
    radius_L: float           # half-size along strike direction [km]
    n_patches: int            # number of patches


# Smallest station count at which the horizontal far-field force balance in
# _compute_sw_okada_system is worth its two constraint rows. They cost a fraction 1/N of
# the horizontal model, so 16 caps that at 6.25%.
#
# Calibrated, not derived. On the Ecuador stack, measuring each field's median value at a
# constraining station as a fraction of that station's own fitted offset (0 = the field
# passes through its stations, 1 = it predicts nothing there), the force balance is
# affordable only well above N = 10:
#
#   us7000jl3s coseismic   N=10   0.11 without -> 0.69 with
#   us7000fxq2 postseismic N=12   0.05 without -> 0.50 with
#   us7000jl3s postseismic N=15   0.19 without -> 0.75 with
#   us60003sc0 postseismic N=25   0.22 with, far-field decay slope -0.41
#   us2000jlfv postseismic N=26   0.23 with, -0.79
#   us20005j32 postseismic N=28   0.10 with, -0.75
#
# So the three densest fields take it for free and everything below N = 16 does not. That
# cliff is this network's geometry as much as a property of the method -- a second network
# should be measured before trusting the exact number. A criterion based on each field's
# own conditioning or azimuthal coverage would be better than a station count.
_FORCE_BALANCE_MIN_SITES = 16


class FaultGeometry:
    """
    Manages fault geometry and Okada dislocation model computations.

    Handles:
    - Fault dimension estimation from magnitude (Wells & Coppersmith)
    - Patch grid computation with separate discretizations for horizontal/vertical
    - Fault plane determination (nodal plane selection)
    - Okada response matrix computation
    """

    def __init__(self, event: Earthquake, stations: List['Station'], relaxation: float, grid: 'GridSystem'):
        """
        Initialize fault geometry from earthquake and station list.

        Parameters
        ----------
        event : Earthquake
            Earthquake with magnitude, location, and focal mechanism
        stations : List[Station]
            Stations with coseismic observations
        """
        self.event = event

        # Fault dimensions from Wells & Coppersmith (1994), inflated for safety
        self.along_strike = 10. ** (-3.22 + 0.69 * event.magnitude) * 1.2  # [km] (inflate 20%)
        self.down_dip = 10. ** (-1.01 + 0.32 * event.magnitude) * 1.6      # [km] (inflate 60%)

        # Separate patch grids for horizontal and vertical
        # Horizontal has 2*N observations, vertical has N observations
        self.patches_h: PatchGrid = None
        self.patches_v: PatchGrid = None

        # Restrict to stations that actually have a jump for this event.
        # Building le/ln/lu with `if j` but indexing with full-list positions causes
        # an IndexError whenever stations without jumps are present (the compressed
        # array is shorter than the index values from the full list).

        self.station_list = [stn for stn in stations if stn.get_coseismic_column(event.id) is not None]

        if len(self.station_list) < 2:
            # 0 stations  → nothing to fit.
            # 1 station   → NN-distance matrix diagonal is forced to inf,
            #               making local_reg = inf and get_qpw return NaN;
            #               plane comparison is impossible.
            # In both cases default to plane 0 and skip the solve.
            msg = ('No stations have' if not self.station_list
                   else 'Only 1 station has')
            tqdm.write(print_yellow(f'   ! {msg} a jump for {self.event.id}; '
                                    f'cannot determine plane, defaulting to plane 0'))
            self.plane = 0
            self._compute_patch_grids(len(self.station_list) if self.station_list else 1)
            self.station_list = [stationID(stn) for stn in self.station_list]
        else:
            jumps = [stn.etm.jump_manager.get_geophysical_jump(self.event.id) for stn in self.station_list]

            # Selected fault plane (0 or 1)
            self.plane = None
            self._compute_patch_grids(len(self.station_list))

            # get the postseismic mask which is used to compute the scale length for the spline interpolation
            mask = grid.earthquake_masks[event.id][1]
            self.determine_plane(self.station_list, jumps, grid, mask, 0.1)

    def _compute_patch_grids(self, n_stations: int):
        """
        Compute separate patch grids for horizontal and vertical components.

        Horizontal: 2*N observations -> n_patches = floor(2*N/4) = floor(N/2)
        Vertical:   N observations   -> n_patches = floor(N/4)

        Each patch has 2 slip components (strike-slip, dip-slip), so the Okada
        matrix has 2*n_patches columns. For well-conditioned inversion, need
        observations > 2*n_patches.
        """
        # Horizontal: 2 observations per station (east, north)
        n_patches_h = max(1, int(np.floor(n_stations / 2)))
        # Vertical: 1 observation per station
        n_patches_v = max(1, int(np.floor(n_stations / 4)))

        tqdm.write(f'   {self.event.id} {self.event.date.yyyyddd()}: {n_stations} station(s) -> '
                   f'{n_patches_h} horizontal patches, {n_patches_v} vertical patches')
        logger.info(f'Fault dimensions: AS={self.along_strike:.1f} km, '
                    f'DD={self.down_dip:.1f} km')

        self.patches_h = self._build_patch_grid(n_patches_h)
        self.patches_v = self._build_patch_grid(n_patches_v)

    def _build_patch_grid(self, n_patches: int, verbose: bool = True) -> PatchGrid:
        """
        Build a fault patch grid with a regular rectangular layout.

        Matches MATLAB's okada_grid approach: divide the fault into a
        ps × ps regular grid where ps = floor(sqrt(n_patches)).  Each
        patch is a rectangle covering its cell exactly, so the patches
        tile the fault without overlap or gap.

        Parameters
        ----------
        n_patches : int
            Target number of patches (actual count = ps*ps)

        Returns
        -------
        PatchGrid
            Patch grid with coordinates and depths
        """
        sind = lambda x: np.sin(np.deg2rad(x))

        # Fault boundaries in fault coordinate system
        L1 = -self.along_strike / 2;  L2 = -L1   # along-strike
        W1 = -self.down_dip / 2;      W2 = -W1   # down-dip

        # Square patch layout: ps patches per side (matches MATLAB)
        ps = max(1, int(np.floor(np.sqrt(n_patches))))
        actual_patches = ps * ps

        L_edges = np.linspace(L1, L2, ps + 1)
        W_edges = np.linspace(W1, W2, ps + 1)

        # Patch centres: stride over strike first, then dip
        stk_centers = (L_edges[:-1] + L_edges[1:]) / 2   # (ps,)
        dd_centers  = (W_edges[:-1] + W_edges[1:]) / 2   # (ps,)
        grid_ss, grid_dd = np.meshgrid(stk_centers, dd_centers)
        grid_ss = grid_ss.ravel()
        grid_dd = grid_dd.ravel()

        radius_L = (L2 - L1) / (2 * ps)   # half-width along strike
        radius_W = (W2 - W1) / (2 * ps)   # half-width down dip

        if verbose:
            logger.info(f'Rectangular patch grid: {ps}×{ps} = {actual_patches} patches '
                       f'(ΔL={2*radius_L:.1f} km, ΔW={2*radius_W:.1f} km)')

        # Compute depths for each possible dip angle
        grid_dep = []
        for dip in self.event.dip:
            fault_dep = self.event.depth + grid_dd * sind(dip)

            # Ensure no patches stick out of the ground
            if np.any(fault_dep.round() <= 0):
                min_dep = fault_dep.min()
                adjustment = min_dep - radius_W * sind(dip) - 1.
                fault_dep = fault_dep - adjustment

            grid_dep.append(fault_dep)

        return PatchGrid(
            grid_dd=grid_dd,
            grid_ss=grid_ss,
            grid_dep=grid_dep,
            radius_W=radius_W,
            radius_L=radius_L,
            n_patches=actual_patches
        )

    def determine_plane(self, stations: List['Station'], jumps, grid: 'GridSystem',
                        mask: np.ndarray, spline_tension: float) -> Tuple[np.ndarray, np.ndarray]:
        """
        Determine which nodal plane best fits the observations.

        Tests both fault planes and selects the one with lower horizontal RMS.

        Parameters
        ----------
        stations : List[Station]
            Stations with coseismic observations
        grid : GridSystem
            Grid system for coordinate transforms
        mask : np.ndarray
            Boolean mask for active grid points
        spline_tension : float
            Spline tension parameter for vertical interpolation

        Returns
        -------
        Tuple[np.ndarray, np.ndarray]
            Design matrix (a) and regularization matrix (p) for selected plane
        """

        def rms_horizontal(residuals: np.ndarray, n_stations: int) -> float:
            """Compute RMS of horizontal (east + north) residuals only."""
            return np.sqrt(np.mean(residuals[:2*n_stations]**2))

        sites_lon = np.array([stn.lon for stn in stations])
        sites_lat = np.array([stn.lat for stn in stations])
        le = np.array([j.p.params[1][0] for j in jumps])
        ln = np.array([j.p.params[0][0] for j in jumps])
        lu = np.array([j.p.params[2][0] for j in jumps])
        obs = np.concatenate([le.ravel(), ln.ravel(), lu.ravel()])

        sites_nam = [stationID(stn) for stn in stations]
        N = len(stations)

        # REMOVED (kept for reference in case this needs revisiting): this used to
        # pre-filter stations for plane determination to only those with all three
        # jump-offset component sigmas < 1mm, same sigma_threshold=0.001 as the
        # Every station with a fitted jump is used; the per-station sigma gate that
        # used to filter this list was removed along with its counterpart in
        # constraints/postseismic.py (see that file for why). Here it had already
        # become a no-op -- under gls_for_all_stations no station cleared the 1 mm bar,
        # so it always fell through to the "use all stations" fallback below.
        keep_idx = list(range(N))
        if len(keep_idx) < 2:
            # A single station produces a 1×1 NN-distance matrix whose diagonal
            # is forced to inf, making local_reg = inf and get_qpw return NaN.
            # At least 2 stations are needed for a finite nearest-neighbour offset
            # and a meaningful plane RMS comparison.
            tqdm.write(print_yellow(f'   ! only {len(keep_idx)} station available '
                                    f'(2 required) for plane determination'))

        keep_idx = np.array(keep_idx)
        N_filt = len(keep_idx)
        sites_lon_filt = sites_lon[keep_idx]
        sites_lat_filt = sites_lat[keep_idx]
        obs_filt = np.concatenate([le[keep_idx], ln[keep_idx], lu[keep_idx]])

        logger.info(f'Testing fault planes for {self.event.id} with {N} stations '
                    f'({N_filt} used for plane determination)')

        a_list = []
        p_list = []
        v_list = []
        m_list = []
        rms_list = []

        # Test both fault planes
        for i in range(2):
            strike, dip = self.event.strike[i], self.event.dip[i]
            logger.info(f'Plane {i}: strike={strike:.1f}, dip={dip:.1f}')

            # Full system for all stations: used for table printout and return value
            # call with default Okada weight to ensure compliance with Okada
            a, p = self._compute_sw_okada_system(
                grid, sites_lon, sites_lat, strike, dip, mask, spline_tension
            )

            # Full solve for table printout
            n_mat = a.T @ a + p
            x = self._solve_sw_okada(n_mat, a.T @ obs, f'{self.event.id} plane {i}, all stations')
            fitted = a @ x
            v = obs - fitted

            # Filtered system for plane selection: only reliable stations contribute
            a_filt, p_filt = self._compute_sw_okada_system(
                grid, sites_lon_filt, sites_lat_filt, strike, dip, mask, spline_tension
            )
            n_mat_filt = a_filt.T @ a_filt + p_filt
            x_filt = self._solve_sw_okada(n_mat_filt, a_filt.T @ obs_filt,
                                          f'{self.event.id} plane {i}, plane-determination subset')
            rms_h = rms_horizontal(obs_filt - a_filt @ x_filt, N_filt)

            a_list.append(a)
            p_list.append(p)
            v_list.append(v)
            m_list.append(fitted)
            rms_list.append(rms_h)

        # Print observed / modeled / residual table
        obs_mat = obs.reshape((3, N))   # rows: E, N, U; cols: stations
        s0, d0 = self.event.strike[0], self.event.dip[0]
        s1, d1 = self.event.strike[1], self.event.dip[1]
        col_w = 7

        # plane_label_width = mod_s width (3*col_w+2) + '   ' (3) + res_s width (3*col_w+2) = 49
        plane_label_width = 3 * col_w + 2 + 3 + 3 * col_w + 2
        hdr1 = (f'  {"Station":<12} | {"Observed [mm]":^23} '
                f'| {f"Plane 0  str={s0:.1f}  dip={d0:.1f}":^{plane_label_width}} '
                f'| {f"Plane 1  str={s1:.1f}  dip={d1:.1f}":^{plane_label_width}}')
        hdr2 = (f'  {"":12} | {"E":>{col_w}} {"N":>{col_w}} {"U":>{col_w}} '
                f'| {"Mod E":>{col_w}} {"Mod N":>{col_w}} {"Mod U":>{col_w}} '
                f'  {"Res E":>{col_w}} {"Res N":>{col_w}} {"Res U":>{col_w}} '
                f'| {"Mod E":>{col_w}} {"Mod N":>{col_w}} {"Mod U":>{col_w}} '
                f'  {"Res E":>{col_w}} {"Res N":>{col_w}} {"Res U":>{col_w}}')
        logger.info(hdr1)
        logger.info(hdr2)

        for i in range(N):
            obs_s = ' '.join([f'{obs_mat[j, i] * 1000.:>{col_w}.1f}' for j in range(3)])
            plane_parts = []
            for k in range(2):
                m_mat = m_list[k].reshape((3, N))
                v_mat = v_list[k].reshape((3, N))
                mod_s = ' '.join([f'{m_mat[j, i] * 1000.:>{col_w}.1f}' for j in range(3)])
                res_s = ' '.join([f'{v_mat[j, i] * 1000.:>{col_w}.1f}' for j in range(3)])
                plane_parts.append(f'{mod_s}   {res_s}')
            logger.info(f'{sites_nam[i]:<12} | {obs_s} | {plane_parts[0]} | {plane_parts[1]}')

        # Select plane with lower horizontal RMS
        self.plane = int(np.argmin(rms_list))
        self.station_list = sites_nam

        tqdm.write(f'      plane {self.plane} selected: '
                   f'strike={self.event.strike[self.plane]:.1f} '
                   f'dip={self.event.dip[self.plane]:.1f}  '
                   f'(horizontal RMS {rms_list[0] * 1000:.2f} vs '
                   f'{rms_list[1] * 1000:.2f} mm)')

        return a_list[self.plane], p_list[self.plane]

    @staticmethod
    def _solve_sw_okada(n_mat: np.ndarray, rhs: np.ndarray, label: str) -> np.ndarray:
        """
        Solve the SW-Okada normal system (a.T @ a + p) in the least-squares sense, the
        same way SWOkada._compute_interpolation_coefficients solves the identical matrix
        and for the same reason: it is genuinely rank-deficient for some station
        geometries, and np.linalg.solve raises LinAlgError rather than coping.

        The deficiency lives in the vertical sub-block. Neither term that regularizes it
        necessarily spans the direction the spline responses leave weak: Poz is an
        annihilator of the vertical Okada column space, so its rank is only N minus the
        number of vertical patches, and the force-balance tie (C_z) adds a single rank-1
        direction on top. With few stations those do not between them cover the null
        space -- us20005j32 with four stations gives a 12x12 normal matrix of rank 11,
        the missing direction entirely inside the 4x4 vertical block.

        A minimum-norm solution is the right answer here rather than a fallback. The
        result is used only for the residuals that pick between the two nodal planes and
        for the diagnostic table; a direction neither the data nor the regularization
        constrains contributes nothing to those residuals, so setting it to zero is
        exactly what is wanted. For a full-rank system this is identical to solve.
        """
        x, _, rank, _ = np.linalg.lstsq(n_mat, rhs, rcond=None)

        if rank < n_mat.shape[0]:
            tqdm.write(print_yellow(
                f'   ! SW-Okada normal matrix for {label} is rank {rank} of '
                f'{n_mat.shape[0]}; solved in the least-squares sense'))

        return x

    def _compute_sw_okada_system(self, grid: 'GridSystem',
                                  stnlon: np.ndarray, stnlat: np.ndarray,
                                  strike: float, dip: float,
                                  mask: np.ndarray, spline_tension: float,
                                  h_weight: float = 10,
                                  v_weight: float = None,
                                  force_balance: bool = True,
                                  local_reg: float = None) -> Tuple[np.ndarray, np.ndarray]:
        """
        Compute the SW-Okada constrained interpolation system.

        Builds:
        - Design matrix a = block_diag(ah, av) for SW (horizontal) and spline (vertical)
        - Regularization matrix p = block_diag(P_h, P_z) with Okada annihilator constraints

        Parameters
        ----------
        grid : GridSystem
            Grid system with interpolation parameters
        stnlon, stnlat : np.ndarray
            Station coordinates
        strike, dip : float
            Fault plane parameters
        mask : np.ndarray
            Boolean mask for active grid points
        spline_tension : float
            Spline tension parameter
        h_weight, v_weight : float
            Weights for horizontal and vertical Okada constraints
        local_reg : float
            SW regularization offset [km], overriding the value derived from the site
            spacing. For a site set that contains pseudo-sites: they are not data and
            must not reset the interpolation length scale -- see
            sw_okada._compute_grid_prediction_kernels.

        Returns
        -------
        Tuple[np.ndarray, np.ndarray]
            Design matrix (a) and regularization matrix (p)
        """
        from scipy.linalg import block_diag

        sind = lambda x: np.sin(np.deg2rad(x))
        cosd = lambda x: np.cos(np.deg2rad(x))

        N = len(stnlon)

        # Project stations relative to the earthquake EPICENTER, not the stacker grid origin.
        # The Okada function positions the fault at (X=0, Y=0), so station coordinates must
        # be relative to the epicenter. Using grid.origin (mean of all stacker stations,
        # potentially hundreds of km away) shifts all stations far from the fault and
        # makes the Okada response matrix near-zero.
        x, y = azimuthal_equidistant(
            np.array(self.event.lon), np.array(self.event.lat), stnlon, stnlat
        )

        # Compute local SW regularization offset from event-specific stations only.
        # Matches MATLAB: reg = max(8, median_nearest_neighbour * 0.5)
        # grid.offset is computed from all stacker stations and would be far too large here.
        # When N < 2 (leave-one-out with only 1 remaining station), the nearest-neighbour
        # distance is undefined (diagonal = inf after fill) and median([inf]) = inf, which
        # propagates as NaN through get_qpw.  Fall back to the minimum safe offset.
        #
        # A caller that augments the site set with pseudo-sites must supply the value it
        # would have had on the real sites alone: the offset is the length scale over
        # which the SW Green's function smooths, so deriving it from a set padded with
        # closely spaced pseudo-sites rewrites the field everywhere, not just near them.
        # Measured on the Ecuador stack, 32 boundary pseudo-sites took it from 78-114 km
        # to 12-40 km and the fields stopped reproducing their own stations (usc000f4ij
        # 0.51 -> 15.43 mm), which read as an effect of the pseudo-sites' weight and was
        # not: it was identical at every weight from 0.25 to 16.
        if local_reg is not None:
            local_reg = float(local_reg)
        elif N >= 2:
            r_ev, _, _ = get_radius(np.column_stack([x, y]), np.column_stack([x, y]))
            np.fill_diagonal(r_ev, np.inf)
            local_reg = max(8.0, float(np.median(r_ev.min(axis=1))) * 0.5)
        else:
            local_reg = 8.0

        q, p, w = get_qpw(np.column_stack([x, y]), np.column_stack([x, y]), local_reg, grid.poisson_ratio)
        ah = np.block([[q, w], [w, p]])

        # Compute spline design matrix for vertical
        _, av = grid._compute_spline_responses(
            np.array([x, y]),
            grid.interpolation_grid[0][mask],
            grid.interpolation_grid[1][mask],
            spline_tension
        )

        # Joint design matrix
        a = block_diag(ah, av)

        # Transform stations to fault coordinate system
        R = np.array([[ cosd(90 - strike), sind(90 - strike)],
                      [-sind(90 - strike), cosd(90 - strike)]])
        T = R @ np.array([x, y])
        tx, ty = T[0, :], T[1, :]

        # Build patch grids sized for the current N so D_ok is always tall
        # (2*N rows, ~N cols).  Using self.patches_h, which is sized for the
        # full coseismic station count, would make D_ok fat when N_other <
        # N_coseismic/2, collapsing Pok to zero and killing the Okada weight.
        local_patches_h = self._build_patch_grid(max(1, int(np.floor(N / 2))), verbose=False)
        local_patches_v = self._build_patch_grid(max(1, int(np.floor(N / 4))), verbose=False)

        # Compute Okada response matrices using local patch grids
        D_ok = self._compute_okada_horizontal(tx, ty, dip, grid.poisson_ratio, patches=local_patches_h)
        D_oz = self._compute_okada_vertical(tx, ty, dip, grid.poisson_ratio, patches=local_patches_v)

        # Rotate horizontal responses back to geographic coordinates
        D_ok = self._rotate_okada_horizontal(D_ok, R, N)

        # Normalize columns
        norms_ok = np.linalg.norm(D_ok, axis=0)
        norms_oz = np.linalg.norm(D_oz, axis=0)
        # Avoid division by zero
        norms_ok[norms_ok == 0] = 1
        norms_oz[norms_oz == 0] = 1
        D_ok = D_ok / norms_ok
        D_oz = D_oz / norms_oz

        # Compute annihilator matrices (use pinv for rank-deficient cases)
        Pok = np.eye(2 * N) - D_ok @ np.linalg.pinv(D_ok)
        Poz = np.eye(N) - D_oz @ np.linalg.pinv(D_oz)

        # Auto-scale weights so that h/v_weight=1 gives an Okada regularization
        # term equal in Frobenius norm to the corresponding data term.  This makes
        # both weights interpretable as dimensionless relative strengths regardless
        # of station count, fault size, or Green's function scale.  Without this,
        # h_weight and v_weight are raw multipliers whose effect depends entirely on
        # the accident of matrix norms, making tuning unpredictable.
        term_ah  = np.linalg.norm(ah.T @ ah,       'fro')
        term_Pok = np.linalg.norm(ah.T @ Pok @ ah, 'fro')
        term_av  = np.linalg.norm(av.T @ av,        'fro')
        term_Poz = np.linalg.norm(av.T @ Poz @ av,  'fro')

        h_weight_eff = h_weight                          * term_ah / max(term_Pok, 1e-10)
        v_weight_eff = (5.0 if v_weight is None else v_weight) * term_av / max(term_Poz, 1e-10)

        # Force balance constraint: sum of alphas = 0 (field decays at infinity)
        C_z = np.ones((1, N))
        mu_z = 1e4 * term_av / N

        # The horizontal counterpart of C_z, and for the same reason. The SW parameters
        # are body forces [fx (N); fy (N)] (ah = [[q, w], [w, p]] maps them to [ux; uy]),
        # and get_qpw's Green's functions carry a (3-nu)ln(r) term -- so in the far field
        # sum_i (3-nu) ln(r_i) f_i tends to (3-nu) ln(r) sum_i f_i, i.e. a non-zero NET
        # force gives a field that GROWS logarithmically without bound instead of
        # decaying. Zeroing it leaves the dipole, which decays.
        #
        # This is not something the Okada annihilator can do in its place: Pok penalizes
        # the field's departure from an Okada shape AT THE STATIONS (P_h is ah.T Pok ah,
        # with ah evaluated at station coordinates), so it says nothing about behaviour
        # away from them. Measured on the Ecuador stack, the slope of log|Vh| against
        # log(distance) saturated at -0.17 for every h_weight from 2 to 100, against the
        # ~-2 an elastic far field should show.
        #
        # Only where the station count can afford it. The two constraint rows cost 2 of
        # the 2N horizontal parameters, i.e. a fraction 1/N of the model: negligible for a
        # well-observed postseismic field (N = 29 for Pedernales) and crippling for a
        # coseismic one with a handful of stations. Applied at every N >= 2 it left the
        # coseismic fields unable to reproduce their own stations -- the median field
        # value at a constraining station missed that station's own fitted offset by 80%
        # of the offset, against 11% without it, which is visible on the map as station
        # vectors disagreeing with the field they sit in. At N >= _FORCE_BALANCE_MIN_SITES
        # the coseismic fields recover (back to 11%) and the postseismic decay slope is
        # kept (-0.50 against -0.51).
        # force_balance=False when this field's amplitudes carry no spatial structure for
        # the condition to shape -- fewer than two stations whose own record spans the
        # onset, so the level is a network-wide constant set by at most one of them (see
        # SWOkada.has_spatial_information). A constant has maximal net body force, so the
        # condition cannot represent it and distorts it instead: on the Ecuador stack
        # usp0008ssb came out as a lobed pattern missing its own stations by up to 36.8 mm
        # on ~20 mm amplitudes, which is the map showing station vectors that disagree
        # with the field they sit in. Without it the field is the uniform value its
        # stations actually carry, which is the honest answer for an amplitude nothing
        # determined. The far field it exists to tame is never evaluated now in any case:
        # GridSystem.validity_surface masks everything outside the station hull.
        if force_balance and N >= _FORCE_BALANCE_MIN_SITES:
            C_h = np.zeros((2, 2 * N))
            C_h[0, :N] = 1.0
            C_h[1, N:] = 1.0
            mu_h = 1e4 * term_ah / (2 * N)
            force_balance_h = mu_h * C_h.T @ C_h
        else:
            force_balance_h = 0.0

        # Same argument for the vertical, which otherwise applies at every N: an
        # unobservable vertical level is as much a constant as an unobservable horizontal
        # one.
        force_balance_v = mu_z * C_z.T @ C_z if force_balance else 0.0

        # Build regularization matrices
        P_h = h_weight_eff * ah.T @ Pok @ ah + force_balance_h
        P_z = v_weight_eff * av.T @ Poz @ av + force_balance_v

        return a, block_diag(P_h, P_z)

    def _compute_okada_horizontal(self, tx: np.ndarray, ty: np.ndarray,
                                   dip: float, poisson_ratio: float,
                                   patches: 'PatchGrid' = None) -> np.ndarray:
        """
        Compute Okada horizontal displacement matrix using horizontal patch grid.

        Parameters
        ----------
        tx, ty : np.ndarray
            Station coordinates in fault system
        dip : float
            Fault dip angle
        poisson_ratio : float
            Poisson ratio (alpha = mu/(lambda+mu)) passed to the Okada kernel

        Returns
        -------
        np.ndarray
            Displacement matrix (2*N, 2*n_patches_h) in fault coordinates
        """
        from geode.pyOkada import okada

        sind = lambda x: np.sin(np.deg2rad(x))
        cosd = lambda x: np.cos(np.deg2rad(x))

        N = len(tx)
        if patches is None:
            patches = self.patches_h
        n_patches = patches.n_patches

        # D_ok: (2*N, 2*n_patches) - [ux; uy] for each slip component
        D_ok = np.zeros((2 * N, 2 * n_patches))

        # Okada depth is the reference depth of the coordinate system (event depth),
        # not the depth of each patch. L1,L2,W1,W2 define patch geometry relative to this.
        depth = self.event.depth

        for i, (dd, stk) in enumerate(zip(patches.grid_dd, patches.grid_ss)):
            L1 = stk - patches.radius_L
            L2 = stk + patches.radius_L
            W1 = dd  - patches.radius_W
            W2 = dd  + patches.radius_W

            # Strike-slip component
            ux, uy, _ = okada(poisson_ratio, tx, ty, depth,
                              L1, L2, W1, W2, sind(dip), cosd(dip), 1, 0, 0)
            D_ok[:N, 2*i + 1] = np.atleast_1d(ux)
            D_ok[N:, 2*i + 1] = np.atleast_1d(uy)

            # Dip-slip component
            ux, uy, _ = okada(poisson_ratio, tx, ty, depth,
                              L1, L2, W1, W2, sind(dip), cosd(dip), 0, 1, 0)
            D_ok[:N, 2*i] = np.atleast_1d(ux)
            D_ok[N:, 2*i] = np.atleast_1d(uy)

        return D_ok

    def _compute_okada_vertical(self, tx: np.ndarray, ty: np.ndarray,
                                 dip: float, poisson_ratio: float,
                                 patches: 'PatchGrid' = None) -> np.ndarray:
        """
        Compute Okada vertical displacement matrix using vertical patch grid.

        Parameters
        ----------
        tx, ty : np.ndarray
            Station coordinates in fault system
        dip : float
            Fault dip angle
        poisson_ratio : float
            Poisson ratio (alpha = mu/(lambda+mu)) passed to the Okada kernel

        Returns
        -------
        np.ndarray
            Displacement matrix (N, 2*n_patches_v)
        """
        from geode.pyOkada import okada

        sind = lambda x: np.sin(np.deg2rad(x))
        cosd = lambda x: np.cos(np.deg2rad(x))

        N = len(tx)
        if patches is None:
            patches = self.patches_v
        n_patches = patches.n_patches

        # D_oz: (N, 2*n_patches)
        D_oz = np.zeros((N, 2 * n_patches))

        # Okada depth is the reference depth of the coordinate system (event depth),
        # not the depth of each patch. L1,L2,W1,W2 define patch geometry relative to this.
        depth = self.event.depth

        for i, (dd, stk) in enumerate(zip(patches.grid_dd, patches.grid_ss)):
            L1 = stk - patches.radius_L
            L2 = stk + patches.radius_L
            W1 = dd  - patches.radius_W
            W2 = dd  + patches.radius_W

            # Strike-slip component
            _, _, uz = okada(poisson_ratio, tx, ty, depth,
                             L1, L2, W1, W2, sind(dip), cosd(dip), 1, 0, 0)
            D_oz[:, 2*i + 1] = np.atleast_1d(uz)

            # Dip-slip component
            _, _, uz = okada(poisson_ratio, tx, ty, depth,
                             L1, L2, W1, W2, sind(dip), cosd(dip), 0, 1, 0)
            D_oz[:, 2*i] = np.atleast_1d(uz)

        return D_oz

    def _rotate_okada_horizontal(self, D_ok: np.ndarray, R: np.ndarray,
                                  N: int) -> np.ndarray:
        """
        Rotate Okada horizontal displacements from fault to geographic coordinates.

        Parameters
        ----------
        D_ok : np.ndarray
            Displacement matrix in fault coordinates (2*N, 2*n_patches)
        R : np.ndarray
            Rotation matrix (fault -> geographic)
        N : int
            Number of stations

        Returns
        -------
        np.ndarray
            Displacement matrix in geographic coordinates
        """
        n_cols = D_ok.shape[1]
        D_rotated = np.zeros_like(D_ok)

        for col in range(n_cols):
            ux = D_ok[:N, col]
            uy = D_ok[N:, col]
            rotated = R.T @ np.vstack([ux, uy])
            D_rotated[:N, col] = rotated[0, :]
            D_rotated[N:, col] = rotated[1, :]

        return D_rotated

    def get_strike_dip(self) -> Tuple[float, float]:
        """Get strike and dip of selected fault plane."""
        if self.plane is None:
            raise ValueError("Fault plane not yet determined")
        return self.event.strike[self.plane], self.event.dip[self.plane]
