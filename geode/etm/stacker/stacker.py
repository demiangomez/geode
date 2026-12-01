"""
ETM Stacker main class.
"""

import logging
from typing import List, Dict, Set
import numpy as np
from tqdm import tqdm

from . import console
from . import etm_builder
from .data_classes import (
    EtmStackerConfig, NormalEquations, Station, EtmStackerField
)
from .earthquake_catalog import EarthquakeCatalogMixin
from .exceptions import EtmStackerException
from .normal_equations import NormalEquationsMixin
from .solver import SolverMixin
from .diagnostics import DiagnosticsMixin
from .grid_system import GridSystem
from .types import ConstraintType
from .constraints import ConstraintRegistry
from .constraints import sparse as sparse_constraint
from ..core.etm_engine import EtmEngine
from ..core.data_classes import Earthquake
from ...dbConnection import Cnn
from ...Utils import stationID, print_yellow

logger = logging.getLogger(__name__)


class EtmStacker(EarthquakeCatalogMixin, NormalEquationsMixin, SolverMixin, DiagnosticsMixin):
    """Orchestrates station/earthquake bookkeeping, the stacking solve, and diagnostics.

    The actual work is split across sibling modules, each mixed in or called explicitly:
      - etm_builder.py: per-station ETM construction (called directly, not mixed in --
        it's a plain function of its inputs, with no `self` access, so it can be handed
        to a multiprocessing pool one station at a time -- see add_stations_parallel).
      - earthquake_catalog.py (EarthquakeCatalogMixin): which earthquakes are modeled and
        the constraints that follow from them.
      - normal_equations.py (NormalEquationsMixin): per-station normal equations and their
        assembly into the system.
      - solver.py (SolverMixin): the linear solve and result extraction.
      - diagnostics.py (DiagnosticsMixin): interactive/plotting helpers.
    """

    def __init__(self, config: EtmStackerConfig = None):

        # Core data
        self.stations: List[Station] = []
        self.sparse_stations: List[Station] = []
        self.normal_equations: List[NormalEquations] = []
        self.earthquakes: List[Earthquake] = []
        self.collided_earthquakes: Set[str] = set()  # IDs of earthquakes that lost collision check

        # Constraint management
        self.constraint_registry: ConstraintRegistry = ConstraintRegistry()

        # Grid system
        self.grids: GridSystem = GridSystem((0, 0))

        # Configuration
        if config is None:
            self.config = EtmStackerConfig()
        else:
            self.config = config

        # System normal equations
        self.total_parameters: int = 0
        self.total_equations: int = 0
        self.total_constraints: int = 0
        self.variance: float = 0.

        # Results
        self.solved: bool = False
        # True when the station set has changed since build_system last ran, so the
        # grids and constraints no longer match self.stations. Every station's
        # vertical_response is produced by one SVD over the whole station set, so a
        # membership change invalidates all of them at once -- solving in that state
        # fails inside the vertical interpolant with a shape mismatch rather than
        # quietly carrying a dead site, which is why solve() refuses instead.
        self.system_stale: bool = False
        self.solution: np.ndarray = np.array([])
        self.covariance: np.ndarray = np.array([])

        # interpolated fields
        self.fields: List[EtmStackerField] = []

        # to save the command history applied to the stacker instance
        self.command_history: List[str] = []
        # to store the name of the current pickle (without extension)
        self.filename: str = ''

        self.print_config()

    def print_config(self):
        """Report the settings this run will use, as the run's opening phase."""
        from ...pyDate import Date

        console.phase('configuration')
        if self.filename:
            console.result('Session', self.filename)
        console.result('Earthquake magnitude limit', f'{self.config.earthquake_magnitude_limit}')
        if isinstance(self.config.post_seismic_back_lim, Date):
            console.result('Postseismic events considered from',
                           self.config.post_seismic_back_lim.yyyyddd())
        else:
            console.result('Postseismic events considered back',
                           f'{self.config.post_seismic_back_lim / 365:.1f} yr from station start')
        console.result('Postseismic separability limit',
                       f'{self.config.postseismic_min_separability:g}')
        console.result('Relaxation constants [yr]',
                       ', '.join(f'{r:.3f}' for r in self.config.relaxation))
        if self.config.earthquakes_cherry_picked:
            console.result('Cherry-picked events',
                           f'{len(self.config.earthquakes_cherry_picked)}')
        console.result('Max condition number [log10]', f'{self.config.max_condition_number}')

        console.result('Interseismic sigmas h/v [mm/yr]',
                       f'{self.config.interseismic_h_sigma * 1000.:g} / '
                       f'{self.config.interseismic_v_sigma * 1000.:g}')
        console.result('Vertical velocity prior sigma [mm/yr]',
                       f'{self.config.vertical_velocity_sigma * 1000.:g}')
        console.result('Coseismic sigmas h/v [mm]',
                       f'{self.config.coseismic_h_sigma * 1000.:g} / '
                       f'{self.config.coseismic_v_sigma * 1000.:g}')
        console.result('Postseismic sigmas h/v [mm]',
                       f'{self.config.postseismic_h_sigma * 1000.:g} / '
                       f'{self.config.postseismic_v_sigma * 1000.:g}')
        console.result('Postseismic non-source sigmas h/v [mm]',
                       f'{self.config.postseismic_nonsource_h_sigma * 1000.:g} / '
                       f'{self.config.postseismic_nonsource_v_sigma * 1000.:g}')
        console.result('Data-gap sigmas h/v [mm]',
                       f'{self.config.gap_h_sigma * 1000.:g} / '
                       f'{self.config.gap_v_sigma * 1000.:g}')
        console.result('Source own-data sigma limit [mm]',
                       f'{self.config.source_sigma_limit * 1000.:g}')
        console.result('Station weight scale', f'{self.config.station_weight_scale:g}')

        console.result('Vertical interpolation', self.config.vertical_method)
        if self.config.vertical_method == 'spline2d':
            console.result('Spline2d tension', f'{self.config.tension:g}')
        else:
            console.result('Vertical load radius [km]', f'{self.config.vertical_load_radius:g}')

        console.result('Station inclusion',
                       f'>= {self.config.min_time_span:g} yr span, '
                       f'>= {self.config.min_span_completion:g}% complete')
        console.result('Sparse-station constraints',
                       'on' if self.config.sparse_constraints_enabled else 'off')
        console.result('GLS for every station',
                       'on' if self.config.gls_for_all_stations else 'off')
        console.result('Parallel workers', f'{self.config.parallel_workers}')

    def add_station(self, cnn: Cnn, network_code: str, station_code: str,
                    json_folder: str = None,
                    save_json_folder: str = None):
        """Build one station's ETM and fold it into the stack.

        Leaves the system stale: the new station has no vertical_response yet (that is
        computed for the whole set at grid-build time) and no constraint references it.
        Call build_system again before solving -- EtmStackerShell.do_add_station does
        both.
        """
        # Build ETM
        # unconstrained_etm (Step 1's own fit, robust-least-squares) isn't used here: a
        # sparse station gets its own dedicated, GLS-fit free fit instead -- see below.
        etm, _, reason = etm_builder.build_etm(self.config, cnn, network_code, station_code,
                                               json_folder, save_json_folder)
        if etm is None:
            return {'station': f'{network_code}.{station_code}', 'role': 'dropped',
                    'reason': reason, 'span': 0., 'completion': 0., 'nobs': 0}
        record = self._add_built_station(etm, network_code, station_code)
        self.system_stale = True
        self.solved = False
        return record

    def add_stations_parallel(self, cnn: Cnn, stnlist: List[dict],
                              json_folder: str = None, save_json_folder: str = None):
        """Same end result as calling add_station for every entry in stnlist, but builds
        each station's ETM (etm_builder.build_etm -- the slow DB-fetch + least-squares
        step, especially with config.gls_for_all_stations) across
        config.parallel_workers worker processes instead of one at a time, using plain
        local multiprocessing (not com/PlotETM.py's dispy/pyJobServer cluster: that
        pattern dispatches to whatever gnss_data.cfg's node_list says, which here is a
        separate machine set up for something else entirely -- this is "all available
        cores" of the machine the stacker itself is running on).

        Folding a built ETM into self.stations/self.sparse_stations/
        self.normal_equations/self.total_parameters always happens here, serially, in
        this (the main) process -- see etm_builder's own module docstring on why that
        split (worker builds, caller folds) is deliberate. pool.imap (not
        imap_unordered) preserves stnlist's order, so which stations end up in
        self.stations and their parameter_range assignment is identical regardless of
        parallel_workers.

        cnn is used directly only when config.parallel_workers <= 1 (falls back to the
        ordinary serial add_station loop below); otherwise each worker opens its own
        fresh connection (see etm_builder.build_station_job) since a connection opened
        here, before forking, must never be reused by a worker process.
        """
        console.phase('station ETMs')
        console.info(f'Building {len(stnlist)} station ETM(s) on '
                     f'{max(1, self.config.parallel_workers)} process(es). '
                     f'Per-station detail: -etm_verbosity info')

        records = []

        if self.config.parallel_workers <= 1:
            for stn in tqdm(stnlist, ncols=console.WIDTH, desc='   building', unit='stn',
                            disable=None):
                records.append(self.add_station(cnn, stn['NetworkCode'], stn['StationCode'],
                                                json_folder, save_json_folder))
            self._report_station_builds(records)
            return

        import multiprocessing as mp

        jobs = [(self.config, stn['NetworkCode'], stn['StationCode'], json_folder, save_json_folder)
                for stn in stnlist]

        ctx = mp.get_context('fork')
        with ctx.Pool(processes=self.config.parallel_workers) as pool:
            for network_code, station_code, etm, error, reason in tqdm(
                    pool.imap(etm_builder.build_station_job, jobs), total=len(jobs),
                    ncols=console.WIDTH, desc='   building', unit='stn', disable=None):
                name = f'{network_code}.{station_code}'
                if error is not None:
                    tqdm.write(print_yellow(f'   ! worker exception building {name}:\n{error}'))
                if etm is None:
                    records.append({'station': name, 'role': 'dropped', 'reason': reason,
                                    'span': 0., 'completion': 0., 'nobs': 0})
                    continue
                records.append(self._add_built_station(etm, network_code, station_code,
                                                      note=reason))

        self._report_station_builds(records)

    def _report_station_builds(self, records: List[dict]) -> None:
        """Summarise a whole build phase in one place.

        Only stations that did something other than join the stack as an ordinary full
        station get a row: being included is the default and needs no line, while being
        set aside as sparse, dropped for a short span, or failing outright is the part
        worth reading. The counts above the table are what you actually check.
        """
        records = [r for r in records if r]
        roles = [r['role'] for r in records]
        interseismic = sum(1 for r in records
                           if r['role'] == 'full' and r.get('interseismic'))

        console.result('Full stations',
                       f'{roles.count("full")}  ({interseismic} constrain the '
                       f'interseismic field)')
        console.result('Sparse stations', f'{roles.count("sparse")}')
        console.result('Dropped', f'{roles.count("dropped") + roles.count("skipped")}')

        # A full station that still carries a note (a rank-deficient first attempt, a
        # zero-tie retry) belongs here too: it did join the stack, but not cleanly, and
        # that is exactly what gets lost when the only report is a count.
        notable = [r for r in records if r['role'] != 'full' or r['reason']]
        if notable:
            console.step('stations needing a second look')
            console.table(
                ['station', 'outcome', 'span[yr]', 'compl[%]', 'nobs', 'reason'],
                [[r['station'], r['role'], f'{r["span"]:.1f}', f'{r["completion"]:.0f}',
                  f'{r["nobs"]}', r['reason']] for r in notable],
                align='llrrrl')

    def _add_built_station(self, etm: EtmEngine, network_code: str, station_code: str,
                           note: str = '') -> dict:
        """Fold an already-built ETM (etm_builder.build_etm's result) into the stack:
        the min_time_span/sparse checks, Station creation, and (for a full station) its
        normal equations -- shared by add_station (serial) and add_stations_parallel.

        Returns a record of what happened to this station rather than printing it. With
        eight workers running, one line per station per decision produced an interleaved
        stream nobody could read; the caller collects these and reports them as one
        table once the phase is done.
        """
        span = float(etm.solution_data.time_vector[-1] - etm.solution_data.time_vector[0])
        completion = float(etm.solution_data.span_completion)
        record = {'station': f'{network_code}.{station_code}', 'span': span,
                  'completion': completion, 'nobs': int(etm.solution_data.solutions),
                  'role': 'full', 'reason': note}

        def add_reason(text: str) -> None:
            record['reason'] = f'{record["reason"]}; {text}' if record['reason'] else text

        if span < self.config.min_time_span:
            record['role'] = 'dropped'
            add_reason(f'span {span:.1f} yr < {self.config.min_time_span:g} yr')
            return record

        if completion < self.config.min_span_completion:
            record['role'] = 'sparse'
            add_reason(f'completion {completion:.1f}% '
                       f'< {self.config.min_span_completion:g}%')
        is_sparse = record['role'] == 'sparse'

        # Create station
        station = etm_builder.create_station(etm)
        record['interseismic'] = station.is_interseismic

        if is_sparse:
            # station.free_fit is NOT built here, even when sparse_constraints_enabled:
            # it needs a model-validity date (see constraints/sparse.station_validity_date),
            # which needs every station added and constraints registered -- neither is
            # true yet at this point in the add_station loop. build_system() builds it
            # once that's available.
            self.sparse_stations.append(station)
            return record

        # Create normal equations
        neq = self._create_normal_equations(station)

        # Store
        self.stations.append(station)
        self.normal_equations.append(neq)

        return record

    def remove_station(self, station_id: str):
        """Drop a station from the stack, leaving the system stale.

        The parameter renumbering below is enough to make the normal equations
        consistent again, but the grids are not: each station's vertical_response comes
        from an SVD over the whole station set, so after a removal they are all the
        wrong length and the vertical interpolant fails. build_system has to run again
        before the next solve -- EtmStackerShell.do_remove_station does both.
        """
        # sparse stations are observation-only (no owned parameters), so removal
        # is immediate -- no normal_equations/parameter_range renumbering needed
        for i, station in enumerate(self.sparse_stations):
            if stationID(station) == station_id:
                self.sparse_stations.pop(i)
                tqdm.write(f'   Removed sparse station {station_id}')
                self.solved = False
                self.system_stale = True
                return

        for i, station in enumerate(self.stations):
            if stationID(station) == station_id:
                removed_param_count = station.normal_equations.parameter_count
                removed_eq_count = station.normal_equations.equation_count
                self.total_parameters -= removed_param_count
                self.total_equations -= removed_eq_count
                self.normal_equations.pop(i)
                self.stations.pop(i)
                # remove from the parameter range the station that has been removed;
                # this is applied to any stations that come after the removed site
                for station_after in self.stations[i:]:
                    station_after.normal_equations.parameter_range -= removed_param_count
                    station_after.normal_equations.parameter_start_idx -= removed_param_count
                break

        self.solved = False
        self.system_stale = True

    def promote_sparse_stations(self, station_ids: List[str] = None) -> List[str]:
        """Move sparse stations into the full set, so each owns trajectory parameters.

        The same thing min_span_completion = 0 does at build time (_add_built_station
        sends a station below it to sparse_stations), but without re-fitting anything:
        a sparse station's ETM is built by exactly the same path as a full one, so the
        only thing it lacks is its own normal equations. This exists so the question of
        whether the completeness gate earns its place can be answered on one built
        session instead of two, which under gls_for_all_stations is minutes rather than
        a second full rebuild.

        station_ids (network.station) promotes a subset; None promotes all of them.
        Returns the ids promoted.

        Appends at the end of self.stations, so every existing station keeps its
        parameter range -- _create_normal_equations numbers each new station from the
        running total and nothing before it moves.

        Leaves the system stale: the grids and each station's vertical_response come
        from an SVD over the full-station set, and the constraints were built from it
        too, so build_system(cnn) has to run again before the next solve.
        """
        if station_ids is None:
            promote = list(self.sparse_stations)
        else:
            wanted = set(station_ids)
            promote = [stn for stn in self.sparse_stations if stationID(stn) in wanted]
            missing = wanted - {stationID(stn) for stn in promote}
            if missing:
                tqdm.write(print_yellow(f'   ! not in sparse_stations: '
                                        f'{", ".join(sorted(missing))}'))

        if not promote:
            return []

        # Filtered by identity, not equality: Station is a dataclass with numpy-array
        # fields, so its generated __eq__ raises on an ambiguous array truth value and
        # list.remove() is not safe here.
        chosen = {id(stn) for stn in promote}
        self.sparse_stations = [stn for stn in self.sparse_stations
                                if id(stn) not in chosen]

        for station in promote:
            self.stations.append(station)
            self.normal_equations.append(self._create_normal_equations(station))

        self.solved = False
        self.system_stale = True

        names = [stationID(stn) for stn in promote]
        console.result('Promoted to full stations',
                       f'{len(names)}: {", ".join(names)}')
        return names

    def build_system(self, cnn: Cnn = None):
        """Build (or rebuild) the shared system from the current station set.

        Safe to call again after add_station or remove_station, and much cheaper than a
        fresh run: the per-station ETMs are the expensive part and this does not touch
        them. What it redoes is everything that depends on WHICH stations are in the
        stack -- the interpolation grids and every station's vertical_response, the
        constraint objects, and each event's fault geometry.

        cnn is only required when self.config.sparse_constraints_enabled AND there are
        sparse stations to build for: it's needed for each one's model-validity-windowed
        free fit, which can only happen now (once constraints are registered below) --
        see constraints.sparse.build_sparse_free_fits. At min_span_completion = 0 nothing
        is sparse, so the flag costs nothing and no cnn is needed.
        """
        console.phase('shared system')

        console.step('interpolation grids')
        self.grids = GridSystem.create_from_stations(self.stations,
                                                     grid_spacing=self.config.grid_spacing,
                                                     grid_load_radius=self.config.vertical_load_radius,
                                                     method=self.config.vertical_method,
                                                     tension=self.config.tension,
                                                     extent_stations=self.sparse_stations)

        # Sparse stations are not part of the GridSystem's own construction (they anchor
        # neither grids_origin nor the vertical-response solve), so create_from_stations
        # never assigns them one and they keep Station.projected_coords' (0., 0.) default.
        # Nothing reads it for a sparse station today -- dedup_colocated_stations, the one
        # consumer that would collapse them all onto the origin, is only ever handed full
        # stations -- but leaving 23 stations sitting on the origin is a trap for the next
        # caller. Project them through the same transform the grids use.
        for station in self.sparse_stations:
            x, y = self.grids.transform_coordinate(station.lon, station.lat)
            station.projected_coords = (float(x), float(y))

        console.step('constraints')
        self._register_constraints()

        # 3b. Apply any non-default Okada regularization weight to every constraint just
        # built, so config.*_sw_okada_h_weight/v_weight take effect from the start of a
        # run instead of needing the interactive okada_weights command afterward. Each
        # type (coseismic/postseismic) is applied separately and is a no-op (and silent)
        # at the SWOkada-internal default (0.0, 0.0) -- see data_classes.py for why they
        # aren't meant to share one value.
        if (self.config.coseismic_sw_okada_h_weight != 0.0 or
                self.config.coseismic_sw_okada_v_weight != 0.0):
            self.update_okada_weights(self.config.coseismic_sw_okada_h_weight,
                                      self.config.coseismic_sw_okada_v_weight,
                                      constraint_type='coseismic')
        if (self.config.postseismic_sw_okada_h_weight != 0.0 or
                self.config.postseismic_sw_okada_v_weight != 0.0):
            self.update_okada_weights(self.config.postseismic_sw_okada_h_weight,
                                      self.config.postseismic_sw_okada_v_weight,
                                      constraint_type='postseismic')

        # Sparse stations' validity-windowed free fits (needs station_list, populated
        # by _register_constraints above).
        #
        # Gated on there being sparse stations as well as on the flag: with
        # min_span_completion = 0 nothing is ever classified sparse, so the flag is left
        # on while there is no work to do, and demanding a cnn for it raised on a
        # build_system() call that needed no database at all.
        if self.config.sparse_constraints_enabled and self.sparse_stations:
            console.step('sparse-station free fits')
            if cnn is None:
                raise EtmStackerException(
                    'build_system: sparse_constraints_enabled is True and there are '
                    f'{len(self.sparse_stations)} sparse station(s), but no cnn was '
                    'given (needed to build each one\'s free fit)')
            sparse_constraint.build_sparse_free_fits(self, cnn)

        self.system_stale = False

    def get_constraint_summary(self) -> Dict:
        """Get summary of constraint system."""
        return self.constraint_registry.get_constraint_summary()

    def update_nonsource_weights(self, h_sigma: float, v_sigma: float):
        """
        Set the sigma [m] of every PostseismicConstraint's non-source rows (ADR-0018), and
        the session config's postseismic_nonsource_h_sigma / _v_sigma with it, so a
        constraint added later (add_event) gets the same. update_weights changes the
        source rows only. Takes effect at the next solve(), which collects the rows again;
        until then the stored solution is marked as not current (solved = False), so plot
        and interpolate_fields_to_grid do not use it.
        """
        self.config.postseismic_nonsource_h_sigma = h_sigma
        self.config.postseismic_nonsource_v_sigma = v_sigma
        constraints = self.constraint_registry.constraints['postseismic']
        for constraint in constraints:
            tqdm.write(f'Updating non-source sigma for {constraint.short_description()}: '
                       f'h={constraint.nonsource_h_sigma * 1000:.2f}mm -> {h_sigma * 1000:.2f}mm  '
                       f'v={constraint.nonsource_v_sigma * 1000:.2f}mm -> {v_sigma * 1000:.2f}mm')
            constraint.nonsource_h_sigma = h_sigma
            constraint.nonsource_v_sigma = v_sigma
        if not constraints:
            tqdm.write('update_nonsource_weights: no postseismic constraints found')

        self.solved = False

    # update_weights: the config fields a type-wide call writes, per registry key
    # (h, v). vertical_velocity has one sigma; its horizontal is always infinite.
    _CONFIG_SIGMA_FIELDS = {
        'interseismic': ('interseismic_h_sigma', 'interseismic_v_sigma'),
        'vertical_velocity': (None, 'vertical_velocity_sigma'),
        'coseismic': ('coseismic_h_sigma', 'coseismic_v_sigma'),
        'postseismic': ('postseismic_h_sigma', 'postseismic_v_sigma'),
        'gap': ('gap_h_sigma', 'gap_v_sigma'),
    }

    def update_weights(self, event_id: str = None, relax: float = None, constraint_type: str = None,
                       h_sigma: float = None, v_sigma: float = None):
        """
        Set the sigma [m] of the matching constraints: every constraint of constraint_type,
        narrowed by event_id and relax when given; with neither a type nor an event, every
        constraint of every type.

        A type-wide call (no event_id) also writes the session config's sigma for that
        type (_CONFIG_SIGMA_FIELDS), so a constraint built later from the config -- an
        event added with add_event, a sparse station's ties -- gets the same sigma. A call
        narrowed to one event changes that event's constraints only and leaves the config
        alone. For postseismic this is the source rows; update_nonsource_weights sets the
        non-source rows.
        """
        if h_sigma is None or v_sigma is None:
            raise ValueError('update_weights: h_sigma and v_sigma are both required')

        apply_to = []
        # registry keys whose config sigma this call sets
        type_wide = []

        if constraint_type and not event_id:
            # only constraint type was given
            apply_to = self.constraint_registry.constraints[constraint_type]
            type_wide = [constraint_type]
        elif constraint_type and event_id and relax:
            # constraint type, event and relax
            for constraint in self.constraint_registry.constraints[constraint_type]:
                if constraint.constraint_type in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
                    if constraint.event.id == event_id and constraint.relaxation == relax:
                        apply_to += [constraint]
        elif constraint_type and event_id and not relax:
            # no relax
            for constraint in self.constraint_registry.constraints[constraint_type]:
                if constraint.constraint_type in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
                    if constraint.event.id == event_id:
                        apply_to += [constraint]
        elif event_id and relax and not constraint_type:
            # event and relax but no constraint type (but implicitly is postseismic)
            for constraint in self.constraint_registry.constraints['postseismic']:
                if constraint.event.id == event_id and constraint.relaxation == relax:
                    apply_to += [constraint]
        elif event_id and not constraint_type and not relax:
            # only event id
            for constraint in (self.constraint_registry.constraints['coseismic'] +
                               self.constraint_registry.constraints['postseismic']):
                if constraint.event.id == event_id:
                    apply_to += [constraint]
        else:
            # nothing given, apply to all. constraints maps each type to a list, so
            # flatten it: iterating .values() handed the loop below lists, not constraints.
            type_wide = list(self.constraint_registry.constraints.keys())
            apply_to = [constraint for key in type_wide
                        for constraint in self.constraint_registry.constraints[key]]

        # do the thing
        for constraint in apply_to:
            tqdm.write(f'Updating sigma for {constraint.short_description()}: '
                       f'h={constraint.h_sigma*1000:.2f}mm -> {h_sigma*1000:.2f}mm  '
                       f'v={constraint.v_sigma*1000:.2f}mm -> {v_sigma*1000:.2f}mm')
            constraint.update_weights(h_sigma, v_sigma)

        for key in type_wide:
            h_field, v_field = self._CONFIG_SIGMA_FIELDS.get(key, (None, None))
            if h_field is not None:
                setattr(self.config, h_field, h_sigma)
            if v_field is not None:
                setattr(self.config, v_field, v_sigma)

        if not apply_to:
            tqdm.write('update_weights: no matching constraints found')

        self.solved = False

    def update_okada_weights(self, h_weight: float, v_weight: float,
                              event_id: str = None, relax: float = None,
                              constraint_type: str = None) -> int:
        """
        Update SW-Okada regularization weights on coseismic/postseismic constraints.

        Sets _sw_okada_h_weight and _sw_okada_v_weight on all matching constraints.
        The LOO coefficient cache is cleared automatically on the next solve() call.

        Parameters
        ----------
        h_weight : float
            New horizontal Okada regularization weight.
        v_weight : float
            New vertical Okada regularization weight.
        event_id : str, optional
            If given, only constraints for this earthquake are updated.
        relax : float, optional
            If given together with event_id, only the postseismic constraint with
            this relaxation constant is updated.
        constraint_type : str, optional
            'coseismic' or 'postseismic'. If given, restricts to that type only
            (independent of event_id/relax) -- e.g. constraint_type='postseismic'
            with no event_id updates every postseismic constraint, any event, any
            relaxation, without touching coseismic. If omitted, both types are
            candidates, same as before this parameter existed.

        Returns
        -------
        int
            Number of constraints updated.
        """
        if constraint_type:
            candidates = self.constraint_registry.constraints[constraint_type]
        else:
            candidates = (self.constraint_registry.constraints['coseismic'] +
                         self.constraint_registry.constraints['postseismic'])

        apply_to = []
        for constraint in candidates:
            if event_id and constraint.event.id != event_id:
                continue
            if relax is not None and getattr(constraint, 'relaxation', None) != relax:
                continue
            apply_to.append(constraint)

        for constraint in apply_to:
            logger.info(f'Okada weights for {constraint.short_description()}: '
                        f'h={constraint.sw_okada_h_weight}->{h_weight}  '
                        f'v={constraint.sw_okada_v_weight}->{v_weight}')
            constraint.sw_okada_h_weight = h_weight
            constraint.sw_okada_v_weight = v_weight
            constraint.dislocation_model = None

        if apply_to:
            console.info(f'Okada regularization h={h_weight:g} v={v_weight:g} applied to '
                         f'{len(apply_to)} '
                         f'{constraint_type or "co/postseismic"} constraint(s)')
        else:
            console.warn('update_okada_weights: no matching constraints found')

        self.solved = False
        return len(apply_to)

