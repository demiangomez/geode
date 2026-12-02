# Interseismic sources by velocity sigma; inflation ratio removed

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

Three 2023 stations in the centre of the Ecuador network (ecu.alec, ecu.cuec, ecu.prec)
defined the interseismic field under the inflation ratio (R <= 4) with velocities 2-4 mm/yr
away from igs.riop's. The investigation showed that R ranks stations backwards. Its
denominator, the velocity sigma with the decays known, is tiny for a long record, so col.neva,
col.psto, col.tuma, ecu.ljec and col.vivi (16-20 years, velocity sigma 0.2-0.5 mm/yr) were
rejected, while nine 2.6-2.9-year records (0.9-2.5 mm/yr) were admitted. Eligibility is now
an absolute limit on the same velocity sigma, 0.7 mm/yr horizontal and 1.5 mm/yr vertical, on
by default. The ratio, its config field and its CLI flag are removed
([ADR-0013](../decisions/0013-interseismic-sources-by-velocity-sigma.md)).

## Files / modules affected

- `geode/etm/stacker/constraints/separability.py`: `velocity_inflation` removed;
  `velocity_sigmas` (block sigma with the weight scale divided out), `eligibility_enabled`;
  `apply_interseismic_eligibility(stacker, system_neq, base_neq)` tests the two limits and
  prints both sigmas for every station whose flag changes.
- `geode/etm/stacker/data_classes.py`: `interseismic_max_inflation` removed;
  `interseismic_max_h_velocity_sigma` = 0.0007, `interseismic_max_v_velocity_sigma` = 0.0015.
- `geode/etm/stacker/solver.py`: probe gated on `eligibility_enabled`, passes the base system.
- `geode/etm/stacker/constraints/interseismic.py`, `roles.py`: descriptions.
- `com/EtmStacker.py`: `-is_inflation` removed, `-is_sigma h v` (mm/yr) added; shell command
  `interseismic_eligibility [<h> <v>]`; the shell fills missing config fields at start-up
  (a loaded session that predates the limits would otherwise fail at `solve`).
- Knowledge base: ADR-0013 (new), `architecture/etm-stacker.md`,
  `postseismic-control-flow-trace.md`, `known-issues.md` (coastal trade-off section, stale
  `-is_inflation` drift bullet removed), `STATUS.md`.
- Outside the repo: the paper and technical report in the Dropbox `Joint ETM Paper` folder
  (Sections 4.4, 7.3, 7.5, 8.2, Tables 2-3, abstract and conclusions; report Sections 2, 5,
  6.2, configuration, shell, validation and open items) and five regenerated figures.

## Architectural decisions

ADR-0013: interseismic sources are chosen by the absolute formal velocity sigma from the
eligibility probe, not by its ratio to the sigma with the decays known.

## Tests executed and results

- `pytest geode/tests/test_stacker_sources.py geode/tests/test_postseismic_roles.py
  geode/tests/test_com_cli_help.py`: 102 passed, 5 skipped.
- Re-solve of the stored Ecuador session at R <= 4, after the refactor and before removing
  the ratio: max |dx| = 0 against the stored solution, 14 eligible.
- Same session at 0.7 / 1.5 mm/yr: 8 eligible, sqrt(VUW) 1.01263 -> 1.01258. The old session
  re-solved with the new defaults (its config still carrying `interseismic_max_inflation`)
  reproduces it exactly.
- Paper (22 pages) and technical report (39 pages) build without errors or overfull boxes.
- `knowledge/scripts/audit.py`: 22 warnings, all pre-existing and unrelated.

## Known issues / limitations

- No station on the Ecuadorian coastal plain qualifies. Coastal East velocities are 4-17 mm/yr
  lower than in the ratio-selected solution at equal fit, the difference going mainly into the
  2023 M6.8 decay (us7000jl3s). The network's own data do not decide between the two
  (`known-issues.md`).
- igs.qui3/qui4, sources in both solutions with a probe sigma of 0.2 mm/yr, have East
  velocities 3.8 mm/yr apart between them: the formal sigmas do not show the dependence on the
  postseismic fields.
- The probe sigma is optimistic for borrowed decays (3 mm tie around a field held fixed).
- The limits sit between ecu.qui2 (0.63) and bra.amta (0.87) horizontally and col.vivi (1.45)
  and ecu.qui2 (1.76) vertically: narrow margins, set on one network.

## Next steps

- Constraint sigmas from each field's held-out prediction error ("recommendation 3"): it
  would make the probe sigma honest for short records and the formal field uncertainties
  closer to the interpolation error.
- Bring outside information on the coastal interseismic gradient (published pre-2016
  coastal velocities, or the campaign stations held out of the solve) to decide the coastal
  trade-off.
- ADR for the postseismic sum constraint (commit `d9b8025`) is still owed.
