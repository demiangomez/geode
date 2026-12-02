# Okada reassessment study scripts (2026-11-29)

Reproduces [checkpoints/2026-11-29-okada-reassessment.md](../../checkpoints/2026-11-29-okada-reassessment.md).
Not production code; nothing imports it.

1. `dump.py` -- builds and solves `~/pg_osu/ecuador_all.pkl` (run from `~/pg_osu`, needs the
   database) and pickles, per co/postseismic constraint: event and fault geometry, stations
   and roles, each station's own-data estimate and covariance (from its own normal
   equations), the stacked value, the mask grid and the stacker's cached leave-one-out
   coefficients.
2. `lib.py` -- offline reimplementation of the stacker's SW interpolation (compensator,
   Okada annihilator penalty) and Okada responses. `validate.py` checks it against the
   cached coefficients (3e-12), `validate_okada.py` against `FaultGeometry` (2e-16).
3. `methods.py` -- the predictors compared (current operator, penalty, uncertainty-weighted
   damped SW, dislocation mean "rcr", nested plane / method selection).
4. `evalcore2.py` -- leave-one-out scoring against stations' own-data estimates.
5. `exp4.py` ... `exp7.py`, `fieldmap.py` -- the experiments and the field figure.

The scripts hardcode the session scratch directory for `dump.pkl` (`lib.DUMP`) and their
outputs (`OUT`); point those somewhere else to rerun.
