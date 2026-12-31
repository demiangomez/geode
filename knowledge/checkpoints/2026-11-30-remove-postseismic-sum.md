# Remove the postseismic sum constraint

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

**`PostseismicSumConstraint` (ADR-0014) is removed (ADR-0019).** The non-source rows of
`PostseismicConstraint` at 0.3 / 0.9 mm (ADR-0018) already hold every borrowed decay, and so
their combination, on the fields.

**Removing it from the default Ecuador solve:**
- no parameter moves by more than 0.44 of its sigma;
- the data residuals fall by 3.2;
- the 13 interseismic sources are the same;
- sqrt(VUW) rises from 1.01198 to 1.01259 only because its 264 nearly residual-free rows no
  longer count as dof.

**Sessions saved with it still load:** the registry drops the entry.

**Paper and technical report.** The paper's Sections 5.2 and 5.3 are merged and Appendix B is
gone. The only eigendecomposition left is Appendix A's own-data null-space test, which is
unrelated. The technical report keeps a short "removed" subsection. Every number quoted for
the tie was re-measured without the constraint.

## Files / modules affected

**Stacker**
- `constraints/postseismic.py`: the class becomes an empty plain-class stub for unpickling.
  `borrowed_decays`, `decay_column` and `_SUM_RCOND` are removed.
- `constraints/registry.py`: the `'postseismic_sum'` entry and its place in the order are
  gone; `__setstate__` drops them from older pickles.
- `constraints/__init__.py`: the export is removed.
- `types.py`: `POSTSEISMIC_SUM` is kept, with a comment, for unpickling; its description
  entry is removed.
- `earthquake_catalog.py`: the constraint is no longer created.
- `solver.py`: removed from the probe's skip list and from the field-interpolation skip
  list; the residual table is gone.
- `stacker.py`: the console line is removed.
- `data_classes.py`: the config fields are removed; the non-source comment no longer claims
  the 104.
- `com/EtmStacker.py`: `-ps_sum`, the `update_constraint postseismic_sum` form and its
  docstring line are removed. Bare, invalid and `help` usage all print the docstring.

**Tests**
- `test_stacker_sources.py`: `TestPostseismicSum` is removed.
- `test_postseismic_nonsource_sigma.py`: a new test that a registry pickled with the entry
  loads without it.

**Knowledge base**
- New: `decisions/0019-remove-postseismic-sum-constraint.md`.
- ADR-0014 is marked superseded; ADR-0018's consequence bullet and its untied comparison are
  updated.
- `architecture/etm-stacker.md`, `known-issues.md` (the drift note and the bra.amta entry),
  `STATUS.md`.
- New study: `studies/2026-11-30-remove-postseismic-sum/`.

**Documents** (Dropbox `Joint ETM Paper/`, `.tex` and `.pdf`; earlier versions in the session
scratchpad as `*.before_nosum.tex`)
- `joint_etm_stacker`:
  - abstract, introduction, Figure 1 and the constraints table;
  - Section 4.4 (probe exclusions);
  - Sections 5.2 and 5.3 merged into one Section 5.2;
  - Section 7.1's note and the configuration table;
  - the effects table;
  - the conclusions;
  - Appendix B removed.
- `joint_etm_stacker_technical_report`:
  - vocabulary, code map, pipeline figure and registry table;
  - the eligibility probe and the postseismic section, with re-measured numbers and the
    bra.amta finding;
  - "Postseismic sum constraint (removed)";
  - configuration, constants, shell and validation tables;
  - limitations and Appendix A.

## Architectural decisions

[ADR-0019](../decisions/0019-remove-postseismic-sum-constraint.md). Pickle compatibility is
kept with a stub class, the enum member and `ConstraintRegistry.__setstate__`, the same
approach as the class-level defaults of ADR-0018.

## Tests executed and results

- **`pytest` on four stacker test files** (`test_postseismic_nonsource_sigma.py`,
  `test_stacker_sources.py`, `test_postseismic_roles.py`, `test_com_cli_help.py`): 129
  passed, 5 skipped.
- **`pyflakes`** on the changed modules: clean.
- **`nosum.py`** (code before the removal), on the default session:
  - the re-solve reproduces the stored solution exactly;
  - with the constraint at infinite sigma, per-parameter changes are in ADR-0019.
- **`verify_removed.py`** (code after the removal) loads the old pickle and re-solves to
  exactly the infinite-sigma solution (maximum difference 0.0). Registry keys after loading:
  no `postseismic_sum`.
- **`remeasure.py`** (code after the removal), against the configured solve:
  - tie with the 8 sources held: data +54.7, with 43 of 47 stations worse; velocities at most
    0.41 mm/yr; 2 stations more than 5 mm off.
  - default: data -107.2, of which bra.amta -99.7; velocities at most 2.49 mm/yr; 2 stations
    off.
  - with bra.amta's ties off: the default fits 9.6 better than the configured solve and 63.4
    better than the tie with 8 sources.
- **The field at bra.amta** recomputed from the saved solutions: 11.908 mm/yr with the
  constraint, 11.916 without.
- **The shell:** `update_constraint postseismic_sum ...` prints "invalid constraint type"
  followed by the full usage. `--help` no longer lists `-ps_sum`.
- **Both documents** build with tectonic with no errors, undefined references or overfull
  boxes. The merged section was rendered and read.

## Known issues / limitations

- **sqrt(VUW) before and after ADR-0019 are not comparable**, because of the 264 rows.
- **The paper's Section 7** results still come from the configured solve, which had the
  constraint (Section 7.1 says so).
- **Some study scripts are pinned to the code they were written against:**
  - `nosum.py` needs the code before ADR-0019;
  - the scripts of `studies/2026-11-30-nonsource-postseismic-sigma` and
    `.../2026-11-30-okada-penalty-and-sigmas` that used `borrowed_decays` or the sum
    constraint need the code before this change.
- **Not re-measured without the constraint:** the cumulative field changes (4.1 / 16.7 mm) and
  the sources' amplitude change (1.1 mm) of ADR-0018. They are no longer quoted in the paper.

## Next steps

- **Decide how a vertical interseismic target outside the sources' coverage is tied** (the
  bra.amta issue). Then regenerate the paper's Section 7 from the chosen configuration.
