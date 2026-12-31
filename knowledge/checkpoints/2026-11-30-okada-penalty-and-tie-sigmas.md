# Okada penalty and per-field tie sigmas, measured on the version-4 stack

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

Two studies on the version-4 Ecuador session (`~/pg_osu/ecuador_v4.pkl`). No production code
changed.
1. **The SW-Okada penalty**, swept over weights 0.01-10, with and without restricting slip
   to the catalogue rake.
2. **Each co- and postseismic field's tie sigma set from its leave-one-out prediction
   error.**

Neither improves the stack. The Okada weights stay at 0, and the tie sigmas stay at the
configured 3 / 9 mm (postseismic) and 20 / 40 mm (coseismic). This closes recommendations 4
and 5 of [2026-11-29-okada-reassessment](2026-11-29-okada-reassessment.md), and corrects
that checkpoint's reading of the postseismic prediction error.

## Files / modules affected

- No production code.
- Added [studies/2026-11-30-okada-penalty-and-sigmas/](../studies/2026-11-30-okada-penalty-and-sigmas/README.md):
  scripts, logs, figure.
- Knowledge base:
  - `STATUS.md`: the open item on constraint sigmas.
  - `known-issues.md`: the s-score version 4 entry for usp000fsnz around igs.riop.

## Architectural decisions

None. Both results keep existing defaults:
- `EtmStackerConfig` Okada weights at 0;
- `postseismic_h_sigma` / `_v_sigma` at 3 / 9 mm;
- `coseismic_h_sigma` / `_v_sigma` at 20 / 40 mm.

## How the studies measured

- **Tie prediction (leave-one-out).**
  - Each source station's own-data estimate (from its own normal equations) is predicted
    from the field's other sources.
  - The operator is the stacker's tie operator, `SWOkada._compute_interpolation_coefficients`
    (zero anchors, twin rule).
  - Constraints covered: 15 with at least 4 sources for the penalty, and those with at least
    3 for the sigmas.
- **Smoothing.** The drawn field (`_compute_grid_prediction_kernels`) at its own sources minus
  their values, as a fraction of the signal.
- **Joint solution.**
  - Full re-solves, compared with a re-solve at the configured settings. That re-solve
    reproduces the stored session: sqrt(VUW) 1.01223, 39 cumulative postseismic steps over
    10 mm between neighbouring grid nodes, 11 stations more than 5 mm from the cumulative
    field.
  - Compared: sqrt(VUW), every velocity and co/postseismic parameter, those steps, and those
    stations.
  - **The station count is mostly extrapolation, not field-station disagreement.** It
    compares a station's own amplitudes with the fields', summed as displacement since the
    validity date (2005.7).
    - For a station that borrows decays of events before its record, most of that
      displacement falls before its first epoch.
    - Within the record, the two agree to 0.1-0.6 mm on the configured solve (the
      postseismic sum constraint).
    - ecu.laec, for example (record 2023.0-2025.6), is 20.3 mm off at the epoch and 0.6 mm
      within its record.
    - Those stations are not sources, so the difference changes no field.
    - `temporal_mismatch.py` in the study folder splits it by cause.
- **Rake restriction** (scratch monkeypatch, `rake.py`).
  - Each patch's strike- and dip-slip columns become cos(rake) * strike-slip + sin(rake) *
    dip-slip, with the rake of the selected plane.
  - The postseismic field uses the same rake.
  - It halves the subspace the penalty projects out.

## Findings

### 1. The Okada penalty

**Coseismic:**
- **Tie prediction only gets worse with weight:** horizontal rms 7.75 mm at 0 and 8.5 mm at
  1. Pedernales (us20005j32) goes 16.9 -> 18.7 mm.
- **The joint solution does not move at weight 0.1:**
  - largest parameter change 0.03 mm, velocities 0.00 mm/yr;
  - at 20 mm, the coseismic ties set nothing the data do not already determine;
  - only the drawn field changes (Pedernales by up to 13.7 mm).

**Postseismic:**

| | weight 0 | rake, 0.1 | any rake, 1 | rake, 1 |
|---|---|---|---|---|
| Tie error, horizontal rms [mm] | 14.35 | 14.20 | 14.08 | 13.86 |
| Drawn field off its sources (fraction of signal) | 0 | 0.36 | 0.51 | 0.51 |
| Velocity change, median / max [mm/yr] | -- | 0.32 / 0.52 | 0.23 / 0.78 | 0.47 / 0.69 |
| Decay change, median / max [mm] | -- | 0.6 / 5.6 | 0.7 / 4.0 | 0.8 / 10.8 |
| Cumulative steps over 10 mm | 39 | 12 | 14 | 9 |
| Stations more than 5 mm from the cumulative field | 11 | 29 | 34 | 35 |
| sqrt(VUW) | 1.01223 | 1.01227 | 1.01229 | 1.01232 |

- **The gain in tie prediction (at most 4%) is damping toward zero.** Pedernales, the event
  with the largest signal, does not gain: 24.8 mm at weight 0, 24.8 at any-rake 1, 24.6 at
  rake 1.
- **Fewer steps, fields off their stations.** The cumulative field gets smoother, mostly by
  flattening usp000fsnz's bump around igs.riop. But the fields stop passing through their
  stations.
- **The largest decay changes are usp0008ssb's (1998, two sources):** ecu.abec, cxec, prec
  and tnec, up to 10.8 mm.
- **No weight is low enough to avoid oversmoothing.** At 0.01 the drawn field already sits
  0.19-0.27 of the signal off its sources, for under 0.5% gain in tie prediction.
- **The rake restriction gives the same picture,** stronger per unit weight: rake at 0.1
  moves the solution about as much as any rake at 1.
  - At matched smoothing (0.51) it is marginally better for postseismic (13.86 against
    14.08 mm).
  - It is marginally worse for coseismic (8.61 against 8.49 mm at weight 1).
- `okada_penalty_tradeoff.png` plots tie error and smoothing against weight for both
  variants.

### 2. Tie sigmas from prediction error

A target's leave-one-out error has three parts:
- the field's model error at the target;
- the target's own-data noise;
- the other sources' noise carried through the operator.

The tie sigma should carry only the model error, since the data noise is already in the
normal equations. `sigma_budget.py` estimates it per field by maximum likelihood, with the
noise budget from the own-data covariances and E and N pooled.

**Postseismic horizontal.**
- The raw errors (13-25 mm, the figure behind "the postseismic 3 mm against 13-25 mm of
  error" in `STATUS.md` and finding 5 of 2026-11-29) are mostly the stations' own noise.
- With that noise removed, the model error is, in mm:
  - us20005j32 (Pedernales) 17.9 and us10005i9n 15.9;
  - us7000jl3s 9.3, usp000fsnz 8.7 and us100062hg 8.2;
  - us7000kp2i 6.9, us7000fxq2 6.5, us2000jlfv 5.2 and us60003sc0 3.9;
  - usp000jta1 3.0, usp000hj05 1.8, us7000pv06 1.5 and usc000f4ij 1.0.
- Four fields have fewer than 3 sources and no estimate.

**Postseismic vertical.**
- Noise dominates. The model error is resolved only for us7000jl3s (22.6 mm) and
  us7000kp2i (14.7 mm).
- For several events the error is smaller than its noise budget (Pedernales: 20 against
  42 mm).
- The formal own-data sigmas are therefore inflated, or the noise is spatially correlated.
  Either way the estimates there are lower bounds.

**Coseismic.** Horizontal 0.7-16.8 mm (Pedernales 16.8, us7000fxq2 12.2) and vertical 0-12 mm,
all below 20 / 40 mm.

Re-solves (`solve_sigma.py`). A field without an estimate keeps its sigma.

| | Configured | Postseismic per field | Coseismic per field |
|---|---|---|---|
| Rule | 3 / 9 and 20 / 40 mm | h = max(s, 1 mm), v = max(s, 9 mm) | h = max(s, 1 mm), v = max(s, 3 mm) |
| sqrt(VUW) | 1.01223 | 1.01229 | 1.01256 |
| Cumulative steps over 10 mm | 39 (max 18.6) | 147 (max 28.5) | 40 (max 17.6) |
| Stations more than 5 mm from the cumulative field | 11 | 16 | 11 |
| Velocity change, median / max [mm/yr] | -- | 0.50 / 4.6 | 0.11 / 0.23 |
| Decay change, median / max [mm] | -- | 0.9 / 23.6 | 0.1 / 3.2 |
| Coseismic change, median / max [mm] | -- | 0.2 / 10.8 | 0.2 / 4.3 (vertical 13.0) |

A loosen-only variant (h = max(s, 3 mm)) gives the same postseismic picture: 146 steps,
sqrt(VUW) 1.01224. The loosening does the damage, not the fields tightened below 3 mm.

**Where the postseismic per-field sigmas do the damage:**
- **Pedernales's weighted field breaks up:** 0 -> 98 steps over 10 mm.
  - Its sources carry about 12 mm of own-data noise.
  - Its determining sources sit 2.7 mm rms from their tie predictions at 3 mm, and 11.4 mm
    at 17.9 mm.
  - The drawn field passes through them exactly.
- **usp000fsnz's bump around igs.riop worsens:** 17 -> 24 weighted steps over 10 mm, max
  19.1 -> 22.9 mm.
- **col.abpd, col.abcc, col.gara and col.vivi gain 3.5-4.6 mm/yr of horizontal velocity,
  mostly East.**
  - It is traded against their usp000d8gx and us7000kp2i decays (8-16 mm) once kp2i's tie
    loosens.
  - The fit does not change.
- **Stations that borrow Pedernales's and usp000fsnz's decays move off the fields before
  their records:** ecu.foec 8.7 -> 39.2 mm, ecu.dpec 7.9 -> 35.5 and ecu.tpec 4.0 -> 25.9 at
  the epoch, but 1.7, 1.0 and 0.8 mm within their records. This is the extrapolation the
  station count measures; it changes no field.
- **Formal decay sigmas grow** by a median 1.25 times, at most 5.

**Coseismic per field.**
- Quito's usp000hj05 and us10005i9n offsets move up to 4.3 mm, and verticals up to 13 mm.
- The fit is worse.
- The fields and velocities are unchanged.

### Why both fail

**The configured tie sigma acts as the fields' smoothing prior, not as their model error.**
The drawn field interpolates its sources' joint estimates exactly. So the tie sigma is what
shrinks those estimates' own-data noise, and what holds the decay/velocity trades at
stations that cannot separate them. That fits how `postseismic_h_sigma` was calibrated: tie
residual over sigma crosses 1 between 3 and 4 mm (the `EtmStackerConfig` comment).

**The Okada penalty smooths toward the dislocation's shape instead.** It takes the fields
off their stations before it removes the bumps.

## Tests executed and results

- No production code changed, so no pytest run.
- The configured re-solve reproduces the stored session (sqrt(VUW) 1.01223, 39 steps, 11
  stations).
- Scripts and their outputs are in the study folder.

## Known issues / limitations

- **One network, one relaxation (0.5 yr).** A model-error estimate from 3-5 sources is
  uncertain by roughly a quarter or more.
- **The held-out truth carries non-tectonic signal.** It is each station's own-data
  estimate, which holds whatever its basis absorbed (as in 2026-11-29).
- **The vertical model errors are lower bounds** (inflated or correlated own-data noise).
- **The rake restriction is a scratch monkeypatch,** not a configurable option.
- **Not tested: a source-noise term in the interpolation.** A drawn field that lets each
  source depart by its own posterior sigma (a nugget) would be needed before model-error
  tie sigmas could work.
- **Neither study fixes usp000fsnz's bump around igs.riop.** The penalty flattens it by
  taking the field off its stations; per-field sigmas make it worse (`known-issues.md`).

## Next steps

- **Keep the Okada weights at 0 and the configured sigmas.** Nothing else here is ready to
  act on.
- **usp000fsnz's bump around igs.riop:** more sources is the lever left.
- **If smoothing of noisy sources is pursued,** add a source-noise term to the SW
  interpolation, weighted by each source's posterior sigma. Measure it with
  `loo_penalty.py`'s smoothing metric and `solve_sigma.py`'s comparisons before changing
  any default.
