"""
Station coverage against the earthquake catalogue, with each station's role per event.

Answers three questions in one figure that are otherwise spread across the log:

  - when does each station have data, how dense is it, and where are its gaps
  - which events kept a postseismic decay, which lost it, and how close the ones that
    lost it came to surviving
  - for every (station, event) pair, does that station's own record determine the decay
    amplitude, or is the amplitude left to the constraint that ties it to its
    neighbours, or was the station never admitted by the s-score at all

The third is a relation between stations and events, so it cannot live on a shared y
axis: events are drawn as vertical lines and the glyph sits where an event's line crosses
a station's row. That placement is the point -- a station whose amplitude is anchored by
its neighbours usually has a coverage bar starting well to the right of the line, so the
figure shows why the measure came out as it did rather than just asserting it.

Resolved or not is a statement about the data, not about two kinds of station: every
admitted station is tied to the field, and one whose own normal equations leave the
column undetermined has it determined by that tie, which is simply what the joint solve
does. The distinction decides only which parameters enter the interpolation basis.

The lower panel counts resolving stations per event against constraints/roles.MIN_SOURCES.
An event below that line has no station able to estimate its amplitude, so nothing
anchors it anywhere, and its decay is dropped network-wide -- the panel is the drop rule
drawn rather than described, and a bar sitting just under the line is a catalogue entry
worth a second look.

Coverage is drawn twice per station: a pale bar for the span between first and last
observation, and a darker raster for the weeks that actually have data. The difference
between them IS the completeness that EtmStackerConfig.min_span_completion gates on, so a
station held back for sparsity looks visibly different from a short one rather than
identical to it.

Resolving stations are drawn as a single filled marker. The rest are shaded by their
separability (constraints/roles.decay_separability) on a log scale, because the quantity
spans orders of magnitude below the cutoff and a linear ramp renders all of them the same
pale tone. Sparse stations own no trajectory parameters at all, so they can resolve
nothing however long their records are; they are drawn in their own block below the full
stations, and only when there are any.

What this figure deliberately does not show is how much a resolving station contributes.
The interpolation coefficients fall off with distance, so one 800 km from the rupture
counts for very little; for that, read the per-event field map instead.
"""
from typing import Dict, List, Optional, Sequence, Tuple

import logging

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm, ListedColormap
from matplotlib.lines import Line2D

from ..core.type_declarations import JumpType
from ..stacker.constraints import roles as roles_module
from ..stacker.grid_system import model_start_date
from ...Utils import stationID

logger = logging.getLogger(__name__)

# Weeks per coverage bin. The raster is built with imshow rather than a scatter because
# a daily scatter is millions of points for a network of this size and renders unusably
# slowly, while telling you nothing the binned version does not.
_BIN_YEARS = 7.0 / 365.25

# Longest break still drawn as part of one continuous span bar. Anything longer is a real
# outage worth seeing as a break rather than as a pale stretch behind an empty raster.
_SPAN_GAP_YEARS = 1.0

_SPAN_COLOR = '#dcdcdc'
_PRESENT_COLOR = '#3c3c3c'
_SPARSE_PRESENT_COLOR = '#2e7d32'
_SOURCE_COLOR = '#1f4e9c'
_BORROW_EDGE = '#8a4500'
_DROPPED_COLOR = '#9a9a9a'
_DROPPED_EVENT_COLOR = '#b0b0b0'
_KEPT_EVENT_COLOR = '#c23b22'
_VALIDITY_COLOR = '#1b7f9e'
_ROW_GUIDE_COLOR = '#a8a8a8'

# Floor for the log colour scale on borrower separability. Below this the column is flat
# to machine precision for any practical purpose and the exact value carries no meaning.
_SEP_FLOOR = 1e-6


def _epochs(stn) -> np.ndarray:
    return np.array([d.fyear for d in stn.etm.solution_data.coordinates.dates])


def _coverage(epochs: Sequence[np.ndarray], t0: float, t1: float) -> np.ndarray:
    """Boolean (station, time-bin) raster of where each station has observations."""
    n_bins = max(int(np.ceil((t1 - t0) / _BIN_YEARS)), 1)
    grid = np.zeros((len(epochs), n_bins), dtype=bool)
    for row, t in enumerate(epochs):
        if not t.size:
            continue
        idx = np.clip(((t - t0) / _BIN_YEARS).astype(int), 0, n_bins - 1)
        grid[row, idx] = True
    return grid


def _spans(t: np.ndarray) -> List[Tuple[float, float]]:
    """(start, width) of each continuous stretch of record, merging breaks under a year."""
    if not t.size:
        return []
    t = np.sort(t)
    breaks = np.where(np.diff(t) > _SPAN_GAP_YEARS)[0]
    starts = np.concatenate([[t[0]], t[breaks + 1]])
    ends = np.concatenate([t[breaks], [t[-1]]])
    return [(float(a), float(max(b - a, _BIN_YEARS))) for a, b in zip(starts, ends)]


_DROPPED = 'dropped'


def _status_table(stacker, stations: Sequence, events: Sequence, relaxation: float,
                  sparse: bool) -> Dict[Tuple[int, str], Tuple[object, float]]:
    """
    (status, separability) for every admitted (station row, event) pair, computed once.

    status is True when the station's own record determines the amplitude, False when the
    constraint determines it, and _DROPPED when the column is gone network-wide.

    The previous version called decay_separability from inside the draw loop, which is a
    QR factorisation per station per event per render. Here each station's epochs are
    read once and each pair scored once.
    """
    out: Dict[Tuple[int, str], Tuple[object, float]] = {}
    tolerance = stacker.config.postseismic_role_tolerance

    for row, stn in enumerate(stations):
        t = _epochs(stn)
        stored = getattr(stn, 'postseismic_resolved', None) or {}
        for event in events:
            jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
            if jump is None:
                continue
            sep = roles_module.decay_separability(t, float(event.date.fyear), relaxation)

            # A decay that is no longer fit was dropped for this event network-wide; the
            # station was admitted but carries no column, which is a different thing from
            # carrying one the constraint determines.
            if not jump.fit or jump.p.jump_type not in (JumpType.COSEISMIC_JUMP_DECAY,
                                                        JumpType.POSTSEISMIC_ONLY):
                out[(row, event.id)] = (_DROPPED, sep)
                continue

            # A sparse station owns no decay parameter, so its record resolving the
            # amplitude puts nothing into the system. The separability is still worth
            # carrying: it is the evidence for whether the completeness gate is
            # discarding a station that would have kept an event alive.
            if sparse:
                out[(row, event.id)] = (False, sep)
                continue

            # Prefer the stacker's own scoring, so the figure reports what the solve
            # actually used rather than recomputing a possibly different answer.
            resolved = stored.get((event.id, relaxation))
            if resolved is None:
                resolved = roles_module.resolves(sep, tolerance)
            out[(row, event.id)] = (bool(resolved), sep)
    return out


def _draw_block(ax, stations, events, table, t0, t1, present_color, norm):
    """One station block: span bars, presence raster, event lines, status glyphs."""
    epochs = [_epochs(s) for s in stations]

    # A thin dotted guide along every row, under everything else, so a glyph far from its
    # station's record -- an event years before the data starts -- can be read back to
    # its label. The record bars cover it wherever the station has data.
    for row in range(len(stations)):
        ax.axhline(row, color=_ROW_GUIDE_COLOR, lw=0.5, ls=(0, (1, 2)), zorder=0.5)

    for row, t in enumerate(epochs):
        for start, width in _spans(t):
            ax.broken_barh([(start, width)], (row - 0.34, 0.68),
                           facecolors=_SPAN_COLOR, edgecolors='none', zorder=1)

    grid = _coverage(epochs, t0, t1)
    ax.imshow(np.where(grid, 1.0, np.nan), aspect='auto', interpolation='nearest',
              extent=(t0, t1, len(stations) - 0.5, -0.5),
              cmap=ListedColormap([present_color]), vmin=0, vmax=1, alpha=0.85,
              zorder=2)

    for event in events:
        x = float(event.date.fyear)
        for row in range(len(stations)):
            entry = table.get((row, event.id))
            if entry is None:
                continue
            status, sep = entry
            if status is True:
                # Deliberately the largest glyph: these are the stations the field is
                # built from, and on a dense network they are far outnumbered by the
                # ones merely tied to it.
                ax.plot(x, row, marker='o', ms=6, mfc=_SOURCE_COLOR, mec='white',
                        mew=0.7, zorder=6, linestyle='none')
            elif status == _DROPPED:
                ax.plot(x, row, marker='x', ms=4.5, color=_DROPPED_COLOR,
                        mew=1.1, zorder=5, linestyle='none')
            else:
                ax.plot(x, row, marker='o', ms=3.6, linestyle='none', zorder=4,
                        mfc=plt.cm.Oranges(norm(max(sep, _SEP_FLOOR))),
                        mec=_BORROW_EDGE, mew=0.4)

    ax.set_yticks(range(len(stations)))
    ax.set_yticklabels([stationID(s) for s in stations], fontsize=6,
                       fontfamily='monospace')
    ax.set_ylim(len(stations) - 0.5, -0.5)
    ax.set_xlim(t0, t1)
    ax.grid(axis='x', color='0.92', lw=0.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(axis='y', length=0)


def plot_station_event_timeline(stacker, relaxation: Optional[float] = None,
                                output_file: Optional[str] = None,
                                figsize: Optional[Tuple[float, float]] = None):
    """
    Render the coverage/role timeline for a solved (or at least built) stacker.

    relaxation selects which postseismic layer's roles to show; defaults to the first
    configured value. output_file saves instead of returning an interactive figure.
    figsize defaults to a height that scales with the station count, so a 20-station run
    is not mostly whitespace and a 60-station one does not overprint its own labels.
    """
    if relaxation is None:
        relaxation = float(np.atleast_1d(stacker.config.relaxation)[0])

    full = sorted(stacker.stations,
                  key=lambda s: s.etm.config.metadata.first_obs.fyear)
    sparse = sorted(stacker.sparse_stations,
                    key=lambda s: s.etm.config.metadata.first_obs.fyear)
    events = sorted(stacker.earthquakes, key=lambda e: e.date.fyear)

    everyone = full + sparse
    if not everyone or not events:
        logger.warning('station/event timeline: nothing to draw '
                       f'({len(everyone)} station(s), {len(events)} event(s))')
        return None

    # The axis has to reach the earliest EVENT, not merely the earliest observation:
    # a station admitted for a 1991 earthquake carries a marker at 1991 even though its
    # record starts decades later, and clipping the axis would hide the line while the
    # label still printed.
    t0 = min([s.etm.config.metadata.first_obs.fyear for s in everyone]
             + [e.date.fyear for e in events]) - 0.8
    t1 = max(s.etm.config.metadata.last_obs.fyear for s in everyone) + 0.5

    full_table = _status_table(stacker, full, events, relaxation, sparse=False)
    sparse_table = _status_table(stacker, sparse, events, relaxation, sparse=True)

    # An event counts as kept when any full station still carries a decay column for it.
    kept = {e.id for e in events
            if any(full_table.get((row, e.id), (_DROPPED, 0.))[0] is not _DROPPED
                   for row in range(len(full)))}
    resolving = {e.id: sum(1 for row in range(len(full))
                           if full_table.get((row, e.id), (None, 0.))[0] is True)
                 for e in events}
    # Sparse stations that resolve a dropped event are the actionable part of this
    # figure: they are the stations the completeness gate is holding back from a field
    # that needs them. Counted against the same cutoff the drop uses.
    tolerance = stacker.config.postseismic_role_tolerance
    sparse_res = {e.id: sum(1 for row in range(len(sparse))
                            if roles_module.resolves(
                                sparse_table.get((row, e.id), (None, 0.))[1], tolerance))
                  for e in events}

    n_full, n_sparse = len(full), len(sparse)
    if figsize is None:
        figsize = (15., 3.4 + 0.17 * (n_full + n_sparse))

    # One row per station plus a fixed-height count panel. Ratios in station-row units so
    # the count panel keeps the same physical height whatever the network size, instead
    # of growing with it as a fraction would.
    count_rows = max(6, (n_full + n_sparse) * 0.18)
    heights = ([n_full] + ([n_sparse] if n_sparse else []) + [count_rows])
    fig, axes = plt.subplots(len(heights), 1, figsize=figsize, sharex=True,
                             gridspec_kw={'height_ratios': heights, 'hspace': 0.07})
    axes = np.atleast_1d(axes)
    count_ax = axes[-1]

    norm = LogNorm(vmin=_SEP_FLOOR, vmax=max(tolerance, 10 * _SEP_FLOOR))

    blocks = [(axes[0], full, full_table, _PRESENT_COLOR,
               'full stations (own trajectory parameters)')]
    if n_sparse:
        blocks.append((axes[1], sparse, sparse_table, _SPARSE_PRESENT_COLOR,
                       'sparse stations (no parameters, so they resolve nothing)'))

    # The epoch from which the model means anything at all: the date by which
    # MODEL_MIN_STATIONS full stations have data, i.e. the first epoch at which any point
    # is inside a station hull. Before it the network cannot
    # determine a postseismic level -- an event there has at most one station spanning
    # its onset, so its amplitude is a common mode the ties cannot resolve -- and the
    # cumulative panel is referenced here for exactly that reason. Drawn on every panel
    # because it bounds how far left any of them should be read.
    validity = model_start_date(stacker.stations)

    for ax, stations, table, colour, title in blocks:
        _draw_block(ax, stations, events, table, t0, t1, colour, norm)
        ax.set_title(title, fontsize=8.5, loc='left', pad=3)
        for event in events:
            x = float(event.date.fyear)
            ax.axvline(x, color=_KEPT_EVENT_COLOR if event.id in kept
                       else _DROPPED_EVENT_COLOR,
                       lw=1.0 if event.id in kept else 0.8,
                       ls='-' if event.id in kept else ':', zorder=3, alpha=0.75)
        if validity is not None:
            ax.axvline(validity, color=_VALIDITY_COLOR, lw=1.8, ls='--', zorder=7,
                       alpha=0.9)
            ax.axvspan(t0, validity, color=_VALIDITY_COLOR, alpha=0.05, zorder=0)

    # Resolving-station count per event, against the MIN_SOURCES line the drop rule
    # applies. This replaces the rotated-label strip the first version used: the bar
    # carries the event date by position and the count by height, so the only text left
    # is the magnitude.
    width = max((t1 - t0) / 160., 0.18)
    ceiling = max(max(resolving.values(), default=0), 4)
    # Magnitude labels are rotated, so the string length is their VERTICAL extent and
    # neighbouring events only collide in x. Two staggered heights assigned greedily is
    # enough for four-character labels; the first version staggered four levels over the
    # station rows and still overprinted, because it keyed the level off the event index
    # rather than off the gap to the last label placed.
    last_x = [-np.inf, -np.inf]
    min_gap = (t1 - t0) / 55.
    for event in events:
        x = float(event.date.fyear)
        n = resolving[event.id]
        colour = _KEPT_EVENT_COLOR if event.id in kept else _DROPPED_COLOR
        count_ax.bar(x, n, width=width, color=colour, zorder=3,
                     alpha=0.9 if event.id in kept else 0.55)
        # A dropped event that sparse stations could have resolved is stacked on top in
        # the sparse colour: the bar then visibly clears the line, which is the argument
        # for promoting those stations rather than dropping the event.
        extra = sparse_res[event.id] if event.id not in kept else 0
        if extra:
            count_ax.bar(x, extra, bottom=n, width=width,
                         color=_SPARSE_PRESENT_COLOR, alpha=0.6, zorder=3)

        level = 0 if x - last_x[0] > min_gap else 1
        last_x[level] = x
        count_ax.annotate(f'M{event.magnitude:.1f}',
                          xy=(x, n + extra + 0.02 * ceiling + level * 0.30 * ceiling),
                          xytext=(0, 2), textcoords='offset points',
                          rotation=90, ha='center', va='bottom', fontsize=5.5,
                          color=colour)

    if validity is not None:
        count_ax.axvline(validity, color=_VALIDITY_COLOR, lw=1.8, ls='--', zorder=7,
                         alpha=0.9)
        count_ax.axvspan(t0, validity, color=_VALIDITY_COLOR, alpha=0.05, zorder=0)
        count_ax.annotate(f'model validity {validity:.2f}', xy=(validity, 0.97),
                          xycoords=('data', 'axes fraction'),
                          xytext=(4, 0), textcoords='offset points',
                          fontsize=6.5, color=_VALIDITY_COLOR, va='top')

    count_ax.axhline(roles_module.MIN_SOURCES - 0.5, color='#444444', lw=0.9, ls='--',
                     zorder=4)
    count_ax.annotate(f'MIN_SOURCES = {roles_module.MIN_SOURCES}',
                      xy=(0.004, roles_module.MIN_SOURCES - 0.5),
                      xycoords=('axes fraction', 'data'),
                      xytext=(0, 3), textcoords='offset points',
                      fontsize=6, color='#444444', va='bottom')
    count_ax.set_ylabel('stations whose\nown data resolve\nthe amplitude', fontsize=6.5)
    count_ax.set_xlabel('year')
    count_ax.set_xlim(t0, t1)
    count_ax.set_ylim(0, ceiling * 1.75)
    count_ax.grid(axis='x', color='0.92', lw=0.5, zorder=0)
    count_ax.set_axisbelow(True)
    count_ax.tick_params(labelsize=7, labelbottom=True)

    # The legend sits below the axes in figure coordinates, so the bottom margin has to
    # reserve its two rows outright -- anchoring it under a 0.085 margin ran it off the
    # canvas and clipped half the entries.
    legend_height = 0.9 / figsize[1]
    fig.subplots_adjust(left=0.075, right=0.90, top=0.945,
                        bottom=0.055 + legend_height)

    handles = [
        Line2D([], [], marker='o', ls='none', mfc=_SOURCE_COLOR, mec='white',
               ms=7, label="own record determines the amplitude"),
        Line2D([], [], marker='o', ls='none', mfc=plt.cm.Oranges(0.65),
               mec=_BORROW_EDGE, ms=7,
               label='amplitude left to the tie to its neighbours'),
        Line2D([], [], marker='x', ls='none', color=_DROPPED_COLOR, ms=6,
               label='admitted, but the decay was dropped'),
        Line2D([], [], color=_SPAN_COLOR, lw=5, label='record span'),
        Line2D([], [], color=_PRESENT_COLOR, lw=5, label='weeks with data'),
        Line2D([], [], color=_KEPT_EVENT_COLOR, lw=1.2, label='event, decay modelled'),
        Line2D([], [], color=_DROPPED_EVENT_COLOR, lw=1.2, ls=':',
               label='event, decay dropped network-wide'),
        Line2D([], [], color=_VALIDITY_COLOR, lw=1.8, ls='--',
               label='model validity date (shaded: nothing is determined before it)'),
    ]
    if n_sparse:
        handles.insert(5, Line2D([], [], color=_SPARSE_PRESENT_COLOR, lw=5,
                                 label='sparse station, weeks with data'))
    fig.legend(handles=handles, loc='lower left', bbox_to_anchor=(0.075, 0.008),
               ncol=4, fontsize=7, frameon=False)

    # Its own axes rather than `ax=axes`: handing the colorbar a list of axes shrinks
    # every one of them to make room, which moves the station panels out of alignment
    # with the count panel below them even though they share an x scale.
    cax = fig.add_axes((0.915, 0.30, 0.012, 0.45))
    cbar = fig.colorbar(plt.cm.ScalarMappable(cmap=plt.cm.Oranges, norm=norm), cax=cax)
    cbar.set_label(f'decay separability below the cutoff ({tolerance:g})', fontsize=7)
    cbar.ax.tick_params(labelsize=6)

    fig.suptitle(f'Station coverage and postseismic roles  -  '
                 f'relaxation {relaxation:g} yr, separability cutoff {tolerance:g}  -  '
                 f'{len(kept)} of {len(events)} event(s) keep a decay',
                 fontsize=10.5, y=0.985)

    if output_file:
        fig.savefig(output_file, dpi=160)
        plt.close(fig)
        logger.info(f'station/event timeline written to {output_file}')
        return None
    return fig
