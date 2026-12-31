"""
Fault geometry and Okada dislocation model for coseismic constraints.
"""

from dataclasses import dataclass
from typing import List, Tuple, TYPE_CHECKING
import logging

import numpy as np
from tqdm import tqdm

logger = logging.getLogger(__name__)

from . import finite_fault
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
    radius_W: float           # half-size along down-dip direction [km]
    radius_L: float           # half-size along strike direction [km]
    n_patches: int            # number of patches


# Shallowest depth [km] a fault's up-dip edge may reach (reference_depth). Okada's
# half-space solution needs the whole dislocation below the free surface.
_MIN_TOP_DEPTH = 1.0

# Floor [m] added in quadrature to each station's own-data sigma when weighting the plane
# fit, so that the stations with the smallest formal sigmas (1-2 mm) do not decide the
# choice alone against a model whose own error is far larger. The value the 2026-11-29
# Okada study used.
_PLANE_SIGMA_FLOOR = 0.001

# The slip model determine_plane fits on each plane: strike- and dip-slip on an
# along-strike x down-dip patch grid, with Laplacian smoothing at this strength relative
# to the data (the 2026-11-29 Okada study's dislocation model). A coarse unsmoothed grid
# cannot follow tapered slip and then fits the wrong plane better: on synthetic offsets
# from a cosine-tapered 4x4 slip on either plane of a Pedernales-like event, 14 stations,
# the 2x2 unsmoothed fit the previous criterion amounted to picked the generating plane in
# 60-80% of cases; this model in 24 of 24, at 20 and 40 km depth, stations within 130 and
# 330 km, and at smoothing 1 or 10.
_PLANE_PATCHES = (10, 5)
_PLANE_SMOOTHING = 10.0


def _slip_laplacian(n_strike: int, n_dip: int) -> np.ndarray:
    """Second-difference operator over an n_strike x n_dip patch grid (strike fastest, as
    FaultGeometry._patch_grid orders it), applied to the dip- and strike-slip of each
    patch separately: (2P, 2P), P = n_strike * n_dip. Rows sum to zero, so uniform slip
    is not penalised."""
    n = n_strike * n_dip
    lap = np.zeros((n, n))
    for j in range(n_dip):
        for i in range(n_strike):
            p = j * n_strike + i
            neighbours = [(a, b) for a, b in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1))
                          if 0 <= a < n_strike and 0 <= b < n_dip]
            lap[p, p] = -len(neighbours)
            for a, b in neighbours:
                lap[p, b * n_strike + a] = 1.0
    return np.kron(lap, np.eye(2))


class FaultGeometry:
    """
    Manages fault geometry and Okada dislocation model computations.

    Handles:
    - Fault dimension estimation from magnitude (Wells & Coppersmith)
    - Patch grid computation with separate discretizations for horizontal/vertical
    - Fault plane determination (nodal plane selection)
    - Okada response matrix computation
    """

    def __init__(self, event: Earthquake, stations: List['Station'], relaxation: float,
                 grid: 'GridSystem', usgs: bool = True):
        """
        Initialize fault geometry from earthquake and station list.

        The fault plane comes from the event's USGS finite-fault model when ComCat has one
        (constraints/finite_fault.py, `usgs`), otherwise from the stations' coseismic
        offsets (determine_plane), otherwise plane 0. plane_source records which.

        Parameters
        ----------
        event : Earthquake
            Earthquake with magnitude, location, and focal mechanism
        stations : List[Station]
            Stations with coseismic observations
        usgs : bool
            Look the plane up in the USGS finite-fault model first
        """
        self.event = event

        # Fault dimensions from Wells & Coppersmith (1994), inflated for safety
        self.along_strike = 10. ** (-3.22 + 0.69 * event.magnitude) * 1.2  # [km] (inflate 20%)
        self.down_dip = 10. ** (-1.01 + 0.32 * event.magnitude) * 1.6      # [km] (inflate 60%)

        # Separate patch grids for horizontal and vertical
        # Horizontal has 2*N observations, vertical has N observations
        self.patches_h: PatchGrid = None
        self.patches_v: PatchGrid = None

        # The stations the plane is chosen from: a coseismic offset that their own data
        # determine (Station.determines, set by the catalogue's role assignment). A station
        # with a gap across the onset has no own estimate of its offset; its fitted value
        # can be metres, and those values used to decide the plane.
        stations = [stn for stn in stations if stn.get_coseismic_column(event.id) is not None]
        self.station_list = [stn for stn in stations if stn.determines(event)]

        model = None
        if usgs and np.all(np.isfinite(np.asarray(event.strike, dtype=float))) \
                and np.all(np.isfinite(np.asarray(event.dip, dtype=float))):
            model = finite_fault.model_plane(event.id)

        if model is not None:
            # The finite-fault inversion has chosen the plane; the catalogue's values for
            # it stay in use.
            self.plane, angle = finite_fault.matching_plane(event.strike, event.dip, model)
            self.plane_source = 'usgs'
            self._compute_patch_grids(max(1, len(self.station_list)))
            self.station_list = [stationID(stn) for stn in self.station_list]
            message = (f'      plane {self.plane} from the USGS finite-fault model: '
                       f'strike={self.event.strike[self.plane]:.1f} '
                       f'dip={self.event.dip[self.plane]:.1f}  (model {model[0]:.0f}/'
                       f'{model[1]:.0f}, {angle:.0f} deg from it)')
            # Two nodal planes are 90 deg apart; a model this far from the nearer one does
            # not clearly pick either.
            tqdm.write(print_yellow(message) if angle > 30 else message)
        elif len(self.station_list) < 2:
            # Two planes cannot be told apart by fewer than two stations: default to
            # plane 0 (plane_was_fit reports it).
            n_jump = len(stations)
            tqdm.write(print_yellow(
                f'   ! {len(self.station_list)} of {n_jump} station(s) with a jump for '
                f'{self.event.id} determine their coseismic offset; cannot determine '
                f'plane, defaulting to plane 0'))
            self.plane = 0
            self.plane_source = 'default'
            self._compute_patch_grids(max(1, len(self.station_list)))
            self.station_list = [stationID(stn) for stn in self.station_list]
        else:
            self.plane = None
            self.plane_source = 'fit'
            self._compute_patch_grids(len(self.station_list))
            self.determine_plane(self.station_list, grid)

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
        Build a fault patch grid with a regular square layout.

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
            Patch grid in fault coordinates (along strike, up-dip offset from the
            reference point)
        """
        # Square patch layout: ps patches per side (matches MATLAB)
        ps = max(1, int(np.floor(np.sqrt(n_patches))))
        patches = self._patch_grid(ps, ps)

        if verbose:
            logger.info(f'Rectangular patch grid: {ps}×{ps} = {patches.n_patches} patches '
                        f'(ΔL={2*patches.radius_L:.1f} km, ΔW={2*patches.radius_W:.1f} km)')
        return patches

    def _patch_grid(self, n_strike: int, n_dip: int) -> PatchGrid:
        """The fault tiled by n_strike x n_dip equal rectangles, strike varying fastest.
        Patch depths are not stored: the Okada calls place the whole grid relative to
        reference_depth(dip), which is where the surface clearance is enforced."""
        L1 = -self.along_strike / 2;  L2 = -L1   # along-strike
        W1 = -self.down_dip / 2;      W2 = -W1   # down-dip

        L_edges = np.linspace(L1, L2, n_strike + 1)
        W_edges = np.linspace(W1, W2, n_dip + 1)

        # Patch centres: stride over strike first, then dip
        stk_centers = (L_edges[:-1] + L_edges[1:]) / 2
        dd_centers = (W_edges[:-1] + W_edges[1:]) / 2
        grid_ss, grid_dd = np.meshgrid(stk_centers, dd_centers)

        return PatchGrid(
            grid_dd=grid_dd.ravel(),
            grid_ss=grid_ss.ravel(),
            radius_W=(W2 - W1) / (2 * n_dip),
            radius_L=(L2 - L1) / (2 * n_strike),
            n_patches=n_strike * n_dip
        )

    def reference_depth(self, dip: float) -> float:
        """
        Depth [km] of the Okada reference point -- the fault centre -- for a plane of
        this dip.

        The fault is centred on the hypocentre and reaches down_dip / 2 up-dip of it
        (Okada's W axis points up-dip), so its top edge is at
        depth - down_dip / 2 * sin(dip). For a steep plane of a shallow event that is
        above ground, where Okada 1985 does not apply: Pedernales' 75-degree plane put it
        at -3.1 km, usp000d8gx's at -0.2 km. The fault is then lowered, keeping its size,
        until its top edge is at _MIN_TOP_DEPTH.
        """
        top = self.event.depth - self.down_dip / 2 * np.sin(np.deg2rad(dip))
        return float(self.event.depth + max(0.0, _MIN_TOP_DEPTH - top))

    def determine_plane(self, stations: List['Station'], grid: 'GridSystem') -> int:
        """
        Choose the nodal plane whose dislocation model fits the stations' coseismic
        offsets better, and store it in self.plane.

        For each plane, strike- and dip-slip on a _PLANE_PATCHES grid over the fault, with
        Laplacian smoothing (_PLANE_SMOOTHING, scaled to the data term), is fit by
        weighted least squares to the East and North offsets, each weighted by
        1 / (sigma^2 + _PLANE_SIGMA_FLOOR^2) with sigma the station's own-data sigma
        (constraints/roles.own_sigmas). The plane with the smaller weighted rms residual
        wins.

        Three changes from the 2026-11-29 Okada study: only stations whose own data
        determine the offset (the caller filters; the others carried metre-level values
        that decided the choice), weights from the own-data sigma instead of none, and
        fault depths from reference_depth, so neither plane reaches above ground. The
        previous criterion -- an SW-Okada solve whose horizontal residual was the part of
        the offsets outside the span of a coarse unsmoothed patch grid, the SW part
        cancelling -- also fit the wrong plane better whenever the slip was not uniform
        (see _PLANE_PATCHES).

        Far from the fault both planes give the same double-couple displacement, so the
        choice rests on finite-fault effects, which mostly stations near the rupture see.
        Where there are none, the two misfits come out close and the choice is weak; the
        console line reports both.

        Parameters
        ----------
        stations : List[Station]
            Stations with a determined coseismic offset for this event (at least two)
        grid : GridSystem
            For the Poisson ratio

        Returns
        -------
        int
            The selected plane, 0 or 1
        """
        from .roles import own_sigmas

        N = len(stations)
        sites_nam = [stationID(stn) for stn in stations]
        jumps = [stn.etm.jump_manager.get_geophysical_jump(self.event.id) for stn in stations]

        # The station's own estimates (ETM params are N, E, U) and own-data sigmas (E, N, U)
        obs = np.concatenate([[j.p.params[1][0] for j in jumps],
                              [j.p.params[0][0] for j in jumps]])
        sig = np.array([own_sigmas(stn)[:2, j.get_jump_col()] for stn, j in zip(stations, jumps)])
        sw = 1.0 / np.sqrt(np.concatenate([sig[:, 0], sig[:, 1]]) ** 2 + _PLANE_SIGMA_FLOOR ** 2)

        x, y = azimuthal_equidistant(np.array(self.event.lon), np.array(self.event.lat),
                                     np.array([stn.lon for stn in stations]),
                                     np.array([stn.lat for stn in stations]))
        patches = self._patch_grid(*_PLANE_PATCHES)
        smoothing = _slip_laplacian(*_PLANE_PATCHES)
        smoothing = smoothing.T @ smoothing

        misfit, model = [], []
        for k in range(2):
            strike, dip = self.event.strike[k], self.event.dip[k]
            R = np.array([[np.cos(np.deg2rad(90 - strike)), np.sin(np.deg2rad(90 - strike))],
                          [-np.sin(np.deg2rad(90 - strike)), np.cos(np.deg2rad(90 - strike))]])
            tx, ty = R @ np.array([x, y])
            d_ok = self._rotate_okada_horizontal(
                self._compute_okada_horizontal(tx, ty, dip, grid.poisson_ratio, patches=patches), R, N)
            g = d_ok * sw[:, None]
            n_mat = g.T @ g
            scale = np.trace(n_mat) / np.trace(smoothing)
            # The smoothing leaves uniform slip free; the tiny ridge only keeps the solve
            # defined when the stations do not determine it either.
            n_mat = n_mat + scale * (_PLANE_SMOOTHING * smoothing + 1e-9 * np.eye(len(n_mat)))
            slip = np.linalg.solve(n_mat, g.T @ (obs * sw))
            model.append(d_ok @ slip)
            misfit.append(float(np.sqrt(np.mean(((obs - model[k]) * sw) ** 2))))

        logger.info(f'  {"Station":<12} | {"Observed E, N [mm]":^17} | {"sigma":>6} '
                    f'| {"Plane 0 residual":^17} | {"Plane 1 residual":^17}')
        for i in range(N):
            res = [f'{(obs[i] - m[i]) * 1000:8.1f} {(obs[N + i] - m[N + i]) * 1000:8.1f}' for m in model]
            logger.info(f'  {sites_nam[i]:<12} | {obs[i] * 1000:8.1f} {obs[N + i] * 1000:8.1f} '
                        f'| {max(sig[i]) * 1000:6.1f} | {res[0]} | {res[1]}')

        self.plane = int(np.argmin(misfit))
        self.station_list = sites_nam

        tqdm.write(f'      plane {self.plane} selected: '
                   f'strike={self.event.strike[self.plane]:.1f} '
                   f'dip={self.event.dip[self.plane]:.1f}  '
                   f'(weighted horizontal misfit {misfit[0]:.2f} vs {misfit[1]:.2f}, '
                   f'{N} stations)')

        return self.plane

    def _compute_sw_okada_system(self, grid: 'GridSystem',
                                  stnlon: np.ndarray, stnlat: np.ndarray,
                                  strike: float, dip: float,
                                  mask: np.ndarray, spline_tension: float,
                                  h_weight: float = 10,
                                  v_weight: float = None,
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
            spacing. SWOkada computes it once on the stations and passes it to every
            system it builds for a field, so the compensating source -- which is not a
            site with data -- cannot change the interpolation length scale.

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

        # The far-field force balance is not a penalty here: SWOkada imposes it with a
        # compensating source, which pays for the constraint rows (ADR-0009).

        # Build regularization matrices
        P_h = h_weight_eff * ah.T @ Pok @ ah
        P_z = v_weight_eff * av.T @ Poz @ av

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

        # The reference depth of the fault coordinate system; L1, L2, W1, W2 place each
        # patch relative to it. Lowered where the fault would breach the surface.
        depth = self.reference_depth(dip)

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

        # The reference depth of the fault coordinate system; L1, L2, W1, W2 place each
        # patch relative to it. Lowered where the fault would breach the surface.
        depth = self.reference_depth(dip)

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

    @property
    def plane_was_fit(self) -> bool:
        """Whether determine_plane chose `plane` from the stations' offsets, as opposed to
        the USGS finite-fault model or the plane-0 default (plane_source)."""
        return self.plane_source == 'fit'

    def get_strike_dip(self) -> Tuple[float, float]:
        """Get strike and dip of selected fault plane."""
        if self.plane is None:
            raise ValueError("Fault plane not yet determined")
        return self.event.strike[self.plane], self.event.dip[self.plane]
