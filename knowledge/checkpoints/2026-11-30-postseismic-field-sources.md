# One source list per postseismic field; role-test prior at the non-source tie

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection (worked on `claude/zealous-wiles-41dbe6`, fast-forwarded
  from it)

## Summary

This fixes code-review findings 2 and 3 (ADR-0021). The user chose each option.

- **Finding 2.** A postseismic field's grid operator, K C Kᵀ, point operator and
  sparse-station predictions now use the same sources as its leave-one-out ties:
  separable AND determined.
- **Finding 3.** `roles.own_data_sigmas` gives a non-separable decay the tie the solve
  actually applies to it, 0.3 / 0.9 mm. It used 3 / 9 mm. Separable decays stay prior-free.
- **Ecuador.** The solve is bit-for-bit unchanged and no role changes. The drawn fields of
  five events lose 1-3 determined-but-inseparable sources.

## Files / modules affected

- `geode/etm/stacker/constraints/postseismic.py`: `PostseismicConstraint.field_station_list`
  overrides the SWOkada property with the 'constraining' stations of `classify_station`.
- `geode/etm/stacker/constraints/sw_okada.py`: `OPERATOR_VERSION` 2 → 3, so pickled sessions
  rebuild their operators. The docstrings of `field_station_list` and
  `_compute_dislocation_model` are updated.
- `geode/etm/stacker/constraints/roles.py`: `own_data_sigmas` prior and docstring.
- `geode/tests/test_postseismic_sources.py`: new, 9 tests.
- `knowledge/decisions/0021-one-source-list-per-postseismic-field.md`, `STATUS.md`,
  `known-issues.md`.
- `knowledge/studies/2026-11-30-postseismic-field-sources/`: `measure.py` (re-run roles,
  rebuild the operators, solve, save), `compare.py`, `sigmas.py` (own-data sigmas under both
  priors).

## Architectural decisions

See [ADR-0021](../decisions/0021-one-source-list-per-postseismic-field.md).

The plane fit was checked. It uses only determined coseismic offsets
(`fault_geometry.py:118-119`), and the postseismic constraints share it, so no decay enters
it. Coseismic ties and fields already shared one list.

## Tests executed and results

- **New tests.** `test_postseismic_sources.py` has 9 tests. Against the unfixed code, the 6
  aimed at the two bugs fail and the 3 invariants pass. With the fix, all 9 pass.
- **Related suites.** `test_postseismic_sources`, `test_zero_tie`, `test_postseismic_roles`,
  `test_postseismic_nonsource_sigma` and `test_stacker_sources` together: 110 passed.
- **Full suite.** `pytest geode/tests`: 380 passed, 188 skipped, 9 failed.
  - Eight failures are the `test_pyrinex_header.py` ones that also fail on a clean tree.
  - The ninth is `test_com_cli_help.py::test_help_renders[PlotETM.py]`. It runs the script
    in a subprocess that imports `geode` from the main checkout (`/home/demian/geode`), not
    from this worktree. Re-run alone, and with its whole file, it skips ("fails before
    argparse": no database host). So it is environment-dependent, not caused by this change.
- **Ecuador.** `ecuador_all.pkl` was re-solved with role re-run and rebuilt operators, before
  and after the fix. The results are in the ADR:
  - sqrt(VUW) 1.01262 both times;
  - 13 interseismic sources, the same stations;
  - largest parameter change 0;
  - the per-event source changes are tabulated in the ADR.

## Known issues / limitations

- **Dropped events.** Events the pickled session dropped when it was built cannot come back
  without a fresh `build_system`, which needs the database. So the measurement cannot show
  whether the tighter prior would keep an event that the old prior dropped.
- **New in known-issues.md.**
  - `add_earthquake` / `remove_earthquake` re-run roles but keep the other events' cached
    grid operators.
  - The sparse injection of a postseismic field is capped at the source sigma.

## Next steps

- Re-check paper line 594 and the technical report against the code. The plane fit is
  coseismic-only, so the paper's "same sources define ... the plane fit" holds only for the
  coseismic list.
- Run a fresh `build_system` on Ecuador to check the dropped-event question.
