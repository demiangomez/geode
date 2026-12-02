# ADR-0026: An indefinite noise-model weight matrix Σ gets a relative escalating jitter, up to 10%

- **Status:** accepted
- **Date:** 2026-10-30 (recorded 2026-12-02)
- **Branch (if not master):** — (`945cdd8`, `c83e19a`)

## Context

Σ is the covariance of the empirical covariance at the fitted lags. `CovarianceFitter` weights every
NNLS fit of the noise model with it. Σ is built once from the unweighted fit's model covariance,
evaluated at every lag 0..N−1.
- On IGS.PECE N and E, Σ was indefinite: one eigenvalue of its correlation matrix was −0.6% (N) and
  −0.9% (E) of the mean diagonal.
- The fixed safety margin `eps · mean(diag)` is only 1e-10. The bad direction loads on lag 0 together
  with the long lags (2381–2856 d).
- The Cholesky failed, and both components fell back to the robust fit.

`gls_fit` already retried its own Cholesky with a jitter scaled by C(0).

## Decision

- **One helper for both Choleskys:** `cholesky_jitter(build, what, start, factor, max_jitter)` in
  `noise_covariance.py`. It tries jitter 0, then 1e-8, then ×10 each time, up to a cap.
- **Σ:** the jitter is relative to each lag's own variance: `Σ + j · diag(Σ)`. The cap is
  `sigma_jitter_max = 0.1`. PECE needs 0.01.
- **GLS covariance:** `+ j · C(0)` up to `gls_jitter_max = 1.0`, the same behaviour as before.
- **Settings:** the ladder is in `NoiseCovarianceSettings` (`jitter_start`, `jitter_factor`,
  `sigma_jitter_max`, `gls_jitter_max`).
- **Nothing hidden:**
  - a jitter that was needed is reported as `noise_model['sigma_jitter_relative']`;
  - it also raises a `sigma_jitter` flag on screen;
  - beyond the cap the `LinAlgError` says how far the ladder went, and the strategy falls back to
    the robust fit (ADR-0024);
  - a non-finite Σ raises `ValueError`.
- **Lags with no observed pairs** have a NaN projected kernel, not ±inf (`c83e19a`). The model
  covariance used for Σ is built only from lags with pairs, and is 0 at the rest.
  - Before this, the FFT pair sum was round-off (~1e-17) divided by a zero count.
  - At PECE that was 115 lags (8556–8729 d), all beyond Tmax.
  - It caused the `invalid value encountered in matmul` warning. Results were unchanged.

## Rationale

- **The jitter is relative** to each lag's own variance. It is the same rule as `gls_fit`'s, whose
  diagonal is constant, so the two Choleskys behave alike. The ladder is then free of units: it
  measures the same thing as the correlation-matrix eigenvalues that diagnose the failure, and the
  cap reads as a fraction (PECE: 1%). Across the test vectors Σ's diagonal varies by only a factor
  of 2–3 over the lags, so this choice is about consistency, not about very different lag scales.
- **Eigenvalue clipping was tested on PECE:** the same rates and periods as with the jitter, and a
  higher χ²/dof. With no difference in the answer, the pattern `gls_fit` already used was kept.
- **The ladder starts at zero**, so every series whose Σ is already positive definite is bit-identical.
  `test_noise_covariance.py` asserts that no test vector needs a jitter.

## Consequences

- Gappy stations like PECE get a noise model instead of the robust fit.
- **The jitter treats a symptom.** PECE's root cause, found afterwards, is three epochs in 2002, 1425
  days before the rest of the series:
  - N = t[-1]+1 overstates the span, and beyond ~7300 d the only pairs are between those three days
    and the end of the series.
  - A pair average over so few pairs is not a valid covariance function, and that makes Σ
    indefinite.
  - The same three days anchor the GLS trend through the unconstrained long-lag covariance, so the
    rate σ is optimistic.
  - See known-issues, "Isolated end blocks make the noise model's Σ indefinite and its σ
    optimistic". A safeguard was proposed there and is not decided.
- A gap *inside* the fitted range (lags ≤ Tmax with no pairs) is a different problem, also in
  known-issues.

## Alternatives considered

- **Keep failing over to the robust fit:** this loses the noise model on exactly the gappy stations
  where it matters.
- **Eigenvalue clipping:** gave the same answer on PECE, and is a second mechanism next to `gls_fit`'s
  jitter.
- **A larger fixed `eps`:** it would change every station's results, and the test vectors would no
  longer be reproduced bit for bit.
- **Changing the lag set or `gamma_covariance`:** out of scope by request. This decision is only
  about making the Cholesky robust.
