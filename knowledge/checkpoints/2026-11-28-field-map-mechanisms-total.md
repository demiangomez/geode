# Field map: focal mechanisms and a total-displacement panel

- **Date:** 2026-11-28
- **Branch:** stacker_role_selection

## Summary

Three additions to the stacker's plots. The station/event timeline gets dotted row guides
so an event glyph far from a station's record can be read back to its label. The field map
draws the selected event's focal mechanism at its epicentre, with the nodal plane the
stacker uses as the fault highlighted. A new "Total displacement" epoch panel shows
everything the model accumulates since the validity date. A variant that counted each grid
point from its own validity date was built, checked and reverted because the map looked
bad (steps along every line where the station hull grew).

Earlier parts of this session are recorded elsewhere: the net-force compensator in
[decisions/0009](../decisions/0009-net-force-compensator-for-sw-interpolation.md) and the
addenda of [2026-11-28-postseismic-common-mode-and-validity.md](2026-11-28-postseismic-common-mode-and-validity.md);
the switch cleanup and the removal of adaptive weighting in
[2026-11-28-stacker-switch-cleanup.md](2026-11-28-stacker-switch-cleanup.md).

Commits: `1cca42b` (timeline guides), `ab9b291` (beachballs), `058b786` (beachball 34 to
26 pt), `8605638` (Total displacement panel), `09e3865` (per-point reference) reverted by
`6dd3667`.

## Files / modules affected

- Timeline: `geode/etm/visualization/station_event_timeline.py`
- Field map:
  - `geode/etm/visualization/field_plot/field_visualizer.py` (`_draw_beachball`,
    `_nodal_plane_trace`, removal in `_remove_artists`, legend entry)
  - `geode/etm/visualization/field_plot/data_classes.py` (`FocalMechanism`,
    `PlotState.beachballs`), `field_plot/__init__.py`
  - `geode/etm/visualization/plot_fields.py` (`focal_mechanisms` pass-through)
- Stacker:
  - `geode/etm/stacker/diagnostics.py` (`_focal_mechanism`, `_total_components`,
    `total_displacement`, `_add_station_terms`; the epoch-panel block of `plot_grid_result`
    now maps each panel index to an explicit mode instead of `bool(i)`)
  - `geode/etm/stacker/constraints/fault_geometry.py` (`FaultGeometry.plane_was_fit`)
- `knowledge/known-issues.md`, `knowledge/STATUS.md`

## Architectural decisions

None ADR-worthy. Choices made, with the reason:

- **Beachball sized in points, anchored with a `ScaledTranslation`.** The transform is
  `Affine2D().scale(1/72) + fig.dpi_scale_trans + ScaledTranslation(x, y, ax.transData)`,
  so the ball keeps its screen size at any zoom and follows pans. obspy's own `axes=`
  option attempts the same thing but treats `width` as pixels; on a cartopy map with
  `width` in metres it painted the entire panel. The ball is drawn with `obspy.beach`
  (already a declared dependency, also used by `reports/station_report.py`).
- **The highlighted plane is the one the stacker uses.** Coseismic and postseismic
  constraints share one `FaultGeometry` per event, so each event has one plane. The ball is
  drawn from that plane's strike/dip/rake, and `_nodal_plane_trace` reproduces obspy's
  `plot_dc` curve, so the line lies on obspy's boundary. Solid means `determine_plane` chose
  it; dashed means fewer than two stations recorded a coseismic offset and the stacker fell
  back to plane 0 (every postseismic-only event, and on the Ecuador stack 6 events in all).
  `plane_was_fit` is a property mirroring `FaultGeometry.__init__`'s branch rather than a
  stored flag, so pickled geometries answer it too.
- **Colours follow the station report:** red when the event has a coseismic constraint (at
  least one station recorded the offset), orange when only the decay was seen.
- **Total displacement references the model start date**, the same date the cumulative
  panel uses. The per-point alternative was rejected by the user on appearance after it
  passed its checks. When the panel is present the slider starts at the validity date; on
  the Ecuador stack that is where it already started.

## Tests executed and results

- **Timeline guides:** rendered from the pickle and inspected at full resolution.
- **Beachball geometry:** the trace formula evaluated on obspy's own sample angles hits
  its vertices to 7e-15 pt; the drawn line is within 0.011 pt of obspy's boundary edges
  over 203 mechanisms (the line is 2.4 pt wide).
- **Beachball on the map:** rendered from the pickle (coseismic usp000fmtk with a fitted
  plane; postseismic-only us100062hg with a defaulted plane). A synthetic plot zoomed 4x:
  ball width 47.2 px before and after (34 pt at 100 dpi), centre 0.00 px from the
  epicentre, plane line ends on the rim. Switching to the interseismic panel leaves no
  beachball artists. The 26 pt size was checked visually at the Ecuador map extent.
- **Total displacement**, on the pickle: the two postseismic panels are bit-for-bit
  identical to before, at the first-render epoch and through the slider callback at 2015.0.
  At the validity date (2004.11) the total is exactly zero. Total minus cumulative
  postseismic equals velocity times elapsed time plus the in-range coseismic offsets to
  1.1e-13 mm, at 2015.0 and 2026.54. The blanked grid points match the cumulative panel.
  At 2026.54 the largest grid total is 384 mm horizontal and 310 mm vertical; the largest
  station total is ecu.qvec, 317 mm east, 247 mm north, 59 mm down.
- **Per-point variant (reverted):** with one reference date everywhere it reproduced the
  scalar version to 1.7e-13 mm; an independent recomputation from the raw fields at 60 grid
  points and three epochs matched exactly; every point read exactly zero on its own date.
  Rejected on appearance, not correctness. After the revert `diagnostics.py` is identical to
  `8605638`.
- `pyflakes`: no new warnings in any touched module. `test_noise_covariance.py` +
  `test_com_cli_help.py`: 37 passed, 132 skipped.
- **Not tested:** clicking in a live interactive window. Field switching was driven through
  `FieldVisualizer.switch_field`, the function the field list calls.

## Known issues / limitations

- **The total omits coseismic offsets that have no field.** It sums `self.fields`, and an
  event whose coseismic constraint has fewer than two stations gets no field
  (`solver.py` skips constraints without a dislocation model). Its offset at the one station
  that recorded it is therefore missing from that station's arrow. On the Ecuador stack this
  applies to usp000d8gx, usp000e09h, usp000fsnz and us7000pv06, which fall after the
  validity date (usp0008ssb falls before it). Deduced from the code and the panel list, not
  measured.
- **Points that enter the hull after the validity date** include velocity times the years
  before the model reached them. This is the accepted cost of a single reference date; the
  per-point alternative is in `09e3865`.
- The total excludes seasonal terms, which the stacker does not interpolate.
- The quiver key reads "mm[/yr]" on every panel, displacement panels included. The label
  is generic and predates this work.
- The field plot's linked zoom undoes scripted zooms under a non-interactive backend;
  recorded in `known-issues.md`. The interactive toolbar zoom is unaffected.

## Next steps

1. Add the coseismic offsets that have no field to the total's station arrows, straight from
   the station parameters (`get_coseismic_column`), so a single-station event still moves
   its own station.
2. Carried over from [2026-11-28-stacker-switch-cleanup.md](2026-11-28-stacker-switch-cleanup.md):
   the two-station events and the separability cutoff (`postseismic_role_tolerance`);
   whether `determine_plane` should use the compensated force balance (the beachball's
   solid line now makes its choice visible); goal 3, the sparse-station class.

## Addendum: station arrows hidden on the Total displacement panel

At the user's request (`9da3472`), the panel shows only the field. A station's total is
the sum of its own parameters, so it holds only the events its record saw: ecu.qui1
carries the 2016 Pedernales offset and ecu.qui2, metres away but started after it, does
not, and the disagreeing pair read as the model failing. The station dots stay
(clicking one still opens its ETM). `FieldVisualizer` takes a per-field
`station_vectors` list, honoured on redraw and by the vector-scale slider; every other
panel still draws its station arrows. Checked on the pickle: no station arrows on the
panel after either slider moves, arrows still present on the cumulative panel.

This makes the first known issue above (coseismic offsets without a field missing from a
station's total) and next step 1 moot for the display. The station totals are still
computed and passed to the plot, only not drawn.
