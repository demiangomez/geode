# ADR-0024: The noise-model GLS is a separate strategy with its own step-1 fit and a single GLS

- **Status:** accepted
- **Date:** 2026-10-19 (recorded 2026-12-02)
- **Branch (if not master):** — (landed in `681a220`, 2026-10-22)

## Context

pgamit's noise project handed GeoDE a new method for the ETM's colored noise
(`~/Dropbox/OSU/Projects/Noise/pgamit/docs/geode_handoff/GeoDE_noise_method_spec.md`; the MATLAB
reference is now in the repo, ADR-0023). Its steps:

1. a weighted fit of the ETM;
2. the empirical covariance of the residuals;
3. a non-negative fit of power laws (α 0.5–1.5) plus white noise, with kernels projected through
   what the ETM absorbs;
4. detection of periodic terms;
5. a GLS of the ETM with the final covariance.

GeoDE already had a colored-noise strategy, `LeastSquaresCollocation`. Four questions had to be
settled:
- whether the new method replaces it;
- what to do with the outliers;
- whether step 1 can reuse the robust fit GeoDE already runs;
- whether to keep the spec's second, "reference" GLS: the ETM refit with the covariance before
  periodic detection, reported as "rate without → with periods".

## Decision

- **A new strategy.** `NoiseCovarianceGLS` (`AdjustmentModels.NOISE_COVARIANCE_GLS`, `PlotETM -lsq gls`)
  sits next to `LeastSquaresCollocation`, which is unchanged.
  - The method lives in `geode/etm/least_squares/noise_covariance.py` (`estimate_noise_model`).
  - It is plain numpy/scipy with no GeoDE imports, so it is tested directly against the MATLAB
    vectors.
- **Outliers are excluded.** `RobustLeastSquares` runs first, and the epochs it rejects are treated
  as missing days in both the noise model and the GLS.
  - The strategy keeps the robust fit, with a warning, when:
    - there are too few inliers;
    - the epochs are not unique days;
    - `estimate_noise_model` raises `LinAlgError` or `ValueError`.
- **Step 1 is the noise model's own WLS on the inliers**, not the robust fit's residuals.
- **Only one GLS per component**, with the final covariance.
  - The reference GLS, its rate in the screen output and its rate in the plot legend were removed.
  - The reference *NNLS* fit stays: detection starts from it, it gives the reference effective α,
    and it is the dashed curve in `-plot noise`.
- **Detection follows the spec**:
  - joint harmonic fit by default (SNR ≥ 8);
  - stepwise grid search as an option (SNR ≥ 7);
  - switches: config `noise_detection` / `-pdet joint|stepwise`, and `noise_snr_min` / `-snr`, which
    sets the threshold of whichever detection is in use.
- **Variances:**
  - a minimum white variance of (0.5 mm)², imposed inside every NNLS, config `noise_white_floor_mm`;
  - the parameter covariance is not scaled by the variance factor;
  - the variance of unit weight is printed;
  - the colored and white variance factors print instead with `noise_variance_factors` / `-vfac`
    (off by default: they cost one more GLS-sized solve).
- **Units:** the method works in mm internally (`scale = 1000`). The `noise_model` report and its
  plot diagnostics are stored in mm, because the JSON output rounds to 6 decimals.

## Rationale

- **Separate strategy:** the method was not yet validated on GeoDE data. With both strategies, the
  same station can be compared.
  - Given the same residuals, the two empirical covariances agree to 2e-15 mm² (IGM1, all
    components). LSC's `_compute_empirical_covariance` takes 1.1 s per component; the new FFT form
    takes 0.02–0.03 s.
  - LSC's own residuals differ by up to 0.035 mm², because it keeps the outliers down-weighted.
- **Outliers excluded:** left in, they move the step-1 parameters enough to change the empirical
  covariance. The user's comment at step 1 in `estimate_noise_model` says so.
- **Own step 1:** it costs 1 ms at IGM1 size (n = 7936), against about 0.9 s for Σ and 1–3 s for the
  GLS. Reusing the robust fit would change the method, not just save work:
  - The robust fit's final parameters still include the outliers, down-weighted. Its loop solves,
    then updates the weights and stops, so the parameters lag the final weights. At IGM1 its
    residuals differ from step 1's by 0.02–0.04 mm rms.
  - The projection `M0 = I − A K0` is exact only for residuals produced by that same `K0`. The
    robust fit never forms `K0`.
  - `estimate_noise_model(t, y, A, p0)` stays self-contained and testable against the vectors,
    which define step 1 as part of the method.
- **One GLS:** the reference GLS refit the whole ETM only to print a rate that no decision uses. The
  user called it "superfluous" and not a good diagnostic. Removing it saves one GLS per component:
  SAJA takes 6.2 s instead of 7–8 s.
- **mm in the report:** variances in m² (order 1e-6) do not survive rounding to 6 decimals.

## Consequences

- There are two colored-noise strategies to maintain until LSC is retired.
- The vector fields `gls_ref` / `gls_ref_x` are deliberately not checked.
- Do not reintroduce a GLS before the final one, or its rate, in the plots or on screen.
- The GLS builds the full n × n covariance (about 650 MB at n = 9000).
- Later work builds on this strategy:
  - the signal/noise split
    ([checkpoints/2026-11-16-stochastic-signal-noise-split.md](../checkpoints/2026-11-16-stochastic-signal-noise-split.md));
  - cross-component covariance (ADR-0008);
  - the stacker's GLS weighting
    ([checkpoints/2026-11-25-gls-outlier-weighting.md](../checkpoints/2026-11-25-gls-outlier-weighting.md)).
- `noise_covariance_lag`, which a later session added in m², is quantized by the same JSON rounding
  (known-issues, "The JSON cache quantizes the GLS noise model").

## Alternatives considered

- **Replace `LeastSquaresCollocation`:** rejected, because the new method was unvalidated and there
  would be nothing to compare it with.
- **Reuse the robust fit's residuals:** rejected for the reasons above. Real reuse would need the
  robust fit to end with one fit that gives outliers zero weight and stores `K0`. That changes every
  strategy's results to save 1 ms.
- **Keep the outliers in the noise model, down-weighted:** rejected, because they change the
  empirical covariance.
- **Keep the reference GLS:** rejected, because it costs a full GLS for a number nothing uses.
