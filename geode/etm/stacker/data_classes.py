"""
ETM Stacker data classes.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple, Union, TYPE_CHECKING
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
    # Separability cutoff (constraints/roles.py) deciding which stations source each
    # event's postseismic field: above it the station's own record determines the decay
    # amplitude and its parameter defines the field; below it the station borrows the
    # amplitude from the field. Every admitted station is tied to the field either way. An event with fewer than roles.MIN_SOURCES stations above
    # the cutoff has no resolving station anywhere, so nothing anchors its amplitude and
    # its decay is dropped network-wide.
    #
    # 0.01 matches ModelingParameters.postseismic_min_separability, which applies the
    # identical measure to the same question for a standalone fit, so the two cutoffs
    # mean the same thing and cannot drift apart unnoticed. 0 means every admitted
    # station with post-event data joins the interpolation basis.
    #
    # Measured on the Ecuador stack, tightening a flat-column station's tie from the 3 mm
    # field tolerance to 0.01 mm changed sqrt(variance of unit weight), the far-field
    # decay, the field-to-station misfit and the worst WRMS increment by nothing at all
    # across a 300x range -- the existing tie is already the only thing determining that
    # parameter, so there is nothing for a tighter one to overcome.
    postseismic_role_tolerance: float = 0.01
    # Largest own-data sigma [m] (the larger of East and North, 1-sigma) at which a
    # station's coseismic offset or decay amplitude may act as an interpolation source:
    # in the leave-one-out ties, in the grid field and in the plane selection. The sigma
    # comes from the station's own normal equations, before any constraint, and is
    # infinite for a parameter in their null space -- the typical case is a gap across
    # the onset holding a second jump. Such a parameter is set by the ties it would feed,
    # so as a source it re-asserts whatever value the solve gave it, metres in the worst
    # cases. The station stays a target either way. See constraints/roles.py.
    #
    # Measured on the Ecuador stack, the sources split into two groups with no overlap:
    # own sigmas up to 3.8 mm (coseismic) and 27 mm (postseismic), and from 53 mm up to
    # infinite. 40 mm sits in the gap.
    source_sigma_limit: float = 0.04
    # Take each event's fault plane from its USGS finite-fault model when ComCat has one
    # (constraints/finite_fault.py), and fit it to the stations' offsets only otherwise.
    # Far-field stations barely tell the two nodal planes apart. False keeps every choice
    # local, e.g. offline.
    usgs_fault_planes: bool = True
    # Which stations may DEFINE the interseismic field, replacing
    # etm_builder.create_station's "does it have clean pre-event data" rule -- see
    # constraints/separability.py for why that proxy fails in both directions. These are
    # the largest formal velocity sigmas [m/yr], horizontal (the larger of East and
    # North) and vertical, that a station may have with its own decay amplitudes free,
    # measured on the system with the co/postseismic ties applied, everything outside
    # the station's block held fixed, and its weight scale divided out
    # (separability.velocity_sigmas; ADR-0013). On the Ecuador stack 0.7 / 1.5 mm/yr
    # selects eight records of 10-30 years (igs.riop, igs.qui3, igs.qui4, col.neva,
    # col.psto, col.tuma, col.vivi, ecu.ljec, horizontal sigma 0.07-0.51 mm/yr) and none
    # of the 2.6-2.9-year records (0.87-2.9 mm/yr). 0 disables that component's test;
    # with both at 0 the pre-event-data rule stands.
    interseismic_max_h_velocity_sigma: float = 0.0007
    interseismic_max_v_velocity_sigma: float = 0.0015
    relaxation: np.ndarray = field(default_factory=lambda: np.array([0.05, 1.0]))
    earthquakes_cherry_picked: list = field(default_factory=list)
    station_weight_scale: float = 1.0
    interseismic_h_sigma: float = 0.0005
    interseismic_v_sigma: float = 0.001
    # Sigma of the zero-mean prior on every full station's vertical velocity [m/yr] --
    # see constraints/vertical_velocity.py. The ties above are relative, so nothing else
    # sets the level, and a short record can trade its vertical velocity against its
    # postseismic decays. A station whose data determines its vertical rate much better
    # than this is barely moved by it.
    vertical_velocity_sigma: float = 0.002
    # Sigma [m] of the data-gap constraint (constraints/gap.py): across a gap in a
    # station's record holding several coseismic offsets, their sum must equal the sum of
    # their fields' predictions. The station's data fix that sum, so this is how the data
    # get a say over the fields and the station's other parameters. The same values as the
    # postseismic tie, the stacker's other tie for a parameter a station cannot determine
    # itself.
    gap_h_sigma: float = 0.003
    gap_v_sigma: float = 0.009
    # 20 mm / 40 mm: about the largest leave-one-out error of the coseismic interpolation
    # on the Ecuador stack (17 mm horizontal rms for Pedernales, 2-8 mm for the other
    # events; the vertical is predicted no better than zero, 5 mm). Tight enough that an
    # offset the station cannot determine gets an honest uncertainty instead of 0.7-0.9 m;
    # loose enough not to pull a determined station's offset (own sigma 1-4 mm) towards the
    # interpolation.
    coseismic_h_sigma: float = 0.020
    coseismic_v_sigma: float = 0.040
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
    # earthquake_catalog.assign_postseismic_roles) -- pinned to a value nothing
    # contradicts, they returned tiny residuals at every sigma and flattened the curve.
    #
    # These apply to the source rows only (stations whose own data determine the decay,
    # constraints/postseismic.classify_station 'constraining'); the non-source rows take
    # postseismic_nonsource_h_sigma / _v_sigma below.
    postseismic_h_sigma: float = 0.003
    postseismic_v_sigma: float = 0.009
    # Sigma [m] of PostseismicConstraint's non-source rows: a station whose own data do not
    # determine its decay amplitude for an event (classify_station 'to_constrain', a
    # borrowed decay) takes the amplitude from the event's field to within this. The
    # amplitude scales log(1 + dt/tau) from the event's onset, which reaches 3-4 a decade
    # or two later, so a 3 mm tolerance on the amplitude let a
    # station's history before its record drift 13-20 mm from the fields' summed over 4-7
    # events (13 Ecuador stations more than 5 mm off at 2026.54), while its record, which
    # sees only the trend and curvature of those decays, could not tell. At 0.3 / 0.9 mm
    # those stations sit on the fields from each onset (2 left, both without parameters for
    # the events concerned), velocities move by at most 0.43 mm/yr with the interseismic
    # sources held fixed, and five short records then qualify as interseismic sources
    # (separability.velocity_sigmas sees these ties). ADR-0018.
    postseismic_nonsource_h_sigma: float = 0.0003
    postseismic_nonsource_v_sigma: float = 0.0009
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
    # Fit every full station's own ETM (both the unconstrained Step 1 and the
    # cherry-picked Step 2 build_etm does, so the Step 3 obs_sigmas/noise_covariance_lag
    # restoration stays unbiased -- see etm_builder.build_etm) with NoiseCovarianceGLS
    # instead of robust least squares, and use the resulting colored-noise covariance
    # (not a diagonal weight) in that station's own contribution to the shared normal
    # equations -- see normal_equations._create_normal_equations.
    #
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
    # decay amplitude? Populated by constraints/roles.assign and consulted by
    # constraints/postseismic.classify_station, where it decides only whether the station
    # joins the interpolation basis -- the station is tied to the field either way, so a
    # False here changes nothing about how its own parameter is determined. Deliberately
    # NOT derived from jump.p.jump_type, which the drop of unresolvable events mutates --
    # reading a flag the action rewrites is what made the old decision a one-way ratchet.
    # See constraints/roles.py.
    #
    # repr=False: one entry per (event, relaxation) is bulk data, and Station's repr is
    # what gets formatted into exception messages and log lines.
    postseismic_resolved: Dict[Tuple[str, float], bool] = field(default_factory=dict,
                                                                repr=False)

    # The co- and postseismic parameters this station's own data cannot determine:
    # own-data sigma above EtmStackerConfig.source_sigma_limit, or in the null space of
    # its own normal equations. Keys are (event id, None) for a coseismic offset and
    # (event id, relaxation) for a decay amplitude. Populated by
    # earthquake_catalog.assign_postseismic_roles; read through determines(). Such a
    # parameter is never an interpolation source -- not in the leave-one-out ties, not in
    # the grid field, not in the plane selection -- but the station is still a target.
    undetermined: Set[Tuple[str, Optional[float]]] = field(default_factory=set, repr=False)

    # Own-data sigma (E, N, U) [m] of each decay amplitude, keyed (event id, relaxation),
    # from the last pass of earthquake_catalog.assign_postseismic_roles that evaluated it:
    # the final pass for a decay that survived, the pass that dropped its event for one
    # that did not. Absent for a decay dropped on separability alone (stage one), which
    # is decided before any sigma is computed. For the diagnostics only (the station/event
    # timeline read-out); the decisions read postseismic_resolved and undetermined.
    postseismic_own_sigma: Dict[Tuple[str, float], np.ndarray] = field(default_factory=dict,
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

    def determines(self, event: Union[Earthquake, str], relaxation: Optional[float] = None) -> bool:
        """Whether this station's own data determine its coseismic offset for `event`
        (relaxation None) or its decay amplitude at `relaxation`. See `undetermined`."""
        event_id = event.id if isinstance(event, Earthquake) else event
        key = (event_id, None if relaxation is None else float(relaxation))
        return key not in self.undetermined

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
                    # relaxation: earthquake_catalog.assign_postseismic_roles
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
    # (ke, kn, ku): the grid values are ke/kn @ [E..., N...] and ku @ [U...] of the source
    # stations' parameters. Kept so that a sum of fields -- the cumulative and total
    # panels -- can be propagated through the full solution covariance, cross-field terms
    # included (diagnostics.FieldCovariance).
    kernels: tuple = None
    # Global solution column (East block) of each source station's parameter, in kernel
    # order; the North and Up columns are this plus total_parameters and twice it.
    kernel_columns: np.ndarray = None
    # Co- and postseismic fields only: the interpolation operator (SWOkada.point_operator),
    # the source values it maps (3, N) in kernel order, and their covariance (3N, 3N), so
    # the field can be computed at any point (get_values_geo) instead of interpolated
    # between grid nodes.
    point_operator: dict = None
    source_values: np.ndarray = None
    source_covariance: np.ndarray = None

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

        def columns(stations):
            if constraint.constraint_type == ConstraintType.INTERSEISMIC:
                cols = [stn.get_velocity_column() for stn in stations]
            elif constraint.constraint_type == ConstraintType.COSEISMIC:
                cols = [stn.get_coseismic_column(constraint.event) for stn in stations]
            else:
                cols = [stn.get_postseismic_column(constraint.event, constraint.relaxation)
                        for stn in stations]
            return np.array([int(np.atleast_1d(c)[0]) for c in cols])

        if constraint.constraint_type == ConstraintType.INTERSEISMIC:
            # Co-located stations removed from the interpolation sources, as the seismic
            # branch below gets from model_station_list: two stations at the same point
            # give identical rows in the Sandwell-Wessel design matrix, which
            # compute_horizontal_grid_interpolant inverts with np.linalg.solve. station_list
            # is constraining + to_constrain, so the representative kept for a cluster is a
            # constraining station where there is one. params, the covariance and the
            # kernel columns are all subset to the same list; constrain_stations stays the
            # full list, every station still drawn with its own velocity.
            from .constraints.sparse import dedup_colocated_stations
            model_stations = dedup_colocated_stations(constraint.station_list)
            keep = np.array([constraint.station_list.index(stn) for stn in model_stations])
            n_all = params.shape[1]
            cov_idx = np.concatenate((keep, keep + n_all, keep + 2 * n_all))

            velocity_field, velocity_sigma, velocity_cova, kernels = grids.interpolate_field(
                model_stations, params[:, keep], sigmas[np.ix_(cov_idx, cov_idx)])

            return EtmStackerField(
                ConstraintType.INTERSEISMIC, grids, enu_field=velocity_field, enu_sigma=velocity_sigma,
                constrain_stations=constraint.station_list, constrained_parameters=params,
                enu_covar=velocity_cova, kernels=kernels,
                kernel_columns=columns(model_stations))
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

            source_values = params[:, keep]
            source_covariance = sigmas[np.ix_(cov_idx, cov_idx)]
            seismic_field, seismic_sigma, seismic_covar, kernels = grids.predict_seismic_deformation(
                constraint.event, model_stations, source_values, source_covariance, constraint
            )

            return EtmStackerField(
                constraint.constraint_type, grids, enu_field=seismic_field, onset_date=constraint.event.date,
                enu_sigma=seismic_sigma, constrain_stations=constraint.station_list,
                event=constraint.event, relaxation=constraint.relaxation,
                constrained_parameters=params, enu_covar=seismic_covar, kernels=kernels,
                kernel_columns=columns(model_stations),
                point_operator=getattr(constraint, 'point_operator', None),
                source_values=source_values, source_covariance=source_covariance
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
        """The field at input lon lat: for a co- or postseismic field, computed at the point
        with the interpolation operator when the point is inside the event's region (None
        outside it); otherwise interpolated between grid nodes."""
        from .types import ConstraintType

        # first check if the station needs this field (CO or POST)
        if self.base_type in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
            if not self.in_region(lon, lat):
                return None, None
            if getattr(self, 'point_operator', None) is not None:
                return self._values_at_point(lon, lat)

        x, y = self.grids.transform_coordinate(lon, lat)

        return self.get_values_proj(x, y)

    def in_region(self, lon: float, lat: float) -> bool:
        """Whether (lon, lat) is inside the region this field applies to: the event's
        s-score region for a coseismic field, its p-score region for a postseismic one.
        Always True for the interseismic field, which covers the whole stack."""
        from .types import ConstraintType

        if self.base_type not in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
            return True
        mask = self.grids.earthquake_masks[self.event.id][2]
        s_score, p_score = mask.score(lat, lon)
        score = s_score if self.base_type == ConstraintType.COSEISMIC else p_score
        return not np.all(np.asarray(score) == 0)

    def carried_by(self, stn) -> bool:
        """Whether the station's own ETM carries this field's parameter: a fitted step for a
        coseismic field, a fitted decay at this relaxation for a postseismic one. Always
        False for the interseismic field, which has no event."""
        from .types import ConstraintType
        from ..core.type_declarations import JumpType

        if self.event is None or getattr(stn, 'etm', None) is None:
            return False
        jump = stn.etm.jump_manager.get_geophysical_jump(self.event.id)
        if jump is None or not jump.fit:
            return False
        if self.base_type == ConstraintType.COSEISMIC:
            return jump.p.jump_type < JumpType.POSTSEISMIC_ONLY
        return jump.p.jump_type != JumpType.COSEISMIC_ONLY and bool(
            jump.get_relaxation_cols(self.relaxation))

    def get_values_at_station(self, stn):
        """The field at a station. A station whose ETM carries the field's parameter gets it
        without the region check: its own admission already placed it in the event's region,
        and the check, on the density-750 mask, can disagree with the station's density-250
        score right at the region's edge (ecu.jnec and us10005i9n on the Ecuador stack). Any
        other station goes through get_values_geo."""
        if self.carried_by(stn):
            return self.get_values_unmasked(stn.lon, stn.lat)
        return self.get_values_geo(stn.lon, stn.lat)

    def get_values_unmasked(self, lon: float, lat: float):
        """The field at input lon lat without the region check, for a station that already
        carries the event's parameter: computed at the point from the interpolation operator
        when the field has one, otherwise interpolated between grid nodes."""
        if getattr(self, 'point_operator', None) is not None:
            return self._values_at_point(lon, lat)
        x, y = self.grids.transform_coordinate(lon, lat)
        return self.get_values_proj(x, y)

    def _values_at_point(self, lon: float, lat: float):
        """The co- or postseismic field at one point from its interpolation operator, in the
        format of get_values_proj: ((E, N, U), (sigma E, sigma N, sigma U)), one-element
        arrays."""
        from .constraints.sw_okada import point_kernels

        ke, kn, ku = point_kernels(self.point_operator, lon, lat)
        values = np.asarray(self.source_values, dtype=float)
        horizontal = np.concatenate([values[0], values[1]])
        ve, vn, vu = ke @ horizontal, kn @ horizontal, ku @ values[2]
        if self.source_covariance is not None:
            sigma, _ = self.grids.propagate_field_covariance(
                ke, kn, ku, self.source_covariance, 'EtmStackerField.get_values_geo')
            se, sn, su = (np.asarray(sigma[k]).ravel() for k in range(3))
        else:
            se = sn = su = np.zeros(1)
        return (ve, vn, vu), (se, sn, su)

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
                         network_code: str = '', station_code: str = '',
                         values=None, sigmas=None):
        """
        Given a position in lat lon and a time vector (optionally provide a network and station code)
        get the corresponding EtmFunction.

        values / sigmas, when given, are the field's (E, N, U) parameters at the point in
        the format of get_values_proj (one array per component: [0, velocity] for the
        interseismic field, [amplitude] for a co- or postseismic one) and are used instead
        of get_values_geo -- see prediction.predict_station_parameters, which computes them
        from the interpolation coefficients rather than from the grid.
        """
        config = EtmConfig(network_code, station_code)
        config.metadata.lon = np.array([lon])
        config.metadata.lat = np.array([lat])
        config.modeling.relaxation = np.array([self.relaxation])

        # init the AdjustmentResults to pass to the etm_function
        result = [AdjustmentResults(), AdjustmentResults(), AdjustmentResults()]
        if values is None:
            values, sigmas = self.get_values_geo(lon, lat)
        elif sigmas is None:
            sigmas = tuple(np.zeros_like(np.asarray(v, dtype=float)) for v in values)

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

    def eval(self, lon: float, lat: float, time_vector: np.ndarray, values=None, sigmas=None):
        """Evaluate the field at a given location. values / sigmas: see get_etm_function."""
        from .types import ConstraintType

        # a generic config to pass to the functions
        funct = self.get_etm_function(lon, lat, time_vector, values=values, sigmas=sigmas)

        if funct is not None:
            values = []
            for i in range(3):
                if self.base_type != ConstraintType.INTERSEISMIC:
                    # must remove interseismic
                    val = funct.eval(i, remove_postseismic=True)
                else:
                    val = funct.eval(i)

                # JumpFunction.eval returns a scalar 0 for an event with no epoch after its
                # onset in time_vector; a NaN component is likewise taken as zero. Either
                # way the row must be full length, or np.array below builds an object
                # array that does not broadcast against the data.
                val = np.asarray(val, dtype=float)
                if np.any(np.isnan(val)):
                    val = np.zeros(time_vector.size)
                values.append(np.broadcast_to(val, (time_vector.size,)))

            return np.array(values)
        return np.zeros((3, time_vector.size))
