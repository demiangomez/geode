#!/usr/bin/env python

"""
Project: Geodetic Database Engine (GeoDE)
Date: 10/10/17 9:10 AM
Author: Demian D. Gomez

Routines to stack ETMs and jointly estimate parameters.
"""
import sys
import os

# =======================
# FORCE UNBUFFERED OUTPUT
# =======================

# Method 1: Reconfigure (Python 3.7+)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)

# Method 2: Environment variable (backup)
os.environ['PYTHONUNBUFFERED'] = '1'
os.environ['OMP_NUM_THREADS'] = '8'
os.environ['MKL_NUM_THREADS'] = '8'
os.environ['OPENBLAS_NUM_THREADS'] = '8'

import argparse
import os.path

import numpy as np
import logging
import cmd
import inspect
import pickle
import time
from datetime import datetime
import matplotlib.pyplot as plt
from scipy.stats import iqr
import readline

# app
from geode.etm.core.etm_config import EtmConfig
from geode.etm.core.etm_engine import EtmEngine
from geode.etm.core.data_classes import ModelingParameters, SolutionType
from geode.etm.core.s_score import Earthquake
from geode.etm.core.logging_config import setup_etm_logging
from geode.etm.core.etm_stacker import EtmStacker, ConstraintType, EtmStackerConfig
from geode.etm.stacker import console
from geode.etm.stacker.constraints import sparse as sparse_constraint
from geode.etm.stacker import prediction
from geode.etm.visualization.station_event_timeline import plot_station_event_timeline
from geode.etm.core.type_declarations import JumpType
from geode.dbConnection import Cnn
from geode.Utils import add_version_argument, station_list_help, SmartHelpFormatter
from geode.Utils import stationID, process_stnlist
from geode.pyDate import Date

# Map verbosity to logging levels
VERBOSITY_MAP = {
    'quiet': logging.CRITICAL,  # or logging.NOTSET to disable all
    'info': logging.INFO,
    'debug': logging.DEBUG
}


class EtmStackerShell(cmd.Cmd):
    intro = 'EtmStacker shell. Type help or ? to list commands.\n'
    prompt = '(EtmStacker) > '

    def __init__(self, etm_stacker: EtmStacker, cnn: Cnn):
        super().__init__()
        self.etm_stacker = etm_stacker
        self.cnn = cnn
        # A loaded session may predate settings that solve reads (the interseismic
        # velocity-sigma limits, for one); give them their defaults now, and say so,
        # rather than failing at the first solve.
        missing = self._fill_config_defaults()
        if missing:
            print(f' -- This session predates {len(missing)} setting(s); filling in '
                  f'defaults: ' +
                  ', '.join(f'{k}={v!r}' for k, v in sorted(missing.items())))
        self.history_file = "etm_stacker_history.log"
        self.history = []
        self.session_start = datetime.now()

        # Restore command history from pickled EtmStacker
        self._restore_history()

        self.velocities = None
        self.postseismic = None

        # Write session header
        with open(self.history_file, 'a') as f:
            f.write(f"\n{'=' * 70}\n")
            f.write(f"Session: {self.session_start.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"CWD: {os.getcwd()}\n")
            f.write(f"{'=' * 70}\n")

    def _restore_history(self):
        """Restore readline history from EtmStacker instance"""
        if hasattr(self.etm_stacker, 'command_history'):
            readline.clear_history()
            for entry in self.etm_stacker.command_history:
                if entry.strip():  # Don't add empty commands
                    readline.add_history(entry.strip())

    def precmd(self, line):
        """Called before each command - log it here"""
        if line.strip():  # Only log non-empty commands

            if not line.strip().startswith('#'):
                # Save to EtmStacker's persistent history
                if not hasattr(self.etm_stacker, 'command_history'):
                    self.etm_stacker.command_history = []
                self.etm_stacker.command_history.append(line)

            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log_entry = f"[{timestamp}] {line}\n"

            # Add to in-memory history
            self.history.append(log_entry)

            # Write to file immediately
            with open(self.history_file, 'a') as f:
                f.write(log_entry)

        return line  # Return the line unmodified

    def do_history(self, arg):
        """
        Print the command history for this EtmStacker
        """
        for entry in self.etm_stacker.command_history:
            print(entry)

    def do_add_station(self, arg: str):
        """
        Build one or more stations' ETMs and fold them into the stack, then rebuild the
        shared system so the new stations are actually usable.
        syntax: add_station <net.stn> [<net.stn> ...] [json_folder]
        The rebuild is not optional and not free, but it is far cheaper than a fresh
        run: every station ETM already in the stack is kept, and only what depends on
        WHICH stations are present is redone (the interpolation grids and every
        station's vertical response, the constraints, each event's fault geometry).
        Invoke solve afterwards.
        """
        parts = arg.split()
        if not parts:
            print('syntax: add_station <net.stn> [<net.stn> ...] [json_folder]')
            return

        json_folder = parts[-1] if os.path.isdir(parts[-1]) else None
        names = parts[:-1] if json_folder else parts
        if not names:
            print('syntax: add_station <net.stn> [<net.stn> ...] [json_folder]')
            return

        try:
            stnlist = process_stnlist(self.cnn, names)
        except Exception as e:
            print(f'Could not resolve station list: {e}')
            return

        existing = {stationID(s) for s in
                    self.etm_stacker.stations + self.etm_stacker.sparse_stations}
        tic = time.time()
        for stn in stnlist:
            name = f'{stn["NetworkCode"]}.{stn["StationCode"]}'
            if name in existing:
                print(f'{name}: already in the stack, skipping')
                continue
            record = self.etm_stacker.add_station(self.cnn, stn['NetworkCode'],
                                                  stn['StationCode'], json_folder)
            reason = f" ({record['reason']})" if record.get('reason') else ''
            print(f'{name}: {record["role"]}{reason}')

        self._rebuild('add_station')
        print(f'Done in {(time.time() - tic):.1f}s. Invoke solve when ready.')

    def do_remove_station(self, arg: str):
        """
        Remove one or more stations from the stack and rebuild the shared system.
        syntax: remove_station <net.stn> [<net.stn> ...]
        The rebuild is required, not a convenience: every station's vertical response
        comes from one decomposition over the whole station set, so after a removal
        they are all the wrong length and a solve would fail inside the vertical
        interpolant. See add_station for what the rebuild does and does not redo.
        """
        names = arg.split()
        if not names:
            print('syntax: remove_station <net.stn> [<net.stn> ...]')
            return

        known = {stationID(s) for s in
                 self.etm_stacker.stations + self.etm_stacker.sparse_stations}
        tic = time.time()
        for name in names:
            if name not in known:
                print(f'{name}: not in the stack, skipping')
                continue
            self.etm_stacker.remove_station(name)
            print(f'{name}: removed')

        self._rebuild('remove_station')
        print(f'Done in {(time.time() - tic):.1f}s. Invoke solve when ready.')

    def _rebuild(self, caller: str):
        """Rebuild the shared system after the station set changed, if it changed."""
        if not self.etm_stacker.system_stale:
            print(f'{caller}: nothing changed, system left as it was')
            return
        print('Rebuilding grids and constraints for the new station set...')
        # Number this rebuild's phases from one. The counter is per-run, and an
        # interactive session can rebuild many times -- "7. SHARED SYSTEM" reads like a
        # seventh distinct step rather than the same one done again.
        console.reset_phases()
        self.etm_stacker.build_system(self.cnn)

    def _fill_config_defaults(self) -> dict:
        """Give the loaded config any field this build expects but the session predates.

        BaseDataClass snapshots its allowed-attribute set in __post_init__, which pickle
        never calls, so a session saved before a field existed both lacks it and refuses
        to accept it on assignment. Returns what was filled in, so the caller can say so
        rather than silently changing the configuration out from under the user.
        """
        from dataclasses import fields as dataclass_fields

        cfg = self.etm_stacker.config
        defaults = EtmStackerConfig()
        added = {}
        for spec in dataclass_fields(defaults):
            if spec.name not in cfg.__dict__:
                cfg.__dict__[spec.name] = getattr(defaults, spec.name)
                added[spec.name] = getattr(defaults, spec.name)
            if hasattr(cfg, '_allowed_attributes'):
                cfg._allowed_attributes.add(spec.name)
        return added

    def do_rebuild(self, arg=''):
        """
        Re-register the grids, constraints and fault geometries from the current station
        set. Does NOT rebuild any station's ETM.
        syntax: rebuild

        What you need after changing anything the constraints are built FROM -- a config
        setting, or the code itself -- on a session you loaded rather than built. solve
        alone is not enough: each constraint caches its SW-Okada dislocation model and
        grid prediction kernels, and collect_all_constraints clears the equations and the
        coefficient cache but not those, so a re-solve reuses them. build_system makes
        fresh constraint objects, which is what drops the caches.

        Cheap relative to a run: the per-station ETMs are the expensive part and they are
        kept. Invoke solve afterwards.
        """
        missing = self._fill_config_defaults()
        if missing:
            print(f' -- This session predates {len(missing)} setting(s); filling in '
                  f'defaults: ' +
                  ', '.join(f'{k}={v!r}' for k, v in sorted(missing.items())))
        tic = time.time()
        console.reset_phases()
        self.etm_stacker.build_system(self.cnn)
        print(f' -- Constraints rebuilt in {(time.time() - tic):.1f}s. Invoke solve.')

    def do_reweight_station(self, arg: str):
        """
        Update the weight scale of one or more stations.
        syntax: reweight_station <net.stn> [<net.stn> ...] <value>
        """
        try:
            values = arg.split()
            stnlist = process_stnlist(self.cnn, arg.split()[0:-1])
            value = values[-1]
            for stn in stnlist:
                self.etm_stacker.change_station_weight(stationID(stn), float(value))
        except ValueError:
            print("Usage: reweight_station <station_id> <value>")

    def do_save(self, arg):
        """
        Save session to file
        syntax: save [filename|new] (no extension). If no filename provided, use current filename (overwrite).
                use save new to create a new automatic filename
        """
        if not arg:
            # no filename, use current
            arg = self.etm_stacker.filename
        elif arg == 'new':
            # save as, use new filename
            arg = 'etm_stacker_session_' + datetime.now().strftime('%Y%m%d_%H%M%S')

        self.etm_stacker.filename = arg

        with open(f'{arg}.pkl', 'wb') as f:
            pickle.dump(self.etm_stacker, f, protocol=pickle.HIGHEST_PROTOCOL)

        print(f"Saved to {arg}")

    def do_load(self, arg):
        """
        Load previously saved session
        """
        pass

    def do_quit(self, arg):
        """Exit the shell"""
        print("Goodbye!")
        return True

    def do_EOF(self, arg):
        """Exit on Ctrl-D"""
        print()
        return True

    def do_sparse(self, arg):
        """
        Turn sparse-station constraints on/off without restarting the CLI, so the same
        session can be re-solved with and without them for comparison.
        syntax: sparse [on|off]  (no argument toggles the current state)
        """
        arg = arg.strip().lower()
        if arg in ('on', 'true', '1'):
            new_state = True
        elif arg in ('off', 'false', '0'):
            new_state = False
        elif arg == '':
            new_state = not self.etm_stacker.config.sparse_constraints_enabled
        else:
            print('Usage: sparse [on|off]')
            return

        self.etm_stacker.config.sparse_constraints_enabled = new_state

        if new_state and self.etm_stacker.sparse_stations:
            missing = [stn for stn in self.etm_stacker.sparse_stations if stn.free_fit is None]
            if missing:
                print(f'Building free fits for {len(missing)} sparse station(s)...')
                sparse_constraint.build_sparse_free_fits(self.etm_stacker, self.cnn)

        print(f'Sparse-station constraints: {"ON" if new_state else "OFF"}. Invoke solve again when ready.')

    def do_add_event(self, arg):
        """
        Add earthquake to the list of modeled events
        syntax add_event <id> <id> ...
        """
        import math

        for e in arg.split():
            # find the event id
            j = self.cnn.query_float(f"SELECT * FROM earthquakes WHERE id = '{e}'", as_dict=True)

            if len(j) > 0:
                j = j[0]
                strike = [float(j['strike1']), float(j['strike2'])] if not math.isnan(j['strike1']) else []
                dip = [float(j['dip1']), float(j['dip2'])] if not math.isnan(j['strike1']) else []
                rake = [float(j['rake1']), float(j['rake2'])] if not math.isnan(j['strike1']) else []

                event = Earthquake(
                    id=j['id'], lat=j['lat'], lon=j['lon'],
                    date=Date(datetime=j['date']), depth=j['depth'], magnitude=j['mag'],
                    distance=0.0, location=j['location'], strike=strike, dip=dip,
                    rake=rake, jump_type=JumpType.COSEISMIC_JUMP_DECAY)
                self.etm_stacker.add_earthquake(event)
            else:
                print(f'Could not find event id {e}')

    def do_remove_event(self, arg):
        """
        Remove earthquake to the list of modeled events
        syntax remove_event <id> <id> ...
        """
        import math

        for e in arg.split():
            # find the event id
            j = self.cnn.query_float(f"SELECT * FROM earthquakes WHERE id = '{e}'", as_dict=True)

            if len(j) > 0:
                j = j[0]
                strike = [float(j['strike1']), float(j['strike2'])] if not math.isnan(j['strike1']) else []
                dip = [float(j['dip1']), float(j['dip2'])] if not math.isnan(j['strike1']) else []
                rake = [float(j['rake1']), float(j['rake2'])] if not math.isnan(j['strike1']) else []

                event = Earthquake(
                    id=j['id'], lat=j['lat'], lon=j['lon'],
                    date=Date(datetime=j['date']), depth=j['depth'], magnitude=j['mag'],
                    distance=0.0, location=j['location'], strike=strike, dip=dip,
                    rake=rake, jump_type=JumpType.COSEISMIC_JUMP_DECAY)
                self.etm_stacker.remove_earthquake(event)
            else:
                print(f'Could not find event id {e}')

    def do_plot(self, arg='field'):
        """
        Plot results using matplotlib to visualize deformation fields
        syntax plot <field> or <sigmas> to plot the sigmas
        """
        if self.etm_stacker.solved:
            if arg == 'field' or arg == '':
                self.etm_stacker.plot_grid_result()
            elif arg == 'sigmas':
                self.etm_stacker.plot_grid_result(sigmas=True)
            else:
                print('unknown argument')
        else:
            print('EtmStacker is not showing as solved. Execute solve first.')

    def do_promote_sparse(self, arg=''):
        """
        Give sparse stations their own trajectory parameters, as if they had passed
        -sc/--min_span_completion, then rebuild the system.
        syntax: promote_sparse [net.stn ...]      (no argument promotes all of them)

        For testing whether the completeness gate earns its place without rebuilding
        every station's ETM. Rebuilds the shared system afterwards, since the grids,
        the vertical responses and the constraints all depend on which stations are
        full; solve again after this.
        """
        if not self.etm_stacker.sparse_stations:
            print('No sparse stations in this stack')
            return

        wanted = arg.split() or None
        promoted = self.etm_stacker.promote_sparse_stations(wanted)
        if not promoted:
            return

        print(f' -- Rebuilding the shared system with {len(self.etm_stacker.stations)} '
              f'full station(s)')
        self.etm_stacker.build_system(self.cnn)
        print(' -- Done. Run solve to re-estimate.')

    def do_plot_timeline(self, arg=''):
        """
        Plot station coverage against the earthquake catalogue, with each station's
        postseismic role per event and the source count that decides the drop.
        syntax: plot_timeline [matrix] [relaxation] [filename.png|.pdf|.svg]

        Does not need a solved system -- the roles are assigned during build_system, so
        this is the figure to read when an event lost its decay and you want to see
        which stations were counted and which were not.

        Without a filename the plot is interactive and shows 50 station rows at a time:
        scroll over a station block with the mouse wheel (or Page Up/Down, Home/End) to
        move through it, and hover a row or a glyph for the station, event, decay state,
        separability and own-data sigma. Click a station label to outline its row, or an
        event to outline its column through every panel (on the timeline: its bar or
        magnitude label in the count panel; in the matrix: its date label above or below,
        or its column in the count panel); click again to clear it. With a filename, networks of more than 60 stations are split
        into pages of 60 rows: pages of one file for .pdf, otherwise one file per page
        named <stem>_p<k><ext>.

        matrix draws the roles on an event axis instead of a calendar one: one
        equal-width column per event, each cell coloured by separability, outlined
        where the station resolves the amplitude and crossed where the decay was
        removed. Events close in time, which overprint on the calendar axis, get
        columns of their own. Scrolling, hover and pages work the same way.
        """
        parts = arg.split()
        relax = None
        out = None
        matrix = False
        for part in parts:
            if part.lower().endswith(('.png', '.pdf', '.svg')):
                out = part
            elif part.lower() == 'matrix':
                matrix = True
            else:
                try:
                    relax = float(part)
                except ValueError:
                    print(f'unknown argument {part}')
                    return

        result = plot_station_event_timeline(self.etm_stacker, relaxation=relax,
                                             output_file=out, matrix=matrix)
        if out:
            for path in result or []:
                print(f'Timeline written to {path}')
        elif result is not None:
            plt.show()

    def do_plot_etm(self, arg):
        """
        plot and save constrained ETM. If folder is provided, save ETM as PNG. Otherwise, show ETM interactively.
        Works for both full and sparse stations.
        syntax: plot_etm <network.station> [folder]
        """
        if self.etm_stacker.solved:
            parts = arg.split()

            def _resolve_folder():
                if len(parts) > 1:
                    folder = parts[1]
                    print(f'Will save ETM for station {parts[0]} in {folder}')
                    if not os.path.exists(folder):
                        os.makedirs(folder)
                    # Trailing separator, for the same reason do_plot_all's _subfolder
                    # adds one: _handle_plot_output treats the path as a directory to
                    # auto-name a file in only when os.path.basename(...) is empty.
                    # Without it the station's plot lands in a file named after the
                    # folder, beside the (empty) folder that was just created.
                    return os.path.join(folder, '')
                return None

            for i, stn in enumerate(self.etm_stacker.stations):
                if stationID(stn) == parts[0]:
                    self.etm_stacker.plot_constrained_etm(i, _resolve_folder())
                    break
            else:
                for i, stn in enumerate(self.etm_stacker.sparse_stations):
                    if stationID(stn) == parts[0]:
                        self.etm_stacker.plot_constrained_sparse_etm(i, _resolve_folder())
                        break
                else:
                    print(f'{parts[0]}: not found in stations or sparse_stations')
            print(self.prompt)
        else:
            print('EtmStacker is not showing as solved. Execute solve first.')

    def do_plot_all(self, arg):
        """
        Plot and save the constrained ETM for every station in the current stack (full
        and sparse), so you can flip through every fit at once instead of one at a time.
        syntax: plot_all <folder> [full|sparse]
        Full and sparse stations are written to <folder>/full and <folder>/sparse, both
        created if needed: the two are not the same kind of plot (a full station's own
        parameters are in the solution, a sparse station's prediction is interpolated to
        it), so flipping through a run means looking at one group at a time. If
        full|sparse is given, only that group is plotted; default is both. A station
        whose fit fails (e.g. missing noise model) is skipped with a message, not fatal
        to the rest of the batch.
        """
        if not self.etm_stacker.solved:
            print('EtmStacker is not showing as solved. Execute solve first.')
            return

        parts = arg.split()
        if not parts:
            print('syntax: plot_all <folder> [full|sparse]')
            return

        folder = parts[0]
        which = parts[1] if len(parts) > 1 else 'both'
        if which not in ('full', 'sparse', 'both'):
            print('syntax: plot_all <folder> [full|sparse]')
            return

        full_list = list(enumerate(self.etm_stacker.stations)) if which in ('full', 'both') else []
        sparse_list = list(enumerate(self.etm_stacker.sparse_stations)) if which in ('sparse', 'both') else []
        total = len(full_list) + len(sparse_list)
        if total == 0:
            print('No stations to plot.')
            return

        def _subfolder(name):
            """<folder>/<name>/, created if needed.

            The trailing separator is not cosmetic: _handle_plot_output only treats the
            path as a directory (one auto-named file per station) when
            os.path.basename(...) is empty -- otherwise it's a single file-name prefix
            and every station in the loop below would silently overwrite one file.
            """
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                os.makedirs(path)
            return os.path.join(path, '')

        full_folder = _subfolder('full') if full_list else None
        sparse_folder = _subfolder('sparse') if sparse_list else None

        print(f'Plotting {total} station(s) to ' +
              ' and '.join(f for f in (full_folder, sparse_folder) if f) + ' ...')
        tic = time.time()
        failed = []

        for n, (i, stn) in enumerate(full_list, start=1):
            name = stationID(stn)
            print(f'  [{n}/{total}] {name} (full)')
            try:
                self.etm_stacker.plot_constrained_etm(i, full_folder)
            except Exception as e:
                print(f'    FAILED: {e}')
                failed.append(name)

        for n, (i, stn) in enumerate(sparse_list, start=len(full_list) + 1):
            name = stationID(stn)
            print(f'  [{n}/{total}] {name} (sparse)')
            try:
                self.etm_stacker.plot_constrained_sparse_etm(i, sparse_folder)
            except Exception as e:
                print(f'    FAILED: {e}')
                failed.append(name)

        print(f'Done: {total - len(failed)}/{total} plot(s) saved '
              f'in {(time.time() - tic):.1f}s')
        if full_folder:
            print(f'  full:   {full_folder} ({len(full_list)})')
        if sparse_folder:
            print(f'  sparse: {sparse_folder} ({len(sparse_list)})')
        if failed:
            print(f'Failed ({len(failed)}): {", ".join(failed)}')
        print(self.prompt)

    def do_list(self, arg):
        """
        list all the <events> or <constraints>
        """
        if arg == 'events':
            for event in self.etm_stacker.earthquakes:
                print(event.id)
        elif arg == 'constraints':
            for cont_list in self.etm_stacker.constraint_registry.constraints.values():
                for const in cont_list:
                    print(repr(const))
        elif arg == 'stations':
            for station in self.etm_stacker.stations:
                print(f'{stationID(station)} weight {station.normal_equations.weight_scale}')

    def _update_constraint_usage(self, problem: str = None):
        """Print what went wrong, if given, then every form of update_constraint (its
        docstring, which is also what `help update_constraint` shows)."""
        if problem:
            print(problem)
        print(inspect.cleandoc(self.do_update_constraint.__doc__))

    def do_update_constraint(self, arg):
        """
        Update constraint sigmas and re-solve (without field interpolation).
        syntax: update_constraint <interseismic|coseismic|postseismic> [event_id] [relax] <h_sigma_mm> <v_sigma_mm>
                update_constraint postseismic_nonsource <h_sigma_mm> <v_sigma_mm>
                update_constraint gap <h_sigma_mm> <v_sigma_mm>
                update_constraint vertical_velocity <v_sigma_mm>
        If event_id is not given, all constraints of the selected type are modified, and the
        sigma also becomes that type's default for a constraint built later (an event added
        with add_event, a sparse station's ties). With an event_id only that event changes.
        Relax is only valid for postseismic.
        postseismic           rows of each field's sources (stations whose own data determine
                              the decay amplitude); -ps at launch
        postseismic_nonsource rows of the stations whose own data do not determine the decay,
                              every event (ADR-0018); -ps_ns at launch
        gap                   the data-gap constraint (ADR-0012); -gap
        vertical_velocity     the zero-mean prior on vertical velocities (ADR-0010); -vv
        Sigmas are in millimetres (vertical_velocity in mm/yr).
        """
        parts = arg.split()
        if parts and parts[0] == 'vertical_velocity':
            try:
                v_sigma = float(parts[1]) / 1000. if len(parts) == 2 else None
            except ValueError:
                v_sigma = None
            if v_sigma is None:
                self._update_constraint_usage('vertical_velocity takes one sigma: '
                                              'update_constraint vertical_velocity <v_sigma_mm>')
                return
            self.etm_stacker.update_weights(constraint_type='vertical_velocity',
                                            h_sigma=float('inf'), v_sigma=v_sigma)
            print('Re-solving...')
            tic = time.time()
            self.velocities, self.postseismic = self.etm_stacker.solve()
            print(f'Solved in {(time.time() - tic):.1f} sec')
            return

        if not arg:
            self._update_constraint_usage()
            return

        parts = arg.split()

        if parts[0] not in ('interseismic', 'coseismic', 'postseismic', 'gap',
                            'postseismic_nonsource'):
            self._update_constraint_usage(f'{parts[0]}: invalid constraint type')
            return
        if parts[0] in ('gap', 'postseismic_nonsource') and len(parts) != 3:
            self._update_constraint_usage(f'{parts[0]} takes two sigmas and no event: '
                                          f'update_constraint {parts[0]} <h_sigma_mm> <v_sigma_mm>')
            return

        try:
            if len(parts) == 5:
                # type event_id relax h v
                relax   = float(parts[2])
                h_sigma = float(parts[3]) / 1000.
                v_sigma = float(parts[4]) / 1000.
                if parts[0] != 'postseismic':
                    print('Relaxation argument only valid for postseismic constraint')
                    return
                self.etm_stacker.update_weights(
                    constraint_type=parts[0], event_id=parts[1], h_sigma=h_sigma, v_sigma=v_sigma, relax=relax
                )
            elif len(parts) == 4:
                # type event_id h v
                h_sigma = float(parts[2]) / 1000.
                v_sigma = float(parts[3]) / 1000.
                self.etm_stacker.update_weights(
                    constraint_type=parts[0], event_id=parts[1], h_sigma=h_sigma, v_sigma=v_sigma
                )
            elif len(parts) == 3:
                # type h v
                h_sigma = float(parts[1]) / 1000.
                v_sigma = float(parts[2]) / 1000.
                if parts[0] == 'postseismic_nonsource':
                    self.etm_stacker.update_nonsource_weights(h_sigma, v_sigma)
                else:
                    self.etm_stacker.update_weights(
                        constraint_type=parts[0], h_sigma=h_sigma, v_sigma=v_sigma
                    )
            else:
                self._update_constraint_usage(f'wrong number of arguments: {arg}')
                return
        except ValueError:
            self._update_constraint_usage(f'not a number among the sigmas or relaxation: {arg}')
            return

        print('Re-solving...')
        tic = time.time()
        self.velocities, self.postseismic = self.etm_stacker.solve()
        print(f'Solved in {(time.time() - tic):.1f} sec')

    def do_okada_weights(self, arg):
        """
        Update SW-Okada regularization weights for co/postseismic constraints and re-solve.
        syntax: okada_weights <h_weight> <v_weight> [event_id|all [relax]] [coseismic|postseismic]
        Examples:
          okada_weights 10 10                                apply to all co/postseismic constraints
          okada_weights 5 5 all postseismic                   apply to all postseismic, any event
          okada_weights 50 50 us20005iis                       apply to one event (co + postseismic)
          okada_weights 20 20 us20005iis 0.050                 apply to one postseismic relaxation only
          okada_weights 50 50 us20005iis none coseismic        apply to one event, coseismic only
        The solver runs automatically after updating (without field interpolation).
        Use predict afterwards if you want the interpolated grid fields refreshed.
        """
        if not arg:
            print('syntax: okada_weights <h_weight> <v_weight> [event_id|all [relax]] [coseismic|postseismic]')
            return

        parts = arg.split()

        constraint_type = None
        if parts and parts[-1] in ('coseismic', 'postseismic'):
            constraint_type = parts.pop()

        try:
            if len(parts) == 2:
                h_weight, v_weight = float(parts[0]), float(parts[1])
                event_id, relax = None, None
            elif len(parts) == 3:
                h_weight, v_weight = float(parts[0]), float(parts[1])
                event_id = None if parts[2] in ('all', 'none') else parts[2]
                relax = None
            elif len(parts) == 4:
                h_weight, v_weight = float(parts[0]), float(parts[1])
                event_id = None if parts[2] in ('all', 'none') else parts[2]
                relax = float(parts[3])
            else:
                print('syntax: okada_weights <h_weight> <v_weight> [event_id|all [relax]] [coseismic|postseismic]')
                return
        except ValueError:
            print('syntax: okada_weights <h_weight> <v_weight> [event_id|all [relax]] [coseismic|postseismic]')
            return

        n = self.etm_stacker.update_okada_weights(h_weight, v_weight, event_id=event_id,
                                                   relax=relax, constraint_type=constraint_type)
        if n == 0:
            return

        print(f'Updated {n} constraint(s). Re-solving...')
        tic = time.time()
        self.velocities, self.postseismic = self.etm_stacker.solve()
        toc = time.time()
        print(f'Solved in {(toc - tic):.1f} sec')

    def do_interseismic_eligibility(self, arg=''):
        """
        Set the velocity-sigma limits that decide which stations may define the
        interseismic field, and re-solve.
        syntax: interseismic_eligibility
                interseismic_eligibility <h_mm/yr> <v_mm/yr>
        With no argument, print the current limits. The same as -is_sigma: a station
        qualifies when the larger of its East and North velocity sigmas is within h and
        its Up sigma within v; 0 disables that component. With both at 0 the solve does
        not re-decide eligibility, so the flags of the last solve stand.
        """
        missing = self._fill_config_defaults()
        if missing:
            print(f' -- This session predates {len(missing)} setting(s); filling in '
                  f'defaults: ' +
                  ', '.join(f'{k}={v!r}' for k, v in sorted(missing.items())))
        cfg = self.etm_stacker.config
        parts = arg.split()
        if not parts:
            print(f'horizontal sigma <= {cfg.interseismic_max_h_velocity_sigma * 1000.:g} '
                  f'mm/yr, vertical sigma <= {cfg.interseismic_max_v_velocity_sigma * 1000.:g} '
                  f'mm/yr (0 = off)')
            return
        try:
            if len(parts) != 2:
                raise ValueError
            h_sigma, v_sigma = float(parts[0]) / 1000., float(parts[1]) / 1000.
        except ValueError:
            print('syntax: interseismic_eligibility [<h_mm/yr> <v_mm/yr>]')
            return
        cfg.interseismic_max_h_velocity_sigma = h_sigma
        cfg.interseismic_max_v_velocity_sigma = v_sigma

        print('Re-solving...')
        tic = time.time()
        self.velocities, self.postseismic = self.etm_stacker.solve()
        print(f'Solved in {(time.time() - tic):.1f} sec')

    def do_print(self, arg=''):
        """
        print the <rms>|<vel>|<config>|<sparse>
              <rms>   : summary for the RMS of applied constraints 
              <vel>   : a priori vs constrained velocities
              <config>: summary of the stacker configuration 
              <sparse>: sparse-station misfit -- the WRMS increment table printed by
                        solve covers full stations only 
        """""

        if arg not in ('rms', 'vel', 'config', 'sparse'):
            print(f'Unknown argument {arg}')
            return

        if arg in ('rms', 'vel', 'sparse') and not self.etm_stacker.solved:
            print('System is not solved. Invoke solve first!')
            return

        if self.etm_stacker.solved and arg == 'rms':
            wrms = self.etm_stacker.constraints_rms()
            print('List ordered by descending constraint rms')
            for item in wrms:
                if item[0].constraint_type == ConstraintType.INTERSEISMIC:
                    unit = '[mm/yr]'
                else:
                    unit = '[mm]'

                print(f'{item[0].short_description():60s}' +
                      f' {item[1]:4} equations -> '
                      f'rms: {item[2] * 1000.: 8.3f} ' + unit + ' '
                      f'a priori: {item[0].h_sigma * 1000.:.3f} {item[0].v_sigma * 1000.:.3f}')

                #for eq in item[3]:
                #    res = ' '.join([f'{v * 1000:8.3f}' for v in eq[1]])
                #    print(f'  -> {eq[0]} {res} ' + unit)

        elif arg == 'sparse':
            sparse_constraint.report_sparse_misfit(self.etm_stacker)

        elif arg == 'config':
            self.etm_stacker.print_config()

        elif arg == 'vel' and self.velocities is not None:
            header = list(self.velocities[0].keys())
            print(f'{header[0]:8s} {header[1]:15s} {header[2]:15s} {header[3]:27s} '
                  f'{header[4]:27s} {header[5]:15s}')

            for stn in self.velocities:
                name = stn['station']
                vc = stn['constrained']
                vp = stn['a_priori']
                lon = stn['lon']
                lat = stn['lat']
                inter = stn['is_interseismic']
                print(f'{name} {lon:15.8f} {lat:15.8f} {vp[0] * 1000.:9.2f} '
                      f'{vp[1] * 1000.:9.2f} {vp[2] * 1000.:9.2f} {vc[0] * 1000.:9.2f} '
                      f'{vc[1] * 1000.:9.2f} {vc[2] * 1000.:9.2f} {inter}')

    @staticmethod
    def _command_flags(words, allowed):
        """Split leading keyword flags (any of `allowed`, any order) off a command's
        words: (set of flags, remaining words)."""
        flags = set()
        while words and words[0] in allowed:
            flags.add(words[0])
            words = words[1:]
        return flags, words

    def _station_prediction(self, net: str, stnm: str, remove_nuisance: bool = True):
        """The pieces test and overlay share for one station: its reference ETM
        (prediction.build_reference_etm: the station's own PPP ETM with the stack's event
        list, every geophysical parameter loosely tied to zero), which gives the data,
        epochs, outlier flags, nuisance terms and data sigmas; the model's validity window
        at its location; every field's parameter there from the interpolation
        coefficients (prediction.predict_station_parameters); the model at the epochs
        used ('model') and the data at those epochs ('data', E, N, U). With
        remove_nuisance, 'data' has the station's own nuisance terms removed
        (prediction.fit_station_nuisance: the reference fit's periodic terms and
        non-geophysical jumps, and a constant fitted to data minus model; 'nuisance' is
        the fit), otherwise it is the raw positions and 'nuisance' is None.
        'obs_sigma' (E, N, U) are the reference fit's per-epoch sigmas, its post-fit
        scatter at the effective degrees of freedom 'ref_dof'
        (prediction.reference_obs_sigma); 'ref_residual' (E, N, U) is the data minus the
        reference fit's model at the epochs used. 'window_data' (E, N, U) is the data
        (nuisance removed as in 'data') at every epoch inside the window, the reference
        fit's outliers included, and 'window_residual' that minus the model; 'window_inlier' flags its inliers, so
        'window_residual'[:, 'window_inlier'] is 'data' - 'model'. None, with a
        message, when the station is never inside the model's station hull or has no
        inlier inside the window."""
        etm = prediction.build_reference_etm(self.etm_stacker, self.cnn, net, stnm)
        config = etm.config

        sid = f'{net}.{stnm}'
        if etm.config.modeling.status == etm.config.modeling.status.UNABLE_TO_FIT:
            print(f'skipped {sid}: the reference ETM could not be fitted')
            return None
        lon, lat = float(config.metadata.lon[0]), float(config.metadata.lat[0])
        start, end = prediction.station_validity_window(self.etm_stacker, lon, lat)
        if start is None:
            print(f'skipped {sid}: never inside the model\'s station hull')
            return None

        t = etm.solution_data.time_vector
        inlier = np.asarray(etm.fit.outlier_flags, dtype=bool)
        in_window = (t >= start) & (t <= end)
        use = inlier & in_window
        if not np.any(use):
            print(f'skipped {sid}: no data inside the validity window {start:.3f}-{end:.3f}')
            return None

        neu = np.array(etm.solution_data.transform_to_local())
        data = neu[[1, 0, 2]][:, use]
        predictions = prediction.predict_station_parameters(self.etm_stacker, net, stnm, lon, lat)
        model = prediction.predict_station_displacement(predictions, lon, lat, t[use])

        # the same at every epoch inside the window, the reference fit's outliers included
        window_data = neu[[1, 0, 2]][:, in_window]
        window_model = prediction.predict_station_displacement(predictions, lon, lat,
                                                               t[in_window])

        nuisance = None
        if remove_nuisance:
            nuisance = prediction.fit_station_nuisance(etm, data - model, use)
            data = data - nuisance.values
            window_data = window_data - nuisance.all_values[:, in_window]

        # per-epoch sigmas of the reference fit (E, N, U), for weighting residuals
        sigmas, dof = prediction.reference_obs_sigma(etm)
        obs_sigma = sigmas[[1, 0, 2]][:, use]
        ref_residual = prediction.reference_residuals(etm, neu)[[1, 0, 2]][:, use]

        return dict(etm=etm, lon=lon, lat=lat, start=start, end=end, t=t, inlier=inlier,
                    in_window=in_window, use=use, data=data, model=model,
                    nuisance=nuisance, predictions=predictions, obs_sigma=obs_sigma,
                    ref_dof=dof[[1, 0, 2]], ref_residual=ref_residual,
                    window_data=window_data, window_residual=window_data - window_model,
                    window_inlier=inlier[in_window])

    @staticmethod
    def _residual_statistics(residual, obs_sigma, model_sigma) -> dict:
        """Per component (E, N, U): WRMS of the residuals weighted by 1/obs_sigma^2, the
        RMS of the normalized residuals residual / sqrt(obs_sigma^2 + model_sigma^2), and
        the fraction of those beyond 3. All arrays (3, n), in metres."""
        w = 1. / obs_sigma ** 2
        z = residual / np.sqrt(obs_sigma ** 2 + model_sigma ** 2)
        return dict(wrms=np.sqrt(np.sum(w * residual ** 2, axis=1) / np.sum(w, axis=1)),
                    nrms=np.sqrt(np.mean(z ** 2, axis=1)),
                    beyond3=np.mean(np.abs(z) > 3, axis=1),
                    obs_sigma=np.median(obs_sigma, axis=1),
                    model_sigma=np.median(model_sigma, axis=1))

    @staticmethod
    def _print_residual_statistics(st: dict, indent: str = '    '):
        """The lines test prints for _residual_statistics."""
        def row(label, v, fmt='8.2f', scale=1000.):
            return (f'{indent}{label:28s} '
                    + ' '.join(f'{c}: {x * scale:{fmt}}' for c, x in zip('ENU', v)))
        print(row('WRMS [mm]', st['wrms']))
        print(row('median sigma data/model [mm]', st['obs_sigma'])
              + '  /' + ' '.join(f' {x * 1000:6.2f}' for x in st['model_sigma']))
        print(row('normalized residual RMS', st['nrms'], scale=1.))
        print(row('normalized |z| > 3 [%]', st['beyond3'], scale=100.))

    @staticmethod
    def _nuisance_summary(nuisance) -> str:
        """One line naming the nuisance terms removed from a station's data."""
        if nuisance is None:
            return 'raw data (no nuisance terms removed, mean removed)'
        jumps = [lab[5:] for lab in nuisance.labels if lab.startswith('jump')]
        periodic = 'periodic' in nuisance.labels
        return (f'removed constant, {"periodic terms" if periodic else "no periodic terms"}, '
                f'{len(jumps)} non-geophysical jump(s)'
                + (f': {", ".join(jumps)}' if jumps else ''))

    def do_test(self, arg):
        """test [ts] [ref] [raw] <net.stnm> [<net.stnm> ...]
        Reduce each station's own time series by the model and plot the residuals of all
        stations together in a darts plot and histograms of the epochs used (inliers
        inside the validity window). With 'ts', instead, one figure per station in the
        ETM's layout: on the left the residuals (data - model) at the inliers, on the
        right the data at every epoch inside the validity window with the stack's model
        on top, the reference ETM's outliers in cyan (they carry the same nuisance terms
        and constant as the inliers). With 'ref', those figures plus, for each station,
        its reference ETM plotted as the ETM plots itself (the full time series with the
        model, its jumps and the outlier panel).

        Each station's data come from its reference ETM (prediction.build_reference_etm):
        the station's own PPP ETM fitted with the stack's event list
        (earthquakes_cherry_picked, as a station loaded into the stack), every
        geophysical parameter loosely tied to zero (1 m) so that a station with few
        epochs keeps every event instead of dropping the ones it cannot resolve. It is
        always fitted with robust least squares, even when the stack uses
        gls_for_all_stations. The outliers, the nuisance terms and the data sigmas below
        are this fit's.

        The model at a station is computed from the interpolation coefficients the solve
        uses to tie a station to each field, not from the display grid
        (geode/etm/stacker/prediction.py). A station that is part of the stack is
        predicted leave-one-out: from the other source stations only, never from its own
        estimate. Only data inside the model's validity window at the station are used:
        from the date its location enters the hull of the stack's stations to the last
        epoch any station in the stack observed; the rest are discarded. The station's
        own ETM outliers are discarded too.

        The station's own nuisance terms are removed first
        (prediction.fit_station_nuisance): its periodic terms and non-geophysical jumps
        (antenna, receiver, reference frame), with the amplitudes of the reference fit,
        and a constant fitted to data minus model. Its velocity and geophysical jumps are
        not removed: those are what is being tested. With 'raw' no nuisance term is
        removed, only the mean of each component.

        Per station it prints each field's predicted parameter (mm or mm/yr, with its
        formal sigma; LOO marks a leave-one-out prediction), the epochs used and
        discarded, the nuisance terms removed, the reference fit (geophysical jumps,
        effective degrees of freedom, and the RMS of the data minus its model at the
        epochs used), the
        value range and RMS of the data (PRIOR, nuisance removed) and of the residuals
        (AFTER) [mm], and:
          - WRMS: residuals weighted by 1/sigma^2, sigma being the reference fit's
            per-epoch observation sigma (prediction.reference_obs_sigma): its post-fit
            scatter, with the variance factor recomputed at the effective degrees of
            freedom n - trace(H), since the loose ties add nothing the fit's own dof
            count should credit. The model is compared against how well the station's
            own trajectory fits its data. This is a white-noise sigma: it ignores the
            correlation between epochs;
          - the median data sigma and the median model sigma: the model's formal sigma
            at each epoch, propagated through the full solution covariance with the
            cross-covariances between fields, without its constant part (absorbed by the
            constant);
          - normalized residuals z = residual / sqrt(data sigma^2 + model sigma^2): their
            RMS (about 1 when the residuals are as large as the sigmas say they should
            be, above 1 when the model misfits beyond them) and the percentage with
            |z| > 3.
        The same statistics over every station tested are printed at the end."""
        flags, words = self._command_flags(arg.split(), ('ts', 'ref', 'raw'))
        plot_ts = 'ts' in flags
        plot_ref = 'ref' in flags
        if not words:
            print('usage: test [ts] [ref] [raw] <net.stnm> [<net.stnm> ...]')
            return

        stnlist = process_stnlist(self.cnn, words)
        stn_t, stn_e, stn_n, stn_u = [], [], [], []
        all_res, all_obs, all_mod = [], [], []
        # every epoch inside the validity window, the reference fit's outliers included
        # per station, for the 'ts' and 'ref' figures
        station_plots = []

        for stn in stnlist:
            net, stnm = stn['NetworkCode'], stn['StationCode']

            try:
                sp = self._station_prediction(net, stnm, remove_nuisance='raw' not in flags)
                if sp is None:
                    continue
                t, use, inlier, in_window = sp['t'], sp['use'], sp['inlier'], sp['in_window']
                start, end, predictions = sp['start'], sp['end'], sp['predictions']

                enu = sp['data']
                enu_ = enu - sp['model']
                model_sigma = prediction.predict_station_sigma(
                    self.etm_stacker, predictions, sp['lon'], sp['lat'], t[use])

                # done applying models, remove mean (of the epochs used, from the outliers too)
                enu = enu - enu.mean(axis=1, keepdims=True)
                res_mean = enu_.mean(axis=1, keepdims=True)
                enu_ = enu_ - res_mean
                if plot_ts or plot_ref:
                    # the model on a continuous time vector inside the window; the
                    # residuals' mean is taken off the data, so data - model is what
                    # the right column shows
                    t_cont = sp['etm'].solution_data.time_vector_cont
                    t_cont = t_cont[(t_cont >= start) & (t_cont <= end)]
                    station_plots.append(dict(
                        sid=stationID(stn), etm=sp['etm'], t=t[in_window],
                        data=sp['window_data'] - res_mean,
                        residual=sp['window_residual'] - res_mean,
                        inlier=sp['window_inlier'], t_model=t_cont,
                        model=prediction.predict_station_displacement(
                            predictions, sp['lon'], sp['lat'], t_cont),
                        start=start, end=end))

                stn_t.extend(t[use].tolist())
                stn_e.extend(enu_[0].tolist())
                stn_n.extend(enu_[1].tolist())
                stn_u.extend(enu_[2].tolist())

                print(f'{stationID(stn)} validity window {start:.3f}-{end:.3f}: '
                      f'{int(use.sum())} epochs used, '
                      f'{int(np.sum(inlier & ~in_window))} outside the window, '
                      f'{int(np.sum(~inlier))} outliers')
                for p in predictions:
                    unit = 'mm/yr' if p.field.base_type == ConstraintType.INTERSEISMIC else 'mm'
                    loo = 'LOO' if p.leave_one_out else '   '
                    print(f'    {p.field.description:60s} {loo} {p.n_sources:3d} src '
                          + ' '.join(f'{c}: {v * 1000:8.2f} +- {e * 1000:6.2f}'
                                     for c, v, e in zip('ENU', p.value, p.sigma))
                          + f' {unit}')
                print(f'    {self._nuisance_summary(sp["nuisance"])}')

                ref = sp['ref_residual'] - sp['ref_residual'].mean(axis=1, keepdims=True)
                rrms = np.sqrt(np.mean(ref ** 2, axis=1)) * 1000.
                n_geo = sum(1 for j in sp['etm'].jump_manager.jumps
                            if j.fit and j.is_geophysical())
                print(f'    reference ETM: {n_geo} geophysical jump(s) tied at 1 m; '
                      f'effective dof '
                      + '/'.join(f'{d:.0f}' for d in sp['ref_dof'])
                      + '; residual RMS [mm] '
                      + ' '.join(f'{c}: {x:8.2f}' for c, x in zip('ENU', rrms)))

                prgn = (enu.max(axis=1) - enu.min(axis=1)) * 1000.
                argn = (enu_.max(axis=1) - enu_.min(axis=1)) * 1000.
                prms = np.sqrt(np.mean(enu ** 2, axis=1)) * 1000.
                arms = np.sqrt(np.mean(enu_ ** 2, axis=1)) * 1000.

                print(f'    value range PRIOR/AFTER [mm] '
                      f'E: {prgn[0]:8.2f}/{argn[0]:8.2f} '
                      f'N: {prgn[1]:8.2f}/{argn[1]:8.2f} '
                      f'U: {prgn[2]:8.2f}/{argn[2]:8.2f}')
                print(f'    RMS         PRIOR/AFTER [mm] '
                      f'E: {prms[0]:8.2f}/{arms[0]:8.2f} '
                      f'N: {prms[1]:8.2f}/{arms[1]:8.2f} '
                      f'U: {prms[2]:8.2f}/{arms[2]:8.2f}')
                self._print_residual_statistics(
                    self._residual_statistics(enu_, sp['obs_sigma'], model_sigma))

                all_res.append(enu_)
                all_obs.append(sp['obs_sigma'])
                all_mod.append(model_sigma)
            except Exception as e:
                print(f'skipped {stationID(stn)}: {str(e)}')

        if not stn_t:
            print('no station left to plot')
            return

        if len(all_res) > 1:
            print(f'All {len(all_res)} stations, {sum(r.shape[1] for r in all_res)} epochs:')
            self._print_residual_statistics(self._residual_statistics(
                np.hstack(all_res), np.hstack(all_obs), np.hstack(all_mod)))

        if plot_ts or plot_ref:
            raw = 'raw' in flags
            for p in station_plots:
                self.plot_station_residuals(
                    p['t'], p['data'] * 1000., p['residual'] * 1000., p['inlier'],
                    p['t_model'], p['model'] * 1000.,
                    title=f'{p["sid"]}: {"raw data" if raw else "data without nuisance terms"}'
                          f'; residuals and the stack\'s model (validity window '
                          f'{p["start"]:.3f}-{p["end"]:.3f})')
                if plot_ref:
                    # the station's reference ETM, full time series, as the ETM plots it
                    p['etm'].config.plotting_config.interactive = True
                    p['etm'].config.plotting_config.plot_show_outliers = True
                    p['etm'].plot()
            plt.show()
        else:
            self.plot_darts(np.array(stn_t), np.array(stn_e) * 1000.,
                            np.array(stn_n) * 1000.,
                            np.array(stn_u) * 1000.)

    def do_export(self, arg):
        """export interpolated field to text file
        available fields: interseismic"""

        if arg == 'interseismic':
            for field in self.etm_stacker.fields:
                if field.base_type == ConstraintType.INTERSEISMIC:
                    lon, lat = field.get_interpolation_grid_geographic()
                    np.savetxt('export_interseismic.txt',
                               np.array([lon, lat,
                                         field.enu_field[0, :] * 1000,
                                         field.enu_field[1, :] * 1000,
                                         field.enu_field[2, :] * 1000]).transpose(),
                               fmt=['%11.6f', '%10.6f', '%7.3f', '%7.3f', '%7.3f'],
                               header="interseismic velocities in mm/yr"
                                      "\ncreated on %s using %s"
                                      "\nlon lat e n u"
                                      % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), self.etm_stacker.filename))
                    break

    def do_overlay(self, arg):
        """overlay [raw] <net.stnm> [<net.stnm> ...]
        Plot each station's own time series with the model on top, one figure per
        station. The model is computed as in test: each field's parameter from the
        interpolation coefficients (leave-one-out for a station that is part of the
        stack), not from the display grid. Data and model are both limited to the
        model's validity window at the station (from the date its location enters the
        hull of the stack's stations to the last epoch any station in the stack
        observed); the station's own ETM outliers are not plotted.

        As in test, the data come from the station's reference ETM (its own PPP ETM
        with the stack's event list, geophysical parameters loosely tied to zero, robust
        least squares) and are
        plotted with its nuisance terms removed (periodic terms and non-geophysical jumps
        from that fit, and a constant);
        with 'raw' the raw positions are plotted. The model is shifted by the
        mean of data minus model, per component."""
        flags, words = self._command_flags(arg.split(), ('raw',))
        if not words:
            print('usage: overlay [raw] <net.stnm> [<net.stnm> ...]')
            return

        for stn in process_stnlist(self.cnn, words):
            net, stnm = stn['NetworkCode'], stn['StationCode']

            try:
                sp = self._station_prediction(net, stnm, remove_nuisance='raw' not in flags)
                if sp is None:
                    continue
                etm, use, lon, lat = sp['etm'], sp['use'], sp['lon'], sp['lat']
                predictions = sp['predictions']

                t_data = sp['t'][use]
                enu = sp['data']

                t_cont = etm.solution_data.time_vector_cont
                t_cont = t_cont[(t_cont >= sp['start']) & (t_cont <= sp['end'])]

                model = prediction.predict_station_displacement(predictions, lon, lat, t_cont)
                # the mean between the model and the data
                model += (enu - sp['model']).mean(axis=1, keepdims=True)

                print(f'{stationID(stn)} validity window {sp["start"]:.3f}-{sp["end"]:.3f}: '
                      f'{int(use.sum())} epochs plotted, {len(predictions)} field(s); '
                      f'{self._nuisance_summary(sp["nuisance"])}')

                self.plot_overlay(
                    t_data, enu[0] * 1000., enu[1] * 1000., enu[2] * 1000.,
                    t_cont, model[0] * 1000., model[1] * 1000., model[2] * 1000.,
                    title=f'{stationID(stn)}: '
                          f'{"raw data" if "raw" in flags else "data without nuisance terms"} '
                          f'and model (validity window {sp["start"]:.3f}-{sp["end"]:.3f})')
            except Exception as e:
                print(f'skipped {stationID(stn)}: {str(e)}')

    @staticmethod
    def plot_darts(t_, e_, n_, u_):

        plt.ion()
        fig, axes = plt.subplots(nrows=2, ncols=2, figsize=(16, 10))

        ax = axes[0, 0]

        residuals = np.sqrt(e_ ** 2 + n_ ** 2)

        mask = np.abs(residuals) <= iqr(residuals) * 5

        print(f'Filtered {len(mask) - np.sum(mask)} observations as outliers out of {len(mask)} ')

        # Generate circle points
        theta = np.linspace(0, 2 * np.pi, 100)
        x = 10 * np.cos(theta)
        y = 10 * np.sin(theta)

        ax.plot(x, y, 'r-', linewidth=2)
        ax.plot(2*x, 2*y, 'r--', linewidth=2)
        ax.plot(4 * x, 4 * y, 'r:', linewidth=2)
        scatter = ax.scatter(e_[mask], n_[mask], c=t_[mask], s=12,
                             alpha=0.8,  # Transparency,
                             cmap='viridis', edgecolors='none')
        cbar = plt.colorbar(scatter, ax=ax, label='Time (years)')
        cbar.ax.tick_params(labelsize=8)  # Adjust tick label size

        ax.grid(True)
        ax.set_xlabel(f"East [mm]")
        ax.set_ylabel(f"North [mm]")
        ax.set_title(f"Residuals East-North")
        ax.axis('equal')

        xlim, ylim = ax.get_xlim(), ax.get_ylim()

        ax = axes[0, 1] # north
        ax.hist(n_[mask], bins=100, alpha=0.75, density=True,
                color=(0, 150 / 255, 235 / 255), orientation='horizontal')

        ax.set_xlabel('Frequency')
        ax.set_ylabel(f"North Residuals [mm]")
        ax.set_ylim(ylim)
        ax.grid(True)

        ax = axes[1, 0] # east
        ax.hist(e_[mask], bins=100, alpha=0.75, density=True,
                color=(0, 150 / 255, 235 / 255), orientation='vertical')
        ax.set_xlabel('Frequency')
        ax.set_ylabel(f"East Residuals [mm]")
        ax.grid(True)
        ax.set_xlim(xlim)

        ax = axes[1, 1] # up
        residuals = np.abs(u_)
        mask = np.abs(residuals) <= iqr(residuals) * 5

        ax.hist(u_[mask], bins=100, alpha=0.75, density=True,
                color=(0, 150 / 255, 235 / 255), orientation='vertical')
        ax.set_xlabel('Frequency')
        ax.set_ylabel(f"Up Residuals [mm]")
        ax.grid(True)

        plt.show()

    @staticmethod
    def plot_station_residuals(t_, data, residual, inlier, t_model, model, title=None):
        """One station, the ETM's layout: on the left the residuals (data - model; E, N,
        U rows, mm) at the inliers; on the right the data at every epoch, the outliers in
        cyan, with the model (on t_model) on top. The columns share the time axis only,
        so outliers far off do not flatten the residual panels."""

        blue = (0, 150 / 255, 235 / 255)
        plt.ion()
        fig, axes = plt.subplots(nrows=3, ncols=2, figsize=(16, 10), sharex=True)
        if title:
            fig.suptitle(title)

        for row, label in enumerate(('East', 'North', 'Up')):
            ax = axes[row, 0]
            ax.plot(t_[inlier], residual[row][inlier], 'o', color=blue, markersize=2)
            ax.axhline(0., color='red', linewidth=1)
            ax.set_ylabel(f'{label} [mm]')
            ax = axes[row, 1]
            ax.plot(t_[~inlier], data[row][~inlier], 'o', color='cyan', markersize=2)
            ax.plot(t_[inlier], data[row][inlier], 'o', color=blue, markersize=2)
            ax.plot(t_model, model[row], color='red')
            for ax in axes[row]:
                ax.grid(True)

        for ax in axes[-1]:
            ax.set_xlabel('Years [yr]')
        axes[0, 0].set_title('Residuals, data - model (reference ETM inliers)')
        axes[0, 1].set_title(f'Data and the stack\'s model ({int(np.sum(~inlier))} '
                             f'outliers in cyan)')
        return axes

    @staticmethod
    def plot_overlay(t_s, e_s, n_s, u_s, t_m, e_m, n_m, u_m, title=None):

        plt.ion()
        fig, axes = plt.subplots(nrows=3, ncols=1, figsize=(16, 10))
        if title:
            fig.suptitle(title)

        ax = axes[0]

        ax.plot(t_s, e_s, 'o', color=(0, 150 / 255, 235 / 255), markersize=2)
        ax.plot(t_m, e_m, color='red')

        ax.grid(True)
        ax.set_xlabel(f"Years [yr]")
        ax.set_ylabel(f"East [mm]")

        ax = axes[1]  # north
        ax.plot(t_s, n_s, 'o', color=(0, 150 / 255, 235 / 255), markersize=2)
        ax.plot(t_m, n_m, color='red')

        ax.grid(True)
        ax.set_xlabel(f"Years [yr]")
        ax.set_ylabel(f"North [mm]")

        ax = axes[2]  # up
        ax.plot(t_s, u_s, 'o', color=(0, 150 / 255, 235 / 255), markersize=2)
        ax.plot(t_m, u_m, color='red')

        ax.grid(True)
        ax.set_xlabel(f"Years [yr]")
        ax.set_ylabel(f"Up [mm]")

        plt.show()

    def do_predict(self, arg):
        """recompute the inter, co, and postseismic interpolated fields"""
        self.etm_stacker.interpolate_fields_to_grid()

    def do_solve(self, arg):
        """
        Trigger EtmStacker solver: collect constraints and obtain parameters
        Call solve false to avoid interpolating the fields onto the grid.
        syntax: solve [false]
        """
        tic = time.time()
        if arg.strip() == '':
            self.velocities, self.postseismic = self.etm_stacker.solve()
        else:
            self.velocities, self.postseismic = self.etm_stacker.solve(interpolate_fields=False)
        toc = time.time()
        print(f'Solved in {(toc - tic):.1f} sec')

def main():

    def_config = EtmStackerConfig()

    parser = argparse.ArgumentParser(description='Routines to stack ETMs and jointly estimate parameters',
                                     formatter_class=SmartHelpFormatter)

    parser.add_argument('stnlist', type=str, nargs='*',
                        help=SmartHelpFormatter.RAW_MARKER + station_list_help())

    parser.add_argument('-is', '--interseismic_sigmas', type=float,
                        default=[def_config.interseismic_h_sigma * 1000., def_config.interseismic_v_sigma * 1000.],
                        metavar='mm/yr', nargs=2,
                        help=f"Interseismic horizontal and vertical sigmas (given in mm/yr) to use for the "
                             f"interseismic constraints. Default h={def_config.interseismic_h_sigma * 1000.} "
                             f"mm/yr and v={def_config.interseismic_v_sigma * 1000.} mm/yr.")

    parser.add_argument('-cs', '--coseismic_sigmas', type=float,
                        default=[def_config.coseismic_h_sigma * 1000., def_config.coseismic_v_sigma * 1000.],
                        metavar='mm', nargs=2,
                        help=f"Coseismic horizontal and vertical sigmas (given in mm) to use for the "
                             f"coseismic constraints. Default values are h={def_config.coseismic_h_sigma * 1000.} "
                             f"mm and v={def_config.coseismic_v_sigma * 1000.} mm.")

    parser.add_argument('-ps', '--postseismic_sigmas', type=float,
                        default=[def_config.postseismic_h_sigma * 1000., def_config.postseismic_v_sigma * 1000.],
                        metavar='mm', nargs=2,
                        help=f"Postseismic horizontal and vertical sigmas (given in mm) to use for the "
                             f"postseismic constraint rows of the field's sources (stations whose own "
                             f"data determine the decay amplitude); see --postseismic_nonsource_sigmas "
                             f"for the others. Default values are h={def_config.postseismic_h_sigma * 1000.} "
                             f"mm and v={def_config.postseismic_v_sigma * 1000.} mm.")

    parser.add_argument('-ps_ns', '--postseismic_nonsource_sigmas', type=float,
                        default=[def_config.postseismic_nonsource_h_sigma * 1000.,
                                 def_config.postseismic_nonsource_v_sigma * 1000.],
                        metavar='mm', nargs=2,
                        help="Horizontal and vertical sigmas (mm) of the postseismic constraint "
                             "rows of stations whose own data do not determine their decay "
                             "amplitude for an event: such a station takes the amplitude from "
                             "the event's field to within this. --postseismic_sigmas applies to "
                             "the stations that do determine it (the field's sources). "
                             f"Default h={def_config.postseismic_nonsource_h_sigma * 1000.:g} and "
                             f"v={def_config.postseismic_nonsource_v_sigma * 1000.:g} mm.")

    parser.add_argument('-vv', '--vertical_velocity_sigma', type=float,
                        default=def_config.vertical_velocity_sigma * 1000., metavar='mm/yr',
                        help=f"Sigma of the zero-mean prior on every station's vertical velocity "
                             f"(mm/yr). The other constraints only tie stations to one another, so "
                             f"without it a short record can trade its vertical velocity against its "
                             f"postseismic decays. Default {def_config.vertical_velocity_sigma * 1000.:g} "
                             f"mm/yr.")

    parser.add_argument('-gap', '--gap_sigmas', type=float,
                        default=[def_config.gap_h_sigma * 1000., def_config.gap_v_sigma * 1000.],
                        metavar='mm', nargs=2,
                        help="Horizontal and vertical sigmas (mm) of the data-gap constraint: across "
                             "a gap in a station's record holding several coseismic offsets, the "
                             "station's data fix their sum but not how it splits among the events, "
                             "and that sum is tied to the sum of the events' field predictions. "
                             f"Default h={def_config.gap_h_sigma * 1000.:g} mm and "
                             f"v={def_config.gap_v_sigma * 1000.:g} mm.")

    parser.add_argument('-sw', '--station_weight', type=float, default=1.0, metavar='unitless',
                        help="Station scale weight to form the normal equations. Default value is 1.0")

    parser.add_argument('-vm', '--vertical_method', type=str, default=def_config.vertical_method,
                        metavar='method', choices=['diskload', 'spline2d', 'rectload'],
                        help="Vertical interpolation method. Choose from diskload, spline2d, and rectload. Default "
                             f"is {def_config.vertical_method}")

    parser.add_argument('-vr', '--vertical_load_radius', type=float,
                        default=def_config.vertical_load_radius, metavar='km',
                        help=f"Vertical loading grid (for methods diskload and rectload). "
                             f"Default value is {def_config.vertical_load_radius} km")

    parser.add_argument('-t', '--tension', type=float, default=def_config.tension, metavar='unitless',
                        help=f"Tension parameter for method spline2d. "
                             f"Default value is {def_config.tension}")

    parser.add_argument('-ts', '--min_time_span', type=float, default=def_config.min_time_span,
                        metavar='years',
                        help=f"Minimum time span (in years) to include a station. "
                             f"Default is {def_config.min_time_span} years")

    parser.add_argument('-sc', '--min_span_completion', type=float, default=def_config.min_span_completion,
                        metavar='percent',
                        help=f"Minimum span completion (%%) to include a station. Stations with fewer "
                             f"observations relative to their data span are dropped. "
                             f"Default is {def_config.min_span_completion}%%")

    parser.add_argument('-s_score', '--s_score_mag_limit', type=float, default=6.0, metavar='magnitude',
                        help="Limit the s-score search to earthquakes with magnitude >= {magnitude}. Default is 6.0")

    parser.add_argument('-ps_separability', '--postseismic_min_separability', type=float,
                        default=def_config.postseismic_min_separability, metavar='fraction',
                        help="Drop an earthquake's postseismic term from a station's ETM when the "
                             "station has no data from before that event AND less than this "
                             "fraction of the decay column's variance survives removing a constant "
                             "and a trend over the station's own span -- i.e. the column is "
                             "effectively a straight line, so fitting it recovers no postseismic "
                             "signal while taking an arbitrary share of the velocity, and it "
                             "keeps the station out of the interseismic field. An event the "
                             "station actually observed is never dropped, however collinear: "
                             "separating that from velocity is what the stacker is for. "
                             f"Default {def_config.postseismic_min_separability:g}; 0 disables the "
                             "filter and fits every event back to the post_seismic_back_lim "
                             "window however flat its column.")

    parser.add_argument('-ps_role_tol', '--postseismic_role_tolerance', type=float,
                        default=def_config.postseismic_role_tolerance, metavar='fraction',
                        help="Separability cutoff that decides, per station and event, whether "
                             "the station's own data determines that event's decay amplitude. "
                             "Above it, the station's parameter joins the interpolation basis "
                             "that defines the event's postseismic field; below it, the "
                             "station's amplitude is anchored by the field. Every station is "
                             "tied to the field either way. Same measure and same scale as "
                             "-ps_separability. An event with fewer than two stations above "
                             "the cutoff has no resolving station anywhere and its decay is "
                             f"dropped network-wide. Default "
                             f"{def_config.postseismic_role_tolerance:g}; 0 puts every admitted "
                             "station with post-event data in the basis.")

    parser.add_argument('-src_sig', '--source_sigma_limit', type=float,
                        default=def_config.source_sigma_limit * 1000., metavar='mm',
                        help="Largest own-data sigma (the larger of East and North, from the "
                             "station's own normal equations, before any constraint) at which a "
                             "station's coseismic offset or decay amplitude may act as an "
                             "interpolation source -- in the leave-one-out ties, the grid field "
                             "and the plane selection. Above it, typically a gap across the "
                             "onset that also holds another jump, the station's own data do not "
                             "determine the parameter, and the station is a target only. "
                             f"Default {def_config.source_sigma_limit * 1000.:g} mm.")

    parser.add_argument('-is_sigma', '--interseismic_max_velocity_sigma', type=float, nargs=2,
                        default=[def_config.interseismic_max_h_velocity_sigma * 1000.,
                                 def_config.interseismic_max_v_velocity_sigma * 1000.],
                        metavar='mm/yr',
                        help="Largest formal velocity sigma (mm/yr), horizontal (the larger of "
                             "East and North) and vertical, at which a station may DEFINE the "
                             "interseismic field. Measured on the system with the co/postseismic "
                             "ties applied and the station's own decay amplitudes free, with the "
                             "station's weight scale divided out, so a station that came online "
                             "after an event can qualify when the postseismic fields supply its "
                             "decays, and a short record whose velocity is still uncertain to "
                             "1-2 mm/yr does not. 0 disables that component's test; with both at "
                             "0 a station qualifies only if it has data before its first "
                             "earthquake, which in a subduction margin admits almost nobody. "
                             "Default "
                             f"h={def_config.interseismic_max_h_velocity_sigma * 1000.:g} and "
                             f"v={def_config.interseismic_max_v_velocity_sigma * 1000.:g} mm/yr.")

    parser.add_argument('-sparse', '--sparse_constraints', action='store_true',
                        default=def_config.sparse_constraints_enabled,
                        help="Let sparse stations (those failing -sc/-ts) feed back into the shared "
                             "interseismic/coseismic/postseismic fields instead of being set aside as "
                             "observation-only. Default is off.")

    parser.add_argument('-sparse_constraint_mode', '--sparse_constraint_mode', action='store_true',
                        default=def_config.sparse_constraint_mode,
                        help="With -sparse: collapse each sparse station's own field estimate (via "
                             "pseudo-inverse) and inject it as a constraint capped at that field's own "
                             "h_sigma/v_sigma, instead of folding its per-epoch data into the base system "
                             "at full data strength. Validated to resolve cross-station distortion that "
                             "the default (data-strength) injection can produce; still off by default "
                             "pending cleanup of the two paths. Recommended when using -sparse.")

    parser.add_argument('-no_gls', '--no_gls_for_all_stations', action='store_true',
                        default=not def_config.gls_for_all_stations,
                        help="Fit every station's own ETM with robust least squares instead of "
                             "NoiseCovarianceGLS, and weight its contribution to the shared normal "
                             "equations with a diagonal per-epoch sigma instead of its full colored-noise "
                             "covariance. GLS is the default because the diagonal weight treats correlated "
                             "daily epochs as independent observations: velocity sigmas come out 3-11x too "
                             "small, and not by a uniform factor, so the RELATIVE weighting between "
                             "stations is wrong too -- a 2.6-year record can end up weighted as more "
                             "informative about velocity than a 21-year one. Use this only for a quick "
                             "look or to reproduce an older run; the uncertainties it produces are not "
                             "usable.")

    parser.add_argument('-parallel_workers', '--parallel_workers', type=int,
                        default=def_config.parallel_workers, metavar='n',
                        help="Build station ETMs across this many worker processes (local cores of this "
                             "machine only) instead of one at a time. Only affects how stations are built, "
                             f"not the shared normal-equation solve itself. Default {def_config.parallel_workers} "
                             "(serial).")

    parser.add_argument('-coseismic_okada_h_weight', '--coseismic_sw_okada_h_weight', type=float,
                        default=def_config.coseismic_sw_okada_h_weight, metavar='weight',
                        help="How strongly a coseismic field's spatial interpolation is regularized toward "
                             "that event's Okada elastic-dislocation shape (decay with distance from the "
                             "fault) versus a free data-driven spline. 1.0 (default) weighs both equally; "
                             "~0.01 is data-dominated, ~10 is strongly Okada-dominated (values above ~10 "
                             "saturate). Only constrains the field's spatial shape, never its overall "
                             "amplitude. Usually best left at the default: a coseismic jump is a "
                             "discontinuous step the data alone resolves well, including genuine "
                             "station-to-station variation a strong Okada penalty would suppress -- see "
                             "-postseismic_okada_h_weight for the knob meant to be turned up. Applied to "
                             "every event from the start of the run -- see the interactive okada_weights "
                             "command to change it mid-session instead.")

    parser.add_argument('-coseismic_okada_v_weight', '--coseismic_sw_okada_v_weight', type=float,
                        default=def_config.coseismic_sw_okada_v_weight, metavar='weight',
                        help="Vertical-component counterpart of -coseismic_okada_h_weight. Default "
                             f"{def_config.coseismic_sw_okada_v_weight}.")

    parser.add_argument('-postseismic_okada_h_weight', '--postseismic_sw_okada_h_weight', type=float,
                        default=def_config.postseismic_sw_okada_h_weight, metavar='weight',
                        help="Same mechanism as -coseismic_okada_h_weight, applied to postseismic "
                             "constraints instead. This is the knob meant to be turned up: postseismic "
                             "decay is collinear with each station's own interseismic velocity within its "
                             "own normal equations, so the data alone can't reliably separate the two, and "
                             "the fault's spatially-consistent physical shape helps break that ambiguity. "
                             "Start around 3-5 and raise from there -- 10 can be too strong (some stations' "
                             "postseismic predictions stop following their data); values above ~10 "
                             "saturate regardless. Default 1.0 (same as coseismic, data-dominated).")

    parser.add_argument('-postseismic_okada_v_weight', '--postseismic_sw_okada_v_weight', type=float,
                        default=def_config.postseismic_sw_okada_v_weight, metavar='weight',
                        help="Vertical-component counterpart of -postseismic_okada_h_weight. Default "
                             f"{def_config.postseismic_sw_okada_v_weight}.")

    parser.add_argument('-load', '--load_from_file', type=str, default=None, metavar='filename',
                        help="Load ETM stacker session from pickle file")

    parser.add_argument('-load_json', '--load_json', type=str, default=None, metavar='path',
                        help="Path to folder containing the json files for the ETMs (rather than using the db)")

    parser.add_argument('-save_json', '--save_json', type=str, default=None, metavar='path',
                        help="Path to folder to save ETM json files (this makes the reprocess faster)")

    parser.add_argument('-plot_timeline', '--plot_timeline', type=str, nargs='?',
                        const='', default=None, metavar='filename',
                        help="Write the station/event timeline once the system is built: "
                             "each station's data coverage and density against the "
                             "earthquake catalogue, which (station, event) pairs have a "
                             "decay column, whether that station's own record resolves "
                             "the amplitude or leaves it to the tie to its neighbours, "
                             "and the resolving-station count per event against the "
                             "two needed to keep it. Read this when an event lost its "
                             "decay and you want to see which stations were counted. "
                             "Defaults to <session>_timeline.png; one file per "
                             "configured relaxation when there is more than one. More "
                             "than 60 stations are split into pages of 60 rows: pages "
                             "of one file for a .pdf name, otherwise <stem>_p<k><ext> "
                             "per page. The interactive plot_timeline command does the "
                             "same thing, or without a filename opens a scrollable "
                             "plot with hover read-outs.")

    parser.add_argument('-plot_matrix', '--plot_matrix', type=str, nargs='?',
                        const='', default=None, metavar='filename',
                        help="Write the station/event role matrix once the system is "
                             "built: the -plot_timeline content on an event axis, one "
                             "equal-width column per event (so events close in time do "
                             "not overprint), each cell coloured by the pair's decay "
                             "separability, outlined where the station resolves the "
                             "amplitude and crossed where the decay was removed, with "
                             "the resolving-station count per event below. Defaults to "
                             "<session>_matrix.png; one file per configured relaxation "
                             "and pages of 60 stations, as for -plot_timeline. The "
                             "interactive command is plot_timeline matrix.")

    parser.add_argument('-batch', '--batch', action='store_true',
                        help="Exit after building, solving and writing any requested "
                             "output instead of dropping into the interactive shell.")

    parser.add_argument('-force', '--force_earthquakes', nargs='+', default=[], metavar='event_id',
                        help="Add cherry-picked seismic earthquake (that fall outside of s_score_mag_limit) to the "
                             "list of jump functions to fit (using the USGS event id). Event needs to have an "
                             "s-score > 0 to be considered, even if it has been cherry-picked")

    parser.add_argument('-relax', '--default_relax', type=float, nargs='+',
                        default=ModelingParameters().relaxation,
                        help="Relaxation value(s) to use during the fit. Default as defined by the station in "
                             "the database or in the ETM module (0.05 and 1 years)")

    parser.add_argument('-etm_verbosity', '--etm_verbosity',
                        choices=['quiet', 'info', 'debug'], default='quiet',
                        help="Determine how detailed the execution messages should be. "
                             "Default is 'info'")

    add_version_argument(parser)

    args = parser.parse_args()

    cnn = Cnn('gnss_data.cfg', write_cfg_file=True)

    console.reset_phases()

    setup_etm_logging(level=VERBOSITY_MAP[args.etm_verbosity])

    if args.stnlist:
        stnlist = process_stnlist(cnn, args.stnlist)
    else:
        stnlist = []

    etm_stacker = None
    # user loading from a previous session pickle
    if not args.load_from_file:

        config = EtmStackerConfig(
            earthquake_magnitude_limit=args.s_score_mag_limit,
            relaxation=np.array(args.default_relax),
            earthquakes_cherry_picked=args.force_earthquakes,
            interseismic_h_sigma=args.interseismic_sigmas[0] / 1000.,
            interseismic_v_sigma=args.interseismic_sigmas[1] / 1000.,
            vertical_velocity_sigma=args.vertical_velocity_sigma / 1000.,
            gap_h_sigma=args.gap_sigmas[0] / 1000.,
            gap_v_sigma=args.gap_sigmas[1] / 1000.,
            coseismic_h_sigma=args.coseismic_sigmas[0] / 1000.,
            coseismic_v_sigma=args.coseismic_sigmas[1] / 1000.,
            postseismic_h_sigma=args.postseismic_sigmas[0] / 1000.,
            postseismic_v_sigma=args.postseismic_sigmas[1] / 1000.,
            postseismic_nonsource_h_sigma=args.postseismic_nonsource_sigmas[0] / 1000.,
            postseismic_nonsource_v_sigma=args.postseismic_nonsource_sigmas[1] / 1000.,
            station_weight_scale=args.station_weight,
            vertical_method=args.vertical_method,
            vertical_load_radius=args.vertical_load_radius,
            tension=args.tension,
            min_span_completion=args.min_span_completion,
            min_time_span=args.min_time_span,
            postseismic_min_separability=args.postseismic_min_separability,
            postseismic_role_tolerance=args.postseismic_role_tolerance,
            source_sigma_limit=args.source_sigma_limit / 1000.,
            interseismic_max_h_velocity_sigma=args.interseismic_max_velocity_sigma[0] / 1000.,
            interseismic_max_v_velocity_sigma=args.interseismic_max_velocity_sigma[1] / 1000.,
            sparse_constraints_enabled=args.sparse_constraints,
            sparse_constraint_mode=args.sparse_constraint_mode,
            gls_for_all_stations=not args.no_gls_for_all_stations,
            parallel_workers=args.parallel_workers,
            coseismic_sw_okada_h_weight=args.coseismic_sw_okada_h_weight,
            coseismic_sw_okada_v_weight=args.coseismic_sw_okada_v_weight,
            postseismic_sw_okada_h_weight=args.postseismic_sw_okada_h_weight,
            postseismic_sw_okada_v_weight=args.postseismic_sw_okada_v_weight
        )

        etm_stacker = EtmStacker(config)

        etm_stacker.prepare_earthquake_list(cnn, stnlist)

        etm_stacker.add_stations_parallel(cnn, stnlist,
                                          json_folder=args.load_json,
                                          save_json_folder=args.save_json)

        etm_stacker.build_system(cnn)

        datestr = datetime.now().strftime('%Y%m%d_%H%M%S')
        etm_stacker.filename = f'etm_stacker_session_{datestr}'

        etm_stacker.solve()
    else:
        print(f' -- Loading saved session {args.load_from_file}')
        with open(args.load_from_file, 'rb') as f:
            etm_stacker = pickle.load(f)

        etm_stacker.filename = os.path.basename(args.load_from_file).removesuffix('.pkl')

    if etm_stacker.solved:
        print(' -- System shows up as solved')
    else:
        print(' -- System needs to be solved first')

    # Deliberately not gated on etm_stacker.solved: the roles and the drop are decided
    # in build_system, so these figures are readable -- and most useful -- exactly when
    # a solve has failed or has not been run yet.
    for requested, suffix, matrix, what in (
            (args.plot_timeline, 'timeline', False, 'Station/event timeline'),
            (args.plot_matrix, 'matrix', True, 'Station/event matrix')):
        if requested is None:
            continue
        stem, ext = os.path.splitext(requested or f'{etm_stacker.filename}_{suffix}')
        ext = ext or '.png'
        relaxations = np.atleast_1d(etm_stacker.config.relaxation)
        for relax in relaxations:
            out = (f'{stem}{ext}' if relaxations.size == 1
                   else f'{stem}_relax{float(relax):g}{ext}')
            for path in plot_station_event_timeline(etm_stacker, relaxation=float(relax),
                                                    output_file=out, matrix=matrix) or []:
                print(f' -- {what} written to {path}')

    if args.batch:
        return

    # Interactive user mode
    EtmStackerShell(etm_stacker, cnn).cmdloop()

if __name__ == '__main__':
    main()
