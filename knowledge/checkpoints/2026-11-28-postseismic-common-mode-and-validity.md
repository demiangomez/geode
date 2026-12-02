# Postseismic common mode, force balance, and spatial model validity

- **Date:** 2026-11-28
- **Branch:** stacker_role_selection (continues 2026-11-27-postseismic-role-selection)

## Summary

Chasing a reported disagreement between station vectors and the postseismic field on the map
turned into a diagnosis with three layers: the postseismic constraint system is purely
relative and cannot fix a network-wide common mode; the far-field force balance in the grid
kernel is the only part of the system that objects to one, which is why the field stops
reproducing its own stations; and an event whose amplitude the network cannot determine is
an artefact of reading the model before it is valid, not of the model being wrong. The fix
is a validity surface -- per grid point, the date from which it is inside the convex hull of
the active stations -- plus referencing cumulative displacement to the model's start date.
A single-parameter Okada model was built, measured, and reverted when the user identified
that it solved a problem the reference epoch solves for free.

## Files / modules affected

All uncommitted on `stacker_role_selection`.

**Validity (new):**
- `geode/etm/stacker/grid_system.py` -- `MODEL_MIN_STATIONS = 3`, `model_start_date()`,
  `GridSystem.validity_surface()` (cached, skips retriangulation when a new station is
  already inside the hull). Also stopped forcing `TkAgg` at import.
- `geode/etm/stacker/diagnostics.py` -- cumulative displacement referenced to
  `model_start_date`; grid masked per epoch by the validity surface; slider floor raised to
  the start date; NaN-safe summation.
- `geode/etm/visualization/station_event_timeline.py` -- validity line and shaded
  pre-validity band on every panel.

**Postseismic resolvability (continues the previous checkpoint):**
- `geode/etm/stacker/constraints/roles.py` -- `resolves()` replaces the SOURCE/BORROW
  vocabulary; `assign()` counts distinct stations per relaxation layer; `anchors()` added;
  degenerate inputs now score 0 rather than 1.
- `geode/etm/stacker/constraints/postseismic.py`, `earthquake_catalog.py`,
  `data_classes.py` -- `postseismic_role_selection` as a switch separate from the cutoff
  value; `postseismic_role_tolerance` defaults to 0.01.

**Plot fixes:**
- `geode/etm/visualization/field_plot/widget_manager.py` -- left-column layout; the field
  selector no longer overlaps the toggles past 19 events.
- `geode/etm/visualization/field_plot/field_visualizer.py` -- `reference_vector` backstop.
- `geode/etm/stacker/stacker.py` -- `promote_sparse_stations()`; sparse free-fit guard now
  also checks that sparse stations exist.
- `com/EtmStacker.py` -- `-plot_timeline`, `-batch`, role-selection flags, `plot_timeline`
  and `promote_sparse` shell commands.

**New:** `geode/tests/test_postseismic_roles.py` (22 tests),
`knowledge/postseismic-control-flow-trace.md`.

## What was established by measurement

All on the user's `ecuador_all.pkl` (52 full stations, 31 events, 20 postseismic fields).

1. **The postseismic constraint system is purely relative.** The leave-one-out interpolation
   weights sum to 1 (median 1.005-1.065 across fields, cross terms ~0), so a spatially
   uniform set of amplitudes satisfies every tie exactly. There is no datum for the
   network-wide mean of an event's amplitude.
2. **The level comes only from stations whose record spans the onset.** Three regimes:
   0 anchors -> collapses to ~0, harmless; >=2 -> real field (Pedernales, 14 anchors, 60 mm
   of spread against a -12 mm mean); exactly 1 -> that station's value is broadcast
   network-wide. `usp0008ssb` (1998.6, M7.2, one anchor `igs.riop`) came out at -20 mm across
   33 stations spanning 700 km with 3.3 mm of spread.
3. **The fit is not what disagrees with the field.** 38 constraint equations on that event
   are satisfied at median 0.24 mm, median 0.1 sigma. The *grid kernel* fails to reproduce
   the stations it was built from.
4. **The cause is the far-field force balance**, not the Okada weights and not conditioning.
   Reproduction error is exactly 0.00 for all 12 fields with N < `_FORCE_BALANCE_MIN_SITES`
   (16) and non-zero for all 8 with N >= 16 -- the gate reproduced exactly. `mu_h` is 1e4 x
   the data term, i.e. effectively a hard constraint, and it is additive to the Okada term so
   zeroing the Okada weights does not disable it. Worst case 36.8 mm on ~20 mm amplitudes.
   The vertical term has no gate at all.
5. **The Okada prior cannot substitute.** Raising `postseismic_sw_okada_h_weight` saturates
   between 1 and 10 (correct behaviour of `(I + w Pok)^-1`, not a bug) at
   `sqrt(1 - ||Pok u||^2)`. For a three-station geometry a uniform field is 95% *inside* the
   Okada column space -- three stations cannot tell a dislocation from a constant -- so the
   prior has almost nothing to remove. Re-solving the whole stack at weight 1 moved
   `usp0008ssb` from -20.0 to -20.8 mm while costing Pedernales 15% of its spatial spread.
6. **Dropping the event is strictly worse than keeping it.** sqrt(vuw) 1.0129 -> 1.0133,
   horizontal velocities moved by median 1.27 and max 9.53 mm/yr, `igs.riop` by 5.29 mm/yr.
   The largest shifts were at stations that never observed the event (`ecu.esec`, first obs
   2023, 9.53 mm/yr): the near-linear tail is in their data too.
7. **Spatial validity is not the temporal one.** At the old scalar validity date (2000.15,
   2nd-earliest first_obs) **0.0%** of the interpolation grid is inside the convex hull of
   active stations. Requiring all hull vertices active gives 2023.00 -- three of the eight
   vertices came online that year. 44% of the grid is never inside the hull at any epoch.

## Architectural decisions

**Validity is a surface, not a date.** `v(x)` is the epoch from which a grid point is inside
the convex hull of the stations active by then; both scalar notions are reductions of it
(whole model = max over the hull; "valid over this country" = max over that polygon). The
field is masked where `v(x) > epoch` instead of refusing to render before a scalar date, so
the model grows rather than being killed by its latest-arriving corner station. Distance to
the nearest station is deliberately **not** a criterion -- the hull is the line between
interpolation and extrapolation, and how good the interpolation is belongs to the uncertainty
field. "Active" means *has started*, not *has data now*: a station that stops keeps its
trajectory parameters and its ties, so coverage only grows and `v(x)` stays a single date.

**Cumulative displacement is referenced to the model start date, not to each event's onset.**
An event predating the model has an amplitude the network cannot determine, which surfaces as
a spatially uniform offset. Referenced from the start date it contributes only what
accumulated afterwards. Not promoted to an ADR yet: the post-validity single-anchor case is
unresolved and may change the framing.

**The single-parameter Okada model was built and reverted.** `d(x) = A*g(x)` with `A`
eliminated through the one anchor did work -- `usp0008ssb` -20.0 -> -2.1 mm, spread 3.3 ->
47.8 mm, obs vpv 264638 -> 264598, worst-station WRMS increment 1.223 -> 1.114. It was
reverted because an unobservable amplitude fixed to a constant is *not* harmful (it is a
common mode, not differential deformation), the reference epoch removes it from the display
without any modelling assumption, and the single-parameter version added one the single
anchor cannot check (uniform slip). Recorded here because the measurements stand and the
approach may be the answer for the post-validity single-anchor case.

**Wells & Coppersmith bound: do not re-implement as a zero-mean prior.** Unbounded, the model
inferred 5.34 m of cumulative afterslip for `usp0008ssb` against a 1.47 m W&C coseismic
average (3.6x) and 4.61 m for `usp000e09h` against 2.37 m (1.9x). But a Gaussian prior at
zero with sigma at the bound pulls toward *zero*, not toward the limit: a 7-sigma violation
collapsed to 0.002 m and an event already inside the bound was shrunk from 0.675 to 0.010 m.
Expressing "at most" needs an active-inequality treatment (solve, then re-solve with `A`
pinned at the bound only where exceeded).

## Tests executed and results

- `geode/tests/test_postseismic_roles.py` -- 22 tests, all passing. Covers
  `decay_separability` (in-record, pre-record, post-record, degenerate inputs, sampling
  density, relaxation monotonicity), `resolves()` including the reserved zero, and
  `assign()`'s per-relaxation distinct-station rule.
- Every measurement above was run against `~/pg_osu/ecuador_all.pkl`, several involving a
  full re-solve of the stacked system (station ETMs untouched).
- `validity_surface` verified: 0.01 s first call, 0.06 ms cached; the cumulative panel grows
  311 -> 806 -> 1638 shown grid points at 2005 / 2015 / 2026.54.
- **Not tested:** no pytest coverage for `validity_surface`, `model_start_date`, the
  reference-epoch change, or the timeline plot. The interactive Tk `plot` path was never
  exercised (no display available) -- only verified by construction.

## Known issues / limitations

- **Two validity notions now coexist.** `constraints/sparse.overall_validity_date` (2
  stations) still windows sparse free fits; `grid_system.model_start_date` (3, the hull
  minimum) drives the panels. Reconcile when the sparse question is settled.
- **The force-balance interaction is diagnosed but unfixed.** See `known-issues.md`.
- **Post-validity single-anchor events are unresolved** -- `usp000d8gx` (2004.87) and
  `usp000e09h` (2005.73) are both after the 2004.11 start with one anchor each.
- **The validity reference only partly removes the pre-validity constant.** `usp0008ssb` is
  1.56 yr before the start date, so with tau = 0.5 only 35% of its log accumulation falls
  before it; 57 mm of its 88 mm worst-station contribution survives.
- 44% of the interpolation grid is now permanently blank: the grid is built with a
  `radius * 4` buffer around the station hull, so it has always extended past it.
- Velocities are not fully protected by a shared constant: the decay gradient is
  `A/(tau+dt)`, which depends on each station's own span, so a common-mode amplitude does not
  produce a pure common mode in velocity.

## Next steps

1. **Define the post-validity single-anchor case** -- the one remaining gap, and the user has
   a proposal.
2. **Fix the force balance** (`knowledge/known-issues.md`): it is a hard constraint at 1e4 x
   the data term, ungated in the vertical, and calibrated on coseismic offsets 10-100x larger
   than the postseismic amplitudes it now damages.
3. **Add tests** for `validity_surface` and `model_start_date` -- hull growth, the
   three-station floor, collinear stations, and the cache key.
4. Fix the two builder bugs in `known-issues.md` (hardcoded `gnss_data.cfg` in
   `build_station_job`, uncreated `./production/`), both of which silently drop stations.
5. The sparse-class question from the previous checkpoint is still unmeasured on settled
   code; `promote_sparse_stations()` now makes it testable on one built session.

---

# Addendum: net-force compensator (same day, later session)

## Summary

The far-field force balance was not wrong, it was unpaid for. The SW-Okada interpolation
is square -- 3N body forces against 3N station displacements -- so the balance's 3 rows
(`sum fx = sum fy = sum fz = 0`) leave it overdetermined by exactly 3, and that is the
entire source of the 77-80% station misfit that caused it to be switched off. Adding one
compensating body force outside the drawn region returns exactly those 3 degrees of
freedom. Both conditions then hold at once. See
[ADR-0009](../decisions/0009-net-force-compensator-for-sw-interpolation.md).

## Measured on `~/pg_osu/ecuador_all.pkl` (32 fields)

|                     | edge amplitude | station misfit med/worst | far-field slope |
|---------------------|---------------|--------------------------|-----------------|
| untied              | 100%          | 0% / 0%                  | -0.009          |
| boundary tie 0.25   | 78%           | 15% / 35%                | -0.028          |
| boundary tie 1.0    | 47%           | 35% / 83%                | -0.105          |
| force balance alone | 24%           | 77% / 125%               | -0.123          |
| **compensator**     | **61%**       | **0% / 0%**              | **-0.27**       |

Worst absolute station misfit across every field: 3.6e-09 mm. `|sum f|` 1e-16.

## Files / modules affected

- `geode/etm/stacker/constraints/sw_okada.py` -- `_forward`, `_spline_tension_parameter`,
  `_local_reg`, compensator in `_compute_grid_prediction_kernels`, `COMPENSATOR_DISTANCE`
- `geode/etm/stacker/constraints/fault_geometry.py` -- `local_reg` override on
  `_compute_sw_okada_system`
- `geode/etm/stacker/data_classes.py` -- `seismic_net_force_compensator`
- `geode/etm/stacker/stacker.py` -- `update_net_force_compensator`
- `geode/etm/stacker/earthquake_catalog.py`, `com/EtmStacker.py` -- wiring, `-no_compensator`,
  `compensator` shell command

## Built and removed in the same session

A zero-amplitude tie on each event's s-score boundary. It works, and it was the first thing
measured to confirm the mask-edge step was real, but it is a penalty on a square system, so
it buys edge reduction by spending station fidelity. The compensator beats it on both axes
and is free, so the tie was removed as strictly dominated. Two traps found while building
it are in `known-issues.md` (pseudo-sites make a weight inert; added sources collapse the
SW regularization offset).

## Tests executed and results

- `geode/tests/test_postseismic_roles.py` -- 22 passed
- End-to-end on the pickle: kernel shape contract holds on 32/32 fields, no NaN, 32/32
  build through `create_field`, solution byte-identical across compensator settings
  (it lives only in the interpolation path)
- `_forward` verified bit-identical to `_compute_sw_okada_system`'s design matrix on every
  field, so the padded Okada annihilator composes correctly

## Known issues / limitations

- **The constraint path is unchanged.** `_compute_interpolation_coefficients` still spends
  3 degrees of freedom it does not buy back, still gated at `N >= 16` and on
  `has_spatial_information`. Same counting argument, same fix should apply, but it moves
  the solution rather than only the rendered field.
- `has_spatial_information` is now used ONLY in that constraint path. The interpolation
  path it was named for passes `force_balance=False` unconditionally.
- The compensator's own distant field puts a weak gradient on a constant field that the
  data does not support -- `usp0008ssb` magnitude CV 0.055 -> 0.245, direction spread
  1.1deg -> 4.4deg. Small and bounded, unlike the `ln(r)` growth it replaces, and the
  stations are still hit exactly.

## Next steps

1. Apply the same compensator to `_compute_interpolation_coefficients` and measure what it
   does to the solution -- velocities, WRMS increments, constraint residuals.
2. If that works, `_FORCE_BALANCE_MIN_SITES` and `has_spatial_information` can both go.

## Addendum 2: the constraint path, converted and measured

The compensator now applies in `_compute_interpolation_coefficients` too. It **pays for the
conditions already being applied and adds none** -- `_FORCE_BALANCE_MIN_SITES` and
`has_spatial_information` are untouched.

Measured by re-solving the whole stack both ways:

| | OFF | ON |
|---|---|---|
| sqrt(variance of unit weight) | 1.0121 | 1.0120 |
| postseismic WRMS (sigma 3/9 mm) median | 4.70 mm | **4.23 mm (-10.1%)** |
| postseismic ties worse / better, of 20 | - | **0 / 14** |
| coseismic WRMS (sigma 1 m) median | 13.51 mm | 13.06 mm |
| coseismic ties, in units of sigma | 0.0135 | 0.0131 |
| velocity change, horizontal median / max | - | 0.106 / 1.901 mm/yr |
| velocity change, vertical median / max | - | 0.461 / 1.474 mm/yr |

Every postseismic tie -- the ones that actually drive the solve -- is better or unchanged.
The coseismic ties move both ways, including usc000f4ij +42% and us10005i9n +49%, but at
sigma = 1 m their residuals are ~0.013 sigma either way, so they are diagnostics rather
than anything the solution can feel.

Amplitudes are the check that is not circular, and the shipped change leaves the
unobservable ones alone: common-mode events (anchors < 2) come out at a median 1.001
[0.997, 1.019] of their untied amplitude. Where it does move amplitudes is the
well-observed N >= 16 fields whose balance was on and unpaid, and it moves them UP --
us7000jl3s 2.11 -> 3.88 mm (1.84x), us7000fxq2 4.01 -> 5.06 (1.26x) -- with their ties
better satisfied at the same time (-11.8% and -13.0% WRMS). The unpaid condition had been
suppressing them.

### Found on the way: the vertical balance is a zero-tie at small N

`force_balance_v` has no N gate (only `force_balance_h` does). On a small station cluster,
`sum fz = 0` leaves the vertical a tight dipole that is ~0 at any target outside it, so the
leave-one-out weights collapse -- `sum w_U` measured at **0.0002** (usc000f4ij), 0.0001
(us60003sc0, us7000fxq2), **-0.098** (usp000jta1), against ~1 for an interpolation. That
tie was not saying "the target agrees with its neighbours", it was saying "the target's
vertical offset is zero". Paying for the balance restores real weights (0.33-0.88), and
that is where the 0.46 mm/yr vertical velocity change comes from. Recorded in
`known-issues.md`.

### Rejected after measuring

- **Keeping the legacy gates** (shipped briefly, then reversed). Rejected on AMPLITUDE BIAS, which
  is the measurement that applies -- constraint WRMS is circular here, since changing a tie
  changes its own residual by definition, and for a field one station observed there is
  nothing independent to compare against. Median postseismic amplitude relative to no
  compensator, for common-mode events (anchors < 2): **1.001** [0.997, 1.019] gated,
  **0.591** [0.416, 0.804] with the gates removed -- usp0008ssb 23.95 -> 10.00 mm. The
  variance of unit weight is 1.0121 either way, so that 40% shrinkage is not information;
  it is a bounded-field condition pulling an unobservable quantity toward zero. It
  propagates: horizontal velocities move 0.633 mm/yr median ungated against 0.106 gated.

  **This reasoning was then overturned, correctly.** Indifference of the fit statistic is
  not symmetry between the hypotheses: a postseismic field that crosses the network
  without decaying is not a physically possible elastic field, and one that decays is. The
  velocity that moves with it is a decomposition convention between decay and linear rate,
  not a measurement being damaged. The gates are OFF by default; `seismic_force_balance_gated`
  restores them. Sweeping COMPENSATOR_DISTANCE over 1.2-3.0 R puts the common-mode
  amplitude ratio at 0.59-0.67 throughout, so the ~40% shrinkage is a consequence of
  requiring decay rather than of where the compensator was put -- though a single event's
  ratio (0.36-0.91) carries more placement sensitivity than the network median does.
- **Gating the vertical by N as well.** Clean (-9.7% on the 7 fields it touches, everything
  else byte-identical) but it leaves the zero-tie above in place, which is a defect rather
  than a conservative choice.

## Next steps (revised)

1. Visual check of the cumulative postseismic panel that started all of this -- the mask-edge
   step should be much reduced now that the fields decay.
2. Goal 3 (the sparse class) is still unmeasured on settled code.
3. `force_balance_v`'s missing N gate is paid for but not decided: whether the condition
   belongs at all at N = 3 is a separate question from whether it is affordable.

## Addendum 3: the vertical

Asked after the fact: what does the compensator do to the vertical interpolation, which
uses a different Green's function (Wessel & Bercovici spline in tension) from the
horizontal (SW elastic).

**It rides on the same argument and the same row.** With tension the spline Green's
function is `K_0(u) + log(u)`, which grows like `log(r)` exactly as `get_qpw`'s
`(3-nu)log(r)` does. So `sum fz = 0` is necessary AND sufficient to kill the growth. Only
the zero-tension case is `r^2 log r`, which would also have needed the first-moment
conditions `sum f_i x_i = sum f_i y_i = 0` that the code does not impose. It does not have
to. `|sum fz|` is met to 1e-14 or better on all 20 postseismic fields.

| far-field slope (ring outside the mask, to 5R) | before | after |
|---|---|---|
| horizontal | +0.071 | **-0.609** |
| vertical | +0.109 | **-0.696** |

Negative on 20 of 20 fields in both components, where before both were positive -- the
fields were growing outward.

**A measurement error of mine, corrected here.** Every beta figure quoted earlier in this
checkpoint and in ADR-0009 was fitted INSIDE the mask, which sits within the field's own
rise to its maximum, so the slope there measures that rise rather than the asymptotic
decay. In-mask the same fields read -0.009 -> -0.27 horizontal and +0.109 -> +0.064
vertical, which made the vertical look unfixed when it is not. The in-mask numbers are
still valid as before/after comparisons on a fixed region; they are not far-field decay.

**What actually changed for the vertical in the constraint path.** The degenerate vertical
zero-ties are gone: `sum w_U` was 0.0002 (usc000f4ij), 0.016 (us7000kp2i), -0.055
(usp000fmtk), 0.138 (us100062hg), 0.180 (us7000pv06), 0.273 (us10005i9n) -- a tie asserting
"the target's vertical offset is zero" -- and is now 0.58-0.88 on those, median across all
fields 0.929 -> 0.950. Vertical velocities move 0.43 mm/yr median, 1.70 max. Vertical
reproduction in the interpolation path stays exact (0.00 mm).

**Still broken, and not by this.** `N_other == 1` keeps `sum w_U` at exactly 0: the spline
self-term is zero, so a single source gives `av = [[0]]` and `lstsq` returns a zero
coefficient. Horizontal weights in that case are 1.5-2.7. Both pathologies predate the
force balance. Applying the compensator there removes them (weights 0.07-0.59, vertical
non-zero) but the answer is then set by the compensator's placement rather than by data,
and the data rejects it -- three postseismic ties roughly double. Left gated at
`N_other >= 2` and recorded in known-issues.md.
