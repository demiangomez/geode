# bra.amta pulls the vertical interseismic field through its tie

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

**The cause.** With 13 interseismic sources (ADR-0018 default), the vertical interseismic
field at bra.amta rose from 3.67 to 11.91 mm/yr. bra.amta's own 2.8-year record does this.
- The record wants +13.6 mm/yr vertical.
- Its 1 mm/yr tie to the field pulls the sources through extrapolation weights far from an
  interpolation's: ecu.tpec +2.69 and ecu.foec -2.30, 165 km apart, for a target 729 km away.
- That moves those two sources' vertical velocities by 2.5 and 1.7 mm/yr.

**It also happens in the configured solve.** There the tie held bra.amta at 7.3 mm/yr, at a
cost of 115 in data residuals, and lifted ecu.ljec from 0.22 to 2.80 mm/yr.

**What it does to the variant comparison.** With bra.amta's and bra.amtg's vertical ties off,
the default fits the data 6.5 better than the configured solve. Through the tie the gain
looked like 104.

## Files / modules affected

No code changes.
- `knowledge/studies/2026-11-30-amta-vertical-field/` (new): `extract.py`, `decompose.py`,
  `velocities.py`, `untie.py`, `untie8.py`, logs, README.
- `knowledge/known-issues.md`: the entry from the previous checkpoint is rewritten as "A
  vertical interseismic target far outside the sources pulls the field".
- `knowledge/decisions/0018-...md`: the untied comparison is added to the corrected bullet.
- `knowledge/STATUS.md`: the ADR-0018 line.

## Architectural decisions

None taken. The fix is the user's choice (see Next steps).

## Tests executed and results

**Weights.** Recomputed with `GridSystem.compute_vertical_interpolant_at_point`, they match
the stored coefficients exactly.

**Decomposition at bra.amta** (mm/yr):

| Weights | Velocities | Field at bra.amta |
|---|---|---|
| 8 sources | old | +3.67 |
| 8 sources | new | -0.72 |
| 13 sources | old | +5.70 |
| 13 sources | new | +11.91 |

**Truncation sweep, 13 sources** (mm/yr):

| k | 4 | 6 | 7 | 9 | 10 (rule) | 12 |
|---|---|---|---|---|---|---|
| Field at bra.amta | +0.65 | +0.53 | +5.82 | +6.43 | +11.91 | +40.5 |

With 8 sources it was +3.3-3.7 for k = 4-7.

**Re-solves with bra.amta's and bra.amtg's vertical interseismic rows at infinite sigma:**

| Solve | sqrt(VUW) | Data residuals | Field at bra.amta [mm/yr] | bra.amta U [mm/yr] |
|---|---|---|---|---|
| 8 sources, 3/9, ties on (reproduces) | 1.01223 | 223,882.8 | -- | -- |
| 8 sources, 3/9, ties off | 1.01201 | 223,768.0 | 0.03 | 13.55 |
| 8 sources, 0.3/0.9, ties off | 1.01213 | 223,825.4 | 0.01 | 13.56 |
| 13 sources, 0.3/0.9, ties off | 1.01195 | 223,761.5 | 0.51 | 13.56 |

Sources' vertical velocities with the ties off:
- 8 sources: ljec 0.22 (was 2.80), riop -0.88 (was -2.07), vivi -1.46 (was -0.20).
- 13 sources: tpec 0.54 (was 3.09), foec 0.19 (was -1.53).

## Known issues / limitations

- **The paper's vertical interseismic numbers** come from the solve with bra.amta pulling the
  field. ecu.ljec's 2.6-2.8 mm/yr uplift and the "+7.2 mm/yr east of 75 W" are among them.
  The paper and the technical report from the previous checkpoint say the bra.amta change
  was not investigated; they do not yet have this result.
- **The -64 by which 13 sources beat 8** at 0.3 / 0.9 mm with the ties off is not split by
  station.
- **Why bra.amta's record wants +13.6 mm/yr** is not checked. Hydrology is a possibility, not
  a finding.

## Next steps

Decide how a vertical target outside the sources' coverage is tied:
- untied, beyond a distance or outside a hull;
- or tied at a sigma that includes the field's uncertainty at the target.

Also:
- decide whether `_determine_svd_truncation` should truncate by condition number, as its
  docstring says, and de-duplicate co-located sources;
- re-solve, and update the paper's interseismic section and the technical report.
