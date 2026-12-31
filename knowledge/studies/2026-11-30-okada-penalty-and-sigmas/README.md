# Okada penalty and per-field tie sigmas (2026-11-30)

Reproduces [checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md](../../checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md).
Not production code; nothing imports it. Every script reads `~/pg_osu/ecuador_v4.pkl` (the
version-4 Ecuador session) and needs no database.

Run at commit f229539, with every `PostseismicConstraint` row at 3 / 9 mm. Since ADR-0018,
re-solving that pickle puts the non-source rows at 0.3 / 0.9 mm. To reproduce these numbers,
call `st.update_nonsource_weights(0.003, 0.009)` before solving (see
`../2026-11-30-nonsource-postseismic-sigma/README.md`).

1. `rake.py` -- monkeypatch of `FaultGeometry._compute_okada_horizontal/_vertical` that
   replaces each patch's strike- and dip-slip columns by cos(rake) * strike-slip +
   sin(rake) * dip-slip, with the rake of the selected plane. `RAKE['on']` switches it.
2. `loo_penalty.py` -- leave-one-out tie prediction and drawn-field departure from the
   sources, for Okada weights 0-10, with and without the rake restriction. Output:
   `loo_penalty.log` and `loo_penalty.pkl`. `okada_penalty_tradeoff.png` plots that pickle
   (drawn inline; there is no script for it).
3. `solve_penalty.py tag co_w post_w rake` -- one re-solve with the given weights;
   `compare_solves.py` compares the re-solves with `base` (`compare_solves.log`). Tags used:
   `base 0 0 0`, `co_any01 0.1 0 0`, `post_any1 0 1 0`, `post_rake01 0 0.1 1`,
   `post_rake1 0 1 1`.
4. `sigma_budget.py` -- each field's model error from leave-one-out, with the stations'
   own-data noise removed (maximum likelihood). Output: `sigma_budget.log`.
5. `solve_sigma.py tag mode` -- one re-solve with per-field sigmas (`base`, `post_ml`,
   `post_loosen`, `co_ml`; rules in the docstring); `compare_sigma.py` compares them with
   `base` (`compare_sigma.log`).

6. `temporal_mismatch.py` -- each station's postseismic history against the fields at its
   location, split by cause:
   - S: source;
   - B: borrowed decay;
   - F: a field where the station has no parameter.

   It reports the mismatch at the epoch, within the station's record (centred), and over the
   span from the validity date. Output: `temporal_mismatch.log`.

The scripts write their pickles next to themselves (`HERE`); copy the folder somewhere else
to rerun. Each re-solve takes about one minute with four BLAS threads.
