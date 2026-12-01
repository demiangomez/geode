# Remove the ETM Stacker variance component estimation

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection (worktree branch `claude/remove-stacker-vce-542229`)

## Summary

**`geode/etm/core/etm_stacker_vce.py` and the `vce` shell command are removed (ADR-0022).**
The module was an experiment; its only caller was the undocumented `do_vce` in
`com/EtmStacker.py`. Its postseismic grouping (source and non-source rows in one factor) is
not fixed; it is gone with the module.

## Files / modules affected

- `geode/etm/core/etm_stacker_vce.py`: deleted.
- `com/EtmStacker.py`: the import and `do_vce` are removed; the `solve` docstring no longer
  points at variance components.
- `geode/etm/stacker/normal_equations.py`: the `observation_weights` comment no longer names
  `do_vce`.
- `knowledge/architecture/etm-stacker.md`, `knowledge/architecture/cli-reference-map.md`,
  `knowledge/STATUS.md`: references updated; ADR-0022 added.
- `knowledge/known-issues.md`: one-off `PlotETM.py --help` test failure recorded.

## Decisions

- No stacker method is removed. Every one the module called has another caller:
  `update_weights` (`com/EtmStacker.py` `update_constraint`), `change_station_weight`
  (`reweight_station`, `com/EtmStacker.py:277`), `solved` (`com/EtmStacker.py` plot/solve
  gates, `solver.py:299`), `observation_weights` (`solver.py:133`).
- No pickle shim: `do_vce` kept the VCE object in a local variable and the module set no new
  attribute on the stacker or its config, so no saved stacker refers to the deleted module.
- Old ADR and checkpoint text that mentions the VCE (ADR-0018, ADR-0020, the 2026-11-30
  non-source sigma checkpoint) is history and is left as written.

## Tests run

- `python -c "import geode.etm.stacker.stacker"`: OK.
- `com/EtmStacker.py --help`: renders.
- `pytest geode/tests`: 380 passed, 189 skipped, 8 failed (the known `test_pyrinex_header.py`
  failures, missing `production/rinex` paths). An earlier `-x` run failed once on
  `test_help_renders[PlotETM.py]` with an IndexError; it passed on rerun (known-issues.md).

## Next steps

- Merge with the parallel "Stacker: small fixes" branch; this branch takes ADR number 0022.
