# ETM Stacker visualizer and timeline readability at large catalogues

- **Date:** 2026-12-01
- **Branch:** stacker_role_selection (commits c010024, da65751, e6ca8cd, plus the
  click-to-highlight commit that includes this checkpoint)

## Summary

The `arg_all` session (163 full stations, 83 events, 17 coseismic and 39 postseismic panels)
made the field visualizer's selector and the station/event timeline unreadable. The
visualizer's selector now lists field kinds, with the events in a filterable, scrolling list.
The timeline scrolls and has a hover read-out when interactive, and is split into pages when
written. A new event-indexed matrix view gives each event its own column. The hover read-out
now shows the own-data sigma that, with separability, decides whether a station resolves a
decay; to support it, role assignment records that sigma, including for events it drops.

## Files / modules affected

Field visualizer (commit c010024):
- `geode/etm/visualization/field_plot/widget_manager.py`: `create_field_selector` takes
  `field_groups` (parallel to the fields: `(group, member label)` or None). Radio list of
  groups; under it, for multi-member groups, a caption, a `TextBox` filter (every typed token
  must appear in the label, case-insensitive; Enter selects the first match), and a
  hand-drawn list (click to select, mouse wheel and ▲/▼ page buttons to scroll; rows per page
  follow the axes height, recomputed on resize). Switching groups keeps the member label when
  the new group has it, so coseismic ↔ postseismic stays on the same event.
- `geode/etm/visualization/field_plot/field_visualizer.py`, `geode/etm/visualization/plot_fields.py`:
  pass `field_groups` through.
- `geode/etm/stacker/diagnostics.py`: `_selector_group` builds the groups; member label
  `YYYY DDD  M#.#  <id:.16>`, the same for an event's co- and postseismic panels.

Timeline and matrix (commits da65751, e6ca8cd):
- `geode/etm/visualization/station_event_timeline.py`:
  - Body refactored into a `render(...)` closure, plus `render_matrix(...)` with the same
    signature, chosen by `matrix=True`.
  - Interactive: `_attach_navigation`, `_apply_window` and `_hover_text`. The view shows
    `_VIEW_ROWS` = 50 rows; mouse wheel, Page Up/Down and Home/End scroll it.
  - Written: `_write_pages` splits into `_PAGE_ROWS` = 60-row pages (a multi-page file for
    `.pdf`, `<stem>_p<k><ext>` otherwise) and returns the list of files written.
  - `_sigma_text` adds the own-data sigma line to the read-out.
  - Click-to-highlight (interactive only): `_click_target` maps a click on a station label
    (left of a block) to its row, and a click on an event (matrix: date label above the
    first block or below the count panel, or the count panel column; timeline: within
    `_HOVER_PX` of an event's bar or magnitude label in the count panel) to its column.
    `_draw_highlight` outlines it in data coordinates, so the outline follows scrolling. A
    second click toggles it off. Toolbar zoom/pan clicks are ignored.
  - `_log_counts`: log-scale count panels with a floor of 0.7.
  - The matrix has dashed guides (zorder 0.5, behind the grey recording cells) and column
    guides in its count panel.
- `geode/etm/stacker/data_classes.py`: new `Station.postseismic_own_sigma`
  (`(event id, relaxation) -> (E, N, U)` in metres).
- `geode/etm/stacker/earthquake_catalog.py`: `assign_postseismic_roles` keeps each decay's
  sigma from the last stage-two pass that evaluated it, and stores it on the stations.
- `com/EtmStacker.py`: `plot_timeline [matrix] [relaxation] [file]`, the new `-plot_matrix`
  option, and help text for paging, scrolling and hover. Both callers print every file
  written.

## Architectural decisions

- The decisions do not read `Station.postseismic_own_sigma`; it is for diagnostics only.
  They still read `postseismic_resolved` and `undetermined`.
- The sigma is kept from the last pass that evaluated the decay, not only the final pass. The
  final pass has no column for a dropped event, so the sigma that decided the drop would
  otherwise be lost.
- The event list in the visualizer is drawn by hand on a plain axes rather than with
  `RadioButtons`, which cannot scroll or show "nothing selected". No GUI-toolkit widget
  (e.g. a Qt combo box) was added, so it works with any backend.

## Tests executed and results

All manual, on `~/pg_osu/arg_all.pkl`, with the `geode` conda env and the Agg backend.
Interactions were driven by real `MouseEvent`/`KeyEvent` objects passed to
`canvas.callbacks.process`, or by calling the widget methods directly:

- Selector: 6 groups, 17 coseismic and 39 postseismic events. Coseismic → step → Postseismic
  stayed on `usp000hf8z`. The filter `2015` gives 3 matches and Enter selects the first;
  `m8.8` gives Maule. Scrolling and clicking a row select the right field. Renders checked.
- Timeline: scrolling moves the window (rows 16-65 of 163), and End goes to the last rows.
  Hover read-out checked (`chf.maul … M8.8 … resolves`). Writing a PNG gives 3 pages; a PDF
  gives 1 file with 3 pages. The full + sparse block path was checked by moving 20 stations
  into `sparse_stations` in memory: a page holding both blocks, and the interactive view with
  42 full + 8 sparse rows.
- Matrix: 3 written pages; interactive scroll and hover checked; renders checked for the
  guides and the log count panel.
- Highlights: in both views a station-label click outlines the row; matrix top/bottom label
  clicks outline the column and toggle it off and on; a timeline count-panel click outlines
  the nearest event's column. Renders checked.
- Sigma read-out: on the old pickle it reports "not recorded". After calling
  `assign_postseismic_roles()` in memory, a kept event shows `E 1.0 N 0.7 U 1.2 mm - within the
  40 mm limit`. 2004 241 (`usp000d30e`, dropped) shows "not evaluated" because no fresh run
  has been done.
- pyflakes is clean on the changed files apart from a redefinition of `epoch_callback` in
  `diagnostics.py`, which was already there before this work.
- No pytest run, and nothing was exercised in a real interactive window: actual mouse wheel,
  `TextBox` typing (keymap suppression) and hover responsiveness are unverified.

## Known issues / limitations

- A dropped event's own-data sigma is recorded only by a fresh run. `rebuild` re-runs role
  assignment, but it keeps the station ETMs, whose dropped decays stay demoted, so a dropped
  event is never re-evaluated. Sessions pickled before this commit show "not recorded". A
  decay dropped in stage one (separability alone) never has a sigma.
- The matrix reduces the coverage raster to "recording at the onset"; gaps and data density
  are only visible in the time-axis timeline.
- On the timeline, events days apart (Maule and the event right after it) are within a
  pixel of each other, so a count-panel click picks whichever is nearer the cursor; the
  matrix has no such ambiguity.
- The `_VIEW_ROWS` and `_PAGE_ROWS` row counts and the interactive height caps (10.5 in for the
  timeline, 11 in for the matrix) are constants. There is no CLI knob for them.

## Next steps

- After a fresh `arg_all` run, hover 2004 241 (`usp000d30e`) to see whether the own-data sigma
  (above 40 mm at the separating stations, e.g. `arg.gas1`, separability 0.018) is what
  dropped it.
- Try the selector, timeline and matrix in a real interactive window (wheel, typing in the
  filter, hover speed) and adjust row counts or pitch if needed.
