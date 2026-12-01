"""
Earthquake catalog bookkeeping for the stacker: which events are modeled, which
jumps/masks they contribute, and registering the coseismic/postseismic constraints
that follow from them.
"""

import logging
from typing import Dict, List, Tuple
import math
from datetime import datetime as _dt

import numpy as np
from tqdm import tqdm

from . import console

from . import etm_builder
from .constraints import (InterseismicConstraint, CoseismicConstraint, PostseismicConstraint,
                          VerticalVelocityConstraint, GapConstraint)
from .constraints import roles as roles_module
from .constraints.fault_geometry import FaultGeometry
from .exceptions import EtmStackerException
from ..core.data_classes import Earthquake
from ..core.s_score import batch_score_scan
from ..core.type_declarations import JumpType
from ...dbConnection import Cnn
from ...pyDate import Date
from ...pyOkada import Mask
from ...Utils import stationID, print_yellow

logger = logging.getLogger(__name__)


def _format_sigma(sigma: np.ndarray) -> str:
    """Own-data horizontal sigma for the console: the larger of East and North, in mm."""
    h = float(max(sigma[0], sigma[1]))
    if not np.isfinite(h):
        return 'singular'
    return f'{h * 1000:.0f} mm' if h < 1 else f'{h:.1f} m'


class EarthquakeCatalogMixin:
    """Mixed into EtmStacker: owns self.earthquakes / self.collided_earthquakes."""

    def prepare_earthquake_list(self, cnn: Cnn, stnlist: list) -> None:
        """
        Pre-compute the canonical earthquake list before any station ETMs are fitted.

        Scans every station in stnlist in one batched query (see
        core.s_score.batch_score_scan) with the configured magnitude_limit to find all
        events with s-score > 0.  Events provided
        via config.earthquakes_cherry_picked (--force) are merged on top without
        a magnitude-limit check (identical to per-station behaviour).

        The union is deduplicated by event ID, sorted, and collision-windowed using
        the same 10-day rule as _record_earthquakes.  Collision losers are excluded
        from cherry_picked entirely (they will not appear in any station ETM).
        Results are written to:
          - self.config.earthquakes_cherry_picked  (surviving event IDs only)
          - self.collided_earthquakes              (IDs of excluded losers, for bookkeeping)

        _record_earthquakes will therefore skip the collision step.
        """
        # date range for the scan
        if isinstance(self.config.post_seismic_back_lim, Date):
            sdate = self.config.post_seismic_back_lim
        else:
            # float = years back from station start; use conservative fallback
            sdate = Date(year=1975, doy=1)
        edate = Date(datetime=_dt.utcnow())

        console.phase('earthquake catalogue')
        console.info(f'Scanning {len(stnlist)} station(s) for events with '
                     f'mag >= {self.config.earthquake_magnitude_limit}')

        # Batch every station's coordinates into one query instead of one round-trip
        # per station -- with 70+ stations this was a meaningful fraction of this
        # function's own wall-clock time before the per-event ScoreTable cost even
        # starts.
        values_list = ', '.join(
            f"""('{stn['NetworkCode']}', '{stn['StationCode']}')""" for stn in stnlist
        )
        coords = {}
        if values_list:
            rs = cnn.query_float(
                f'SELECT "NetworkCode", "StationCode", lat, lon FROM stations '
                f'WHERE ("NetworkCode", "StationCode") IN ({values_list})',
                as_dict=True
            )
            for row in rs:
                coords[(row['NetworkCode'], row['StationCode'])] = (float(row['lat']), float(row['lon']))

        # s-score scan for every station at once -- batch_score_scan does the same
        # per-(station, event) scoring ScoreTable does, but in a single query instead of
        # one full scan of the earthquakes table per station (see its own docstring).
        scan_stations = []
        for stn in stnlist:
            net, code = stn['NetworkCode'], stn['StationCode']
            if (net, code) not in coords:
                console.warn(f'no coordinates for {net}.{code}, skipping')
                continue
            lat, lon = coords[(net, code)]
            scan_stations.append((net, code, lat, lon))

        candidate_events, event_stations = batch_score_scan(
            cnn, scan_stations, sdate, edate, self.config.earthquake_magnitude_limit)
        seen_ids = {eq.id for eq in candidate_events}

        console.result('Events passing the s-score scan', f'{len(candidate_events)} from '
                   f'{len(stnlist)} stations')

        # merge force (cherry-picked) events on top
        if self.config.earthquakes_cherry_picked:
            for eid in self.config.earthquakes_cherry_picked:
                if eid in seen_ids:
                    continue
                rows = cnn.query_float(
                    f"SELECT * FROM earthquakes WHERE id = '{eid}'", as_dict=True
                )
                if not rows:
                    console.warn(f'cherry-picked event {eid} not found in the database')
                    continue
                j = rows[0]
                has_fm = not math.isnan(float(j['strike1']))
                strike = [float(j['strike1']), float(j['strike2'])] if has_fm else []
                dip    = [float(j['dip1']),    float(j['dip2'])]    if has_fm else []
                rake   = [float(j['rake1']),   float(j['rake2'])]   if has_fm else []
                candidate_events.append(Earthquake(
                    id=j['id'],
                    lat=float(j['lat']), lon=float(j['lon']),
                    date=Date(datetime=j['date']),
                    depth=int(j['depth']),
                    magnitude=float(j['mag']),
                    location=j['location'],
                    strike=strike, dip=dip, rake=rake,
                    jump_type=JumpType.COSEISMIC_JUMP_DECAY
                ))
                seen_ids.add(eid)
                console.info(f'added cherry-picked event {eid}')

        candidate_events.sort()

        # Exclude events with no focal mechanism — SW-Okada requires strike/dip/rake
        no_fm = [e for e in candidate_events if not e.strike]
        if no_fm:
            console.result('Excluded, no focal mechanism', f'{len(no_fm)}: '
                       + ', '.join(e.id for e in no_fm))
            candidate_events = [e for e in candidate_events if e.strike]

        console.result('Candidate events', f'{len(candidate_events)}')

        # collision detection: exclude the smaller event whenever two events are
        # within 15 days of each other, regardless of ordering.
        collision_window_days = 15
        for i, event_i in enumerate(candidate_events):
            for j, event_j in enumerate(candidate_events):
                if i >= j:
                    continue
                days_apart = abs(event_i.date.fyear - event_j.date.fyear) * 365.25
                if days_apart <= collision_window_days:
                    # Only a true collision when both events affect at least one
                    # common station.  Two events close in time but in different
                    # regions (no shared stations) are independent and should
                    # remain in the stacker separately.
                    shared = (event_stations.get(event_i.id, set()) &
                              event_stations.get(event_j.id, set()))
                    if not shared:
                        tqdm.write(
                            f'  Events {event_i.id} and {event_j.id} are '
                            f'{days_apart:.1f} days apart but have no common '
                            f'stations — not a collision'
                        )
                        continue

                    if event_i.magnitude >= event_j.magnitude:
                        loser, winner = event_j, event_i
                    else:
                        loser, winner = event_i, event_j

                    if loser.id not in self.collided_earthquakes:
                        tqdm.write(
                            f'WARNING: Earthquake collision detected between '
                            f'{event_i.id} (M{event_i.magnitude:.1f}, {event_i.date.yyyyddd():s}) and '
                            f'{event_j.id} (M{event_j.magnitude:.1f}, {event_j.date.yyyyddd():s}) '
                            f'({days_apart:.1f} days apart). '
                            f'Keeping {winner.id}, excluding {loser.id}.'
                        )
                        self.collided_earthquakes.add(loser.id)

        if self.collided_earthquakes:
            console.result('Excluded, collisions', f'{len(self.collided_earthquakes)}: '
                       + ', '.join(sorted(self.collided_earthquakes)))

        # publish results — collision losers are excluded entirely, not zero-tied
        kept = [e.id for e in candidate_events if e.id not in self.collided_earthquakes]
        self.config.earthquakes_cherry_picked = kept
        console.result('Events to be modelled', f'{len(kept)} '
                   f'({len(self.collided_earthquakes)} excluded due to collisions)')

    def _record_earthquakes(self):

        # open connection to database
        cnn = Cnn('gnss_data.cfg')

        for stn in tqdm(self.stations, ncols=console.WIDTH, desc='   event masks',
                        unit='stn', disable=None):
            for jump in [jump for jump in stn.etm.jump_manager.jumps
                         if jump.is_geophysical() and jump.fit]:

                if jump.earthquake is None:
                    tqdm.write(f'Could not identify earthquake ID for station '
                               f'{stationID(stn)} for jump date {jump.date}')
                    continue

                if jump.earthquake not in self.earthquakes:
                    logger.info('Recording event ' + repr(jump))
                    self.earthquakes.append(jump.earthquake)
                    self.earthquakes.sort()

                # The mask is a property of the GRID, not of the event list, so it is
                # keyed off whether this grid has it rather than off whether the event
                # is new. build_system creates a fresh GridSystem every time it runs,
                # so on a rebuild (a station added or removed) every event is already
                # in self.earthquakes while the new grid has no masks at all -- tying
                # the two together left FaultGeometry reading an empty dict.
                if jump.earthquake.id not in self.grids.earthquake_masks:
                    lon, lat = self.grids.interpolation_geographic

                    mask = Mask(cnn, jump.earthquake.id)
                    s_score, p_score = mask.score(lat, lon)

                    # save the actual object to query it
                    self.grids.earthquake_masks[jump.earthquake.id] = (s_score > 0,
                                                                       p_score > 0, mask)

        # Collision detection was already performed in prepare_earthquake_list.
        # self.collided_earthquakes is pre-populated; no action needed here.

    def assign_postseismic_roles(self) -> List[str]:
        """
        Score whether each (station, event, relaxation) triple's own record determines
        the decay amplitude, drop the decay of any event no station resolves, and rebuild
        the normal equations without those columns. Returns the event ids dropped.

        See constraints/roles.py for what the score means and why deleting a column a
        station is sensitive to biases its velocity rather than cleaning it up.

        Why an event no station resolves is dropped rather than carried: every station
        would still hold a free decay column for it, tied to zero by BaseConstraint's
        fallback, and that is worse than it looks.

          - It is not neutral. The column stays nearly collinear with velocity, and the
            tie only bounds it to within its own sigma, so each such event can still
            absorb that much velocity -- times six to ten events per station in a
            catalogue reaching back to 1990.
          - It fakes information. constraints/separability.py reads a tightly-tied
            parameter as KNOWN, so the more unresolvable events are carried, the better
            a station's velocity looks separated from its decays. Exactly backwards.

        Dropping the column does not recover the transient -- that signal is in the data
        either way and still lands in the velocity. It stops the model claiming
        otherwise, which is the prerequisite for reporting the velocity's uncertainty
        honestly. A jump that also has a coseismic step keeps it: the step is observable
        whenever a station straddles the event, and is not collinear with a trend. Only
        the decay goes. And only for events no station resolves: a station that cannot
        resolve an event its neighbours can keeps its column and takes the amplitude from
        the field.

        The scores are stored on the stations rather than returned, because the consumer
        is constraints.postseismic.classify_station, which select_stations calls once
        per station per collect_constraints and has no route back to the stacker.

        The same pass records, in Station.undetermined, every co- and postseismic
        parameter the station's own data cannot determine (roles.own_data_sigmas above
        EtmStackerConfig.source_sigma_limit). A decay there does not resolve, whatever
        its separability; a coseismic offset there is not a source of its constraint.

        Dropping happens in two stages, because a decay's own-data sigma depends on
        which other columns are still in the station's design. Stage one drops the events
        no station resolves on separability alone. Nothing else in the design changes that
        verdict, and their columns -- nearly flat over records that start after them -- are
        what leave the decays of neighbouring events undetermined. On the Ecuador stack
        the 1991 and 1992 decays (separability 0.003 at col.vivi) left the 2004 event's
        decay at vivi undetermined, so all three failed in one pass and the 2004 event was
        dropped with them, although with them gone vivi determines it to 12 mm. Stage two
        then applies the own-data test and drops what is still unresolvable one event at a
        time, the one with the fewest resolving stations (then the oldest) first,
        re-evaluating after each: removing a decay can only make the others better
        determined, so an event may survive what would have dropped it alongside another.
        """
        tolerance = self.config.postseismic_role_tolerance
        limit = self.config.source_sigma_limit
        by_station = {stationID(stn): stn for stn in self.stations}
        fyear = {e.id: e.date.fyear for e in self.earthquakes}

        # Accumulated over the passes so the report still shows the events dropped in an
        # earlier pass, which a later pass no longer scores (they have no decay column).
        assigned_all: Dict[Tuple[str, str, float], bool] = {}
        decay_determined: Dict[Tuple[str, str], bool] = {}
        # Each decay's own-data sigma from the last pass that evaluated it, kept for the
        # diagnostics: a dropped event's decays leave the design, so the final pass has
        # no sigma for the one that decided the drop
        decay_sigma: Dict[Tuple[str, str, float], np.ndarray] = {}
        reasons: Dict[str, str] = {}
        dropped: List[str] = []

        # Stage one: separability alone.
        assigned, unresolvable = roles_module.assign(self, tolerance, limit, None)
        assigned_all.update(assigned)
        demoted, changed = self._drop_decays(unresolvable)
        self._check_all_demoted(unresolvable, demoted)
        for event_id in unresolvable:
            reasons[event_id] = 'decay dropped: fewer than 2 stations separate it'
        dropped += demoted
        if changed:
            self._rebuild_all_normal_equations(changed)

        # Stage two: own-data determinability, one event at a time.
        stage_two_pass = 0
        while True:
            stage_two_pass += 1
            sigmas = roles_module.own_data_sigmas(
                self, desc=f'   own-data sigma, pass {stage_two_pass}')
            decay_sigma.update({k: v for k, v in sigmas.items() if k[2] is not None})
            assigned, unresolvable = roles_module.assign(self, tolerance, limit, sigmas)
            assigned_all.update(assigned)
            # Per station and event over all relaxation layers, so the report does not
            # depend on which layer was scored last.
            this_pass: Dict[Tuple[str, str], bool] = {}
            for (sid, event_id, relax), sigma in sigmas.items():
                if relax is not None:
                    this_pass[(sid, event_id)] = (this_pass.get((sid, event_id), True)
                                                  and roles_module.determined(sigma, limit))
            decay_determined.update(this_pass)

            if not unresolvable:
                break
            resolving = {e: len({k[0] for k, ok in assigned.items() if k[1] == e and ok})
                         for e in unresolvable}
            worst = min(unresolvable, key=lambda e: (resolving[e], fyear.get(e, 0.0)))
            demoted, changed = self._drop_decays([worst])
            self._check_all_demoted([worst], demoted)
            reasons[worst] = 'decay dropped: fewer than 2 separable stations determine it'
            dropped += demoted
            self._rebuild_all_normal_equations(changed)

        # The roles the constraints use: the last pass, on the final design.
        for stn in self.stations:
            stn.postseismic_resolved = {}
            stn.undetermined = set()
            stn.postseismic_own_sigma = {}
        for (sid, event_id, relax), sigma in decay_sigma.items():
            station = by_station.get(sid)
            if station is not None:
                station.postseismic_own_sigma[(event_id, relax)] = np.asarray(sigma)
        for (sid, event_id, relax), resolved in assigned.items():
            station = by_station.get(sid)
            if station is not None:
                station.postseismic_resolved[(event_id, relax)] = resolved
        for (sid, event_id, relax), sigma in sigmas.items():
            if not roles_module.determined(sigma, limit):
                by_station[sid].undetermined.add((event_id, relax))

        unresolvable = list(reasons)
        assigned = assigned_all

        # Sparse stations are scored for the report only -- they own no decay parameter,
        # so they cannot source a field and must not count toward MIN_SOURCES. What the
        # column is for is the case the completeness gate creates: an event with no full
        # resolver and several sparse ones is not unresolvable, it is mis-partitioned,
        # and the table is where that shows up instead of in a silent drop.
        sparse = (roles_module.sparse_resolvers(self, tolerance)
                  if self.sparse_stations else {})
        undetermined_decays = {k for k, ok in decay_determined.items() if not ok}
        table = roles_module.summarize(self, assigned, unresolvable, sparse,
                                       undetermined_decays, reasons,
                                       evaluated={e for _, e in decay_determined})
        if table:
            console.step(f'postseismic decay resolvability (separability cutoff '
                         f'{tolerance:g}, own-data sigma limit {limit * 1000:g} mm)')
            console.table(['event', 'date', 'mag', 'resolving', 'anchored',
                           'undetermined', 'note'], table)

        # The coseismic counterpart: offsets that are targets only. Few, and each one is
        # a station whose record has a gap across the onset, so they are listed by name.
        undetermined_offsets: Dict[str, List[str]] = {}
        for (sid, event_id, relax), sigma in sigmas.items():
            if relax is None and not roles_module.determined(sigma, limit):
                undetermined_offsets.setdefault(event_id, []).append(
                    f'{sid} ({_format_sigma(sigma)})')
        if undetermined_offsets:
            console.step(f'coseismic offsets their own data do not determine (own-data '
                         f'sigma above {limit * 1000:g} mm; targets only)')
            console.table(['event', 'stations (own-data horizontal sigma)'],
                          [[e.id, ', '.join(undetermined_offsets[e.id])]
                           for e in sorted(self.earthquakes, key=lambda e: e.date.fyear)
                           if e.id in undetermined_offsets])

        recoverable = [e for e in unresolvable if len(sparse.get(e, [])) >= roles_module.MIN_SOURCES]
        if recoverable:
            console.warn(f'{len(recoverable)} dropped event(s) are resolved by sparse '
                         f'stations alone ({", ".join(recoverable)}); lowering '
                         f'min_span_completion would keep them')

        # Count only the pairs still carrying a column. assign() deliberately scores
        # every event, including the ones just dropped, so that classify_station finds an
        # entry for every column still in the system when dropping is disabled -- but
        # reporting those would overstate what is actually in the system.
        live = {k: v for k, v in assigned.items() if k[1] not in set(dropped)}
        console.result('Postseismic decay columns',
                       f'{sum(1 for ok in live.values() if ok)} resolved by their own '
                       f'station, {sum(1 for ok in live.values() if not ok)} anchored by '
                       f'the field, {len(dropped)} event(s) dropped')
        return dropped

    @staticmethod
    def _check_all_demoted(event_ids, demoted):
        """
        Raise if _drop_decays left any of `event_ids` in place. roles.assign reports an
        event as unresolvable only from the triples roles.score_pairs scored, and it
        scores a triple only for an active COSEISMIC_JUMP_DECAY or POSTSEISMIC_ONLY jump
        on a full station -- exactly what _drop_decays demotes. An event it cannot demote
        therefore means the two disagree about what a decay column is. Keeping the event
        would leave a postseismic constraint with fewer than two sources, zero-tied
        instead of interpolated, so the run stops instead.
        """
        kept = [e for e in event_ids if e not in demoted]
        if kept:
            raise EtmStackerException(
                f'role selection found no station source for the decay of '
                f'{", ".join(kept)}, but _drop_decays found no decay column to remove; '
                f'roles.score_pairs and EarthquakeCatalogMixin._drop_decays disagree '
                f'about which jumps carry a decay')

    def _drop_decays(self, event_ids) -> Tuple[List[str], set]:
        """
        Remove the decay of each event in `event_ids` from every station that carries it
        (full and sparse): COSEISMIC_JUMP_DECAY keeps its step as COSEISMIC_ONLY, a
        POSTSEISMIC_ONLY jump is switched off. Returns the events actually demoted and
        the id()s of the stations whose design changed; the caller rebuilds their normal
        equations.
        """
        changed = set()
        demoted_events = []
        for event_id in event_ids:
            demoted = 0
            for stn in self.stations + self.sparse_stations:
                jump = stn.etm.jump_manager.get_geophysical_jump(event_id)
                if jump is None or not jump.fit:
                    continue
                if jump.p.jump_type == JumpType.COSEISMIC_JUMP_DECAY:
                    jump.p.jump_type = JumpType.COSEISMIC_ONLY
                    jump.param_count = 1
                elif jump.p.jump_type == JumpType.POSTSEISMIC_ONLY:
                    jump.fit = False
                else:
                    continue
                demoted += 1
                changed.add(id(stn))
            if demoted:
                demoted_events.append(event_id)
        return demoted_events, changed

    def _rebuild_all_normal_equations(self, changed: set):
        """Re-derive normal equations after some stations' designs changed.

        DesignMatrix.matrix is a property that reassigns column indices and rebuilds
        from the currently active functions, so demoting a jump shrinks that station's
        matrix -- and shifts parameter_start_idx for every station after it.

        Only the stations in `changed` (a set of id()) are recomputed. The rest keep
        their matrices and are merely renumbered. That distinction matters under
        gls_for_all_stations: _create_normal_equations builds a dense epoch-by-epoch
        covariance and Choleskys it, which for a station with 7786 daily solutions is a
        7786x7786 factorisation per component. Recomputing all of them to renumber a
        few would roughly double the most expensive step of the build for no gain.
        """
        self.total_parameters = 0
        self.total_equations = 0
        rebuilt = []
        # Only the changed stations do real work, so the bar counts those alone. It is
        # transient (leave=False): assign_postseismic_roles may rebuild once per dropped
        # event, and a finished bar per rebuild would bury the step's report.
        bar = tqdm(total=len(changed), ncols=console.WIDTH, desc='   rebuilding',
                   unit='stn', leave=False, disable=None)
        for station, neq in zip(self.stations, list(self.normal_equations)):
            if id(station) in changed:
                rebuilt.append(self._create_normal_equations(station))
                bar.update()
                continue
            neq.parameter_start_idx = self.total_parameters
            neq.parameter_range = np.arange(neq.parameter_count) + self.total_parameters
            station.normal_equations = neq
            self.total_parameters += neq.parameter_count
            self.total_equations += neq.equation_count
            rebuilt.append(neq)
        bar.close()
        self.normal_equations = rebuilt

    def _register_constraints(self):
        """Register all constraint types, replacing any already registered.

        Every constraint object is rebuilt from the current self.stations, so this is
        also how a rebuild picks up an added or removed station.
        """
        self.constraint_registry.clear()

        # Interseismic
        self.constraint_registry.add_constraint(
            InterseismicConstraint(
                self.stations,
                self.config.interseismic_h_sigma,
                self.config.interseismic_v_sigma
            )
        )
        self.constraint_registry.add_constraint(
            VerticalVelocityConstraint(self.stations, self.config.vertical_velocity_sigma)
        )

        # record all earthquakes that might affect the ETMs
        self._record_earthquakes()

        # Must run here, not before _register_constraints: self.earthquakes is populated
        # by _record_earthquakes just above, so calling it any earlier iterates an empty
        # list and silently does nothing. It must still run before the loop below, which
        # builds the constraints whose station sets it changes.
        self.assign_postseismic_roles()

        # Coseismic and postseismic for each earthquake
        for event in tqdm(self.earthquakes, ncols=console.WIDTH, desc='   building',
                          unit='event', disable=None):
            # Skip collided earthquakes - they will be constrained to zero
            if event.id in self.collided_earthquakes:
                logger.info(f'Collided earthquake {event.id}: station count set to zero')

            # coseismic stations
            stations = [stn for stn in self.stations if stn.get_coseismic_column(event.id) is not None]
            # compute fault_geometry for this event (will use co or postseismic stations)
            fault_geometry = FaultGeometry(event, self.stations, np.max(self.config.relaxation),
                                           self.grids, usgs=self.config.usgs_fault_planes)

            if len(stations):
                coseis = CoseismicConstraint(
                    event, fault_geometry, stations, self.grids,
                    self.config.coseismic_h_sigma,
                    self.config.coseismic_v_sigma,
                    is_collision=event.id in self.collided_earthquakes
                )
                self.constraint_registry.add_constraint(coseis)
            else:
                console.warn(f'no station observed coseismic event {event.id}; '
                             f'no coseismic constraint added')

            # Postseismic for each relaxation
            for relax in self.config.relaxation:
                # Build a FaultGeometry from postseismic stations if coseismic had none
                stations = [stn for stn in self.stations if stn.get_postseismic_column(event.id, relax) is not None]

                if not stations:
                    tqdm.write(f'No stations for postseismic event {event.id} relax={relax:.3f}. '
                               f'Skipping postseismic constraint.')
                    continue

                postseis = PostseismicConstraint(
                    event, fault_geometry, stations, relax, self.grids,
                    self.config.postseismic_h_sigma,
                    self.config.postseismic_v_sigma,
                    is_collision=event.id in self.collided_earthquakes,
                    nonsource_h_sigma=self.config.postseismic_nonsource_h_sigma,
                    nonsource_v_sigma=self.config.postseismic_nonsource_v_sigma
                )
                self.constraint_registry.add_constraint(postseis)

        # Across a data gap holding several coseismic offsets, their sum must follow the
        # fields (constraints/gap.py). Handed the registry's own coseismic list, so events
        # added or removed later are picked up at collection.
        self.constraint_registry.add_constraint(
            GapConstraint(self.stations, self.constraint_registry.constraints['coseismic'],
                          self.config.gap_h_sigma, self.config.gap_v_sigma))

    def _recompute_affected_stations(self, cnn: Cnn, mask: Mask,
                                     json_folder: str = None, save_json_folder: str = None):
        """
        Rebuild the ETM (and normal equations) for every station whose s-score or
        p-score against `mask` is nonzero, and renumber parameter ranges for the rest.

        Shared by add_earthquake and remove_earthquake, which both need to redo this
        whenever the earthquake list changes which jumps a station's ETM must fit.

        The drop has to be replayed afterwards. build_etm derives its jump table from
        earthquakes_cherry_picked, so a rebuilt station comes back carrying every event
        in that list -- including the ones assign_postseismic_roles had demoted,
        which it edited in place on the ETM objects that existed at the time. Those decay
        columns have no constraint (their events are not in self.earthquakes), are flat
        and collinear with velocity, and are what sent a removed-then-re-added event to a
        NaN variance of unit weight and velocities in the thousands of mm/yr.
        """
        changed = set()

        for stn in self.stations:
            s_score, p_score = mask.score(stn.lat, stn.lon)
            if p_score <= 0 and s_score <= 0:
                continue

            tqdm.write(f'Recomputing etm for {stationID(stn)}')
            etm_result = etm_builder.build_etm(self.config, cnn, stn.network_code,
                                               stn.station_code, json_folder, save_json_folder)
            if etm_result[0] is None:
                tqdm.write(print_yellow(
                    f'   ! could not rebuild ETM for {stationID(stn)}: {etm_result[2]}'))
                continue

            stn.etm = etm_result[0]
            changed.add(id(stn))

        if changed:
            # _rebuild_all_normal_equations renumbers every station from the rebuilt
            # parameter counts in one pass. This used to be done inline, by resetting
            # total_parameters inside a nested loop over all stations for each rebuilt
            # station and shifting the others by the difference -- which only held while
            # exactly one station changed and self.normal_equations stayed index-aligned
            # with self.stations.
            self._rebuild_all_normal_equations(changed)
            self.assign_postseismic_roles()

        self.solved = False

    def add_earthquake(self, event: Earthquake, json_folder: str = None, save_json_folder: str = None):
        """Add event to the list of modeled earthquakes."""

        # check the event is not already in the list
        if event in self.earthquakes:
            tqdm.write(f'Event {event.id} is already in the list of modeled events')
            return

        tqdm.write('Adding event ' + str(event))
        self.earthquakes.append(event)
        self.config.earthquakes_cherry_picked.append(f'{event.id}')
        self.earthquakes.sort()

        # get the mask
        # open connection to database
        cnn = Cnn('gnss_data.cfg')
        lon, lat = self.grids.interpolation_geographic

        # save a mask for the event
        mask = Mask(cnn, event.id)
        s_score, p_score = mask.score(lat, lon)

        tqdm.write(f'Getting mask for event {event.id}')
        s_score = s_score > 0
        p_score = p_score > 0
        # save the actual object to query it
        self.grids.earthquake_masks[event.id] = (s_score, p_score, mask)

        # figure out which stations need to be recomputed
        self._recompute_affected_stations(cnn, mask, json_folder, save_json_folder)

        # now add the constraint
        fault_geometry = FaultGeometry(event, self.stations, np.max(self.config.relaxation),
                                       self.grids, usgs=self.config.usgs_fault_planes)

        stations = [stn for stn in self.stations if stn.get_coseismic_column(event.id) is not None]
        if len(stations):
            coseis = CoseismicConstraint(
                event, fault_geometry, stations, self.grids,
                self.config.coseismic_h_sigma,
                self.config.coseismic_v_sigma,
                is_collision=event.id in self.collided_earthquakes
            )
            self.constraint_registry.add_constraint(coseis)
        else:
            console.warn(f'no station observed coseismic event {event.id}; '
                         f'no coseismic constraint added')

        # Postseismic for each relaxation
        for relax in self.config.relaxation:
            stations = [stn for stn in self.stations if stn.get_postseismic_column(event.id, relax) is not None]

            if not stations:
                tqdm.write(f'No stations for postseismic event {event.id} relax={relax:.3f}. '
                           f'Skipping postseismic constraint.')
                continue

            self.constraint_registry.add_constraint(
                PostseismicConstraint(
                    event, fault_geometry, stations, relax, self.grids,
                    self.config.postseismic_h_sigma,
                    self.config.postseismic_v_sigma,
                    is_collision=event.id in self.collided_earthquakes,
                    nonsource_h_sigma=self.config.postseismic_nonsource_h_sigma,
                    nonsource_v_sigma=self.config.postseismic_nonsource_v_sigma
                )
            )

        # Apply any non-default Okada regularization weight to this event's new
        # constraints too -- see stacker.build_system's own call for why coseismic and
        # postseismic are applied separately instead of sharing one value.
        if (self.config.coseismic_sw_okada_h_weight != 1.0 or
                self.config.coseismic_sw_okada_v_weight != 1.0):
            self.update_okada_weights(self.config.coseismic_sw_okada_h_weight,
                                      self.config.coseismic_sw_okada_v_weight,
                                      event_id=event.id, constraint_type='coseismic')
        if (self.config.postseismic_sw_okada_h_weight != 1.0 or
                self.config.postseismic_sw_okada_v_weight != 1.0):
            self.update_okada_weights(self.config.postseismic_sw_okada_h_weight,
                                      self.config.postseismic_sw_okada_v_weight,
                                      event_id=event.id, constraint_type='postseismic')

    def remove_earthquake(self, event: Earthquake, json_folder: str = None, save_json_folder: str = None):
        """Remove event from the list of modeled earthquakes."""

        # check the event is not already in the list
        if event in self.earthquakes:
            tqdm.write('Removing event ' + str(event))

            self.earthquakes.pop(self.earthquakes.index(event))
            self.config.earthquakes_cherry_picked.pop(self.config.earthquakes_cherry_picked.index(f'{event.id}'))
            self.earthquakes.sort()

            cnn = Cnn('gnss_data.cfg')

            # remove mask
            _, _, mask = self.grids.earthquake_masks[event.id]
            self.grids.earthquake_masks.pop(event.id)

            # figure out which stations need to be recomputed
            self._recompute_affected_stations(cnn, mask, json_folder, save_json_folder)

            # now remove the constraints
            for i, constraint in enumerate(self.constraint_registry.constraints['coseismic']):
                if constraint.event.id == event.id:
                    tqdm.write(f'Removed {constraint}')
                    self.constraint_registry.constraints['coseismic'].pop(i)
                    break

            # remove the as many postseismic constraints as we have
            while event.id in [c.event.id for c in self.constraint_registry.constraints['postseismic']]:
                for i, constraint in enumerate(self.constraint_registry.constraints['postseismic']):
                    if constraint.event.id == event.id:
                        tqdm.write(f'Removed {constraint}')
                        self.constraint_registry.constraints['postseismic'].pop(i)
                        break

        else:
            tqdm.write(f'Event {event.id} is not in the list of modeled events')
