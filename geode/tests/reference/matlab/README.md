# MATLAB reference for the noise-model tests

This directory holds the MATLAB reference implementation of the noise method and the scripts that
generate the test vectors in `geode/tests/data/noise_vectors`. `test_noise_covariance.py` and
`test_cross_covariance.py` compare `geode/etm/least_squares/noise_covariance.py` and
`cross_covariance.py` against these vectors (ADR-0023). It is a copy of the subset of the pgamit
noise project (`~/Dropbox/OSU/Projects/Noise/pgamit`) that the generators call, so they run here on
their own.

## Contents

| File | Role |
|---|---|
| `PL_make_test_vectors.m` | single-component vectors: `saja_{n,e,u}`, `naus_u`, `igm1_{n,e,u}`, `toy_flicker`, `toy_flicker_175d` |
| `PL_make_cross_test_vectors.m` | cross-covariance vectors: `{igm1,saja}_cross_{ne,nu,eu}` |
| `toy_arma/*.m`, `DCorrFn_PLN.m` | the reference method (`joint_harmonic_fit.m`, `stepwise_grid_search.m`, `pl_fit.m`, ...) |
| `arg.saja_ppp.json`, `arg.igm1_igs20.json` | station inputs, slimmed to the fields the generators and `test_cross_covariance.py` read: `observations.time_vector_mjd`, `observations.neu`, `raw_results[*].outlier_flags`, `raw_results[*].obs_sigmas`, `design_matrix` |
| `toy_arma/results_real/naus_U_analysis.mat` | NAUS U input, slimmed to `mjd`, `A`, `y` |

The vectors store every 8th column of the stepwise grid's projected cosines (`sgs_Cg`, with the
1-based column indices in `sgs_Cg_cols`), not the whole matrix, which was most of the file size.
The vectors also carry `set_jhf_taper_alpha = 0`: the MATLAB misfit spectrum applies no taper,
while GeoDE's default `jhf_taper_alpha` is 0.75.

## Regenerating

From MATLAB (R2025a was used), with this directory as the current folder:

```matlab
cd geode/tests/reference/matlab
PL_make_test_vectors
PL_make_cross_test_vectors
```

or from a shell, at the repository root:

```bash
matlab -batch "cd('geode/tests/reference/matlab'); PL_make_test_vectors; PL_make_cross_test_vectors"
```

Both write to `../../data/noise_vectors`. Then run the tests:

```bash
python -m pytest geode/tests/test_noise_covariance.py geode/tests/test_cross_covariance.py
```

A change to GeoDE's noise method that is meant to change results (a new rule, a new default) needs
the same change here and regenerated vectors, in the same commit. A change to the reference without
a GeoDE counterpart, or the reverse, shows up as failing reference tests.

`GEODE_NOISE_TEST_VECTORS` and `GEODE_CROSS_RAW_DATA` point the tests at other directories.
