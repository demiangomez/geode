# s-score regions: 3D again, postseismic region as a convex hull; every borrowed decay joins the postseismic sum

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

On the cumulative postseismic panel igs.riop and col.tuma pointed away from the field. Three
causes, all fixed:

- **riop: the s-score regions and their cache.** Commit `681a220` (2026-10-22) made
  `pyOkada.Score`'s region horizontal-only. Above a deep source the horizontal displacement
  vanishes, so a deep event's coseismic region became a ring, and the postseismic region (the
  coseismic one stretched by 1.5) no longer contained it. The `s_score_cache` hash covered only
  the formula constants, so scores from before that change survived. Of 506 cached pairs, 23
  disagreed with the code; riop carried a step and decay of usp000hj05 (207 km deep) although
  the current code puts it outside both regions, and the drawn field never reached it. The
  region is 3D again, the postseismic region contains the coseismic one at every point, and the
  cache hash and the cached-ETM signature carry `SCORE_MASK_VERSION`.
- **riop, after a rebuild: a gap in the postseismic region.** Even in 3D, usp000hj05's area is two
  lobes with a near-nodal band between them just north of riop. The postseismic field, cut to zero
  there, removed about 20 mm of eastward cumulative displacement 25-50 km from riop while riop kept
  it. The postseismic region is now the convex hull of its area; the coseismic s-score region is
  unchanged, at the user's direction ([ADR-0015](../decisions/0015-event-regions.md)). The field
  visualizer also painted every event across the hull of its grid points, so its per-event panels
  hid such gaps; it now paints only where the field has values.
- **tuma: decays starting in a data gap.** Its gaps (2007.9-2014.0, 2014.9-2017.0) hold four
  events whose decays are separable but undetermined, so each was tied to its field alone and the
  cross-gap remainder spread among them, 3-7 mm east each. The postseismic sum constraint now
  takes every decay a station borrows (every one it is not a source of), not only the
  non-separable ones ([ADR-0014](../decisions/0014-postseismic-sum-constraint.md), which also
  records the constraint itself). A gap-only rule was tried first and left 15 separable
  pre-record decays out.

## Files / modules affected

- `geode/pyOkada.py`: 3D displacement in `compute_disp_field`; the postseismic region is the
  convex hull of its area (`_fill_convex`) and contains the coseismic region in the grid and at
  every query; `SCORE_MASK_VERSION` = 3.
- `geode/etm/visualization/field_plot/field_visualizer.py`: `coverage_mask`, so the display grid
  is painted only within 0.75 of the data spacing of a point with values.
- `geode/etm/core/s_score.py`: `score_cache_hash()` (constants plus mask version) for
  `ScoreTable` and the batch scan.
- `geode/etm/stacker/etm_builder.py`: `s_score_mask_version` in the cached-ETM signature.
- `geode/etm/stacker/constraints/postseismic.py`: `borrowed_decays` replaces
  `non_separable_decays`; `PostseismicSumConstraint` drops its `tolerance` argument
  (`earthquake_catalog.py` call updated).
- `geode/etm/stacker/solver.py`: the sum table is titled "borrowed decays".
- `geode/tests/test_stacker_sources.py`: borrowed-decay selection, s/p containment and the
  convex postseismic region for usp000hj05, `_fill_convex`, cache keys, display coverage.
- Knowledge base: ADR-0014 and ADR-0015 (new), `known-issues.md` (stale KML polygons, fields
  absent at a region's edge).
- Outside the repo: paper Sections 2.1 and 5.2, Table 1, abstract and Appendix B; technical
  report sections on the s-score regions, the ETM cache, the sum constraint and the validation
  record.

## Architectural decisions

ADR-0014 and ADR-0015. The mask revert follows the user's call that the 10-22 change was a
mistake; the coseismic region stays as it is and only the postseismic one becomes a hull, also at
the user's direction (a hull for both would have given 37 station-event pairs a new step).

## Tests executed and results

- `pytest geode/tests/test_stacker_sources.py geode/tests/test_postseismic_roles.py
  geode/tests/test_com_cli_help.py`: 107 passed, 5 skipped.
- New code on the Ecuador events, dense sampling and the stacker grid: no point coseismic but
  not postseismic (up to 56 grid points per event before).
- Cached scores against the new code, read-only: 16 station-event pairs of the stack gain a
  term once recomputed (8 decay only, 5 step and decay, 3 decay to step and decay; fsnz,
  hj05, sc0, f4ij, jl3s, jta1, Pedernales). None loses one.
- Re-solve of the solved session with gap decays in the sum: tuma's gap decays (hj05, jta1,
  us20005j32, us10005i9n) within 1 mm of their fields; cumulative arrow azimuth 213 against the
  field's 220 (125 against 249 before); tuma East velocity 13.4 -> 15.1 mm/yr; network median
  velocity change 0.08 mm/yr; sqrt(VUW) 1.01258 -> 1.01265.
- With every borrowed decay: 207 decays at 41 stations (188 at 39 non-separable only, 192 at 40
  with gaps); none of the earlier set lost; velocities move by a median of 0.02 mm/yr (max
  0.22) against the gap rule; sqrt(VUW) 1.01260.
- The user rebuilt the stack under version 2 (1744 cache rows recomputed; riop's usp000hj05
  now s = 1, p = 1) and riop still departed: the lobe gap above.
- Version 3 against version 2, read-only on the stack's stations: postseismic areas grow by
  10-20% for most events (up to 57%, usc000f4ij); 53 station-event pairs gain a decay, none a
  step. The ETMs were not rebuilt under version 3.

## Known issues / limitations

- Sessions and cached ETMs built before this change keep the old event lists until rebuilt.
- The KML polygons stored in the `earthquakes` table, which the web app draws, still show the
  old postseismic regions; regenerating them changes what every user of the database sees and
  was left to the user (`known-issues.md`).
- A station just inside a region's edge can have no grid point of it nearby, so the field is
  absent there (`known-issues.md`).

## Next steps

- Rebuild the Ecuador stack from the database so the scores are recomputed, then re-run the
  paper extraction (numbers in the paper and report come from the session before this change).
- tuma's East velocity (15.1 mm/yr) against col.psto's (1-2): it defines the interseismic field.
- Constraint sigmas from each field's prediction error.
