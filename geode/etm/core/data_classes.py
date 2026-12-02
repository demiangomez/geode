"""
Project: Geodetic Database Engine (GeoDE)
Date: 9/21/25 4:58 PM
Author: Demian D. Gomez
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Any, Union, Callable
from datetime import datetime

# app
from geode.pyDate import Date
from geode.metadata.station_info import StationInfoRecord
from geode.etm.core.type_declarations import (JumpType, PeriodicStatus, FitStatus,
                                               AdjustmentModels, CovarianceFunction, SolutionType, EtmException)


@dataclass
class BaseDataClass:
    """
    base class for data manipulated by user preventing adding non-existent elements to the class
    """
    def __post_init__(self):
        # after initialization
        self._allowed_attributes = {item for item in dir(self) if item[0] != '_'}

    def __setattr__(self, name: str, value: Any) -> None:
        # A field the class declares is always allowed. _allowed_attributes is captured at
        # creation and pickled with the instance, so an instance unpickled after the class
        # gained a field would otherwise refuse to set it (a stacker session saved before
        # EtmStackerConfig.postseismic_nonsource_h_sigma existed, for one).
        if (hasattr(self, '_allowed_attributes') and name not in self._allowed_attributes
                and name not in getattr(type(self), '__dataclass_fields__', {})):
            raise AttributeError(f"'{type(self).__name__}' has no attribute '{name}'. ")
        super().__setattr__(name, value)


@dataclass
class AdjustmentResults(BaseDataClass):
    """Results from least squares adjustment"""
    origin: str = ''
    parameters: np.ndarray = field(default_factory=lambda: np.array([]))
    parameter_sigmas: np.ndarray = field(default_factory=lambda: np.array([]))
    residuals: np.ndarray = field(default_factory=lambda: np.array([]))
    empirical_covariance: np.ndarray = field(default_factory=lambda: np.array([]))
    covariance_function_params: np.ndarray = field(default_factory=lambda: np.array([]))
    stochastic_signal: np.ndarray = 0
    # complement of stochastic_signal (NOISE_COVARIANCE_GLS only): collocation-predicted power
    # laws with alpha < noise_signal_alpha_min, no periodic terms, and deliberately excluding white
    # noise (it has no meaningful predictor away from the data). Always 0 for LSQ_COLLOCATION,
    # which has no colored band below its single kernel. Saved to/restored from the DB alongside
    # stochastic_signal (see etm_functions/stochastic.py's Stochastic.p.params, a (2, n)
    # array per component: row 0 signal, row 1 noise).
    stochastic_noise: np.ndarray = 0
    spectral_index_random_noise: float = 0
    spectral_index_stochastic_noise: float = 0
    periodogram_frequencies: np.ndarray = field(default_factory=lambda: np.array([]))
    periodogram_power: np.ndarray = field(default_factory=lambda: np.array([]))
    variance_factor: float = 0
    wrms: float = 0
    obs_sigmas: np.ndarray = field(default_factory=lambda: np.array([]))
    covariance_matrix: np.ndarray = field(default_factory=lambda: np.array([]))
    outlier_flags: np.ndarray = field(default_factory=lambda: np.array([]))
    converged: bool = False
    iterations: int = 0
    # report of the estimated noise model (NoiseCovarianceGLS only)
    noise_model: dict = field(default_factory=dict)
    # NoiseCovarianceGLS only: the fitted lag-indexed covariance function itself (NoiseModelResult.c_lag_final,
    # Cov(lag) for lag = 0..n_days-1 of this component's own fit), not just the zero-lag variance noise_model
    # already carries. Kept so a caller can rebuild the same colored-noise covariance (as a Toeplitz matrix of
    # pairwise integer-day lags) for a DIFFERENT time vector of this station/component, without re-running the
    # noise-model estimation -- e.g. the stacker's sparse-station weighting. Empty when the adjustment model
    # wasn't NoiseCovarianceGLS, or it fell back to the plain robust fit.
    noise_covariance_lag: np.ndarray = field(default_factory=lambda: np.array([]))

    def __post_init__(self):
        super().__post_init__()

        # Convert lists to numpy arrays if needed
        array_fields = ['parameters', 'parameter_sigmas', 'residuals', 'empirical_covariance',
                        'covariance_function_params', 'stochastic_signal', 'stochastic_noise', 'obs_sigmas',
                        'covariance_matrix', 'outlier_flags', 'periodogram_frequencies', 'periodogram_power',
                        'noise_covariance_lag']
        for field_name in array_fields:
            value = getattr(self, field_name)
            if isinstance(value, list):
                setattr(self, field_name, np.array(value))


@dataclass
class EtmFunctionParameterVector(BaseDataClass):
    # Parameter storage
    frequencies: np.ndarray = field(default_factory=lambda: np.array([]))
    relaxation: np.ndarray = field(default_factory=lambda: np.array([]))
    params: List[np.ndarray] = field(default_factory=lambda: [np.array([]), np.array([]), np.array([])])
    sigmas: List[np.ndarray] = field(default_factory=lambda: [np.array([]), np.array([]), np.array([])])
    covar: List[np.ndarray] = field(default_factory=lambda: [np.array([]), np.array([]), np.array([])])
    # cross-component parameter covariance of this function's own columns, keyed by pair label ('NE',
    # 'NU', 'EU'): {'matrix': [...], 'method': ...}. See cross_covariance.py. 'method' names whichever
    # one actually produced this block (see EtmFit.cross_covariance[pair]['method'] at the station
    # level) -- the power-law cross-spectrum model when it was fit for this pair, otherwise the
    # borrowed-residual-correlation fallback. Empty unless the ETM was fit with NOISE_COVARIANCE_GLS
    cross_covar: dict = field(default_factory=dict)

    object: str = ''
    metadata: Optional[str] = None
    param_metadata: Optional[str] = None
    hash: int = 0
    jump_date: datetime = None
    jump_type: JumpType = None
    t_ref: float = None

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.jump_type, dict):
            self.jump_type = JumpType(self.jump_type['value'])

        if isinstance(self.jump_date, dict):
            self.jump_date = Date(**self.jump_date).datetime()

        # Convert lists to numpy arrays if needed
        array_fields = ['relaxation', 'frequencies']
        for field_name in array_fields:
            value = getattr(self, field_name)
            if isinstance(value, list):
                setattr(self, field_name, np.array(value))

        for i, uj in enumerate(self.params):
            if isinstance(uj, list):
                self.params[i] = np.array(uj)

        for i, uj in enumerate(self.sigmas):
            if isinstance(uj, list):
                self.sigmas[i] = np.array(uj)

        for i, uj in enumerate(self.covar):
            if isinstance(uj, list):
                self.covar[i] = np.array(uj)


@dataclass
class Earthquake(BaseDataClass):
    id: str = None
    lat: float = None
    lon: float = None
    date: Date = None
    depth: int = 0
    magnitude: float = 0
    distance: float = 0
    location: str = None
    strike: List[float] = field(default_factory=lambda: [])
    dip: List[float] = field(default_factory=lambda: [])
    rake: List[float] = field(default_factory=lambda: [])
    jump_type: JumpType = None

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.jump_type, dict):
            self.jump_type = JumpType(self.jump_type['value'])

        if isinstance(self.date, dict):
            self.date = Date(**self.date)

    def build_metadata(self) -> str:
        link = ('<a href="https://earthquake.usgs.gov/earthquakes/eventpage/%s" '
                'target="_blank">%s</a>'
                % (self.id, self.id))
        return f'{link}: M{self.magnitude:.1f} {self.location} -> {self.distance:.0f} km'

    def __eq__(self, other):
        """Compare earthquakes based on event_date"""
        if isinstance(other, Earthquake):
            return self.id == other.id
        return False

    def __lt__(self, other):
        """Less than comparison based on event_date"""
        if isinstance(other, Earthquake):
            return self.date < other.date
        return NotImplemented

    def __hash__(self):
        """Make the object hashable based on event_date"""
        return hash(self.date)

    def __str__(self):
        """return a human-readable string"""
        return f'{self.id} {self.date.yyyyddd()} Mw {self.magnitude}'

@dataclass
class JumpParameters(BaseDataClass):
    jump_type: JumpType = field(default_factory=lambda: JumpType)
    relaxation: np.ndarray = field(default_factory=lambda: np.array([0.5]))
    date: Date = None
    action: str = None

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.jump_type, dict):
            self.jump_type = JumpType(self.jump_type['value'])

        if isinstance(self.date, dict):
            self.date = Date(**self.date)

        # Convert lists to numpy arrays if needed
        if isinstance(self.relaxation, list):
            self.relaxation = np.array(self.relaxation)

@dataclass
class LeastSquares(BaseDataClass):
    iterations: int = 10
    sigma_filter_limit: float = 2.5
    arma_roots: int = 49
    arma_points: int = 200
    covariance_function: CovarianceFunction = CovarianceFunction.GAUSSIAN
    adjustment_model: AdjustmentModels = AdjustmentModels.ROBUST_LEAST_SQUARES
    # ROBUST_LEAST_SQUARES: when set, every user constraint (least_squares_strategy.constraints)
    # weighs this many times the data's own information on its parameter -- the diagonal of
    # the weighted data normal matrix, at each iteration -- instead of 1 / sigma^2. For a fit
    # whose constraints must be reproduced, not traded against the data: sigma-based weights
    # are capped at 1e8 (DesignMatrix.get_constraints_normal_eq floors sigma at 1e-4), which
    # thousands of daily epochs outweigh (a velocity's data weight reaches ~1e11). None keeps
    # the sigma-based weights. The internal (stabilising) constraints are not affected.
    constraint_data_ratio: Optional[float] = None
    # NOISE_COVARIANCE_GLS: compute the colored and white variance factors of the GLS
    # (costs one n x n triangular inverse per component)
    noise_variance_factors: bool = False
    # NOISE_COVARIANCE_GLS: minimum white noise (sigma, in mm) imposed in every fit of the noise model
    noise_white_floor_mm: float = 0.5
    # NOISE_COVARIANCE_GLS: detection of periodic terms, 'joint' (joint harmonic fit) or 'stepwise' (stepwise
    # grid search, kept for comparison)
    noise_detection: str = 'joint'
    # NOISE_COVARIANCE_GLS: SNR threshold of the detection of periodic terms; None = the default of the method
    # (8 for the joint harmonic fit, where it is also the misfit-ratio threshold of the final check; 7 for the
    # stepwise grid search)
    noise_snr_min: Optional[float] = None
    # NOISE_COVARIANCE_GLS, joint harmonic fit only: Tukey taper applied to the misfit before its FFT, to
    # control spectral leakage/sidelobes in the candidate search. 0 = no taper, rectangular window;
    # 0 < alpha <= 1 = taper fraction (1 = full Hann). Default 0.75
    noise_taper_alpha: float = 0.75
    # NOISE_COVARIANCE_GLS, joint harmonic fit only: shortest period searched, in days (the high-frequency
    # edge of the candidate search band -- lower = higher max frequency). None = the method's own default
    # (NoiseCovarianceSettings.jhf_p_min)
    noise_p_min_days: Optional[float] = None
    # NOISE_COVARIANCE_GLS: the stochastic_signal (the part of the noise model collocation-predicted and
    # removed from the residuals) is the detected periodic terms plus the power-law components with spectral
    # index alpha >= this threshold; flatter power laws and the white noise stay in the residuals as noise.
    # Default 1.0 keeps flicker (alpha=1.0) and steeper (random walk, alpha up to 1.5) as signal, and white /
    # near-white noise (alpha=0.5, 0.75) as noise. Raise it (e.g. just above 1.0) to also treat flicker as
    # noise and keep only random-walk-like components as signal
    noise_signal_alpha_min: float = 1.0
    # NOISE_COVARIANCE_GLS: fit the power-law cross-spectrum model (cross_covariance.py) to the N-E/N-U/E-U
    # parameter cross-covariance (Cov(x_i, x_j) = K_i C_ij K_j'), reported per ETM parameter. Each component's
    # own GLS/noise-model fit is unaffected either way. Default False: the N-E/N-U/E-U cross-covariance is
    # instead approximated by borrowing the correlation of the daily residuals (sigma_ij = r * sigma_i * sigma_j)
    noise_cross_covariance: bool = False
    # NOISE_COVARIANCE_GLS: minimum data span (years, first to last solution) required to attempt a GLS fit;
    # below this, EtmEngine falls back to ROBUST_LEAST_SQUARES. Matches EtmStackerConfig.min_time_span and
    # clears the joint harmonic fit's own ~2-year floor for resolving the annual signal (jhf_min_cycles=2).
    # 0 disables this check.
    min_gls_time_span: float = 2.5
    # NOISE_COVARIANCE_GLS: minimum span_completion (%, fraction of days with data within the station's own
    # [first, last] window) required to attempt a GLS fit; below this (campaign-like stations) EtmEngine falls
    # back to ROBUST_LEAST_SQUARES. 0 disables this check.
    min_gls_span_completion: float = 20.0
    # constraints to apply to the fit
    constraints: List = field(default_factory=lambda: [])

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.covariance_function, dict):
            self.covariance_function = CovarianceFunction(self.covariance_function['value'])

        if isinstance(self.adjustment_model, dict):
            self.adjustment_model = AdjustmentModels(self.adjustment_model['value'])


@dataclass
class ModelingParameters(BaseDataClass):
    """Configuration for modeling parameters"""
    # default configuration for running the EtmEngine
    relaxation: np.ndarray = field(
        default_factory=lambda: np.array([0.5])
    )
    poly_terms: int = 2
    reference_epoch: float = 0
    frequencies: np.ndarray = field(
        default_factory=lambda: np.array([1 / 365.25, 1 / (365.25 / 2)])
    )
    periodic_status: PeriodicStatus = PeriodicStatus.AUTOMATICALLY_ADDED

    user_jumps: List[JumpParameters] = field(default_factory=lambda: [])
    earthquake_jumps: List[Earthquake] = field(default_factory=lambda: [])
    # if not all data is to be fit, introduce a time window
    data_model_window: List[List[float]] = None
    # type of adjustment strategy to use
    least_squares_strategy: LeastSquares = field(default_factory=LeastSquares)
    # pre-fit models to apply to the data before doing a fit
    prefit_models: List = field(default_factory=lambda: [])

    # floor_sigmas for returning coordinate uncertainties
    sigma_floor_h: float = 0.10
    sigma_floor_v: float = 0.15
    # minimum number of days between earthquakes
    earthquake_min_days: int = 15
    # minimum magnitude to consider adding jumps
    earthquake_magnitude_limit: int = 6.0
    # earthquakes to add to the fit even if they fall outside of earthquake_magnitude_limit
    earthquakes_cherry_picked: List[str] = field(default_factory=lambda: [])
    # flag to activste / deactivate checks between jumps
    check_jump_collisions: bool = True
    # minimum number of days between jumps
    jump_min_days: int = 5
    # how far back from the first observation earthquakes of at least pre_record_min_magnitude are still fit as
    # postseismic transients: a number of days (default 5 years) or a Date. This is the default for every caller
    # (PlotETM, web, scripts)
    post_seismic_back_lim: Union[int, Date] = 365 * 5
    # Smallest magnitude of an earthquake BEFORE the first observation that still gets a decay column (within
    # post_seismic_back_lim). 7 suits a free fit, where nothing else constrains a decay that started before the
    # record. The stacker sets it to its s-score magnitude limit (etm_builder.apply_config): an event the stack
    # models must have a column at every station the s-score admits, tied to its field where the station cannot
    # resolve it -- otherwise its signal lands in that station's velocity.
    pre_record_min_magnitude: float = 7.0
    # Second, independent filter on the same pre-first-observation earthquakes
    # post_seismic_back_lim admits -- and ONLY on those. An event inside the observation
    # window is never touched by this: the station recorded the transient, separating it
    # from the station's velocity is precisely what a joint fit (and, in the stacker, the
    # shared postseismic field) is for, and dropping the column would throw that away.
    #
    # For an event the station missed entirely, the question is different. Its
    # log(1 + dt/tau) column over the station's own span may carry no information the
    # constant and velocity terms do not already carry, in which case fitting it does not
    # recover any postseismic signal -- it only hands an arbitrary share of the velocity
    # to a parameter that cannot be determined, and (in the stacker) keeps the station
    # out of the interseismic field entirely, since etm_builder.create_station reads
    # is_interseismic off the first geophysical jump.
    #
    # This is the minimum fraction of such a column's own variance that must SURVIVE
    # projecting out a constant and a linear trend in t over that station's epochs --
    # i.e. how much of it is not already a straight line. Below this, the term is dropped
    # from the jump table (JumpManager._load_earthquake_jumps).
    #
    # Measured as separability rather than as elapsed time because the decay is
    # logarithmic and so never saturates: how long ago the event was does not decide
    # this, the ratio of the span's end to its start (both measured from the event) does.
    # A station that came online 3 years after an event and then ran for 10 retains real
    # curvature; one that came online 4 years after an event and ran for 2.6 does not,
    # even though the elapsed times are nearly the same. 0 disables the filter, fitting
    # every event back to the post_seismic_back_lim window however flat its column.
    #
    # On by default because this governs a STANDALONE fit, where an unresolvable column
    # has nothing to gain and a lot to cost: nothing outside this station can supply the
    # amplitude, so the column only takes an arbitrary share of the velocity. Measured
    # on real stations (-post_back 1990/01/01, -cond 8), it is a no-op wherever the
    # column carries curvature and a large correction where it does not -- ecu.jnec
    # 11.83/53.23/-15.33 -> 9.05/8.68/-3.81 mm/yr with its sigmas 8x better, while
    # igs.qui4 and per.lb01 are untouched.
    #
    # The ETM stacker deliberately turns this OFF
    # (EtmStackerConfig.postseismic_min_separability defaults to 0 and is pushed down
    # here by etm_builder.apply_config). There the trade reverses: dropping a column
    # does not drop its signal -- a flat log(1 + dt/tau) column still has a gradient,
    # which moves into the velocity and reads as an interseismic rate it is not -- and
    # it also strips the station of its postseismic parameter, and with it membership of
    # every postseismic constraint, removing the one route by which the shared field
    # could have supplied the amplitude and freed the velocity.
    postseismic_min_separability: float = 0.01

    # General status of the fit process
    status: FitStatus = FitStatus.PREFIT

    # master switches activating certain components
    fit_earthquakes: bool = True
    fit_generic_jumps: bool = True
    fit_metadata_jumps: bool = True
    fit_auto_detected_jumps: bool = False
    fit_auto_detected_jumps_method: str = 'dbscan'

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.periodic_status, dict):
            self.periodic_status = PeriodicStatus(self.periodic_status['value'])

        if isinstance(self.status, dict):
            self.status = FitStatus(self.status['value'])

        if isinstance(self.least_squares_strategy, dict):
            self.least_squares_strategy = LeastSquares(**self.least_squares_strategy)

        if isinstance(self.post_seismic_back_lim, dict):
            self.post_seismic_back_lim = Date(**self.post_seismic_back_lim)

        # Convert lists to numpy arrays if needed
        array_fields = ['relaxation', 'frequencies']
        for field_name in array_fields:
            value = getattr(self, field_name)
            if isinstance(value, list):
                setattr(self, field_name, np.array(value))

        for i, eq in enumerate(self.earthquake_jumps):
            if isinstance(eq, dict):
                self.earthquake_jumps[i] = Earthquake(**eq)

        for i, uj in enumerate(self.user_jumps):
            if isinstance(uj, dict):
                self.user_jumps[i] = JumpParameters(**uj)

    def get_observation_mask(self, time_vector):
        """apply the observation mask to know which observations to consider during fitting"""
        if self.data_model_window:
            mask = np.zeros(time_vector.shape).astype(bool)
            for win in self.data_model_window:
                mask[np.logical_and(time_vector > win[0], time_vector < win[1])] = True

            if ~np.any(mask):
                raise EtmException('Fit window yielded a null observation vector. Check your fit window dates '
                                   'and the available station data.')
        else:
            mask = np.ones(time_vector.shape).astype(bool)

        return mask

    def get_user_jump(self,
                      date: Union[Date, datetime],
                      jump_type: JumpType) -> Union[JumpParameters, None]:
        """obtain a jump from the database jump config using date and type"""

        for jump_params in self.user_jumps:
            if jump_params.date == date:
                # dates match, check types
                if (jump_params.jump_type == jump_type or
                        (jump_type == JumpType.REFERENCE_FRAME and
                         jump_params.jump_type == JumpType.MECHANICAL_MANUAL)):
                    # types match exactly, so it is the jump being looked for
                    return jump_params
                elif (jump_params.jump_type >= JumpType.COSEISMIC_JUMP_DECAY
                      and jump_type >= JumpType.COSEISMIC_JUMP_DECAY):
                    # a geophysical jump with a change in behavior, return it to the caller
                    return jump_params
        return None


@dataclass
class StationMetadata(BaseDataClass):
    # @ todo: add station monument and station type to the metadata
    name: str = ''
    country_code: str = ''
    lat: np.ndarray = field(default_factory=lambda: np.array([0]))
    lon: np.ndarray = field(default_factory=lambda: np.array([0]))
    height: np.ndarray = field(default_factory=lambda: np.array([0]))
    auto_x: np.ndarray = field(default_factory=lambda: np.array([6378137.]))
    auto_y: np.ndarray = field(default_factory=lambda: np.array([0]))
    auto_z: np.ndarray = field(default_factory=lambda: np.array([0]))
    first_obs: Date = Date(year=1980, doy=1)
    last_obs: Date = Date(datetime=datetime.now())
    max_dist: float = 20.0
    station_information: list = field(default_factory=lambda: [])

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to Date objects if needed
        if isinstance(self.first_obs, dict):
            self.first_obs = Date(**self.first_obs)

        if isinstance(self.last_obs, dict):
            self.last_obs = Date(**self.last_obs)

        if isinstance(self.station_information, list):
            for i, stn in enumerate(self.station_information):
                self.station_information[i] = StationInfoRecord(stn['NetworkCode'], stn['StationCode'], _record=stn)

        # Convert lists to numpy arrays if needed
        array_fields = ['lat', 'lon', 'height', 'auto_x', 'auto_y', 'auto_z']
        for field_name in array_fields:
            value = getattr(self, field_name)
            if isinstance(value, list) or isinstance(value, tuple):
                setattr(self, field_name, np.array(value))


@dataclass
class SolutionOptions(BaseDataClass):
    solution_type: SolutionType = SolutionType.PPP
    stack_name: str = 'ppp'
    project: str = '' # to store the project name for GAMIT solutions
    filename: str = '' # to store the filename location if SolutionType is NGL
    format: str = ('fyear', 'x', 'y', 'z') # default format reader for the filename

    def __post_init__(self):
        super().__post_init__()

        # Convert dict to custom objects
        if isinstance(self.solution_type, dict):
            self.solution_type = SolutionType(self.solution_type['value'])

# @ todo: analyze if this class belongs inside of modeling
@dataclass
class ValidationRules(BaseDataClass):
    """Configuration for validation rules"""
    max_relaxation_amplitude: float = 100.0  # meters (inflated after tests from 4 to 100)
    min_solutions_for_etm: int = 4
    min_data_for_jump: int = 50  # data points
    max_condition_number: float = 8 # log10 of the condition number


