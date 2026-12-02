# ADR-0019: Remove the postseismic sum constraint

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** stacker_role_selection

## Context

`PostseismicSumConstraint` (ADR-0014) tied, per station and over the station's record, the
combined history of the decays the station does not resolve to the history their fields
predict. It wrote one equation per eigen-direction of the decays' Gram matrix, at 0.3 / 0.9 mm.
It existed because those decays were tied to their fields one by one at the source-row sigma
(3 / 9 mm). That was too loose to stop a disagreement between the record and the fields from
being shared among them.

ADR-0018 gave those rows (`PostseismicConstraint` non-source rows) their own sigma, 0.3 / 0.9
mm. Each borrowed amplitude then sits on its field, and so does any combination of them. The
sum constraint's weighted residual fell from 30.2 to 0.8, and it kept a second mechanism, with
an eigendecomposition, in the method and the paper for almost no effect.

## Decision

Remove it.
- The class is reduced to an empty stub, so sessions pickled before the removal still unpickle.
  It is a plain class because pickle cannot instantiate an abstract `BaseConstraint`.
  `ConstraintRegistry.__setstate__` drops the `'postseismic_sum'` entry and its place in the
  application order.
- `ConstraintType.POSTSEISMIC_SUM` stays as an enum member for the same reason.
- Also removed:
  - `borrowed_decays`, `decay_column` and `_SUM_RCOND`;
  - the config fields `postseismic_sum_h_sigma` / `_v_sigma`, CLI `-ps_sum`, and the shell
    form `update_constraint postseismic_sum`;
  - the console line and the "borrowed decays minus their fields" table;
  - its entry in the eligibility probe's skip list.

## Rationale

Measured on `~/pg_osu/ecuador_v4_borrowed_tight.pkl`, the ADR-0018 default (13 interseismic
sources). The re-solve as stored reproduces the stored solution exactly; the second re-solve
has the constraint's sigma at infinity, which is an exact removal (weight 1/inf = 0, rows not
counted). Script: `studies/2026-11-30-remove-postseismic-sum/nosum.py`.

| | With | Without | Change |
|---|---|---|---|
| sqrt(VUW) | 1.01198 | 1.01259 | +0.00061 |
| dof | 218891 | 218627 | -264 (its 88 equations x 3) |
| Data weighted residuals | 223,778.79 | 223,775.59 | -3.20 |
| Other constraints' residuals | 388.58 | 389.83 | +1.25 |
| Its own rows' residual at 0.3 / 0.9 | 0.76 | 9.17 | |

Interseismic sources: the same 13.

Largest change of each parameter type:

| Parameter | Largest change | Where | Largest change / own sigma |
|---|---|---|---|
| Velocities | 0.065 mm/yr horizontal, 0.045 vertical | col.tuma, per.am04 | 0.16 |
| Coseismic offsets | 0.24 mm | col.tuma / us20005j32 | 0.17 |
| Source decay amplitudes | 0.42 mm | ecu.coec / us20005j32 | 0.15 |
| Borrowed decay amplitudes | 0.33 mm | ecu.piec / us20005j32 | 0.44 (col.tuma / usp000hj05 E) |
| Any parameter | 0.60 mm | ecu.tnec vertical constant, sigma 15 mm | 0.44 |

- 24 of 1980 parameters move by more than 0.1 sigma.
- Each station's cumulative postseismic displacement from 2005.71 to 2026.54 changes by a
  median 0.16 mm horizontal; the largest are 1.44 mm (col.tuma) horizontal and 0.80 mm
  (per.am04) vertical.
- Data residuals: 32 stations better and 15 worse; the largest change is col.tuma, -1.91.

The sqrt(VUW) rise is the dof count, not the fit. The constraint's 264 rows carried 0.76 of
residual, so they counted as 264 nearly free degrees of freedom. The fit to the data improves
slightly.

The code as changed (stub and `__setstate__`) loads the pickle, which carries the
constraint, and re-solves to exactly the infinite-sigma solution: maximum difference 0.0
(`verify_removed.py`).

## Consequences

- **The method has one mechanism for borrowed decays:** the non-source sigma of
  `PostseismicConstraint`. The paper's Gram-matrix/eigendecomposition section and its
  appendix are gone.
- **sqrt(VUW) is not comparable across the removal.** Solves with the constraint count 264
  extra rows on Ecuador. Numbers recorded before this ADR (ADR-0014, ADR-0018, the 2026-11-30
  studies) include them.
- **If `postseismic_nonsource_h_sigma` is set back toward 3 mm**, nothing holds the combination
  the record sees, as before ADR-0014. Loosening the non-source rows now reintroduces that
  problem.

## Alternatives considered

- **Keep it** (ADR-0018 as first written): nearly redundant at the default; it kept a second
  mechanism and its eigendecomposition in the method.
- **Keep it, off by default:** the code and the documentation would still carry it for a
  configuration nobody uses.
