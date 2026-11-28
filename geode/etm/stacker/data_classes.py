"""
ETM Stacker data classes.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Union, TYPE_CHECKING
import numpy as np

from ..core.type_declarations import JumpType
from ..core.data_classes import BaseDataClass, Earthquake, AdjustmentResults
from ..core.etm_config import EtmConfig
from ..etm_functions.polynomial import PolynomialFunction
from ..etm_functions.jumps import JumpFunction
from ...pyDate import Date

if TYPE_CHECKING:
    from ..core.etm_engine import EtmEngine
    from .grid_system import GridSystem
    from .types import ConstraintType
    from .constraints.interseismic import InterseismicConstraint
    from .constraints.coseismic import CoseismicConstraint
    from .constraints.postseismic import PostseismicConstraint

@dataclass
class EtmStackerConfig(BaseDataClass):
    """Configuration for ETM Stacker."""
    max_condition_number: float = 15
    earthquake_magnitude_limit: float = 8.0
    post_seismic_back_lim: Union[float, Date] = field(default_factory=lambda: Date(year=1990, doy=1))
    # Pushed down to ModelingParameters.postseismic_min_separability on every station
    # this stacker builds (etm_builder.apply_config, build_etm's step 1, and
    # build_free_fit), overriding that field's own default -- see it for what the filter
    # measures and why a standalone fit wants it on.
    #
    # Off here, deliberately. A stacker exists to resolve what one station cannot, so
    # the trade that justifies the filter for a standalone fit runs the other way: the
    # column is unresolvable from this station's data alone, but the shared postseismic
    # field can supply its amplitude from the stations that do have early post-event
    # data. Dropping it forfeits that -- the gradient of a flat log(1 + dt/tau) column
    # moves into the velocity and reads as an interseismic rate it is not, and the
    # station loses the postseismic parameter that was its membership of every
    # postseismic constraint, so nothing can tell it otherwise. On the Ecuador stack at
    # 0.01 that left 13 of the 17 interseismic-field-defining stations carrying a
    # transient they were then used to define the field with.
    postseismic_min_separability: float = 0.
    # Stop estimating an event's postseismic decay when no station in the network can
    # resolve one -- fewer than roles.MIN_SOURCES stations whose own record determines
    # the amplitude under postseismic_role_selection, or fewer than two 'constraining'
    # stations by constraints.postseismic.classify_station's observation-date rule
    # without it. See earthquake_catalog.drop_unconstrainable_postseismic.
    #
    # The alternative is not neutral: those columns stay in every station's fit, nearly
    # collinear with velocity, tied to zero only to within their own sigma, and read by
    # constraints/separability.py as known values, so carrying more unresolvable events
    # makes a station's velocity look better separated than it is.
    #
    # This governs events no station can resolve. It has nothing to say about a station
    # that cannot resolve an event its neighbours can: that station keeps its column and
    # borrows the amplitude, which is the point of role selection.
    drop_unconstrainable_postseismic: bool = True
    # Decide which stations source each event's postseismic field from whether their own
    # record determines the decay amplitude (constraints/roles.py), rather than from
    # whether they caught the onset within five days and ran two more years
    # (constraints.postseismic.classify_station's observation-date rule). The two answer
    # different questions: the date rule tests whether the coseismic STEP can be told
    # apart from the decay, which is not the same as whether the AMPLITUDE is estimable,
    # and a station that came online a year after a great earthquake fails it while still
    # carrying ample curvature.
    #
    # Both rules only pick the interpolation basis -- which stations' parameters DEFINE
    # each field. Every admitted station is tied to the field either way, so a station
    # whose own data cannot determine its decay amplitude has that amplitude anchored by
    # its neighbours in both cases. That is the least-squares solve resolving a column
    # its own normal-equation block cannot invert, not a mode anything selects.
    #
    # The substantive change is to the network-wide drop, which stops being "did anyone
    # catch the onset" and becomes "can anyone estimate the amplitude" -- see
    # earthquake_catalog.assign_postseismic_roles.
    postseismic_role_selection: bool = True
    # Separability cutoff used by that selection: above it the station's own record
    # determines the amplitude. An event with fewer than roles.MIN_SOURCES stations above
    # the cutoff has no resolving station anywhere, so nothing anchors its amplitude and
    # its decay is dropped network-wide.
    #
    # 0.01 matches ModelingParameters.postseismic_min_separability, which applies the
    # identical measure to the same question for a standalone fit, so the two cutoffs
    # mean the same thing and cannot drift apart unnoticed. 0 is a valid setting and does
    # not disable anything (use postseismic_role_selection for that): it means every
    # admitted station with post-event data joins the interpolation basis.
    #
    # Measured on the Ecuador stack, tightening a flat-column station's tie from the 3 mm
    # field tolerance to 0.01 mm changed sqrt(variance of unit weight), the far-field
    # decay, the field-to-station misfit and the worst WRMS increment by nothing at all
    # across a 300x range -- the existing tie is already the only thing determining that
    # parameter, so there is nothing for a tighter one to overcome.
    postseismic_role_tolerance: float = 0.01
    # Which stations may DEFINE the interseismic field, replacing
    # etm_builder.create_station's "does it have clean pre-event data" rule -- see
    # constraints/separability.py for why that proxy fails in both directions. This is
    # the largest factor by which a station's velocity uncertainty may be inflated by
    # not knowing its own postseismic decay amplitudes, measured on the system with the
    # co/postseismic ties already applied. 1 would demand the velocity be determined as
    # though the decays were known exactly; the default allows the entanglement to cost
    # up to a factor of two in velocity precision. 0 disables the test and restores the
    # pre-event-data rule, which is the default for now: measured on the Ecuador stack
    # with every postseismic term present, R has no natural threshold (1 station at
    # R<=2, 2 at R<=3, 15 at R<=5, 28 at R<=10 -- a smooth distribution with no gap),
    # and it ranks the stations whose decays the postseismic field PINS above the ones
    # with genuine pre-event data that help define it (col.psto 4.26, ecu.coec 15.93
    # against a 2023 cohort at 3.0-4.5). Both are consequences of R being a posterior
    # quantity: it credits a tight external tie without asking whether that tie is
    # right. Off until that is resolved.
    interseismic_max_inflation: float = 0.0
    relaxation: np.ndarray = field(default_factory=lambda: np.array([0.05, 1.0]))
    earthquakes_cherry_picked: list = field(default_factory=list)
    station_weight_scale: float = 1.0
    interseismic_h_sigma: float = 0.0005
    interseismic_v_sigma: float = 0.001
    coseismic_h_sigma: float = 1
    coseismic_v_sigma: float = 1
    # 3 mm / 9 mm, matching PostseismicConstraint's class default. Calibrated rather
    # than chosen: sweeping h_sigma over 0.5-8 mm (v = 3h) on the Ecuador stack under
    # GLS, with unresolvable events already dropped, the ratio of the postseismic
    # constraint's own residual rms to the sigma that produced it rises monotonically
    # 0.39, 0.56, 0.74, 0.91, 1.10, 0.88, 1.12 and crosses 1 between 3 and 4 mm. Below
    # that the tie asserts more agreement between a station and the interpolated field
    # than the data supports and overrides stations instead of coupling them -- at the
    # old 1 mm, Pedernales came back with a 4.1 mm residual against a 1 mm tolerance.
    #
    # Self-consistent, not optimal: sqrt(variance of unit weight) sits at 1.372 across
    # that entire range and the per-station WRMS increments barely move, so whatever
    # limits this fit is not the postseismic sigma. Also note the sweep can only be read
    # this way once the zero-tied constraints are gone (see
    # drop_unconstrainable_postseismic) -- pinned to a value nothing contradicts, they
    # returned tiny residuals at every sigma and flattened the curve.
    postseismic_h_sigma: float = 0.003
    postseismic_v_sigma: float = 0.009
    vertical_method: str = 'spline2d'
    vertical_load_radius: float = 50  # in km
    tension: float = 0.10
    grid_spacing: float = 25  # in km
    min_span_completion: float = 75.0
    min_time_span: float = 2.5
    # Off by default: when False, sparse stations are detected and set aside
    # (self.sparse_stations) exactly as before, but never feed back into the shared
    # normal-equation system. When True, each sparse station gets a dedicated
    # NoiseCovarianceGLS free fit (Station.free_fit) and its cleaned data is folded
    # directly into the base normal equations -- see constraints/sparse.py.
    sparse_constraints_enabled: bool = False
    # Floor on the station count the validity test uses. The test itself is spatial, not
    # a count: constraints/sparse.station_validity_date asks from WHEN the model reaches
    # a given station's location, i.e. when that location falls inside the convex hull of
    # the active full stations (grid_system.validity_for_points). Raised to
    # grid_system.MODEL_MIN_STATIONS (3) when it is lower, because a hull needs three
    # points to enclose anything.
    #
    # The count on its own was the old test, and it was not a conservative version of the
    # spatial one -- it was unrelated. Measured on the Ecuador stack it put the validity
    # date at 2000.15 while no point on the grid is inside the hull before 2004.11, and
    # the per-location dates run from 2004.11 at the centre to 2023.00 at the edge. One
    # scalar is wrong in both directions at once.
    sparse_validity_min_stations: int = 2
    # Overrides the computed model-validity date (fyear) that constraints/sparse.py uses
    # to drop epochs predating the model's coverage -- for folding a sparse station's
    # data into the system and for windowing its diagnostic constrained-ETM plot. One
    # value for every station, so it also overrides the per-location variation described
    # above. None (default) computes it per station.
    sparse_validity_override: Union[float, None] = None
    # Experimental: a common-mode (rank-1, not-diagonal) trust ceiling added to every
    # sparse station's own observation covariance before whitening -- see
    # constraints/sparse._whiten_and_weight's docstring. 0.0 (default) leaves behavior
    # unchanged; this is here to test the idea empirically, not yet validated.
    sparse_common_mode_sigma: float = 0.0
    # Experimental: when True, a sparse station's contribution is collapsed to one point
    # estimate per field (via pseudo-inverse) and injected as a constraint capped at that
    # field's own h_sigma/v_sigma, instead of being folded into the base system at full
    # data strength -- see constraints/sparse._collapse_to_tempered_constraint. False
    # (default) keeps the original direct-injection behavior.
    sparse_constraint_mode: bool = False
    # On by default: tightens (never loosens) the mutual-constraint weight on a full
    # station's own velocity/postseismic-decay ties when that station's own
    # normal-equation diagonal implies far more confidence than its external tie, which
    # happens when velocity and a relaxation term are highly correlated in that
    # station's own fit (e.g. a postseismic event whose decay has mostly saturated by
    # the time most data arrives, making it look almost like a straight trend line) --
    # see constraints/adaptive_weight.py. A well-conditioned station's own diagonal
    # never triggers this, so it's a no-op for most stations.
    adaptive_constraint_weighting_enabled: bool = True
    # Caps the ratio between a flagged station's own diagonal and its external tie's
    # weight at this value (own_diag / tie_weight <= target_ratio). Smaller means the
    # external (spatially-interpolated) field is trusted more over that station's own
    # data; empirically the result is insensitive to this below ~1 (converges to the
    # field-only prediction) and degrades gradually, not sharply, above it -- see
    # constraints/adaptive_weight.py's module docstring for the reasoning. 5.0 was
    # validated against a severely entangled case (~0.88 correlation) without visibly
    # affecting well-conditioned stations.
    adaptive_constraint_target_ratio: float = 5.0
    # Off by default (slow -- see parallel_workers below): fit every full station's own
    # ETM (both the unconstrained Step 1 and the cherry-picked Step 2 build_etm does, so
    # the Step 3 obs_sigmas/noise_covariance_lag restoration stays unbiased -- see
    # etm_builder.build_etm) with NoiseCovarianceGLS instead of the default robust least
    # squares, and use the resulting colored-noise covariance (not a diagonal weight) in
    # that station's own contribution to the shared normal equations -- see
    # normal_equations._create_normal_equations. This complements, not replaces,
    # adaptive_constraint_weighting_enabled: GLS corrects an overconfident own-diagonal
    # (the actual cause), the adaptive weight corrects the remaining imbalance once that
    # diagonal is honest. Off by default because full-network GLS is considerably
    # slower than robust least squares; use parallel_workers to offset that cost.
    # On by default. Robust least squares weights every daily epoch as an independent
    # observation, which for a GNSS position series is simply false -- the noise is
    # flicker-dominated and strongly correlated in time -- and the consequence is not a
    # harmless constant factor. Measured against GLS on this network, velocity sigmas
    # are optimistic by 3-11x (matching the published range for flicker), and not
    # uniformly: North inflates 11x at ecu.laec and ecu.chec but 2.8x at col.psto, East
    # 8.6x at ecu.coec. Since the stacker forms every field by weighting stations
    # against each other, getting the ratios wrong is worse than getting the scale
    # wrong.
    #
    # The clearest symptom under robust least squares was that ecu.chec (967 days) had
    # the TIGHTEST velocity sigma in the network, better than igs.riop (7786 days) --
    # sigma falling as 1/sqrt(N) over correlated daily epochs, so a short dense record
    # outranks a two-decade one. GLS restores the physical ordering. That mis-weighting
    # is independent of, and additional to, any eligibility rule: it is how a cohort of
    # 2.6-year stations came to dominate a field built from 30-year records.
    #
    # Costs roughly 3 minutes for 68 stations across 8 workers (see -parallel_workers),
    # against well under a minute for robust least squares.
    gls_for_all_stations: bool = True
    # Number of worker processes used to build each station's own ETM (the unit of work
    # etm_builder.build_etm already does independently per station -- see its own module
    # docstring). 1 (default) runs serially, same as before this existed. Only affects
    # how stations are built, not the shared normal-equation solve itself, which stays
    # single-process. See stacker.add_stations_parallel.
    parallel_workers: int = 1
    # How strongly a coseismic or postseismic field's own leave-one-out interpolation
    # (constraints/sw_okada.py's SWOkada) is regularized toward the Okada
    # elastic-dislocation shape for that specific event's fault geometry, versus left
    # free to follow a pure data-driven spline. 1.0 (default, matching SWOkada's own
    # internal default) gives the Okada term equal Frobenius-norm weight to the data
    # term; ~0.01 is data-dominated, ~10 is strongly Okada-dominated (values above ~10
    # saturate -- see constraints/fault_geometry.py._compute_sw_okada_system's own
    # comment). Only constrains the field's spatial SHAPE/decay-with-distance, never
    # its overall amplitude (Pok is an annihilator of the Okada column space, so any
    # uniformly-scaled version of the Okada pattern costs nothing -- see that same
    # function).
    #
    # Coseismic and postseismic have separate knobs (below) because they don't need the
    # same treatment: a coseismic jump is a discontinuous step that the data alone
    # usually resolves well, including genuine station-to-station variation (e.g. local
    # site effects, non-uniform slip) that a strong Okada penalty would suppress. It
    # should stay close to data-dominated (default 1.0). Postseismic decay, in contrast,
    # is collinear with each station's own interseismic velocity within its own normal
    # equations, so the data alone can't reliably separate the two -- that's exactly
    # where the fault's spatially-consistent physical shape earns its keep, and why
    # postseismic is the one meant to be turned up.
    #
    # Both are applied automatically to every matching constraint as soon as it's built
    # (stacker.build_system and earthquake_catalog.add_earthquake), not something you
    # need the interactive okada_weights command for unless you want to change it again
    # mid-session. See stacker.update_okada_weights for the mechanism (also clears the
    # cached dislocation model so a changed value actually takes effect on the next
    # solve).
    #
    # All four default to 0, i.e. no Okada shape prior, measured rather than assumed on
    # the Ecuador stack -- see
    # knowledge/checkpoints/2026-11-26-okada-weight-assessment.md. Once co-located
    # stations stopped making the design matrix singular (da5ea21) and the horizontal
    # block gained its far-field force balance (077ddf2, gated in 7226121), the penalty
    # has nothing left to contribute: the fields are already smooth to under 1%
    # noise-equivalent without it, and on the three fields with enough stations to carry
    # the deformation signal it leaves the far-field decay unchanged (-0.75 -> -0.72,
    # -0.79 -> -0.80, -0.41 -> -0.32) while tripling the misfit between the field and the
    # stations it was built from. Where it does buy decay, it is on 3- to 9-station
    # fields that it then stops representing at all.
    #
    # One caveat on that measurement: rel, oos, sink and roughness all evaluate the field
    # at or near stations, so none of them sees the offshore field, which is exactly where
    # a dislocation prior would earn its keep. If that matters for a given network, 0.25
    # is the least damaging non-zero value.
    # Apply the legacy force-balance gates (_FORCE_BALANCE_MIN_SITES = 16 and
    # SWOkada.has_spatial_information) in the leave-one-out constraint path.
    #
    # Off by default. Both gates were calibrated when the condition was unaffordable --
    # it spent 3 degrees of freedom a square system did not have -- and existed to contain
    # the damage. seismic_net_force_compensator removes the reason they were needed, and
    # the field interpolation has never had a gate to apply, so leaving them on in the
    # constraint path means the rendered field and the station parameters rest on
    # different assumptions for the same event.
    #
    # What they change is the postseismic amplitude of events no station anchored, which
    # nothing observed and the data cannot referee (sqrt of the variance of unit weight is
    # 1.0121 either way). Median amplitude relative to no compensator, for events with
    # fewer than two anchors: 1.001 with the gates on, 0.591 without (usp0008ssb 23.95 ->
    # 10.00 mm). Off is the physically consistent answer -- a field that extends across
    # the network without decaying is not a possible elastic field -- and the velocity
    # that moves with it is a decomposition convention, not a measurement. On preserves
    # the older behaviour for comparison.
    seismic_force_balance_gated: bool = False
    # Carry whatever net body force an event's interpolation comes out with on one extra
    # source placed outside the drawn region, so the total is zero.
    #
    # The SW Green's functions carry a (3-nu)ln(r) term, so a non-zero net force makes
    # the field GROW logarithmically instead of decaying -- untied, these fields have a
    # far-field slope of +0.071 horizontal and +0.109 vertical, i.e. growing outward,
    # on 20 of 20 (fitted outside the mask; in-mask slopes understate it badly). The far-field force balance is the condition
    # that fixes it (sum fx = sum fy = sum fz = 0) and it was switched off in the
    # interpolation path because it fought the data, missing the stations by 77% of field
    # amplitude.
    #
    # It fought the data for a countable reason: the interpolation is exactly square (3N
    # body forces against 3N station displacements), so 3 balance rows leave it
    # overdetermined by 3. One extra source returns exactly those 3 degrees of freedom.
    # The system is square again and satisfies both -- measured on the Ecuador stack,
    # station misfit 0.00% at machine precision with |sum f| at 1e-16, and the far-field
    # slope negative on every field: +0.071 -> -0.609 horizontal, +0.109 -> -0.696
    # vertical. Free, so there is no weight to set.
    #
    # The vertical rides on the same row and the same argument: with tension the spline
    # Green's function is K_0(u) + log(u), which grows like log(r) exactly as the SW one
    # does, so sum fz = 0 is necessary and sufficient there too (only the zero-tension
    # r^2 log r case would also need the first moments).
    #
    # Applies to BOTH paths that build an SW-Okada system:
    #
    #   - the field interpolation (_compute_grid_prediction_kernels), where there is no
    #     gate to respect and the balance is simply on;
    #   - the leave-one-out constraint coefficients (_compute_interpolation_coefficients),
    #     where it pays for the conditions already being applied and adds none, leaving
    #     _FORCE_BALANCE_MIN_SITES and has_spatial_information exactly as they were.
    #
    # In the constraint path it moves the solution, so it was measured by re-solving:
    # every postseismic tie (sigma 3/9 mm, the ones that drive the solve) is better or
    # unchanged, 0 of 20 worse and 14 better, median WRMS -10.1%. Velocities move by a
    # median 0.11 mm/yr horizontally and 0.46 mm/yr vertically -- the vertical because
    # its balance was never gated by N, so on a small station cluster it had degenerated
    # into "the target's vertical offset is zero" (sum of the leave-one-out weights
    # 0.0002, against ~1 for an interpolation). Paying for it restores real weights.
    #
    # Off restores the untied behaviour. See SWOkada.COMPENSATOR_DISTANCE for placement.
    seismic_net_force_compensator: bool = True
    coseismic_sw_okada_h_weight: float = 0.0
    coseismic_sw_okada_v_weight: float = 0.0
    postseismic_sw_okada_h_weight: float = 0.0
    postseismic_sw_okada_v_weight: float = 0.0


@dataclass
class NormalEquations:
    """Holds normal equation components for a station."""
    station: str
    # stored as ENU
    neq: List[np.ndarray] = field(
        default_factory=lambda: [np.array([]), np.array([]), np.array([])]
    )
    # stored as ENU
    ceq: List[np.ndarray] = field(
        default_factory=lambda: [np.array([]), np.array([]), np.array([])]
    )
    design_matrix: np.ndarray = field(
        default_factory=lambda: np.array([])
    )
    # stored as ENU
    observation_vector: List[np.ndarray] = field(
        default_factory=lambda: [np.array([]), np.array([]), np.array([])]
    )
    observation_weights: List[np.ndarray] = field(
        default_factory=lambda: [np.array([]), np.array([]), np.array([])]
    )
    weighted_observations: List[float] = field(
        default_factory=lambda: [0., 0., 0.]
    )
    weight_scale: float = 1.0
    dof: int = 0
    prior_wrms: List[float] = field(
        default_factory=lambda: [0., 0., 0.]
    )

    parameter_count: int = 0
    equation_count: int = 0
    parameter_start_idx: int = 0
    # range of indices in the general normal equations matrix
    parameter_range: List[np.ndarray] = field(
        default_factory=lambda: [np.array([])]
    )


@dataclass
class Station:
    """Pure data about a station - no computation logic."""
    network_code: str
    station_code: str
    lon: float
    lat: float
    first_obs: Date = None
    etm: 'EtmEngine' = None
    normal_equations: NormalEquations = None

    # Geometric properties
    projected_coords: Tuple[float, float] = (0., 0.)
    vertical_response: np.ndarray = field(default_factory=lambda: np.array([]))

    # Parameter tracking
    is_interseismic: bool = False
    etm_constraints: List = None
    posterior_wrms: List = None

    # Per-(event id, relaxation): does this station's own record determine that event's
    # decay amplitude? Populated by constraints/roles.assign when
    # EtmStackerConfig.postseismic_role_selection is on and consulted by
    # constraints/postseismic.classify_station, where it decides only whether the station
    # joins the interpolation basis -- the station is tied to the field either way, so a
    # False here changes nothing about how its own parameter is determined. Empty dict
    # means the scoring did not run for this station and the observation-date rule
    # applies instead. Deliberately NOT derived from jump.p.jump_type, which
    # drop_unconstrainable_postseismic mutates -- reading a flag the action rewrites is
    # what made the old decision a one-way ratchet. See constraints/roles.py.
    #
    # repr=False: one entry per (event, relaxation) is bulk data, and Station's repr is
    # what gets formatted into exception messages and log lines.
    postseismic_resolved: Dict[Tuple[str, float], bool] = field(default_factory=dict,
                                                                repr=False)

    # Cache for a sparse station's "free fit": the same kind of plain, no-cherry-picked
    # ETM fit that etm_builder.build_etm already computes for every station (there, to
    # get unbiased obs_sigmas and detect mechanical jumps for every station, not just
    # sparse ones). It is cached here too because a sparse station's own cherry-picked
    # ETM (station.etm) is not a safe stand-in for it: that fit jointly estimates
    # nuisance terms (constant/periodic/mechanical jumps) alongside geophysical jumps,
    # so using its output to clean the station's data would reintroduce that bias.
    # Only ever populated for stations in EtmStacker.sparse_stations, and only when
    # EtmStackerConfig.sparse_constraints_enabled is True.
    free_fit: 'EtmEngine' = None

    def __str__(self):
        return f'{self.network_code}.{self.station_code}'

    def get_velocity_column(self):
        polynomial = self.etm.design_matrix.get_polynomial()
        return polynomial.column_index[1] + self.normal_equations.parameter_start_idx

    def get_coseismic_column(self, jump_or_id: Union[Earthquake, str]):
        """Get the column of a given earthquake or earthquake id."""
        if isinstance(jump_or_id, Earthquake):
            event_id = jump_or_id.id
        else:
            event_id = jump_or_id

        jumps = [j for j in self.etm.jump_manager.jumps if j.is_geophysical()
                 and j.earthquake is not None and j.p.jump_type < JumpType.POSTSEISMIC_ONLY and
                 j.earthquake.id == event_id and j.fit]

        if jumps:
            return jumps[0].get_jump_col() + self.normal_equations.parameter_start_idx
        else:
            return None

    def get_postseismic_column(self, jump_or_id: Union[Earthquake, str], relaxation: float):
        """Get the column of a given earthquake or earthquake id and relaxation."""
        if isinstance(jump_or_id, Earthquake):
            event_id = jump_or_id.id
        else:
            event_id = jump_or_id

        jumps = [j for j in self.etm.jump_manager.jumps if j.is_geophysical()
                 and j.earthquake is not None and j.p.jump_type != JumpType.COSEISMIC_ONLY and
                 j.earthquake.id == event_id and j.fit]

        if jumps:
            return np.array(jumps[0].get_relaxation_cols(relaxation)) + self.normal_equations.parameter_start_idx
        else:
            return None

    def get_constrained_velocity(self, solution, covariance):
        """Return the velocity and sigma."""
        idx = self.get_velocity_column()
        tp = solution.shape[1]
        return solution[:, idx], np.sqrt(np.diag(covariance)[[idx, idx + tp, idx + 2 * tp]])

    def get_constrained_jump(self, event: Union[Earthquake, str],
                             solution: np.ndarray,
                             covariance: np.ndarray) -> Union[Tuple[np.ndarray, np.ndarray], Tuple[None, None]]:
        """Return the jump and sigma or none if not fit."""
        idx = self.get_coseismic_column(event)
        if idx:
            tp = solution.shape[1]
            return solution[:, idx], np.sqrt(np.diag(covariance)[[idx, idx + tp, idx + 2 * tp]])
        else:
            return None, None

    def get_constrained_relax(self, event: Union[Earthquake, str],
                              relaxation: float,
                              solution: np.ndarray,
                              covariance: np.ndarray) -> Union[Tuple[np.ndarray, np.ndarray], Tuple[None, None]]:
        """Return the postseismic relaxation and sigma."""
        idx = self.get_postseismic_column(event, relaxation)
        tp = solution.shape[1]
        if idx is not None:
            # this only requests one relaxation so solution[:, idx] can be flattened to be only 1d
            return solution[:, idx].flatten(), np.sqrt(np.diag(covariance)[[idx, idx + tp, idx + 2 * tp]]).flatten()
        else:
            return None, None

    def extract_etm_constraints(self,
                                earthquakes: List[Earthquake],
                                relaxations: np.ndarray,
                                solution: np.ndarray,
                                covariance: np.ndarray):
        """Extract ETM constraints from solution."""
        # for mapping NEU to ENU
        col = [1, 0, 2]

        self.etm_constraints = []

        # create the polynomial constraint
        poly = PolynomialFunction(self.etm.config)
        vel, sig = self.get_constrained_velocity(solution, covariance)
        # MULT sigma to force ETM to honor the stacked parameters
        MULT = 100
        for j in range(3):
            # assign the values
            poly.p.params[j][1] = vel[col[j]]
            poly.p.sigmas[j][1] = sig[col[j]] / MULT

        self.etm_constraints.append(poly)

        # create a constraint for each earthquake
        for event in earthquakes:
            jump = self.etm.jump_manager.get_geophysical_jump(event.id)

            if jump and jump.fit:
                # create the constraint
                jc = JumpFunction(self.etm.config, time_vector=np.array([0]),
                                  date=jump.date, jump_type=jump.p.jump_type, fit=False)

                if jump.p.jump_type < JumpType.POSTSEISMIC_ONLY:
                    par, sig = self.get_constrained_jump(event, solution, covariance)

                    if par is not None:
                        for j in range(3):
                            # assign the values (coseismic, always 0)
                            jc.p.params[j][0] = par[col[j]]
                            jc.p.sigmas[j][0] = sig[col[j]] / MULT

                for relax in relaxations:
                    # A jump can be fitted and still have no column for this
                    # relaxation: earthquake_catalog.drop_unconstrainable_postseismic
                    # demotes an unresolvable event to COSEISMIC_ONLY, keeping the step
                    # and removing every decay. Both lookups below return None in that
                    # case, and assigning from None is how this surfaced.
                    idj = jump.get_relaxation_cols(relax, False)
                    if not idj:
                        continue

                    par, sig = self.get_constrained_relax(event, relax, solution, covariance)
                    if par is None:
                        continue

                    for j in range(3):
                        # assign the values
                        jc.p.params[j][idj] = par[col[j]]
                        jc.p.sigmas[j][idj] = sig[col[j]] / MULT

                self.etm_constraints.append(jc)
        return

    def __hash__(self):
        """Hash based on station identity only."""
        return hash((self.network_code, self.station_code))

    def __eq__(self, other):
        """Two stations are equal if they have the same network and station code."""
        if not isinstance(other, Station):
            return False
        return (self.network_code == other.network_code and
                self.station_code == other.station_code)


@dataclass
class ConstraintEquation:
    """Parameters for a single constraint equation."""
    station: Station
    # design matrix of the constraint
    constraint_design: Tuple[np.ndarray, np.ndarray, np.ndarray] = field(
        default_factory=lambda: [np.array([]), np.array([]), np.array([])]
    )
    constraint_sigma: np.ndarray = field(default_factory=lambda: np.array([]))  # Constraint sigma (for weighting)
    is_active: bool = True  # Can be toggled on/off


@dataclass
class EtmStackerField(BaseDataClass):
    """Field data for ETM stacking results."""
    base_type: 'ConstraintType'
    grids: 'GridSystem'
    onset_date: Date = None
    event: Earthquake = None
    relaxation: float = None
    enu_field: np.ndarray = None
    enu_sigma: Union[np.ndarray, None] = None
    enu_covar: Union[np.ndarray, None] = None
    constrain_stations: List[Station] = field(default_factory=list)
    constrained_parameters: np.ndarray = None
    convex_hull: np.ndarray = None

    @property
    def description(self) -> str:
        # Import here to avoid circular imports
        from .types import ConstraintType

        if self.base_type == ConstraintType.COSEISMIC:
            event = f' {self.event.date.yyyyddd()} {self.event.id:.16}'
        elif self.base_type == ConstraintType.POSTSEISMIC:
            event = f' {self.event.date.yyyyddd()} {self.event.id:.16} ({self.relaxation:.3f})'
        else:
            event = ''
        return self.base_type.description + event

    @classmethod
    def create_field(cls,
                     solution: np.ndarray,
                     covariance: np.ndarray,
                     grids: 'GridSystem',
                     constraint: Union['InterseismicConstraint', 'CoseismicConstraint', 'PostseismicConstraint']):
        """Create field(s) from solution.

        Every station list here comes from constraint.station_list, because that is the
        order get_parameters_and_covariance indexes `params` in. This used to take the
        stacker's own station list as an argument and pass it to interpolate_field for the
        interseismic case, which was correct only while InterseismicConstraint.__init__ set
        _station_list to exactly that list; once collect_constraints began rebuilding it as
        constraining + to_constrain, the two orders diverged and every velocity was
        interpolated at another station's coordinates. The argument is gone so the mismatch
        cannot be reintroduced.
        """

        # Import here to avoid circular imports
        from .types import ConstraintType

        params, sigmas = constraint.get_parameters_and_covariance(solution, covariance)

        if constraint.constraint_type == ConstraintType.INTERSEISMIC:
            velocity_field, velocity_sigma, velocity_cova = grids.interpolate_field(
                constraint.station_list, params, sigmas)

            return EtmStackerField(
                ConstraintType.INTERSEISMIC, grids, enu_field=velocity_field, enu_sigma=velocity_sigma,
                constrain_stations=constraint.station_list, constrained_parameters=params,
                enu_covar=velocity_cova)
        else:
            # params/sigmas are indexed by station_list; the dislocation model and the
            # grid kernels are built on model_station_list (co-located duplicates
            # removed), so subset to that before predicting. constrain_stations below
            # stays the full list: every station still owns parameters and is still drawn
            # on the map, it just no longer acts as an interpolation source.
            model_stations = constraint.model_station_list
            keep = np.array([constraint.station_list.index(stn) for stn in model_stations])
            n_all = params.shape[1]
            cov_idx = np.concatenate((keep, keep + n_all, keep + 2 * n_all))

            seismic_field, seismic_sigma, seismic_covar = grids.predict_seismic_deformation(
                constraint.event, model_stations, params[:, keep],
                sigmas[np.ix_(cov_idx, cov_idx)], constraint
            )

            return EtmStackerField(
                constraint.constraint_type, grids, enu_field=seismic_field, onset_date=constraint.event.date,
                enu_sigma=seismic_sigma, constrain_stations=constraint.station_list,
                event=constraint.event, relaxation=constraint.relaxation,
                constrained_parameters=params, enu_covar=seismic_covar
            )

    def get_interpolation_grid(self) -> Tuple[np.ndarray, np.ndarray]:
        """Get interpolation grid coordinates."""
        from .types import ConstraintType

        if self.base_type == ConstraintType.INTERSEISMIC:
            return self.grids.interpolation_grid[0], self.grids.interpolation_grid[1]
        elif self.base_type == ConstraintType.POSTSEISMIC:
            mask = self.grids.earthquake_masks[self.event.id][1]
        else:
            mask = self.grids.earthquake_masks[self.event.id][0]

        return self.grids.interpolation_grid[0][mask], self.grids.interpolation_grid[1][mask]

    def get_interpolation_grid_geographic(self) -> Tuple[np.ndarray, np.ndarray]:
        """Get interpolation grid in geographic coordinates."""
        from .types import ConstraintType

        if self.base_type == ConstraintType.INTERSEISMIC:
            return self.grids.interpolation_geographic[0], self.grids.interpolation_geographic[1]
        elif self.base_type == ConstraintType.POSTSEISMIC:
            mask = self.grids.earthquake_masks[self.event.id][1]
        else:
            mask = self.grids.earthquake_masks[self.event.id][0]

        return self.grids.interpolation_geographic[0][mask], self.grids.interpolation_geographic[1][mask]

    def get_values_geo(self, lon: float, lat: float) -> Tuple[Union[Tuple[np.ndarray, np.ndarray, np.ndarray], None],
        Union[Tuple[np.ndarray, np.ndarray, np.ndarray], None]]:
        """Get the field value interpolated to input lon lat."""
        from .types import ConstraintType

        # first check if the station needs this field (CO or POST)
        if self.base_type in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
            # check if we really need to apply
            mask = self.grids.earthquake_masks[self.event.id][2]
            s_score, p_score = mask.score(lat, lon)
            if s_score == 0 and self.base_type == ConstraintType.COSEISMIC:
                return None, None
            elif p_score == 0 and self.base_type == ConstraintType.POSTSEISMIC:
                return None, None

        x, y = self.grids.transform_coordinate(lon, lat)

        return self.get_values_proj(x, y)

    def get_values_proj(self,
                        x: float,
                        y: float) -> Union[Tuple[None, None],
                        Tuple[Tuple[np.ndarray, np.ndarray, np.ndarray], Tuple[np.ndarray, np.ndarray, np.ndarray]]]:
        """Get the field value interpolated to input x y."""
        from .types import ConstraintType
        from ...elasticity.elastic_interpolation import get_radius
        from scipy.interpolate import griddata

        # unpack the grid values
        xg, yg = self.get_interpolation_grid()
        # unpack the field values
        ve, vn, vu = self.enu_field
        if self.enu_sigma is not None:
            se, sn, su = self.enu_sigma
        # determine the valid locations
        valid = ~np.isnan(ve)

        # find the data within a certain radius of the requested point
        r, _, _ = get_radius(np.column_stack([xg, yg]), np.column_stack([x, y]))
        # invalidate range to points outside the valid area
        r[0, ~valid] = np.inf
        # get 10 closest points (for safety)
        sorted_indices = np.argsort(r, axis=None)
        valid[sorted_indices[10:]] = False

        if np.sum(valid) > 3:
            ve_int = griddata((xg[valid], yg[valid]), ve[valid], (x, y), method='cubic')
            vn_int = griddata((xg[valid], yg[valid]), vn[valid], (x, y), method='cubic')
            vu_int = griddata((xg[valid], yg[valid]), vu[valid], (x, y), method='cubic')
            # now interpolate sigmas
            if self.enu_sigma is not None:
                se_int = griddata((xg[valid], yg[valid]), se[valid], (x, y), method='cubic')
                sn_int = griddata((xg[valid], yg[valid]), sn[valid], (x, y), method='cubic')
                su_int = griddata((xg[valid], yg[valid]), su[valid], (x, y), method='cubic')

            if not np.isnan(ve_int):
                if self.base_type == ConstraintType.INTERSEISMIC:
                    ve_out = np.array([0, ve_int])
                    vn_out = np.array([0, vn_int])
                    vu_out = np.array([0, vu_int])

                    if self.enu_sigma is not None:
                        se_out = np.array([0, se_int])
                        sn_out = np.array([0, sn_int])
                        su_out = np.array([0, su_int])
                    else:
                        se_out = np.array([0, 0])
                        sn_out = np.array([0, 0])
                        su_out = np.array([0, 0])
                else:
                    ve_out = np.array([ve_int])
                    vn_out = np.array([vn_int])
                    vu_out = np.array([vu_int])

                    if self.enu_sigma is not None:
                        se_out = np.array([se_int])
                        sn_out = np.array([sn_int])
                        su_out = np.array([su_int])
                    else:
                        se_out = np.array([0, 0])
                        sn_out = np.array([0, 0])
                        su_out = np.array([0, 0])
            else:
                return None, None
        else:
            return None, None

        return (ve_out, vn_out, vu_out), (se_out, sn_out, su_out)

    def get_etm_function(self, lon: float, lat: float, time_vector: np.ndarray,
                         network_code: str = '', station_code: str = ''):
        """
        Given a position in lat lon and a time vector (optionally provide a network and station code)
        get the corresponding EtmFunction.
        """
        config = EtmConfig(network_code, station_code)
        config.metadata.lon = np.array([lon])
        config.metadata.lat = np.array([lat])
        config.modeling.relaxation = np.array([self.relaxation])

        # init the AdjustmentResults to pass to the etm_function
        result = [AdjustmentResults(), AdjustmentResults(), AdjustmentResults()]
        values, sigmas = self.get_values_geo(lon, lat)

        if values is not None:
            for i in range(3):
                result[i].parameters = values[i]
                result[i].parameter_sigmas = sigmas[i]
                # dummy covariance matrix
                result[i].covariance_matrix = np.ones((2, 2))

            funct = self.base_type.function(config=config, time_vector=time_vector, date=self.onset_date)

            funct.column_index = np.arange(0, funct.param_count)
            funct.load_parameters(result)

            return funct
        else:
            return None

    def eval(self, lon: float, lat: float, time_vector: np.ndarray):
        """Evaluate the field at a given location."""
        from .types import ConstraintType

        # a generic config to pass to the functions
        funct = self.get_etm_function(lon, lat, time_vector)

        if funct is not None:
            values = []
            for i in range(3):
                if self.base_type != ConstraintType.INTERSEISMIC:
                    # must remove interseismic
                    val = funct.eval(i, remove_postseismic=True)
                else:
                    val = funct.eval(i)

                if np.any(np.isnan(val)):
                    values.append(0)
                else:
                    values.append(val)

            return np.array(values)
        return np.zeros((3, time_vector.size))
