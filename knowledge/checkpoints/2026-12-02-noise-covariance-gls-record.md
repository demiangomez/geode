# Noise-model GLS: implementation, diagnostics and robustness (record of 2026-10-19 to 10-31)

- **Date:** 2026-12-02 (records the work of 2026-10-19 to 2026-10-31)
- **Branch:** master

## Summary

This checkpoint records, after the fact, the session that implemented pgamit's noise method in GeoDE.
The method is the `NoiseCovarianceGLS` strategy: power laws plus white noise plus periodic terms,
then a GLS. The session also added its diagnostics and the joint harmonic fit, and made the weight
matrix Σ robust.
- The bulk landed in `681a220` (2026-10-22, "Added Generalized Least Squares as adjustment
  strategy").
- Three later commits are on master: `945cdd8` (Σ jitter), `c83e19a` (NaN for lags without pairs)
  and `643cb77` (comments).
- The knowledge base did not exist yet, so none of it was recorded. The lasting decisions are now
  ADR-0024 to ADR-0027. The open problems are in `known-issues.md`.

Later sessions changed this code. Where they did, this record says so; trust the code and the later
checkpoints.

## Files / modules affected

**Method** (`geode/etm/least_squares/noise_covariance.py`, new):
- **Settings and step 1:** `NoiseCovarianceSettings`; step 1, the noise model's own WLS on the inliers
  (ADR-0024).
- **Empirical covariance and kernels:** `EpochProjector` computes the empirical covariance and the
  projected kernels by FFT on a daily grid.
  - `project_cosines` is a rank-2 shortcut for cosine kernels.
  - `gamma_covariance` computes Σ in one pass: one batched `irfft` per row, then per-pair dot
    products trimmed to the range where the counts can be non-zero.
    - FFT length `scipy.fft.next_fast_len(2N−1, real=True)`.
    - `fft_workers = -1`; set it to 1 when many stations run in parallel.
- **Covariance fit:** `CovarianceFitter` and `fit_white_min`, a weighted NNLS with the minimum white
  variance substituted (white = `white_min` + s).
- **Detection:**
  - `JointHarmonicFit` (the default);
  - `StepwiseGridSearch` (the former "power rule").
- **Results:**
  - `EffectiveAlpha`;
  - `gls_fit`, which works with C's Cholesky and never forms C⁻¹;
  - `NoiseModelResult`, which provides `summary()`, `flag_items()` and the stochastic signal.
- **Robustness:** `cholesky_jitter` (ADR-0026).

**Strategy and config:**
- `geode/etm/least_squares/least_squares.py`:
  - `NoiseCovarianceGLS` (ADR-0024); its screen output (`_log_summary`, `_log_parameters`);
    `component_label`;
  - `AdjustmentStrategy.compute_periodogram = False`;
  - `EtmFit.run_fit` passes `component=i`, so the robust fit's outlier line names the component.
- `geode/etm/core/data_classes.py`:
  - `AdjustmentResults.noise_model`;
  - `LeastSquares.noise_variance_factors`, `noise_white_floor_mm`, `noise_detection`, `noise_snr_min`;
  - `ModelingParameters.post_seismic_back_lim` comment (ADR-0027).
- `geode/etm/core/type_declarations.py`: `AdjustmentModels.NOISE_COVARIANCE_GLS`.
- `geode/etm/core/etm_engine.py`: `plot_noise()`; the "Estimated parameters" time is rounded to 0.01 s.

**Plots:**
- `geode/etm/visualization/noise_model_template.py` (new). One row per N/E/U:
  - **left:** the empirical covariance with the reference fit (dashed blue (0, 0.447, 0.741), no
    periodic terms) and the final fit (solid orange);
  - **right:** the joint fit's misfit-ratio spectrum (reference and final R, thresholds in the
    legend), or the stepwise grid scan.
  - The blue means "reference" in both panels.
- `visualization/data_classes.py` (`NoiseModelPlotData`), `data_prep.py`, `etm_plotting.py`
  (`plot_noise_model`).

**CLI** (`com/PlotETM.py`):
- `-lsq gls`;
- `-plot noise`, which forces a recomputation, because the diagnostics are not in the database;
- `-vfac`, `-pdet joint|stepwise`, `-snr <threshold>`;
- `-post_back` defaults to `None` (ADR-0027).

**Tests:**
- `geode/tests/test_noise_covariance.py`: both detections on every vector case, `test_sigma_one_pass`,
  and an assertion that no vector needs a jitter.
- `geode/tests/test_noise_covariance_jitter.py`: 5 tests that need no vectors.

**Handoff with pgamit:**
- **From pgamit:** `GeoDE_noise_method_spec.md`, `CHANGES_joint_harmonic_fit.md` and `INSTRUCTIONS_*`.
- **From GeoDE:** `REPORT_from_GeoDE_2026-10-21.md`.
- All live in `~/Dropbox/OSU/Projects/Noise/pgamit/docs/geode_handoff/`. Since ADR-0023 the
  reference and vectors used by the tests are the copies in `geode/tests/`.

## Architectural decisions

- [ADR-0024](../decisions/0024-noise-covariance-gls-strategy.md): a separate strategy next to LSC,
  its own step 1, outliers excluded, a single GLS (the spec's reference GLS removed), the report in mm.
- [ADR-0025](../decisions/0025-stochastic-signal-alpha-cut.md): the stochastic signal is the periodic
  terms plus the power laws with α ≥ 1.
- [ADR-0026](../decisions/0026-sigma-relative-jitter.md): a relative escalating jitter for Σ, up to
  10%, reported, and a fallback beyond it.
- [ADR-0027](../decisions/0027-post-seismic-back-default.md): one postseismic look-back default,
  5 years, in `ModelingParameters`.

**Smaller choices**, not ADRs:
- **The joint harmonic fit is the default detection**, following pgamit's
  `CHANGES_joint_harmonic_fit.md`. It is pgamit's decision; GeoDE only follows it.
  - Names follow the vectors (`jhf_*`, `sgs_*`), and "power ratio" became SNR.
  - One `-snr` sets the threshold of the detection in use (defaults 8 and 7). For the joint fit it is
    also the level at which the final check adds peaks.
- **The periodic-term table:**
  - one row per period, sorted by period;
  - columns: amplitude, SNR final (`*` below the threshold), SNR harmonic, survives ETM, and final
    check (passed / added / removed);
  - removed periods get their own rows, with "-" in place of the amplitude and SNR.
- **The parameter table:** every ETM parameter, robust LSQ against GLS, ± σ. It is also in
  `noise_model['parameters']`.
- **Effective α** is printed as a band of periods in days, longest first.
- **The review flags** (`final_snr`, `long_period`, `chi2`, `sigma_jitter`) go to the screen and to
  `noise_model['flags']`. The `final_snr` kind is in the table, not on the flag lines.
- **The periodogram is off for now** (known-issues).
- **Departures from the spec:**
  - two shortcuts that are mathematically identical (the rank-2 cosine projection, one kernel term),
    both tested against the general algorithm;
  - a loop guard in the stepwise grid search's re-entry, which can otherwise cycle.

**Superseded or changed since:**
- `jhf_p_min` was 365.25/4 here; `cefa0d7` made it 365.25/7 and added `jhf_taper_alpha`.
- `2e3d2c6` applied `jhf_keep_min` in `refine` and in the final check.
- The signal/noise split and DB persistence came later (2026-11-16/17 checkpoints), as did the
  cross-covariance (ADR-0008).

## Tests executed and results

- **MATLAB vectors** (9 single-component cases, both detections): every field passes.
  - The largest difference is 4e-11 relative.
  - The fields required to be exact are exact: candidates, outcomes, and the found, added and final
    periods.
  - Σ matches `Sig` to 2.5e-13.
  - `gls_ref*` is not checked, by design.
- **Σ in one pass:** IGM1 U 0.89 s (was 2.91 s; MATLAB 1.92 s), NAUS U 0.46 s (was 1.22 s).
  - The spec's literal per-pair loop takes 3.3 s in Python.
  - `next_fast_len` is as fast as the 2^k·{1,3,5} rule or faster.
- **Full suite:** 294 passed at `c83e19a`.
- **The comments commit (`643cb77`)** was checked to leave the code identical, by comparing syntax
  trees with the docstrings removed.
- **Real stations** (PPP from the database, all runs `-no_save`): SAJA, NAUS, IGM1, MPL2, CORD and
  RWSN, both detections.
  - The joint fit finds more periods in the long series. The rate σ drops by 5–37%, and the rates
    move by at most 0.11 mm/yr (0.23 at NAUS U).
  - 11 periods passed in the harmonic fit but fell below SNR 8 in the final fit.
  - Periods longer than a quarter of the span: IGM1 N 4428 d, MPL2 U 2831 d.
- **IGS.PECE `-lsq gls`:** N/E fitted with a 1% jitter instead of falling back; U identical.
- **IGS.BACK `-lsq rls`:** identical to the baseline.
- **Empirical covariance against LSC's `EmpiricalCovariance._compute_empirical_covariance`:**
  identical to 2e-15 mm² given the same residuals.

## Known issues / limitations

All of these are in [known-issues.md](../known-issues.md):
- isolated end blocks (PECE): Σ indefinite and the σ optimistic; a safeguard is proposed, not decided;
- a gap inside the fitted range silences the joint harmonic fit;
- `JointHarmonicFit.refine` lacks the reference's `dsep` guard (found while writing this record);
- the final check refines the added periods without re-testing them, and nothing flags an added
  period that drops below SNR 8;
- the periodogram is temporarily off;
- IGM1 PPP: N/E χ²/dof of 31–37, an ~8-day signal outside the band, and a rate σ that is probably
  too small;
- the GLS builds the full n × n covariance (about 650 MB at n = 9000); limited by memory, not
  recorded as a bug.

## Next steps

1. **The isolated-end-block safeguard:** decide with pgamit (option 1 in known-issues), then
   implement it with the PECE numbers as the check.
2. **`dsep` in `JointHarmonicFit.refine`:** add the guard and read `jhf_n_skip` in
   `test_noise_covariance.py`. It needs no new vectors, because they already have the guard.
3. **The `final_snr` flag:** also flag added periods whose final SNR is below the threshold.
4. **Interior gaps:** decide with pgamit how the joint fit's spectrum should treat lags without pairs.
5. **The periodogram:** turn it back on, or make it a config switch, once timing matters less.
