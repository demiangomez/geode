# Undetermined parameters stop being sources; nodal plane selection fixed

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

Recommendations 1 and 3 of `2026-11-29-okada-reassessment.md`. A co- or postseismic
parameter whose own data give a sigma above 40 mm (or none at all) is no longer an
interpolation source: not in the leave-one-out ties, the grid field or the plane selection.
The station stays a target. The nodal plane is now chosen by a sigma-weighted, smoothed slip
fit on those determined stations, with faults kept below ground. The total displacement
uncertainty at 2026.54 drops from a median of 101 mm (peak 1076 mm) to 8.3 mm (peak 47 mm),
and Pedernales now uses the interface plane, though only by a small margin.
ADR: [decisions/0011](../decisions/0011-undetermined-parameters-are-not-sources.md).

## Files / modules affected

- `geode/etm/stacker/constraints/roles.py`: `own_sigmas` (own-data sigma from the station's
  normal equations, weight scale divided out, infinite in the null space),
  `own_data_sigmas`, `determined`; `assign` takes the sigmas and the limit; `summarize`
  reports undetermined counts.
- `geode/etm/stacker/earthquake_catalog.py`: `assign_postseismic_roles` fills
  `Station.undetermined`, repeats after a drop until nothing more is dropped, and prints
  the undetermined coseismic offsets per event.
- `geode/etm/stacker/data_classes.py`: `EtmStackerConfig.source_sigma_limit` (0.04 m),
  `Station.undetermined`, `Station.determines`.
- `geode/etm/stacker/constraints/coseismic.py`: sources are the determined stations.
- `geode/etm/stacker/constraints/sw_okada.py`: `field_station_list`, used for the grid
  field; `sparse.py` uses it for sparse-station predictions.
- `geode/etm/stacker/constraints/fault_geometry.py`: `determine_plane` rewritten;
  `reference_depth`; `_patch_grid` (rectangular grids), `_slip_laplacian`. Removed: the
  unpaid force balance in `_compute_sw_okada_system` (only `determine_plane` used it),
  `_FORCE_BALANCE_MIN_SITES`, `_solve_sw_okada`, the unused `PatchGrid.grid_dep`.
- `geode/etm/stacker/stacker.py` (config line), `com/EtmStacker.py` (`-src_sig`, mm).
- Tests: `geode/tests/test_stacker_sources.py` (new), `test_postseismic_roles.py`.
- Knowledge: ADR-0011, `architecture/etm-stacker.md`, `known-issues.md`, `STATUS.md`.

## Architectural decisions

- **The rule is an own-data sigma, not a null-space test and not a separability score.**
  On the Ecuador stack, the sources split into two groups: own sigmas up to 3.8 mm
  (coseismic) and 27 mm (postseismic), then 53 mm to infinite. The null-space test alone
  misses the near-singular ones (0.5-18 m). A "joint separability" against the whole
  design was tried and rejected: it ignores record length, and well-determined Pedernales
  decays (13 mm) scored 1.5e-5. See ADR-0011.
- **The grid fields exclude undetermined stations too.** Before, they passed through every
  station in the constraint, borrowers included. Almost every postseismic borrower is
  also undetermined, so the postseismic grid fields now pass through 2-19 stations instead
  of 3-49.
- **Plane selection by a smoothed slip model.** Algebraically, the old criterion (SW-Okada
  solve, horizontal residual) was an unsmoothed fit of a coarse ps x ps patch grid. On
  synthetic offsets from tapered slip on either plane of a Pedernales-like event, 14
  stations, it picked the generating plane in 60-80% of cases. The 10 x 5 Laplacian-smoothed
  fit picked it in 24 of 24, across depths 20/40 km, stations within 130/330 km and
  smoothing 1/10. Weighted by 1/(own sigma^2 + 1 mm^2), determined stations only.
- **Depth fix by lowering, not truncating.** `reference_depth` lowers a fault whose top
  edge would be above 1 km, keeping its Wells & Coppersmith size.

## Tests executed and results

Ecuador pickle, same configuration, HEAD (before) against this change, both built from
`~/pg_osu` with the database:

- **Undetermined coseismic offsets:**
  - ecu.qui1 for 5 events, col.popa for 3, col.cali for 2 (all singular);
  - col.tuma for 2 (42 mm and 384 mm).
- **Postseismic:**
  - 91 decays resolved by their own station, 198 anchored;
  - usc000f4ij's decay is now dropped. Its only other source was col.tuma, at a 1.2 m own
    sigma.
- **Total displacement sigma, horizontal median / max:**
  - 2015.0: 9.5 / 1169 mm before, 4.8 / 17.3 mm after;
  - 2026.54: 101 / 1076 mm before, 8.3 / 46.7 mm after.
- **Total displacement values:** they change by 6.9 mm rms (max 33) at 2015.0 and 13.2 mm
  rms (max 98) at 2026.54.
- **Coseismic fields:**
  - Before, the four events with undetermined sources had a median sigma of 88-206 mm;
    now 0.46-0.73 mm.
  - Values change by 1.6-2.3 mm rms (max 11 mm horizontal, 29 mm vertical); Pedernales'
    largest value is 58 mm.
  - The other events are unchanged to 0.3 mm.
- **Postseismic fields:** values change by 0.03-4.1 mm rms (max 10.6 mm horizontal, 37 mm
  vertical, the latter in Pedernales). The median sigma drops or stays put, except
  us100062hg, which rises from 1.64 to 2.08 mm.
- **Station parameters, horizontal:**
  - velocities change by a median of 0.28 mm/yr, max 2.6 mm/yr (igs.riop and ecu.erec,
    which are linked);
  - decay amplitudes by a median of 1.0 mm, max 11.7 mm (the Quito stations' Pedernales
    decay);
  - coseismic offsets by a median of 0.13 mm, max 10 mm, at the undetermined stations.
- **sqrt(variance of unit weight):** 1.013 after.
- **Planes, before -> after:**
  - us20005j32 (Pedernales): 0 -> 1, the interface 26/16. Weighted misfit 0.52 against 0.57.
  - usp000fmtk 0 -> 1, usp000hj05 0 -> 1, us60003sc0 0 -> 1, us7000kp2i 1 -> 0.
  - usc000f4ij 1 -> 0: none of its stations is determined, so the plane is the default.
  - Unchanged: usp000jta1 (1), us10005i9n (1), us2000jlfv (0), us7000fxq2 (0),
    us7000jl3s (0).
  - Margins range from 0.48/0.50 (us10005i9n) to 0.59/1.41 (us7000kp2i).
- **Rendered:** the total displacement sigma at 2026.54 (smooth, 0-45 mm, largest on the
  coast between 0 and 2 S) and the Pedernales coseismic panel with its beachball.
- **pytest:**
  - `test_stacker_sources.py`, `test_postseismic_roles.py` and `test_com_cli_help.py`:
    76 passed, 5 skipped.
  - The new plane test generates offsets on each plane from three station layouts.
- **pyflakes:** clean on the modified modules.

## Known issues / limitations

- **Plane choices are weak where only far-field stations are determined.** At those
  distances both planes give the same double-couple field. A forward model with the
  catalogue moment and rake gives misfits within 2% for every event. Pedernales' choice
  is a 9% misfit difference. See known-issues, "Far-field stations barely tell the two
  nodal planes apart".
- **Undetermined stations keep the tie's uncertainty for their own offsets:** 0.72-0.88 m
  under the 1 m coseismic tie. Their values equal the field's prediction (for example
  col.popa Pedernales: 6, -11, -16 mm). Tightening the coseismic tie would shrink that
  uncertainty without moving the value much.
- **The coseismic field sigma near determined stations is now about 0.5 mm.** That is
  `K C K^T` with 1-2 mm source sigmas. It does not include interpolation error, which the
  study measured at 2-17 mm by leave-one-out. This is the constraint-sigma question again.
- **Several coseismic constraints are zero-tied** (0 or 1 determined station). At 1 m that
  is inert.
- **The 40 mm limit was set on one network.**

## Next steps

1. Calibrate the constraint sigmas against the leave-one-out prediction error
   (recommendation 4). The coseismic tie at about 20 mm would replace the 0.7-0.9 m
   uncertainty of the undetermined offsets with an honest one.
2. Dislocation model as the coseismic interpolant's mean for M >= 7 (recommendation 2).
   It uses the plane chosen here, so first decide how to settle weak plane choices
   (override or slab prior).

## Addendum: the data-gap constraint

With undetermined stations out of the sources, col.popa's Pedernales vector still
pointed against the field. Its 2008.67-2021.0 gap holds three events. The data fix only
the sum of their offsets, and the part of it the fields did not predict, (28, -30, -45) mm,
was split equally among the three at the 1 m coseismic tie. Lowering that tie does not
change the split.

- **Free step: tried and removed.** One free step per gap absorbed the remainder, so each
  offset equalled its prediction, but nothing then checked the models against the
  station's data.
- **What replaced it: `GapConstraint` (ADR-0012).** The sum of the offsets in a gap is tied
  to the sum of their field predictions (3 / 9 mm). The data's total then pulls on the
  models.
- **Result at 3 / 9 mm:**
  - gap residuals are at most 1.2 mm horizontal and 2.7 mm vertical;
  - popa's offsets are within about 1 mm of their fields;
  - the remainder went mostly into popa's decays for the events inside the gap (a few mm
    of amplitude, 2.3-3.1 times that by the gap's end);
  - velocities moved by a median of 0.03 mm/yr (max 0.51); determined offsets by at most
    0.73 mm;
  - sqrt(variance of unit weight) 1.013.
- **At 20 / 40 mm**, about two thirds of the remainder stays in the offsets.

Files: `constraints/gap.py` (new), `registry.py`, `constraints/__init__.py`, `types.py`
(`ConstraintType.GAP`), `earthquake_catalog.py` (registration), `solver.py` (no field,
post-solve residual table), `data_classes.py` (`gap_h_sigma`, `gap_v_sigma`),
`stacker.py`, `com/EtmStacker.py` (`-gap`, `update_constraint gap`). Tests:
`test_stacker_sources.py::TestStepGroups`. pytest: 80 passed, 5 skipped.

Found on the way: the constrained ETM refit does not reproduce poorly determined stacked
parameters (known-issues).

## Addendum: antenna changes in a gap, and the constrained refit

- **New build check: `etm_builder.antenna_gap_conflicts`.**
  - A station is dropped, with the reason in the build table, when an antenna change and
    a modelled coseismic step are no more than `jump_min_days` epochs apart. That is the
    free fit's own collision threshold, so the free fit would keep only one of them.
  - On the Ecuador pickle it drops col.popa (antenna change 2018 068 in its 2008.67-2021.0
    gap), ecu.qui1 (2023 001, at the end of its gap), col.cali (2012 283), col.buen
    (2012 276, two days after usp000jta1) and per.iqts (2004 340).
  - So popa's (28, -30, -45) mm remainder very likely held its antenna offset, which the
    gap constraint had been pushing into its decays.
  - Those three were the only stations with a gap constraint. It stays for gaps with no
    equipment change.
  - Tests: `test_stacker_sources.py::TestAntennaGapConflicts`.
- **The constrained refit now reproduces the stacked solution.**
  - **Cause:** `DesignMatrix.get_constraints_normal_eq` floors constraint sigmas at 1e-4,
    capping their weight at 1e8. A velocity from daily data carries 1e10-1e11, so the
    constraint weighed 0.0001-0.003 of the data for the velocity and 0.004-0.6 for jumps
    and decays. The refit was close to the station's free fit: igs.riop's velocity
    0.3 mm/yr off, col.popa's 2 mm/yr.
  - **Fix:**
    - New opt-in `LeastSquares.constraint_data_ratio`. With it, `RobustLeastSquares`
      replaces each user constraint's weight with ratio x the data's own weight for that
      parameter, every iteration (`least_squares.data_relative_constraints`).
    - `DesignMatrix.constraint_entries` records each constraint's column, weight and
      value; internal constraints are untouched.
    - `diagnostics._run_constrained_etm` sets the ratio to 1e4
      (`REFIT_CONSTRAINT_RATIO`). Everything else (PlotETM, PrintVelocities, the gridder)
      keeps the sigma weights.
  - **Verified:** igs.riop and col.popa refits match every stacked velocity, offset and
    decay to 0.01 mm. popa's refit North WRMS goes from 3.05 to 4.70 mm, which is the
    stacked velocity's real misfit to popa's data, previously hidden.
  - **Tests:** `test_stacker_sources.py::TestDataRelativeConstraints`; ETM noise and
    cross-covariance tests pass.
  - **Still open:** the header uncertainties are data-only (known-issues).

## Addendum: the plane from the USGS finite-fault model

- **The lookup.** The plane now comes from the event's USGS finite-fault model when ComCat
  has one, with the station fit as fallback (`constraints/finite_fault.py`).
  - It reads the preferred `finite-fault` product from the same detail feed
    `com/UpdateEarthquakes.py` uses, takes the moment-weighted strike and dip from
    `basic_inversion.param`, and picks the catalogue nodal plane with the nearer normal.
  - The catalogue's values stay in use, so the geometry and the beachball are unchanged.
  - Answers are cached per session. A connection failure stops further queries; an HTTP
    error is per event.
  - Switch: `usgs_fault_planes` (default True). `FaultGeometry.plane_source` is 'usgs',
    'fit' or 'default'; the beachball legend reads "fault plane (USGS finite fault)".
- **Ecuador stack.** Five of 19 events have a model, each within 0.1-4.3 deg of a nodal
  plane. us20005j32, us60003sc0 and us7000fxq2 keep their plane; us2000jlfv (fit plane 0)
  and usp000e09h (default plane 0) move to plane 1.
- **Coseismic tie default** is 20 / 40 mm (commit 9fdb945).
- **Tests:** `test_stacker_sources.py::TestFiniteFault` (parsing, angle wrap, dip
  direction, offline and HTTP-error fallbacks, `FaultGeometry` taking the plane), plus a
  live lookup.

## Addendum: staged decay drops, and the timeline shows separability everywhere

- **The flaw.** In the user's run, usp000d8gx (2004.87, M7.2) was dropped with one resolving
  station. col.vivi and col.neva both separate it (0.037, 0.066 against 0.013). But while
  the 1991-1992 decays were still in the design (separability 0.003, nearly flat over
  vivi's record), vivi's own-data sigma for the 2004 decay exceeded 40 mm. All three
  failed in the first pass and were dropped together. Without them vivi determines it to
  12 mm.
- **The fix: `assign_postseismic_roles` now drops in two stages.**
  - Stage one: events fewer than two stations separate, all at once. Nothing else in the
    design changes that verdict.
  - Stage two: own-data determinability, one event at a time (fewest resolving stations,
    then oldest, first), re-evaluating after each.
  - `roles.assign(..., sigmas=None)` tests separability alone. The console note says which
    stage dropped an event, and the undetermined column reads '-' for events dropped at
    stage one.
- **Result.** On the user's session with the dropped decays restored, usp000d8gx keeps
  its decay (vivi and neva resolve it). The other 14 drops are unchanged: 13 at stage one,
  usc000f4ij at stage two.
- **Timeline (`station_event_timeline.py`).**
  - Every pair the s-score admitted (`earthquake_jumps`) is drawn, modelled or not,
    coloured by separability on a log scale split at `postseismic_role_tolerance`:
    oranges below, white to blue above.
  - Circle: the decay is modelled at this station. Square: it is not.
  - Ring: the station resolves the amplitude. A blue dot without a ring is separable but
    not determined by the station's own data, given the rest of its design.

## Addendum: every modelled event gets a column (pre_record_min_magnitude)

- **The M7 rule.** `JumpManager._load_earthquake_jumps` admitted an event before a
  station's first observation only at M >= 7, a literal meant for free fits. In the stack
  that left modelled events without a column at stations the s-score admits, for
  example the 2007 M6.8 events at ecu.coec (separability 0.026) and ecu.ljec (0.078). Their
  decays then went into those stations' velocities.
- **The knob.**
  - New `ModelingParameters.pre_record_min_magnitude`, default 7 (free fits unchanged),
    applied through `jump_manager.admits_earthquake`.
  - The stacker sets it to its own s-score magnitude limit (`earthquake_magnitude_limit`,
    CLI `-s_score`) in `etm_builder.apply_config`, for its ETMs and the constrained refit.
    There is no separate stacker switch, so the two cannot disagree.
  - It is part of the cached-ETM signature, so cached ETMs built under the old rule are
    rebuilt, not reused.
- **Timeline.**
  - Three states: circle = modelled, square = removed (dropped network-wide, or by the
    fit), triangle = never admitted. The ring label states both cutoffs from the config.
  - Pairs outside the window any column needs (after the record ends, before the
    back-limit) are not drawn. With the stacker defaults no triangle remains. In the
    user's session, built under the M7 rule, all 50 triangles were before-the-record
    M < 7 events.
- **Tests:** `TestPreRecordAdmission` (the rule, the window, and that cached ETMs built
  under another limit are rejected).

## Addendum: non-separable decays enter the own-data check with their ties

- **Problem.** A decay the station cannot separate takes its value from the network:
  the stack ties it to its field. The own-data determinability check treated it as a
  free column, so flat decays of events long before the record left the station's other
  decays undetermined. With `pre_record_min_magnitude` = 0 there are more such columns.
- **Fix: `roles.own_data_sigmas`.** Every decay below `postseismic_role_tolerance` gets
  its tie (`postseismic_h_sigma` / `_v_sigma`) as a prior. `roles.own_sigmas(stn, prior)`
  applies the priors to every other parameter and removes each parameter's own prior
  from its own variance (rank-one downdate), so a tied decay keeps the sigma its data
  alone give it and stays out of the grid field.
- **On the user's session with the dropped decays restored:**
  - col.vivi's 2004 320 decay: 5.5 / 5.0 mm (was > 40 mm with the 1991-1992 decays free);
  - us7000fxq2: 13 resolving stations (was 5; the 2023-start Ecuadorian stations);
  - usp000hj05: 5 (was 4);
  - drops unchanged.
- **Tests:** `TestOwnSigmaPriors` (the downdate against an explicit solve; a tied flat
  column sharpens the later decay; the tied column's own sigma is unchanged).
