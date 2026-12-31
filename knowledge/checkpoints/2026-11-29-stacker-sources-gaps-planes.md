# Stacker: interpolation sources, data gaps, fault planes and decay roles

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection
- **Commits:** c106368, afd9afb, 9fdb945, 915392b, 9a35049, 1179ab8

## Summary

This session followed up the Okada reassessment (`2026-11-29-okada-reassessment.md`):
recommendations 1 and 3, plus the problems they exposed.

- **Undetermined sources (rec 1).** A station's own data must determine a parameter for
  it to act as an interpolation source.
- **Plane selection (rec 3).** The plane comes from the USGS finite-fault model where
  ComCat has one, and otherwise from a better station fit.
- **Data gaps.** The coseismic offsets inside one data gap are tied to their fields
  through their sum.
- **Antenna changes.** Stations with an antenna change inseparable from a modelled
  earthquake are excluded.
- **Constrained refit.** It now reproduces the stacked solution.
- **Decay roles.** Every modelled event gets a decay column at every station the s-score
  admits. Decay drops are staged. The own-data check treats non-separable decays as the
  ties they get.
- **Timeline.** It shows every station-event separability.

Detail, with all the measurements, is in the addenda of `2026-11-29-sources-and-plane.md`.

## Files / modules affected

**Stacker**
- `geode/etm/stacker/constraints/roles.py`: `own_sigmas` (own-data sigma with optional
  tie priors, rank-one downdate), `own_data_sigmas`, `determined`; `assign` (separability
  plus determinability; `sigmas=None` for separability only); `summarize` (notes,
  undetermined column).
- `geode/etm/stacker/earthquake_catalog.py`: `assign_postseismic_roles` (staged drops,
  `Station.undetermined`, console tables), `_drop_decays`, `GapConstraint` registration,
  `FaultGeometry(..., usgs=)`.
- `geode/etm/stacker/constraints/gap.py` (new): `GapConstraint`, `step_groups`.
- `geode/etm/stacker/constraints/finite_fault.py` (new): USGS finite-fault plane lookup.
- `geode/etm/stacker/constraints/fault_geometry.py`:
  - plane order: USGS model, then station fit, then default;
  - `determine_plane` is a sigma-weighted, smoothed 10 x 5 slip fit;
  - `reference_depth`, `plane_source`;
  - the unpaid force balance and `_solve_sw_okada` are removed.
- Other constraint changes:
  - `coseismic.py`: sources are the determined stations; default sigma 20 / 40 mm.
  - `sw_okada.py`: `field_station_list`.
  - `sparse.py`: uses `field_station_list`.
  - `registry.py`, `types.py`: gap type.
- `geode/etm/stacker/etm_builder.py`: `antenna_gap_conflicts` (build-time exclusion); the
  pre-record limit set from `earthquake_magnitude_limit`; cached-ETM signature.
- `geode/etm/stacker/diagnostics.py`: refit with `constraint_data_ratio = 1e4`; beachball
  plane source.
- `geode/etm/stacker/solver.py`: gap residual table; no field for the gap type.
- `geode/etm/stacker/data_classes.py`: `source_sigma_limit`, `gap_h_sigma` /
  `gap_v_sigma`, `usgs_fault_planes`, coseismic 20 / 40 mm, `Station.undetermined`.

**ETM core**
- `geode/etm/core/jump_manager.py`: `admits_earthquake`; pre-record magnitude limit.
- `geode/etm/core/data_classes.py`: `ModelingParameters.pre_record_min_magnitude` (7),
  `LeastSquares.constraint_data_ratio`.
- `geode/etm/least_squares/`: `data_relative_constraints`,
  `DesignMatrix.constraint_entries`.
- `geode/pyOkada.py`: KML beachball figures are closed.

**Visualisation**
- `station_event_timeline.py`: separability for every pair; circle, square and triangle
  states; ring.
- `field_plot/`: USGS plane in the beachball legend.

**CLI:** `com/EtmStacker.py`: `-src_sig`, `-gap`, `update_constraint gap`.

**Tests:** `geode/tests/test_stacker_sources.py` (new), `test_postseismic_roles.py`.

**Knowledge base:** ADR-0011, ADR-0012, `architecture/etm-stacker.md`,
`known-issues.md`, `STATUS.md`, `2026-11-29-sources-and-plane.md`.

## Architectural decisions

- **[ADR-0011](../decisions/0011-undetermined-parameters-are-not-sources.md): undetermined
  parameters are never interpolation sources.** A parameter is undetermined when its
  own-data sigma is above 40 mm. That applies everywhere: the leave-one-out ties, the grid
  fields and the plane fit. Non-separable decays enter the own-data check with their
  postseismic ties.
- **[ADR-0012](../decisions/0012-data-gap-constraint.md): the data-gap constraint.** The
  sum of the coseismic offsets in a gap is tied to the sum of their field predictions at
  3 / 9 mm. A free step in the gap was tried and rejected: it hides the model error the
  data reveal.
- **No ADR, recorded in the detailed checkpoint:**
  - USGS finite-fault plane first;
  - antenna-in-gap exclusion at build;
  - staged decay drops;
  - relative constraint weights in the refit;
  - pre-record events admitted down to the s-score limit.

## Tests executed and results

- **pytest:** `test_stacker_sources.py`, `test_postseismic_roles.py` and
  `test_com_cli_help.py`: 99 passed, 5 skipped. ETM noise and cross-covariance tests: 29
  passed (the data-dependent ones skip).
- **Measured on the Ecuador stack** (stale pickle, then the user's 10:26 session):
  - **Total displacement sigma** at 2026.54: 101 / 1076 mm (median / max) became
    8.3 / 46.7 mm. At 2015.0: 9.5 / 1169 became 4.8 / 17.3 mm.
  - **Coseismic field sigma** of the four events with undetermined sources: a median of
    88-206 mm became 0.46-0.73 mm.
  - **Plane fit on synthetics:** 24 of 24 correct, against 60-80% for the previous coarse
    fit.
  - **USGS planes:** 5 of 19 events; us2000jlfv and usp000e09h moved to plane 1.
  - **Gap constraint, col.popa:** residual (1.2, -0.9, -2.7) mm. The (28, -30, -45) mm
    remainder very likely held its 2018 068 antenna offset, so popa is now excluded.
  - **Antenna rule:** drops col.popa, ecu.qui1, col.cali, col.buen and per.iqts
    (47 of 52 stations remain).
  - **Refit:** the velocity constraint used to carry 0.0001-0.003 of the data's weight;
    the refit now matches every stacked parameter to 0.01 mm.
  - **Roles, on the user's session with the dropped decays restored:**
    - usp000d8gx kept, resolved by col.vivi and col.neva (vivi's own-data sigma 5.5 mm,
      was > 40 mm);
    - us7000fxq2: 5 became 13 resolving stations;
    - usp000hj05: 4 became 5.

## Known issues / limitations

- **Not yet run end to end.** The user's saved session predates commits 9a35049 and
  1179ab8. The next build rebuilds every station ETM, because the cached-ETM signature
  changed. Its effect is unmeasured, in particular the newly admitted pre-record M < 7
  decays and how they change roles. The validation above restored the dropped decays but
  did not add those columns.
- **The gap constraint has no station in the Ecuador network.** All three gap stations are
  now excluded by the antenna rule.
- **Field sigma omits interpolation error.** It is about 0.5 mm next to determined
  stations, against leave-one-out errors of 2-17 mm.
- **The refit's plot header shows data-only uncertainties** (known-issues).
- **Plane choices without a USGS model** (14 of 19 events) stay weak.
- **Hand-picked events below the s-score limit** get no column before a station's record
  (known-issues).
- **Single-network calibration:** the 40 mm source limit and the 20 / 40 mm coseismic and
  3 / 9 mm postseismic sigmas were set on one network.

## Next steps

1. Rebuild the Ecuador stack with the current code, then review the role table, the
   undetermined offsets, the gap residuals and the timeline.
2. What remains from the Okada study, in order of expected value:
   - **Dislocation mean for coseismic fields of large events (rec 2).** The study's
     biggest measured gain: coseismic horizontal error 8.2 to 3.6 mm (-56%) with an
     M >= 7 rule, and Pedernales 16.7 to 3.7 mm. The plane problem that held it back is
     now solved for the events with USGS models. Their published slip could also serve
     directly as the mean, or as a prior for the slip fit. Needs a right-hand side in the
     constraint machinery and the coefficient form `G_t K + S_t (I - G K)`.
   - **An elastic model that holds at 150-600 km.** The uniform half-space overpredicted
     far-field offsets by about 2x (scale 0.3-0.8). The dislocation mean needs either a
     per-event scale or the spherical / layered Green's functions already in the repo
     (`DLN_func.py`, `green_func.py`).
   - **Constraint sigmas from prediction error (rec 4).** The postseismic tie is 3 mm
     against 13-25 mm measured for Pedernales. It sets the amplitude of most station-event
     pairs: 198 anchored against 91 resolved. Per-constraint sigma from leave-one-out rms,
     or predictive variance, would also make the field uncertainties honest.
   - **Dislocation mean for the postseismic field of shallow large events.** Pedernales
     25 to 13 mm, with a fault twice the rupture size. Only one event in this network
     benefits.
   - **A damped, uncertainty-weighted interpolant for the vertical postseismic field.**
     Nothing else beat predicting zero there.
   - **Okada penalty at h = v = 1 for postseismic (rec 5).** 13.8 to 12.8 mm; low
     priority.
