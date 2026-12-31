# Reassessing the SW-Okada dislocation weights after the compensator

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

A study, no production code changed. With the net-force compensator in place (ADR-0009), the
existing Okada penalty is still a small lever: a modest gain on postseismic, a small loss on
coseismic. The penalty only denoises the station values towards an Okada shape, and between
and away from stations the field is still pure SW. Three other things matter far more for
the reliability of the interpolation and the constraints:

- the sources include stations whose own data cannot determine the parameter, a gap at the
  coseismic onset being the typical case;
- the dislocation model, used as the long-wavelength *mean* of the interpolant rather than
  as a penalty, is a large improvement for coseismic fields of large events;
- `determine_plane` picks the wrong nodal plane for Pedernales.

## How the study measured reliability

Leave-one-out prediction, on the Ecuador pickle (`~/pg_osu/ecuador_all.pkl`; the stale
pickle is used only as a fixed input). Each constraining station is predicted from the
other constraining stations, which is what a constraint does for a station that missed an
onset. The prediction is compared with that station's *own-data* estimate, from its own
normal equations and independent of the stacking. Sources within 5 km of the target are
excluded, because the stacker links those directly. Scores: rms error [mm], and skill = 1 -
sum(err^2)/sum(obs^2), the fraction of the held-out signal predicted (0 = no better than
predicting zero).

The offline operator reproduces the stacker's cached leave-one-out coefficients to 3e-12
over 351 targets, and its Okada responses match `FaultGeometry` to 2e-16. Scripts and
reproduction notes are in [studies/2026-11-29-okada/](../studies/2026-11-29-okada/README.md).

Limitation: own-data estimates contain whatever the station's basis absorbed, tectonic or
not (bra.amta's Pedernales vertical "decay" is -36 +/- 3.7 mm at 1222 km). A physically
sensible predictor is scored against that.

## Findings

### 1. Sources whose own data cannot determine the parameter

Among constraining station-entries, the own-data sigma is infinite (singular own system)
for **10 of 58 coseismic** and **11 of 121 postseismic**. Coseismic: every station with a
jump is a source, so a gap at the onset makes one: ecu.qui1, col.popa and col.cali for
Pedernales, with own "offsets" of 1-6 m. Postseismic: role selection scores each decay on
its own and misses several decays being collinear in one short record (ecu.erec,
per.am04).

An exact interpolant passes through every source. Predicting from own-data values with
these included, the postseismic leave-one-out rms is **415 mm** for the current operator,
against 6.8 mm for predicting zero. An uncertainty-weighted, damped version of the same SW
operator stays at 6.7 mm. In the stacker these stations' values are parameters fixed
jointly by the ties, not raw garbage, but they are then set by the very ties they feed.

### 2. The existing Okada penalty

Reliable sources only (own sigma < 10 mm horizontal / 20 mm vertical for coseismic; < 25 /
50 mm for postseismic, where the stations that carry the signal sit at 11-15 mm):

| rms error [mm] | coseismic h | coseismic u | postseismic h | postseismic u |
|---|---|---|---|---|
| predict zero | 11.2 | 4.8 | 14.2 | 16.5 |
| current (weights 0) | 8.2 | 5.1 | 13.8 | 27.2 |
| penalty h = v = 1 | 8.6 | 5.1 | **12.8** | 19.5 |

Lowering the faults that breach the surface (finding 4) changes these by < 0.1 mm. The
penalty helps postseismic a little and costs coseismic a little; no weight sweep (0.1-10,
horizontal and vertical separately) changed that picture.

### 3. The dislocation model as the interpolant's mean

Fit strike- and dip-slip on a 10 x 5 patch grid over the event's plane, to all three
components jointly, each weighted by 1/(own sigma^2 + 1 mm^2), with Laplacian smoothing.
Interpolate the residual with the existing SW operator, compensator included, and add the
two. The fit at the stations stays exact; gaps and the far field fall back to the
dislocation model.

Coseismic, per event (rms error of the held-out offsets, horizontal):

| event | held-out rms | current | dislocation, stacker's plane | dislocation, other plane |
|---|---|---|---|---|
| us20005j32 (Pedernales, M7.8) | 23.8 | 16.7 | 6.9 | **3.7** |
| us2000jlfv (M7.5, 145 km) | 4.5 | 3.9 | 2.7 | **1.8** |
| us7000jl3s (M6.8, 68 km) | 4.7 | 4.3 | 5.3 | 4.6 |
| us7000kp2i (M6.1, 10 km) | 5.7 | **4.8** | 9.6 | 7.1 |
| usp000hj05 (M7.1, 207 km) | 1.4 | 1.5 | 1.3 | **0.9** |

Physical check: fitted only to 10 stations 170-600 km from Pedernales, with no moment or
mechanism imposed, the slip model on the interface recovers **Mw 7.81** (catalogue 7.8) and
mean rake 108 deg (catalogue 113), and puts 0.72 m of horizontal motion in the near field,
the right order for what coastal stations recorded. The current field's largest value
anywhere is 58 mm: it cannot exceed its stations. us2000jlfv: Mw 7.48-7.50 against 7.5.
us7000jl3s overestimates (Mw 7.2-7.3 against 6.8), where a soft moment prior from the
catalogue would help. See `studies/2026-11-29-okada/field_us20005j32_coseismic_p1.png`.

Small events lose. At M6.1 the rupture is a point at network scale and catalogue location
errors dominate. With a rule of M >= 7 for the dislocation mean (devised after seeing these
five events, so not independently validated) the coseismic horizontal rms is 3.6 mm
against 8.2 (-56%), vertical 5.0 against 5.1.

Postseismic: the coseismic-plane dislocation model predicts the decays badly, sometimes
absurdly (us7000pv06: 98 mm error on a 4.9 mm signal), except for Pedernales, the one
shallow large event with real postseismic signal: 12.9 mm against 25.0 (fault twice the
rupture size). Most other postseismic events are deep (120-210 km) or small, and their
station decays are not fault-generated signal. Vertical postseismic is noise-dominated:
nothing beats predicting zero except the damped operator, which ties it.

Automatic per-event selection between operators by an inner leave-one-out was tried. It
gains on postseismic horizontal (13.8 -> 11.4 mm), but it is unstable with the floor on the
weights, and coseismic events have too few reliable stations (<= 6) for it to run at all.
Not recommended.

### 4. Nodal plane selection

`determine_plane` picks plane 0 (183/75, steep) for Pedernales, where the interface is
plane 1 (26/16); leave-one-out prediction picks plane 1 (nested, 8 of 12 folds), and also
picks the other plane for us2000jlfv and us7000jl3s. Two causes:

- it fits each plane to the stations' own jump estimates, **unweighted**, and picks the
  lower horizontal misfit, so for Pedernales the undetermined gap stations (metre-level
  values) drive the choice;
- its Okada responses use the event depth with the patch's up-dip offset and ignore the
  per-patch depths `_build_patch_grid` computes, so a steep plane can reach above the
  ground: Pedernales' plane 0 top is at -3.1 km, usp000d8gx's at -0.2 km. Okada 1985 is not
  valid there, and it gives the steep plane extra flexibility.

`determine_plane` calls `_compute_sw_okada_system` with its default weights (10 / 5), so
the plane choice uses the Okada penalty even though every constraint has it at 0. Consumers
today: the Okada penalty (off) and the beachball highlight added on 2026-11-28, which
therefore highlights the steep plane for Pedernales.

### 5. Constraint sigmas against actual prediction error

The postseismic tie is 3 mm; the leave-one-out error for events with signal is 13-25 mm
(Pedernales). The coseismic tie is 1 m, which is inert, while the dislocation mean predicts
large-event offsets to 2-4 mm. For Pedernales postseismic, 38 of 49 stations take their
amplitude from the field, most started in 2023. Two near-field ones (ecu.esec at 66 km,
ecu.ecec at 90 km) are handed -20 mm by the current operator and -100 to -380 mm by the
dislocation model, depending on plane and size. Neither is verifiable, and both are tied
at 3 mm.

## Recommendations, in order of value

1. **Do not use undetermined parameters as interpolation sources.** Coseismic: a station
   whose own data cannot determine its offset (gap at the onset) becomes a target only,
   the coseismic counterpart of postseismic role selection. Postseismic: add a
   joint-determinability check (singular own system) to role selection.
2. **Dislocation mean for coseismic fields and constraints of large events (M >= 7)**,
   with the depth fix, sigma-weighted smoothed slip, and optionally soft moment and rake
   priors from the catalogue. It is linear in the source values, so it fits the existing
   coefficient framework: the coefficients become `G_t K + S_t (I - G K)`, with K the
   regularised slip estimator and S_t the SW leave-one-out row. This is what makes a gap
   station's coseismic offset predictable.
3. **Fix plane selection:** sigma-weighted, determined stations only, Okada depths fixed;
   or choose by leave-one-out prediction skill of the dislocation model.
4. **Constraint sigma from the predictor's own error** (predictive variance, or at least
   the per-constraint leave-one-out rms) instead of one global value. This is the same
   question as the field uncertainties, now being worked on.
5. **The existing penalty:** postseismic h = v = 1 is a small, real gain; coseismic stays at
   0. Low priority next to 1-4.

## Files / modules affected

None in production. Added `knowledge/studies/2026-11-29-okada/` (scripts, figure, README).

## Architectural decisions

None taken. Recommendations 1-3 would each deserve an ADR if adopted.

## Tests executed and results

The experiments above. Validation: offline operator against the stacker's cached
coefficients, 3e-12 over 351 targets; Okada responses against `FaultGeometry`, 2e-16.

## Known issues / limitations

- One network, one relaxation, five coseismic events with usable signal. The M >= 7 rule
  was not independently validated.
- The held-out "truth" is each station's own-data estimate, which carries non-tectonic
  signal where the basis absorbed it.
- Also found while reading `grid_system.predict_seismic_deformation`: the seismic field
  covariance mixes spaces (body-force covariance pushed through observation-to-grid
  kernels). Being fixed in the field-uncertainty work, not recorded separately.

## Next steps

Decide which of recommendations 1-4 to implement. 1 and 3 are bug-level and cheap; 2 is
the substantive one.
