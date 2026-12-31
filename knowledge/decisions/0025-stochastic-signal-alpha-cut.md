# ADR-0025: The GLS stochastic signal is the periodic terms plus the power laws with α ≥ 1

- **Status:** accepted
- **Date:** 2026-10-20 (recorded 2026-12-02)
- **Branch (if not master):** — (landed in `681a220`, 2026-10-22)

## Context

`NoiseCovarianceGLS` (ADR-0024) draws a "stochastic signal" on the ETM plot and removes it from the
residuals, like `LeastSquaresCollocation`.
- The signal is a collocation prediction `C_s(grid, t) C⁻¹ v` from some part of the fitted
  covariance.
- That covariance has three kinds of part: white noise, power laws with α 0.5–1.5, and the detected
  periodic terms.
- Which parts count as "signal" decides what the curve and the residuals look like. It does not
  decide the parameters or their σ.

Three definitions were tried first:

1. **The whole colored part.** Before the white floor, the fit could leave no white noise
   (`saja_u`, white = 0). The prediction then interpolates the data exactly: the residuals are zero,
   and after a JSON reload the N/E/U correlations are NaN.
2. **Periodic terms plus every power law with α > 0.5** (the first version adopted). The SAJA U
   curve came out noisy:

   | SAJA | power laws in the signal | signal variance at periods < 30 d |
   |---|---|---|
   | N | α 1.25 (0.87 mm²), 1.5 (1.02 mm²) | 1.5% |
   | E | α 1.25 (2.60 mm²), 1.5 (0.38 mm²) | 1.3% |
   | U | α 0.75 (26.8 mm², 74% of U's noise) | 39% |

   At α 0.75, 55% of the variance is at periods under 30 days, so the "signal" follows the day-to-day
   scatter.
3. **Periodic terms only.** All curves are smooth, but N and E lose their slow wander (N signal rms
   1.02 → 0.67 mm). The user chose this briefly, then reverted to α ≥ 1.

## Decision

The signal is the detected periodic terms plus the power laws with α ≥ `signal_alpha_min` = 1.0.
- The setting is `NoiseCovarianceSettings.signal_alpha_min`; config `noise_signal_alpha_min` was
  added 2026-11-16.
- The flatter power laws (α 0.5, 0.75) and the white noise stay in the residuals.

## Rationale

- Flicker and steeper is the slow wander, so for the SAJA cases above:
  - N and E keep exactly the signal they had under definition 2 (rms 1.02 / 1.46 mm);
  - U becomes the ~600-day periodic term (rms 2.16 mm), with nothing under 30 days.
- The exact-interpolation failure of definition 1 cannot return: the white floor keeps at least
  0.25 mm² outside the signal.
- The cut is not perfect: flicker still has about 30% of its variance under 30 days. A station with
  strong flicker shows some short-period wiggle, about half of what α 0.75 gives.

## Consequences

- The split changes only the display (the curve, the residuals) and what `-rm stoch_s` removes.
  - The GLS parameters and σ always use the full covariance.
  - The SAJA velocities did not change when the definition changed.
- On 2026-11-16, `stochastic_noise` was added as the complement: a collocation prediction of the power
  laws below the cut, excluding white noise
  ([checkpoints/2026-11-16-stochastic-signal-noise-split.md](../checkpoints/2026-11-16-stochastic-signal-noise-split.md)).
- `AdjustmentResults.spectral_index_stochastic_noise` is computed from the signal (known-issues, "Doc/code
  drift"). It is not computed at all while the periodogram is off.

## Alternatives considered

- **The whole colored part:** rejected; it interpolates the data exactly when white noise is small.
- **α > 0.5:** rejected; at stations whose colored noise is mostly α 0.75, the signal is noise.
- **Periodic terms only:** rejected; it drops the slow wander that steep power laws describe at N and E.
