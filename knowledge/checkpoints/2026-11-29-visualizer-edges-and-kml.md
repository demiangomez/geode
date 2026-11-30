# Smooth field edges in the visualizer; versioned s-score KML; fields evaluated at points

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

Follow-ups to the s-score region changes of commit `d607779`
([ADR-0015](../decisions/0015-event-regions.md)).

- **Field edges.** The visualizer blanked whole 20 km display cells outside each field's
  values, so every edge was a staircase, and the ocean mask ended fields in steps up to 25 km
  offshore. The filled contours are now clipped to an outline of where the field has values:
  the triangles of its grid points without the gap-spanning ones, straightened
  (Douglas-Peucker, 0.7 spacing) and padded half a spacing with round corners, intersected
  with the Natural Earth 1:50m land. Arrows and ellipses are drawn only inside it.
- **Stored KML.** The web app draws the s-score polygons stored in `earthquakes.c_kml` and
  `cp_kml`, which `pyOkada.Mask` computed once per event and never invalidated, so the version
  bump of `d607779` reached `s_score_cache` but not the web map. The KML now carries
  `KML_VERSION_TAG` and `Mask` rebuilds a stored KML without the current tag. The 903 stored
  polygons were regenerated under version 3 with the user's approval, and all 46,432
  `s_score_cache` rows recomputed under it (1,986 station-event classifications changed). The
  web app computes affected stations with its own GeoDE copy, so its lists follow only once
  that copy is updated (`architecture/external-django-app.md`).
- **Fields at points.** A co- or postseismic field read at a station was interpolated between
  grid nodes; near a region's edge nodes were missing and the value degraded or absent (jnec
  20.7 mm, abec 5.2 mm of their cumulative postseismic). Each constraint now keeps its
  interpolation operator (`SWOkada.point_operator`), the field carries it with its source
  values and covariance, and `get_values_geo` computes the field at the point
  (`sw_okada.point_kernels`, identical to the grid at the nodes to 1e-15 mm). A station whose
  ETM carries the event skips the region check (`get_values_at_station`).
- **Tried and dropped:** a hull only when the postseismic area is in pieces (version 4),
  reverted at the user's direction: the piece count depended on grid density (usp000hj05 one
  piece at 250, two at 750). A shared compensator position for the grid field and the ties made
  no difference (the two interpolants agree within 0.25 mm) and was reverted.

## Files / modules affected

- `geode/etm/visualization/field_plot/field_visualizer.py`: `coverage_shape`, `shape_to_path`,
  `cells_inside`; `_process_data` fills cells up to one spacing (nearest value outside the
  triangulation), builds the clip outline and the inside mask; `_clip_to_outline`,
  `_inside_only`.
- `geode/etm/visualization/field_plot/map_renderer.py`: `land_in_projection`, the land loaded
  once per process.
- `geode/etm/visualization/field_plot/data_classes.py`: `PlotState.clip_path`, `inside_grid`.
- `geode/pyOkada.py`: `KML_VERSION_TAG` in every KML; `Mask` rebuilds stale stored KML.
- `geode/etm/stacker/constraints/sw_okada.py`: `point_kernels`, `SWOkada.point_operator`.
- `geode/etm/stacker/data_classes.py`: `EtmStackerField.point_operator`, `source_values`,
  `source_covariance`, `carried_by`, `get_values_at_station`, `get_values_unmasked`;
  `get_values_geo` computes co/postseismic fields at the point.
- `geode/etm/stacker/diagnostics.py`: sparse-station field values through
  `get_values_at_station` / `get_values_unmasked`.
- `geode/tests/test_stacker_sources.py`: outline tests (separate patches, straightened edges,
  holes), KML tag, field at a station with and without the region check.
- `knowledge/known-issues.md`, ADR-0015 consequences.

## Architectural decisions

None beyond ADR-0015.

## Tests executed and results

- Stacker test set: 112 passed, 5 skipped.
- The user's session rebuilt with point evaluation: the point operator reproduces the grid on
  all 26 fields to 8.7e-16 mm; station against field at the station, cumulative postseismic
  since 2005.71, median 2.9 -> 1.9 mm, and no station is missing the field of an event it
  carries. What remains (abec 24 mm, laec 21) is the cumulative weighting of borrowed decays'
  departures (about 1 mm each, multiplied by about 3 since 2005.7); over each station's own
  record the station and the field agree within 0.7-4 mm.
- The real visualizer rendered off-screen on the user's session (usp000hj05 coseismic and
  postseismic, cumulative postseismic): smooth outlines, the coseismic lobes kept apart, fields
  ending on the coastline. matplotlib's `Path.contains_points` ignores holes, so the inside
  test uses shapely; rendering a clip path with a hole leaves the hole unpainted (checked).
- KML regeneration: 903 of 903 events, no failures; cache recompute: 44,688 stale rows, no
  failures, none stale afterwards.

## Known issues / limitations

- A field no longer shows over the sea; the earlier display had a 25 km fringe past the coast.
- The web app may keep its own copy of the polygons until its cache is cleared.
- A stacker session started before these edits keeps the earlier display code until restarted.

## Next steps

- Fields that decay to zero at their region's edge (zero anchors along the boundary, both in
  the drawn field and in the ties), to remove the steps the summed panels show at region edges.
- Commit, after the user has looked at the display.
