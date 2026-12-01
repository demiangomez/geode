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

Every (station, event) pair the s-score admitted gets a glyph coloured by its
separability (constraints/roles.decay_separability), whether or not the station ended up
modelling the decay, so an event that did not make it shows how far it was from the
cutoff. The scale is logarithmic, because the quantity spans orders of magnitude, and
splits sharply at postseismic_role_tolerance: oranges below (pale far below, dark close
to it), white to blue above. A circle is a decay the station models; a square one that
was admitted and then removed (the event dropped network-wide, or the station's own fit
removed it); a triangle one that never entered the station's jump table (before the
record and below pre_record_min_magnitude, which the stacker sets to its s-score
magnitude limit, or below postseismic_min_separability, off by default; normally there
are none). A ring marks a station whose own
record resolves the amplitude -- the decision itself, which also needs the station's own
data to determine it (source_sigma_limit), so a blue dot without a ring is separable but
undetermined. The ring also settles the pale cases, where a dot just
above the cutoff and one far below it are both light. Sparse stations own no trajectory
parameters at all, so they can resolve nothing however long their records are; they are
drawn in their own block below the full stations, and only when there are any.

What this figure deliberately does not show is how much a resolving station contributes.
The interpolation coefficients fall off with distance, so one 800 km from the rupture
counts for very little; for that, read the per-event field map instead.
"""
from typing import Dict, List, Optional, Sequence, Tuple

import logging

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm, ListedColormap
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter, NullFormatter

from ..core.jump_manager import admits_earthquake
from ..core.type_declarations import JumpType
from ...pyDate import Date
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
_DROPPED_COLOR = '#9a9a9a'
_DROPPED_EVENT_COLOR = '#b0b0b0'
_KEPT_EVENT_COLOR = '#c23b22'
_VALIDITY_COLOR = '#1b7f9e'
_ROW_GUIDE_COLOR = '#a8a8a8'
# Matrix view: a cell where the station was recording at the event's onset
_RECORDING_CELL_COLOR = '#e6e6e6'
# Bottom of the logarithmic count axis: below one, so a single resolving station shows
_COUNT_FLOOR = 0.7
# Matrix view: dashed guides from each station and event label to its cells
_MATRIX_GUIDE_COLOR = '#7a7a7a'

# Floor for the log colour scale on borrower separability. Below this the column is flat
# to machine precision for any practical purpose and the exact value carries no meaning.
_SEP_FLOOR = 1e-6

# Station rows per page in a written figure, and in view at once in the interactive one.
# 60 rows at 0.17 in each is a page about 14 in tall; 50 in view keep the 6 pt labels
# apart on a typical screen.
_PAGE_ROWS = 60
_VIEW_ROWS = 50
# How close, in pixels, the cursor has to be to an event line to read out that pair
_HOVER_PX = 6
# Outline of a station row or an event column selected by clicking its label
_HIGHLIGHT_COLOR = '#d6008f'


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


def _candidate_events(stn, events) -> List:
    """The events the s-score admitted for this station (s_score.ScoreTable, from the
    event's magnitude and distance) that its ETM could carry a decay column for: the
    ETM's earthquake_jumps, whether or not each ended up in its jump table or kept a
    decay. The s-score gives every one of them a decay -- COSEISMIC_JUMP_DECAY inside the
    coseismic zone, POSTSEISMIC_ONLY inside the postseismic zone only.

    Left out: events no station nearby felt, and events outside the window any column
    needs whatever the settings -- after the station's last observation (no data to fit)
    or before its back-limit -- since no setting could give them a column.
    """
    jm = stn.etm.jump_manager
    back_lim = stn.etm.config.modeling.post_seismic_back_lim
    start = back_lim if isinstance(back_lim, Date) else jm.date_min - back_lim
    admitted = {getattr(e, 'id', None)
                for e in (stn.etm.config.modeling.earthquake_jumps or [])}
    in_table = {j.earthquake.id for j in jm.jumps
                if j.is_geophysical() and j.earthquake is not None}
    return [e for e in events
            if (e.id in admitted or e.id in in_table)
            and admits_earthquake(e.date, np.inf, jm.date_min, jm.date_max, start, -np.inf)]


# Per-pair states of the decay at a station
_MODELLED = 'modelled'          # the station's ETM carries the decay column
_REMOVED = 'removed'            # admitted, then removed (dropped network-wide, or the fit)
_NOT_ADMITTED = 'not admitted'  # never entered the station's jump table


def _status_table(stacker, stations: Sequence, events: Sequence, relaxation: float,
                  sparse: bool) -> Dict[Tuple[int, str], Tuple[str, bool, float]]:
    """
    (state, resolved, separability) for every (station row, event) pair the s-score
    admitted, computed once.

    state:
      _MODELLED      the station's ETM carries a decay column for the event at
                     `relaxation`;
      _REMOVED       the event is in its jump table but the decay is gone: dropped
                     network-wide (EarthquakeCatalogMixin.assign_postseismic_roles), or
                     removed by the station's own fit;
      _NOT_ADMITTED  the event never entered its jump table: before the record and below
                     pre_record_min_magnitude (the stacker's s-score magnitude limit), or
                     below postseismic_min_separability (off by default). For events the
                     s-score scan found this does not happen.

    resolved: the station's own record determines the amplitude, so its parameter is an
    interpolation source (Station.postseismic_resolved: separability at or above
    postseismic_role_tolerance, and own-data sigma within source_sigma_limit). Always False
    for a sparse station, which owns no decay parameter.

    separability: constraints/roles.decay_separability over the station's own epochs,
    for every pair whatever its state -- the point being to see how far an event the
    station does not model is from the cutoff.

    The previous version called decay_separability from inside the draw loop, which is a
    QR factorisation per station per event per render. Here each station's epochs are
    read once and each pair scored once.
    """
    out: Dict[Tuple[int, str], Tuple[str, bool, float]] = {}
    for row, stn in enumerate(stations):
        t = _epochs(stn)
        stored = getattr(stn, 'postseismic_resolved', None) or {}
        for event in _candidate_events(stn, events):
            event_id = event.id
            sep = roles_module.decay_separability(t, float(event.date.fyear), relaxation)
            jump = stn.etm.jump_manager.get_geophysical_jump(event_id)
            if jump is None:
                state = _NOT_ADMITTED
            elif (jump.fit and jump.p.jump_type in (JumpType.COSEISMIC_JUMP_DECAY,
                                                     JumpType.POSTSEISMIC_ONLY)
                  and jump.get_relaxation_cols(relaxation)):
                state = _MODELLED
            else:
                state = _REMOVED
            resolved = bool(state == _MODELLED and not sparse
                            and stored.get((event_id, relaxation)))
            out[(row, event_id)] = (state, resolved, sep)
    return out


# marker and scatter size per state
_GLYPHS = {_MODELLED: ('o', 22), _REMOVED: ('s', 16), _NOT_ADMITTED: ('v', 18)}


def _separability_colours(cutoff: float):
    """
    (colormap, norm) for separability on a log scale from _SEP_FLOOR to 1, split sharply
    at `cutoff`: oranges below it (light far below, dark close to it), white to blue above.
    The two halves meet at a hard edge, so which side of the cutoff a pair sits on reads
    off the hue even where both are pale; the resolving ring settles the cases right at
    it.
    """
    lo, hi = np.log10(_SEP_FLOOR), 0.0
    split = (np.log10(max(cutoff, 10 * _SEP_FLOOR)) - lo) / (hi - lo)
    x = np.linspace(0.0, 1.0, 1024)
    below = plt.cm.Oranges(0.12 + 0.88 * np.clip(x / split, 0, 1))
    above = plt.cm.Blues(0.02 + 0.93 * np.clip((x - split) / (1 - split), 0, 1))
    colours = np.where((x < split)[:, None], below, above)
    return ListedColormap(colours), LogNorm(vmin=_SEP_FLOOR, vmax=1.0)


def _draw_block(ax, stations, events, table, t0, t1, present_color, cmap, norm):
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

    # One scatter per glyph kind, coloured through the shared separability scale.
    points = {state: ([], [], []) for state in _GLYPHS}     # state -> x, y, sep
    rings = ([], [])
    for event in events:
        x = float(event.date.fyear)
        for row in range(len(stations)):
            entry = table.get((row, event.id))
            if entry is None:
                continue
            state, resolved, sep = entry
            px, py, pc = points[state]
            px.append(x); py.append(row); pc.append(max(sep, _SEP_FLOOR))
            if resolved:
                rings[0].append(x); rings[1].append(row)

    for state, (px, py, pc) in points.items():
        if px:
            marker, size = _GLYPHS[state]
            ax.scatter(px, py, c=pc, cmap=cmap, norm=norm, marker=marker, s=size,
                       edgecolors='#555555', linewidths=0.4, zorder=5)
    if rings[0]:
        # The ring, not the colour, says the station resolves the amplitude: a pale dot
        # is either just above the cutoff or far below it.
        ax.scatter(rings[0], rings[1], marker='o', s=70, facecolors='none',
                   edgecolors=_SOURCE_COLOR, linewidths=1.2, zorder=6)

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
                                figsize: Optional[Tuple[float, float]] = None,
                                rows_per_page: int = _PAGE_ROWS,
                                view_rows: int = _VIEW_ROWS,
                                matrix: bool = False):
    """
    Render the coverage/role timeline for a solved (or at least built) stacker.

    relaxation selects which postseismic layer's roles to show; defaults to the first
    configured value.

    Without output_file the figure is interactive and returned. It shows at most
    view_rows station rows at once, at a readable height whatever the network size: the
    mouse wheel over a station block scrolls it (Page Up/Down and Home/End too), and
    hovering a row or a glyph names the station, the event, the decay's state, its
    separability and its own-data sigma, so the labels do not have to be legible at all.
    Clicking a station label outlines its row; clicking an event (its bar or magnitude
    label in the count panel; in the matrix also its date labels) outlines its column
    through every panel. A second click clears it.

    With output_file the figure is written and the list of files written is returned.
    Networks of more than rows_per_page stations are split into pages of that many
    rows, full stations first and then sparse, each page with the network-wide count
    panel, legend and colour scale: a .pdf gets them as pages of one file, any other
    extension one file per page, named <stem>_p<k><ext>.

    figsize defaults to a height that scales with the rows drawn (per page, or in view).

    matrix=True draws the same roles on an event axis instead of a calendar one: one
    equal-width column per event in date order, each cell coloured by the pair's
    separability, outlined where the station resolves the amplitude, crossed where the
    decay was removed, and pale where the station was recording at the event without a
    decay candidate. Events weeks apart, which overprint on the calendar axis, get
    columns of their own; what is lost is the coverage raster, reduced to whether the
    station was recording at each onset.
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
            if any(full_table.get((row, e.id), (None, False, 0.))[0] == _MODELLED
                   for row in range(len(full)))}
    resolving = {e.id: sum(1 for row in range(len(full))
                           if full_table.get((row, e.id), (None, False, 0.))[1])
                 for e in events}
    # Sparse stations that resolve a dropped event are the actionable part of this
    # figure: they are the stations the completeness gate is holding back from a field
    # that needs them. Counted against the same cutoff the drop uses.
    tolerance = stacker.config.postseismic_role_tolerance
    limit = stacker.config.source_sigma_limit
    sparse_res = {e.id: sum(1 for row in range(len(sparse))
                            if roles_module.resolves(
                                sparse_table.get((row, e.id), (None, False, 0.))[2],
                                tolerance))
                  for e in events}

    all_full_table, all_sparse_table = full_table, sparse_table
    n_all_full, n_all_sparse = len(full), len(sparse)

    def render(full, sparse, full_table, sparse_table, shown_full, shown_sparse,
               figsize, block_note, page_note):
        """One figure over the given full and sparse station lists (tables keyed by row
        in those lists). shown_* are the rows per block the figure is sized for: all of
        them on a page, the scroll window interactively."""
        if figsize is None:
            figsize = (15., 3.4 + 0.17 * (shown_full + shown_sparse))

        # One row per station plus a fixed-height count panel. Ratios in station-row units so
        # the count panel keeps the same physical height whatever the network size, instead
        # of growing with it as a fraction would. The rows are the ones in view (interactive)
        # or on the page, not the whole network.
        count_rows = max(6, (shown_full + shown_sparse) * 0.18)
        heights = ([shown_full] if shown_full else []) + ([shown_sparse] if shown_sparse else []) + [count_rows]
        fig, axes = plt.subplots(len(heights), 1, figsize=figsize, sharex=True,
                                 gridspec_kw={'height_ratios': heights, 'hspace': 0.07})
        axes = np.atleast_1d(axes)
        count_ax = axes[-1]

        cmap, norm = _separability_colours(tolerance)

        blocks = []
        if full:
            blocks.append((axes[0], full, full_table, _PRESENT_COLOR,
                           'full stations (own trajectory parameters)'))
        if sparse:
            blocks.append((axes[len(blocks)], sparse, sparse_table, _SPARSE_PRESENT_COLOR,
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
            _draw_block(ax, stations, events, table, t0, t1, colour, cmap, norm)
            # For the hover read-out, which looks up the pair under the cursor
            ax._timeline_events = events
            ax._timeline_context = (relaxation, limit, stations is sparse)
            ax.set_title(title + block_note.get(id(stations), ''), fontsize=8.5, loc='left',
                         pad=3)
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
            # Offset in points above the bar top, not in data units: the axis is
            # logarithmic, and a zero-height bar sits at the axis floor
            count_ax.annotate(f'M{event.magnitude:.1f}',
                              xy=(x, max(n + extra, _COUNT_FLOOR)),
                              xytext=(0, 2 + level * 20), textcoords='offset points',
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
        # Headroom for the two staggered magnitude label levels above the tallest bar
        _log_counts(count_ax, ceiling * 15)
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
            Line2D([], [], marker='o', ls='none', mfc=cmap(norm(0.1)), mec='#555555', ms=6,
                   label='decay modelled at this station (colour: separability)'),
            Line2D([], [], marker='s', ls='none', mfc=cmap(norm(0.003)), mec='#555555', ms=5,
                   label='decay removed (event dropped network-wide, or by the fit)'),
            Line2D([], [], marker='o', ls='none', mfc='none', mec=_SOURCE_COLOR, mew=1.2,
                   ms=9, label=f'ring: resolves the amplitude (separability >= {tolerance:g}, '
                               f'own-data sigma <= {limit * 1000:g} mm)'),
            Line2D([], [], color=_SPAN_COLOR, lw=5, label='record span'),
            Line2D([], [], color=_PRESENT_COLOR, lw=5, label='weeks with data'),
            Line2D([], [], color=_KEPT_EVENT_COLOR, lw=1.2, label='event, decay modelled'),
            Line2D([], [], color=_DROPPED_EVENT_COLOR, lw=1.2, ls=':',
                   label='event, decay dropped network-wide'),
            Line2D([], [], color=_VALIDITY_COLOR, lw=1.8, ls='--',
                   label='model validity date (shaded: nothing is determined before it)'),
        ]
        if any(v[0] == _NOT_ADMITTED for table in (all_full_table, all_sparse_table)
               for v in table.values()):
            handles.insert(2, Line2D([], [], marker='v', ls='none', mfc=cmap(norm(0.003)),
                                     mec='#555555', ms=5,
                                     label='never admitted (before the record and below the '
                                           'magnitude limit)'))
        if n_all_sparse:
            handles.insert(5, Line2D([], [], color=_SPARSE_PRESENT_COLOR, lw=5,
                                     label='sparse station, weeks with data'))
        fig.legend(handles=handles, loc='lower left', bbox_to_anchor=(0.075, 0.008),
                   ncol=4, fontsize=7, frameon=False)

        # Its own axes rather than `ax=axes`: handing the colorbar a list of axes shrinks
        # every one of them to make room, which moves the station panels out of alignment
        # with the count panel below them even though they share an x scale.
        cax = fig.add_axes((0.915, 0.30, 0.012, 0.45))
        cbar = fig.colorbar(plt.cm.ScalarMappable(cmap=cmap, norm=norm), cax=cax)
        cbar.ax.axhline(tolerance, color='black', lw=1.0)
        cbar.set_label(f'decay separability (cutoff {tolerance:g}: orange below, blue above)',
                       fontsize=7)
        cbar.ax.tick_params(labelsize=6)

        fig.suptitle(f'Station coverage and postseismic roles  -  '
                     f'relaxation {relaxation:g} yr, separability cutoff {tolerance:g}  -  '
                     f'{len(kept)} of {len(events)} event(s) keep a decay{page_note}',
                     fontsize=10.5, y=0.985)
        # For the click-to-highlight in _attach_navigation
        fig._timeline_count_ax = count_ax
        return fig, blocks


    def render_matrix(full, sparse, full_table, sparse_table, shown_full, shown_sparse,
                      figsize, block_note, page_note):
        """The same content on an event axis: one equal-width column per event in date
        order instead of a calendar x axis, so events weeks apart get columns of their
        own rather than overprinting. Same signature and return as render."""
        m = len(events)
        if figsize is None:
            figsize = (max(12., 3.2 + 0.15 * m), 4.6 + 0.17 * (shown_full + shown_sparse))
        cmap, norm = _separability_colours(tolerance)
        validity = model_start_date(stacker.stations)
        x = np.arange(m)
        onsets = np.array([float(e.date.fyear) for e in events])
        labels = [f'{e.date.yyyyddd()} M{e.magnitude:.1f}' for e in events]
        label_colours = [_KEPT_EVENT_COLOR if e.id in kept else _DROPPED_COLOR
                         for e in events]

        count_rows = max(6, (shown_full + shown_sparse) * 0.18)
        heights = (([shown_full] if shown_full else [])
                   + ([shown_sparse] if shown_sparse else []) + [count_rows])
        fig, axes = plt.subplots(len(heights), 1, figsize=figsize, sharex=True,
                                 gridspec_kw={'height_ratios': heights, 'hspace': 0.07})
        axes = np.atleast_1d(axes)
        count_ax = axes[-1]

        blocks = []
        if full:
            blocks.append((axes[0], full, full_table, _PRESENT_COLOR,
                           'full stations (own trajectory parameters)'))
        if sparse:
            blocks.append((axes[len(blocks)], sparse, sparse_table, _SPARSE_PRESENT_COLOR,
                           'sparse stations (no parameters, so they resolve nothing)'))

        # Columns before the validity date: the network determines nothing there
        before = int(np.sum(onsets < validity)) if validity is not None else 0

        for k, (ax, stations, table, colour, title) in enumerate(blocks):
            n = len(stations)
            # Pale cell where the station was recording at the event's onset: a coloured
            # cell on white is an event before (or after) the station's record
            recording = np.zeros((n, m))
            for row, stn in enumerate(stations):
                first = stn.etm.config.metadata.first_obs.fyear
                last = stn.etm.config.metadata.last_obs.fyear
                recording[row] = (onsets >= first) & (onsets <= last)
            ax.imshow(np.where(recording > 0, 1.0, np.nan), aspect='auto',
                      interpolation='nearest', extent=(-0.5, m - 0.5, n - 0.5, -0.5),
                      cmap=ListedColormap([_RECORDING_CELL_COLOR]), vmin=0, vmax=1,
                      zorder=1)

            sep = np.full((n, m), np.nan)
            removed, absent, rings = ([], []), ([], []), []
            column = {e.id: c for c, e in enumerate(events)}
            for (row, event_id), (state, resolved, value) in table.items():
                c = column[event_id]
                sep[row, c] = max(value, _SEP_FLOOR)
                if state == _REMOVED:
                    removed[0].append(c); removed[1].append(row)
                elif state == _NOT_ADMITTED:
                    absent[0].append(c); absent[1].append(row)
                if resolved:
                    rings.append(Rectangle((c - 0.42, row - 0.42), 0.84, 0.84))
            ax.imshow(sep, aspect='auto', interpolation='nearest', cmap=cmap, norm=norm,
                      extent=(-0.5, m - 0.5, n - 0.5, -0.5), zorder=2)
            if removed[0]:
                ax.scatter(*removed, marker='x', s=9, c='#333333', linewidths=0.7,
                           zorder=4)
            if absent[0]:
                ax.scatter(*absent, marker='v', s=9, c='#333333', linewidths=0, zorder=4)
            if rings:
                ax.add_collection(PatchCollection(rings, facecolor='none',
                                                  edgecolor=_SOURCE_COLOR, linewidth=1.1,
                                                  zorder=5))

            # Dashed guides through every row and column centre, from the station label
            # and the event label to each cell. Under the recording cells as well as the
            # coloured ones (zorder 0.5 against 1 and 2), so they show only across the
            # white cells where the station was not recording.
            guides = ([[(-0.5, r), (m - 0.5, r)] for r in range(n)]
                      + [[(c, -0.5), (c, n - 0.5)] for c in range(m)])
            ax.add_collection(LineCollection(guides, colors=_MATRIX_GUIDE_COLOR,
                                             linewidths=0.6, linestyles=(0, (3, 3)),
                                             zorder=0.5))

            # Cell grid, and the kept/dropped state on the column itself
            ax.set_xticks(np.arange(-0.5, m), minor=True)
            ax.set_yticks(np.arange(-0.5, n), minor=True)
            ax.grid(which='minor', color='white', lw=0.4, zorder=3)
            ax.tick_params(which='minor', length=0)
            if before:
                ax.axvline(before - 0.5, color=_VALIDITY_COLOR, lw=1.8, ls='--', zorder=7)
                ax.axvspan(-0.5, before - 0.5, color=_VALIDITY_COLOR, alpha=0.06, zorder=6)

            ax.set_yticks(range(n))
            ax.set_yticklabels([stationID(s) for s in stations], fontsize=6,
                               fontfamily='monospace')
            ax.tick_params(axis='y', length=0)
            ax.set_ylim(n - 0.5, -0.5)
            ax.set_xlim(-0.5, m - 0.5)
            # Above the event labels on the first block
            ax._timeline_title_pad = 3 if k else 62
            ax.set_title(title + block_note.get(id(stations), ''), fontsize=8.5,
                         loc='left', pad=ax._timeline_title_pad)
            # For the hover read-out
            ax._timeline_events = events
            ax._timeline_matrix = True
            ax._timeline_context = (relaxation, limit, stations is sparse)
            # Event labels on top of the first block too, so they stay in reach while
            # scrolling a long block
            if k == 0:
                ax.tick_params(axis='x', which='major', top=True, labeltop=True,
                               bottom=False, labelbottom=False, length=2)
                ax.set_xticks(x)
                ax.set_xticklabels(labels, rotation=90, fontsize=5.5)
                for tick, c in zip(ax.get_xticklabels(), label_colours):
                    tick.set_color(c)
            else:
                ax.tick_params(axis='x', which='major', bottom=False, labelbottom=False)

        # Resolving-station count per event column, against MIN_SOURCES
        for c, e in enumerate(events):
            n_res = resolving[e.id]
            colour = _KEPT_EVENT_COLOR if e.id in kept else _DROPPED_COLOR
            count_ax.bar(c, n_res, width=0.8, color=colour, zorder=3,
                         alpha=0.9 if e.id in kept else 0.55)
            extra = sparse_res[e.id] if e.id not in kept else 0
            if extra:
                count_ax.bar(c, extra, bottom=n_res, width=0.8,
                             color=_SPARSE_PRESENT_COLOR, alpha=0.6, zorder=3)
        ceiling = max(max(resolving.values(), default=0), 4)
        count_ax.axhline(roles_module.MIN_SOURCES - 0.5, color='#444444', lw=0.9,
                         ls='--', zorder=4)
        count_ax.annotate(f'MIN_SOURCES = {roles_module.MIN_SOURCES}',
                          xy=(0.004, roles_module.MIN_SOURCES - 0.5),
                          xycoords=('axes fraction', 'data'), xytext=(0, 3),
                          textcoords='offset points', fontsize=6, color='#444444',
                          va='bottom')
        if before:
            count_ax.axvline(before - 0.5, color=_VALIDITY_COLOR, lw=1.8, ls='--',
                             zorder=7)
            count_ax.axvspan(-0.5, before - 0.5, color=_VALIDITY_COLOR, alpha=0.06,
                             zorder=0)
            count_ax.annotate(f'model validity {validity:.2f}', xy=(before - 0.5, 0.97),
                              xycoords=('data', 'axes fraction'), xytext=(4, 0),
                              textcoords='offset points', fontsize=6.5,
                              color=_VALIDITY_COLOR, va='top')
        count_ax.set_ylabel('stations whose\nown data resolve\nthe amplitude',
                            fontsize=6.5)
        _log_counts(count_ax, ceiling * 1.6)
        count_ax.set_xlim(-0.5, m - 0.5)
        count_ax.set_xticks(x)
        count_ax.set_xticklabels(labels, rotation=90, fontsize=5.5)
        for tick, c in zip(count_ax.get_xticklabels(), label_colours):
            tick.set_color(c)
        count_ax.tick_params(axis='x', labelbottom=True, length=2)
        count_ax.tick_params(axis='y', labelsize=7)
        count_ax.grid(axis='y', color='0.92', lw=0.5, zorder=0)
        # The column guides carried down to the bars and the event labels under them
        count_ax.vlines(x, _COUNT_FLOOR, count_ax.get_ylim()[1], colors=_MATRIX_GUIDE_COLOR,
                        linewidths=0.5, linestyles=(0, (3, 3)), zorder=1)
        count_ax.set_axisbelow(True)

        # Margins in inches turned into fractions: the rotated event labels need about
        # 0.9 in above the first block and below the count panel, the legend 0.75 in
        h = figsize[1]
        fig.subplots_adjust(left=0.075, right=0.90, top=1 - 1.45 / h,
                            bottom=(0.95 + 0.75) / h)

        handles = [
            Rectangle((0, 0), 1, 1, fc=cmap(norm(0.1)), ec='none',
                      label='cell colour: decay separability at this station'),
            Line2D([], [], marker='s', ls='none', mfc='none', mec=_SOURCE_COLOR, mew=1.2,
                   ms=8, label=f'outline: resolves the amplitude (separability >= '
                               f'{tolerance:g}, own-data sigma <= {limit * 1000:g} mm)'),
            Line2D([], [], marker='x', ls='none', mec='#333333', ms=5,
                   label='decay removed (event dropped network-wide, or by the fit)'),
            Rectangle((0, 0), 1, 1, fc=_RECORDING_CELL_COLOR, ec='#bbbbbb',
                      label='no decay candidate, station recording at the event'),
            Line2D([], [], color=_KEPT_EVENT_COLOR, lw=4,
                   label='event label/bar: decay modelled'),
            Line2D([], [], color=_DROPPED_COLOR, lw=4,
                   label='event label/bar: decay dropped network-wide'),
            Line2D([], [], color=_VALIDITY_COLOR, lw=1.8, ls='--',
                   label='model validity date (shaded: nothing is determined before it)'),
        ]
        if any(v[0] == _NOT_ADMITTED for table in (all_full_table, all_sparse_table)
               for v in table.values()):
            handles.insert(3, Line2D([], [], marker='v', ls='none', mfc='#333333',
                                     mec='none', ms=5,
                                     label='never admitted (before the record and below '
                                           'the magnitude limit)'))
        if n_all_sparse:
            handles.append(Line2D([], [], color=_SPARSE_PRESENT_COLOR, lw=4,
                                  label='sparse stations that would resolve a dropped '
                                        'event'))
        fig.legend(handles=handles, loc='lower left', bbox_to_anchor=(0.075, 0.1 / h),
                   ncol=3, fontsize=7, frameon=False)

        cax = fig.add_axes((0.915, 0.30, 0.012, 0.45))
        cbar = fig.colorbar(plt.cm.ScalarMappable(cmap=cmap, norm=norm), cax=cax)
        cbar.ax.axhline(tolerance, color='black', lw=1.0)
        cbar.set_label(f'decay separability (cutoff {tolerance:g}: orange below, '
                       f'blue above)', fontsize=7)
        cbar.ax.tick_params(labelsize=6)

        fig.suptitle(f'Station roles per event  -  relaxation {relaxation:g} yr, '
                     f'separability cutoff {tolerance:g}  -  {len(kept)} of {len(events)} '
                     f'event(s) keep a decay{page_note}', fontsize=10.5, y=1 - 0.12 / h)
        # For the click-to-highlight in _attach_navigation
        fig._timeline_count_ax = count_ax
        return fig, blocks

    draw = render_matrix if matrix else render

    if output_file:
        return _write_pages(draw, full, sparse, full_table, sparse_table, figsize,
                            rows_per_page, output_file)

    # Interactive: every row is drawn, and each block shows a scrolling window of them.
    total = n_all_full + n_all_sparse
    view_rows = max(int(view_rows), 5)
    if total <= view_rows:
        shown_full, shown_sparse = n_all_full, n_all_sparse
    else:
        shown_sparse = (min(n_all_sparse, max(8, round(view_rows * n_all_sparse / total)))
                        if n_all_sparse else 0)
        shown_full = min(n_all_full, view_rows - shown_sparse)
        shown_sparse = min(n_all_sparse, view_rows - shown_full)
    if figsize is None:
        # Capped at what fits a laptop screen; past it the window manager shrinks the
        # figure and the rows with it
        rows_h = 0.17 * (shown_full + shown_sparse)
        figsize = ((max(12., 3.2 + 0.15 * len(events)), min(4.6 + rows_h, 11.))
                   if matrix else (15., min(3.4 + rows_h, 10.5)))
    fig, blocks = draw(full, sparse, full_table, sparse_table, shown_full, shown_sparse,
                       figsize, {}, '')
    _attach_navigation(fig, blocks, {id(full): shown_full, id(sparse): shown_sparse})
    return fig


def _log_counts(count_ax, top: float) -> None:
    """Logarithmic count axis with plain-number labels. Counts run from one or two
    stations at a small event to a hundred at a great one, and on a linear axis the
    small ones -- the ones near MIN_SOURCES, where the drop is decided -- are invisible.
    A count of zero draws no bar; one sits just above the floor."""
    count_ax.set_yscale('log')
    count_ax.set_ylim(_COUNT_FLOOR, max(top, 10.))
    count_ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: f'{v:g}'))
    count_ax.yaxis.set_minor_formatter(NullFormatter())


def _slice_table(table, start: int, stop: int):
    """The rows start..stop-1 of a status table, renumbered from 0."""
    return {(row - start, event_id): value for (row, event_id), value in table.items()
            if start <= row < stop}


def _write_pages(render, full, sparse, full_table, sparse_table, figsize, rows_per_page,
                 output_file) -> List[str]:
    """Write the figure, split into pages of rows_per_page stations when the network is
    larger. Returns the files written."""
    import os
    rows_per_page = max(int(rows_per_page), 5)
    # (list, table, start, stop) chunks: full stations first, then sparse, a page never
    # holding more than rows_per_page rows in total
    entries = [(full, full_table, i) for i in range(len(full))] + \
              [(sparse, sparse_table, i) for i in range(len(sparse))]
    pages = [entries[k:k + rows_per_page] for k in range(0, len(entries), rows_per_page)]
    n_pages = len(pages)

    stem, ext = os.path.splitext(output_file)
    pdf = None
    if n_pages > 1 and ext.lower() == '.pdf':
        from matplotlib.backends.backend_pdf import PdfPages
        pdf = PdfPages(output_file)

    written = []
    for k, page in enumerate(pages, start=1):
        f_rows = [i for lst, _t, i in page if lst is full]
        s_rows = [i for lst, _t, i in page if lst is sparse]
        f_list = full[f_rows[0]:f_rows[-1] + 1] if f_rows else []
        s_list = sparse[s_rows[0]:s_rows[-1] + 1] if s_rows else []
        f_tab = _slice_table(full_table, f_rows[0], f_rows[-1] + 1) if f_rows else {}
        s_tab = _slice_table(sparse_table, s_rows[0], s_rows[-1] + 1) if s_rows else {}
        note = {}
        if n_pages > 1:
            if f_rows:
                note[id(f_list)] = f'  -  rows {f_rows[0] + 1}-{f_rows[-1] + 1} of {len(full)}'
            if s_rows:
                note[id(s_list)] = f'  -  rows {s_rows[0] + 1}-{s_rows[-1] + 1} of {len(sparse)}'
        page_note = f'  -  page {k} of {n_pages}' if n_pages > 1 else ''
        fig, _blocks = render(f_list, s_list, f_tab, s_tab, len(f_list), len(s_list),
                              figsize, note, page_note)
        if pdf is not None:
            pdf.savefig(fig, dpi=160)
            if k == n_pages:
                pdf.close()
                written.append(output_file)
        else:
            path = output_file if n_pages == 1 else f'{stem}_p{k}{ext}'
            fig.savefig(path, dpi=160)
            written.append(path)
        plt.close(fig)
    for path in written:
        logger.info(f'station/event timeline written to {path}')
    return written


def _attach_navigation(fig, blocks, shown):
    """Scroll window and hover read-out for the interactive figure's station blocks.

    Each block's y limits show `shown[id(stations)]` rows; the mouse wheel over a block
    scrolls it three rows, Page Up/Down a window, Home/End to either end. Hovering names
    the station under the cursor and, within a few pixels of an event line, that
    (station, event) pair's state, separability and whether the station resolves it.
    """
    state = {}
    for ax, stations, table, _colour, title in blocks:
        n = len(stations)
        rows = max(1, min(shown.get(id(stations), n), n))
        tip = ax.annotate('', xy=(0, 0), xytext=(12, 10), textcoords='offset points',
                          fontsize=7.5, va='bottom', ha='left', zorder=20,
                          bbox=dict(boxstyle='round,pad=0.35', fc='#fffff0', ec='#888888',
                                    alpha=0.95))
        tip.set_visible(False)
        state[ax] = dict(stations=stations, table=table, title=title, n=n, rows=rows,
                         offset=0, tip=tip)
        _apply_window(ax, state[ax])

    def on_scroll(event):
        st = state.get(event.inaxes)
        if st is None or st['n'] <= st['rows']:
            return
        st['offset'] += -3 if event.button == 'up' else 3
        _apply_window(event.inaxes, st)
        fig.canvas.draw_idle()

    def on_key(event):
        st = state.get(event.inaxes)
        if st is None or st['n'] <= st['rows']:
            return
        step = {'pageup': -st['rows'] + 1, 'pagedown': st['rows'] - 1,
                'home': -st['n'], 'end': st['n']}.get(event.key)
        if step is None:
            return
        st['offset'] += step
        _apply_window(event.inaxes, st)
        fig.canvas.draw_idle()

    def on_move(event):
        changed = False
        for ax, st in state.items():
            if ax is not event.inaxes and st['tip'].get_visible():
                st['tip'].set_visible(False)
                changed = True
        st = state.get(event.inaxes)
        if st is not None and event.ydata is not None:
            text = _hover_text(event.inaxes, st, event)
            tip = st['tip']
            if text:
                tip.xy = (event.xdata, event.ydata)
                # Flip to the left of the cursor on the right half, and above it on the
                # lower half of the block, so the box stays inside the axes
                bbox = event.inaxes.bbox
                right = event.x > bbox.x0 + 0.6 * bbox.width
                low = event.y < bbox.y0 + 0.35 * bbox.height
                tip.set_text(text)
                tip.set_position((-12 if right else 12, 10 if low else -10))
                tip.set_ha('right' if right else 'left')
                tip.set_va('bottom' if low else 'top')
                tip.set_visible(True)
                changed = True
            elif tip.get_visible():
                tip.set_visible(False)
                changed = True
        if changed:
            fig.canvas.draw_idle()

    highlights = {}

    def on_click(event):
        # Toolbar zoom/pan clicks are the toolbar's
        toolbar = getattr(fig.canvas, 'toolbar', None)
        if event.button != 1 or (toolbar is not None and getattr(toolbar, 'mode', '')):
            return
        target = _click_target(fig, state, event)
        if target is None:
            return
        if target in highlights:
            for patch in highlights.pop(target):
                patch.remove()
        else:
            highlights[target] = _draw_highlight(fig, state, target)
        fig.canvas.draw_idle()

    fig.canvas.mpl_connect('scroll_event', on_scroll)
    fig.canvas.mpl_connect('key_press_event', on_key)
    fig.canvas.mpl_connect('motion_notify_event', on_move)
    fig.canvas.mpl_connect('button_press_event', on_click)
    fig._timeline_navigation = state
    fig._timeline_highlights = highlights


def _event_positions(ax) -> np.ndarray:
    """x of each event on a block: its column in the matrix, its onset on the timeline."""
    events = getattr(ax, '_timeline_events', ())
    if getattr(ax, '_timeline_matrix', False):
        return np.arange(len(events), dtype=float)
    return np.array([float(e.date.fyear) for e in events])


def _click_target(fig, state, event):
    """What a click on a label selects, or None.

    ('row', block axes, row) for a click on a station label, left of a block.
    ('col', event index) for a click on an event: in the matrix, on an event label above
    the first block or below the count panel, or anywhere in the count panel (the
    column); on the timeline, in the count panel within a few pixels of an event's bar
    or magnitude label.
    """
    blocks = list(state)
    if not blocks:
        return None
    first = blocks[0]
    matrix = getattr(first, '_timeline_matrix', False)
    count_ax = getattr(fig, '_timeline_count_ax', None)
    positions = _event_positions(first)

    # Station labels: left of a block, within its height
    for ax, st in state.items():
        box = ax.bbox
        if event.x < box.x0 and box.y0 <= event.y <= box.y1:
            _x, ydata = ax.transData.inverted().transform((box.x0, event.y))
            row = int(round(ydata))
            if 0 <= row < st['n']:
                return ('row', ax, row)
            return None

    def column_at(ax):
        xdata, _y = ax.transData.inverted().transform((event.x, ax.bbox.y0))
        if matrix:
            col = int(round(xdata))
            return col if 0 <= col < len(positions) else None
        if not len(positions):
            return None
        px = np.abs(ax.transData.transform(np.column_stack(
            (positions, np.zeros_like(positions))))[:, 0] - event.x)
        k = int(np.argmin(px))
        return k if px[k] <= _HOVER_PX else None

    box = first.bbox
    if matrix and box.x0 <= event.x <= box.x1 and event.y > box.y1:
        col = column_at(first)
        return None if col is None else ('col', col)
    if count_ax is not None:
        cbox = count_ax.bbox
        if cbox.x0 <= event.x <= cbox.x1 and (
                cbox.y0 <= event.y <= cbox.y1 or (matrix and event.y < cbox.y0)):
            col = column_at(count_ax)
            return None if col is None else ('col', col)
    return None


def _draw_highlight(fig, state, target) -> list:
    """Rectangles outlining a station's row in its block, or an event's column through
    every block and the count panel. Data coordinates, so they follow the scrolling."""
    patches = []
    style = dict(facecolor='none', edgecolor=_HIGHLIGHT_COLOR, linewidth=1.8, zorder=9)
    if target[0] == 'row':
        _kind, ax, row = target
        x0, x1 = sorted(ax.get_xlim())
        patches.append(ax.add_patch(Rectangle((x0, row - 0.5), x1 - x0, 1.0, **style)))
        return patches

    col = target[1]
    first = next(iter(state))
    x = _event_positions(first)[col]
    if getattr(first, '_timeline_matrix', False):
        half = 0.5
    else:
        # The width of the count panel's bar, at least a few pixels either side
        x0, x1 = sorted(first.get_xlim())
        half = max((x1 - x0) / 320., 0.09)
    axes = list(state) + [a for a in [getattr(fig, '_timeline_count_ax', None)] if a]
    for ax in axes:
        y0, y1 = sorted(ax.get_ylim()) if ax not in state else (-0.5, state[ax]['n'] - 0.5)
        patches.append(ax.add_patch(Rectangle((x - half, y0), 2 * half, y1 - y0, **style)))
    return patches


def _apply_window(ax, st):
    """Set a block's y limits to its scroll window and note the window in its title."""
    st['offset'] = int(np.clip(st['offset'], 0, max(0, st['n'] - st['rows'])))
    top = st['offset']
    ax.set_ylim(top + st['rows'] - 0.5, top - 0.5)
    if st['n'] > st['rows']:
        ax.set_title(f"{st['title']}  -  rows {top + 1}-{top + st['rows']} of {st['n']}"
                     f"  (scroll over the block to move; hover for details)",
                     fontsize=8.5, loc='left', pad=getattr(ax, '_timeline_title_pad', 3))


def _hover_text(ax, st, event) -> str:
    """Read-out for the cursor position in a station block: the station on that row,
    and the nearest (station, event) pair within a few pixels of its event line."""
    row = int(round(event.ydata))
    if not 0 <= row < st['n']:
        return ''
    stn = st['stations'][row]
    t = _epochs(stn)
    lines = [f'{stationID(stn)}   record {t.min():.2f}-{t.max():.2f}' if t.size
             else stationID(stn)]

    events = getattr(ax, '_timeline_events', ())
    best, best_px = None, _HOVER_PX
    if getattr(ax, '_timeline_matrix', False):
        # Matrix view: the column under the cursor
        col = int(round(event.xdata))
        if 0 <= col < len(events) and (row, events[col].id) in st['table']:
            best = events[col]
        elif 0 <= col < len(events):
            ev = events[col]
            lines.append(f'{ev.date.yyyyddd()}  M{ev.magnitude:.1f}  {ev.id}')
            lines.append('no decay candidate at this station')
        events = ()
    for ev in events:
        if (row, ev.id) not in st['table']:
            continue
        px = abs(ax.transData.transform((float(ev.date.fyear), row))[0] - event.x)
        if px <= best_px:
            best, best_px = ev, px
    if best is not None:
        state, resolved, sep = st['table'][(row, best.id)]
        relaxation, limit, sparse = getattr(ax, '_timeline_context', (None, None, False))
        lines.append(f'{best.date.yyyyddd()}  M{best.magnitude:.1f}  {best.id}')
        lines.append(f'decay {state}, separability {sep:.3g}'
                     + ('  -  resolves the amplitude' if resolved else ''))
        if not sparse and relaxation is not None:
            lines.append(_sigma_text(stn, best.id, relaxation, limit))
    return '\n'.join(lines)


def _sigma_text(stn, event_id: str, relaxation: float, limit: float) -> str:
    """The own-data sigma line of the read-out: the other half of the resolve decision
    (roles.determined: the larger of East and North within source_sigma_limit), as
    recorded on the station by assign_postseismic_roles."""
    recorded = getattr(stn, 'postseismic_own_sigma', None)
    if recorded is None:
        # A rebuild records it for the decays still in the design; a dropped event's
        # decays are gone from the kept ETMs, so only a fresh run evaluates them
        return ('own-data sigma not recorded in this session (rebuild records kept '
                'decays, a fresh run dropped ones)')
    sigma = recorded.get((event_id, relaxation))
    if sigma is None:
        return ('own-data sigma not evaluated (decay dropped on separability, or not in '
                'the design, before any sigma was computed)')
    sigma = np.asarray(sigma, dtype=float)

    def mm(v):
        return 'inf' if not np.isfinite(v) else f'{v * 1000:.1f}'

    horizontal = float(max(sigma[0], sigma[1]))
    verdict = ('within' if np.isfinite(horizontal) and horizontal <= limit else 'above')
    return (f'own-data sigma E {mm(sigma[0])}  N {mm(sigma[1])}  U {mm(sigma[2])} mm  -  '
            f'{verdict} the {limit * 1000:g} mm limit')
