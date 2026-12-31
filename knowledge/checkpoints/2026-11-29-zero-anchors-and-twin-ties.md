# Zero anchors on event region edges; co-located twins out of each other's ties

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

Every co- and postseismic field now reaches zero at its event region's edge. Exact zero
anchors sit on the grid nodes just outside the region, in the drawn field and in every
leave-one-out tie alike. They replace the net-force compensator, which remains the
fallback for a region with no edge on the grid
([ADR-0016](../decisions/0016-zero-anchors-on-region-edges.md)). A tie target's co-located
twin is no longer among its neighbours (commit `f2a923c`). The twin had made igs.qui3 /
igs.qui4 tie only to each other, so their 2016 decays could split arbitrarily.

## Files / modules affected

- `geode/etm/stacker/constraints/sw_okada.py`:
  - `region_edge_nodes` and `_pad_regularization` (module level).
  - On `SWOkada`: `_edge_anchors`, `_station_operator`, `ANCHOR_CLEARANCE_KM`,
    `OPERATOR_VERSION`.
  - `_compute_grid_prediction_kernels` and `_compute_interpolation_coefficients` both
    build through `_station_operator`.
  - `compute_constraint_coefficients` rebuilds a constraint pickled under another operator
    version.
  - The leave-one-out neighbours leave out the target's twins (`f2a923c`).
- `geode/etm/stacker/constraints/sparse.py`: `drop_colocated_with` (`f2a923c`).
- `geode/tests/test_stacker_sources.py`: `TestColocatedTwin`, `TestZeroAnchors`.
- Knowledge base:
  - ADR-0016, with ADR-0009 marked superseded.
  - `known-issues.md`: twin fixed; single-neighbour ties resolved where anchors exist; new
    entries for sparse fields breaking into bumps and for steep slopes at edges.
  - `STATUS.md` and `architecture/etm-stacker.md`.

## Architectural decisions

[ADR-0016](../decisions/0016-zero-anchors-on-region-edges.md).

## Tests executed and results

- Stacker tests (`test_stacker_sources`, `test_postseismic_roles`, covariance and noise
  tests): 87 passed, 184 skipped.
- **Drawn field only, current solution, 26 fields:**
  - Edge value: median 26% → 2.5% of the largest station value.
  - Stations reproduced to 3e-8 mm.
  - Anchors alone and anchors plus compensator agree on the edge and overshoot statistics
    to 0.01. Where a region runs off the grid (no anchors on that side), the compensator
    changes the field by up to 29% of the largest station value (us60003sc0's decay, 1 mm
    at the grid's eastern edge).
- **User's Ecuador session solved three ways** (current; twin fix; twin fix + anchors):
  - Twin fix: Quito's 2016 decays 42.1 / 14.5 / 1.5 → 18.3 / 4.2 / 2.4 mm; sqrt(VUW)
    1.01299 → 1.01313.
  - Anchors on top: sqrt(VUW) 1.01289; cumulative postseismic neighbour jumps > 10 mm
    157 → 11; stations > 5 mm from the cumulative field 10 → 7; riop East velocity
    +2.3 mm/yr.
- **The repo code reproduces the patched experiment exactly** (max |dx| 0). Point
  evaluation matches the grid to 6e-13 mm. The 7 constraints left on operator version 1
  are zero-tied coseismic ones with no field.
- The user's `~/pg_osu/ecuador_all.pkl` was replaced, at their request, with the session
  solved with both changes.

## Known issues / limitations

- riop's 1998 decay and velocity trade (10.0 → 19.8 mm, 1.1 → 3.4 mm/yr East) once the
  3.06-weight single-neighbour tie becomes an interpolation. The data cannot referee it.
- Fields with few sources in a small region break into bumps (us100062hg).
- The anchors follow the grid nodes, so `grid_spacing` moves them.
- A region running off the grid has no anchors on that side. The compensator is not added
  there (only when a region has no edge at all).
- `sw_okada_methodology.md` still describes the compensator. The paper and technical
  report were updated, with their numbers and figures re-extracted from the anchored
  session (Dropbox `Joint ETM Paper/`).

## Next steps

- Decide whether to add the compensator wherever a region has an open side on the grid,
  as well as the anchors. Measure in a solve first.
- Optionally, anchors on the region's true contour (from the event's `Mask`), to make
  them independent of the grid spacing. Measure first.
