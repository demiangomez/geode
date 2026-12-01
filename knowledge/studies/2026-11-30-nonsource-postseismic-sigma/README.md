# Non-source postseismic rows at 0.3 / 0.9 mm (2026-11-30)

Reproduces [checkpoints/2026-11-30-nonsource-postseismic-sigma.md](../../checkpoints/2026-11-30-nonsource-postseismic-sigma.md)
and [decisions/0018](../../decisions/0018-nonsource-postseismic-rows-follow-their-fields.md).
Not production code; nothing imports it.

**Written against commit f229539, before ADR-0018.** At that commit every
`PostseismicConstraint` row was at 3 / 9 mm. The scripts patch in what ADR-0018 then made
the default.

With the current code, re-solving `~/pg_osu/ecuador_v4.pkl` already puts the non-source
rows at 0.3 / 0.9 mm. Its constraints predate the option and take the class default. To get
the pre-ADR-0018 baseline back, call `st.update_nonsource_weights(0.003, 0.009)` before
`solve()` (shell: `update_constraint postseismic_nonsource 3 9`). That reproduces sqrt(VUW)
1.01223, dof 218906 and the 8 interseismic sources.

**Inputs:**
- `~/pg_osu/ecuador_v4.pkl`.
- `sigma_base.pkl` in the working directory: the configured re-solve that
  `../2026-11-30-okada-penalty-and-sigmas/solve_sigma.py base` writes. Used by
  `span_sum.py`, `borrowed_tight.py` and `borrowed_where.py` as the baseline.

Each re-solve takes about one minute with four BLAS threads.

1. `span_sum.py` -- `PostseismicSumConstraint` with its time window extended from each
   station's record to the validity date (2005.71), through a patch of `borrowed_decays`.
   The module docstring is `temporal_mismatch.py`'s, whose report it reuses.
   - `count_sum.py` (`SPAN=1` or `0`): its equation count and dof.
   - `eq_per_station.py`: equations per station over the record against the span, 88 -> 229.
2. `borrowed_tight.py` -- `PostseismicConstraint` non-source rows at `BH` / `BV` (default
   0.3 / 0.9 mm), source rows unchanged; compared with `sigma_base.pkl`. Environment:
   - `FIXIS=1`: keep the configured interseismic sources (skip the eligibility probe).
   - `POSTVALID=1`: leave the rows of events before the validity date at 3 / 9 mm.
   - `SAVE=<path>`: pickle the solved session.

   Logs:
   - `borrowed_tight.log`: sources re-decided;
   - `borrowed_tight_fixed_is.log`: `FIXIS=1`;
   - `borrowed_tight_postvalid.log`: `POSTVALID=1`.

   The pickles `~/pg_osu/ecuador_v4_borrowed_tight.pkl` and `..._fixed_is.pkl` come from
   this script (the first through an equivalent earlier script).
3. `borrowed_drivers.py` -- which non-source rows the tightening acts on (their misfit in
   the configured solve). Log: `borrowed_drivers.log`.
4. `borrowed_where.py` -- which velocities move and in which direction. Log:
   `borrowed_where.log`.
5. `dof_parts.py`, `interseismic_roles.py`, `vpv_by_type.py` -- read the saved pickles:
   - dof by part;
   - which stations changed interseismic role;
   - the weighted residuals of the data and of each constraint type.
6. `verify_impl.py` -- re-solves `ecuador_v4.pkl` with the code as committed (no patch):
   sqrt(VUW) 1.01198, dof 218891, data 223,778.8, 13 interseismic sources.
7. `stn_vpv.py` -- the weighted data residuals per station in the three pickles, in the GLS
   metric of the solve. The per-station sums reproduce each solver's `obs_vpv` exactly. Log:
   `stn_vpv.log`, the output of a first run in two halves, which the script joins.
   - Sources fixed: +58.4, with 43 of 47 stations worse.
   - Sources re-decided: -104.0, of which -99.7 is bra.amta (vertical -98.6), -7.9 the five
     new sources and +3.6 the other 41 stations.
8. `amta.py` -- bra.amta and bra.amtg in the three pickles:
   - the velocity;
   - the interseismic field at the station (tie residual plus own velocity);
   - the vertical velocity prior residual.

   With the five new sources the vertical field there goes from 3.67 to 11.91 mm/yr, and
   bra.amta's vertical velocity from 7.30 to 12.56. Log: `amta.log`.
