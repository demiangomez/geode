# Remove the measurement switches added on stacker_role_selection

- **Date:** 2026-11-28
- **Branch:** stacker_role_selection

## Summary

Removed the on/off switches that existed only to compare old and new behaviour while the
force balance and postseismic role selection were being worked out. With the results
settled, the compensated force balance and separability-based role selection are
unconditional. Behaviour with default settings is unchanged: a full build and solve
gives bit-for-bit identical results before and after.

## What was removed

Relative to `stacker_refactor`:

| switch | what it selected | now |
|---|---|---|
| `-no_compensator`, `EtmStackerConfig.seismic_net_force_compensator`, shell `compensator`, `EtmStacker.update_net_force_compensator` | compensated force balance on/off | always on |
| `-gated_balance`, `seismic_force_balance_gated`, shell `balance_gates` | legacy `N >= 16` / spatial-information gates | gates gone |
| `SWOkada.has_spatial_information` | the spatial-information gate itself | gone |
| `EtmStackerShell._sync_constraint_settings` | existed only for the two shell commands above | gone |
| `-no_ps_roles`, `postseismic_role_selection` | separability roles vs the observation-date rule | separability only |
| `classify_station`'s date rule, `MISSING_DAYS_TOLERANCE`, `MIN_CONSTRAINING_YEARS`, `event_is_recent`, `earthquake_catalog.drop_unconstrainable_postseismic` (the dispatcher method) | the date-rule branch | gone; callers call `assign_postseismic_roles` |
| `-keep_unresolvable` (CLI flag only) | skip the drop of unresolvable events | flag gone; the `drop_unconstrainable_postseismic` config field predates the branch and stays |

Kept, because they are values or operational rather than toggles: `-ps_role_tol` /
`postseismic_role_tolerance` (the separability cutoff, which the two-station question
below will need), `-plot_timeline`, `-batch`, shell `rebuild`, `promote_sparse`,
`plot_timeline`, and `EtmStacker.promote_sparse_stations` (goal 3, sparse stations, is
still open).

Also removed: a dead comment left in `postseismic.py` by the reverted single-parameter
Okada model, three imports in `postseismic.py` and one in `earthquake_catalog.py` that
nothing used. The `-ps_role_tol` help text no longer uses the source/borrower wording.

## Files / modules affected

- `com/EtmStacker.py`
- `geode/etm/stacker/constraints/sw_okada.py`, `fault_geometry.py`, `postseismic.py`,
  `roles.py`
- `geode/etm/stacker/data_classes.py`, `earthquake_catalog.py`, `stacker.py`
- `geode/etm/visualization/station_event_timeline.py`
- `geode/tests/test_postseismic_roles.py` (a comment)
- `knowledge/decisions/0009-...md`, `knowledge/known-issues.md`,
  `knowledge/postseismic-control-flow-trace.md`

## Architectural decisions

None new. This finishes ADR-0009 by making it unconditional; the ADR now says so.

`FaultGeometry.determine_plane` was deliberately left on the unpaid, gated force balance
(`_compute_sw_okada_system`'s `force_balance` default). It only picks between the two
nodal planes, and converting it could change which plane is picked, which a cleanup
should not do. Recorded in `known-issues.md`.

## Tests executed and results

- **Equivalence:** `build_system` + `solve` on `~/pg_osu/ecuador_all.pkl`, run from
  `~/pg_osu` against the campus database, before and after. Variance of unit weight,
  parameter/equation/constraint-row counts, the full solution vector and covariance,
  all 33 interpolated fields and their sigmas, every constraint's equation count, every
  station's postseismic role table and every jump's fit flag: **bit-for-bit identical**
  (worst relative difference 0.0). Checked once after the force-balance group and again
  after everything.

  The pickle predates much of this branch and is not a trusted model. It was used only as
  a fixed input to show the code computes the same thing before and after. Not covered by
  this check: building station ETMs (`etm_builder`, untouched), sparse stations (off by
  default, untouched).
- `geode/tests/test_postseismic_roles.py` + `test_com_cli_help.py`: 59 passed, 5 skipped
  (unchanged).
- `pytest geode/tests`: 292 passed, 189 skipped, 8 failed. All 8 are in
  `test_pyrinex_header.py` (`FileNotFoundError` under `./production/rinex/`), which
  imports nothing this change touched; recorded in `known-issues.md`.
- `EtmStacker.py -h` renders. A static check confirms no `EtmStackerConfig(...)` call
  passes a removed keyword.
- `pyflakes` clean on every touched module except `com/EtmStacker.py`, whose 18 warnings
  are all pre-existing (same set before and after).
- Station/event timeline re-rendered after the title change; correct.

## Known issues / limitations

- Two-station events (single-neighbour ties) are left as they were, by decision. The
  `known-issues.md` entry was corrected: it now has the right station pairs, including
  igs.riop's tie for usp000fsnz via the co-located ecu.qui1/ecu.qui2, and the measured
  reason the ties stay, replacing a rationale that rested on constraint WRMS.
- `drop_unconstrainable_postseismic` (config field, predates the branch) is now
  unreachable from the CLI. It and `interseismic_max_inflation` (default off, documented
  as unresolved) are candidates for the same treatment, but were outside this scope.

## Next steps

1. The two-station events: measure raising `postseismic_role_tolerance` above 0.01, which
   would stop estimating events whose stations started recording years after them.
2. Whether `determine_plane` should use the compensated balance: check if any event's
   plane choice changes.
3. Goal 3, the sparse-station class, is still unmeasured on settled code.
