# Stacker review: the small, independent findings (4, 6, 7, 8 and nits)

- **Date:** 2026-11-30
- **Branch:** claude/cranky-merkle-2070a7 (fast-forwarded from `stacker_role_selection` at
  da2da6b before the fixes)

## Summary

Four findings from the code review of the ETM Stacker, plus three nits, one commit each:

- **4 — stale solution after `update_nonsource_weights`** (be2a06c). It now sets
  `solved = False`, as `update_weights` does. By the user's choice, a type-wide
  `update_weights` call (no event) also writes that type's config sigma
  (`EtmStacker._CONFIG_SIGMA_FIELDS`), so events added later and sparse-station ties
  (`sparse._field_h_v_sigma`) use the same sigma; an event-narrowed call leaves the config
  alone. Nit fixed here: with no type and no event, `update_weights` iterated the
  registry's per-type lists and raised AttributeError; it now flattens them, and refuses
  missing sigmas. The shell help of `update_constraint` says what a type-wide change does.
- **7 — interseismic grid interpolation without co-located dedup** (1051f38).
  `EtmStackerField.create_field` applies `dedup_colocated_stations` to the interseismic
  sources and subsets params, covariance and `kernel_columns` to the same list.
- **8 — compensator placed differently for ties and grid** (0ed717f).
  `SWOkada.compensator_point(mask)` is the single definition (model stations' centroid +
  1.5 × radius of the drawn region, stations and masked grid). By the user's choice the
  whole point is shared, not only the extent: the grid path is numerically unchanged, the
  leave-one-out ties move to it. `OPERATOR_VERSION` 3 → 4 rebuilds pickled sessions'
  kernels on the next solve. Nits fixed here: the anchor cache is keyed on a SHA-1 of the
  mask's bytes; the `_station_operator` docstring no longer says "square, so exact" for the
  Okada-regularized case.
- **6 — postseismic panel sigma on the wrong scale** (d98618c).
  `DiagnosticsMixin.postseismic_panel_sigma` propagates the panel's weighted sum over
  relaxations through `FieldCovariance` (cross terms included), on the event's postseismic
  mask; fallback without kernels combines relaxations as independent. Used by both sigma
  mode and the value mode's uncertainty toggle. `FieldCovariance` is built once per plot.

## Verification

- `geode/tests`: 394 passed, 8 failed (the pre-existing `test_pyrinex_header.py` ones).
  `TestZeroAnchors` in `test_stacker_sources.py` updated for the new `compensator`
  argument (separate commit).
- New tests: `test_stacker_update_weights.py`, `test_interseismic_field_dedup.py`,
  `test_sw_okada_compensator.py`, `test_postseismic_panel_sigma.py` (the last checks the
  panel sigma against diag(L Cov L^T) computed directly).
- Render check on `~/pg_osu/ecuador_all.pkl` (read only): every event's panel sigma is
  0.69 = ln 2 of what was shown (one 0.5 yr relaxation), same spatial pattern;
  `plot_grid_result(sigmas=True)` renders.
- Finding 8's effect on a real solve (ties in regions with no zero anchors) was not
  measured; it needs a re-solve, which this session did not run.

## Known issues / next steps

- `known-issues.md`: the per-event panel entry is marked fixed; the interseismic dedup
  drift bullet now says the ties still do not deduplicate; new entry on
  `update_constraint interseismic <event>` matching nothing.
- Re-solve the Ecuador stack to measure finding 8 on the ties of anchor-less regions.
