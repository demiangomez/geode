# ETM Stacker: postseismic control flow, line by line

A verification trace for the diagram. Every row names the exact function so the claim can
be checked against the source rather than taken on trust. Line numbers are against the
working tree of `stacker_role_selection` at the time of writing; function names are the
stable reference.

**Changed on this branch** is marked `[CH]`. Everything else is pre-existing.

---

## 1 — Catalogue

| step | where | what it does |
|---|---|---|
| s-score scan | `earthquake_catalog.py:36` `prepare_earthquake_list` | Scores every catalogue event against every station, builds `config.earthquakes_cherry_picked`. Magnitude floor is `earthquake_magnitude_limit`; the back limit is `post_seismic_back_lim` (an absolute `Date`, not a window before each station's start). |

## 2 — Per-station ETM

Runs once per station, in `parallel_workers` processes.

| step | where | what it does |
|---|---|---|
| worker entry | `etm_builder.py:467` `build_station_job` | Opens its **own** DB handle with the hardcoded relative path `Cnn('gnss_data.cfg')`. See `known-issues.md`. |
| build | `etm_builder.py:249` `build_etm` | Jump table → unconstrained GLS fit → `obs_sigmas` → cherry-picked refit. |
| flat-column filter | `jump_manager.py:123` `_postseismic_is_separable` | Refuses a decay column when it is flat over the station's span **AND** the station missed the event entirely (`eq_date.fyear >= time_vector.min()` returns `True` unconditionally). Threshold is `ModelingParameters.postseismic_min_separability`, default `0.01` — but `EtmStackerConfig.postseismic_min_separability` is `0.0` and `etm_builder.apply_config` pushes that down, so **in the stacker this filter is off**. |
| partition | `stacker.py:263` `_add_built_station` | `span < min_time_span` (2.5 yr) → dropped, line 283. `completion < min_span_completion` (75%) → `sparse_stations`, line 288 — owns no trajectory parameters. Otherwise → `stations` + `_create_normal_equations`. |

## 3 — build_system

`stacker.py:353` `build_system` → grids → `earthquake_catalog.py:425` `_register_constraints`.

| step | where | what it does |
|---|---|---|
| event list | `earthquake_catalog.py:191` `_record_earthquakes` | Populates `self.earthquakes` from the stations' jump tables and builds each event's grid mask. |
| **the decision** | `earthquake_catalog.py:229` `drop_unconstrainable_postseismic` | `[CH]` Branches on `config.postseismic_role_selection` (line 258). Called from `_register_constraints:436`, i.e. after `_record_earthquakes` and before the constraint objects are built. Also re-called after every rebuild from `_recompute_affected_stations:523`. |

### 3a — separability branch (default)

`earthquake_catalog.py:305` `assign_postseismic_roles` `[CH]`

| step | where | what it does |
|---|---|---|
| score | `roles.py:122` `score_pairs` | Separability of every (station, event, relaxation) the s-score admitted. Iterates `stacker.stations` only — a sparse station owns no decay parameter, so its score puts nothing into the system. Skips relaxations the jump carries no column for. |
| the measure | `roles.py:63` `decay_separability` | Fraction of the decay column's variance surviving projection onto span{1, t} over the station's own epochs. Column built as the design builds it: zero before the event, `log(1 + dt/tau)` after. Degenerate cases (fewer than 3 epochs, non-positive relaxation, no post-event data) return **0.0**, never 1.0. |
| cutoff | `roles.py:159` `resolves` | `sep > 0 and sep >= tolerance`. Zero is excluded explicitly so a cutoff of 0 still cannot promote a station that measured nothing. |
| event rule | `roles.py:172` `assign` | Groups by **(event, relaxation)**. An event survives if **any** relaxation layer has at least `MIN_SOURCES` (= 2, `roles.py:57`) **distinct** station ids clearing the cutoff. "Any layer" because the demotion below removes every relaxation column at once; "distinct" because one station scored under two relaxations is still one station. |
| store | `earthquake_catalog.py:324-330` | `stn.postseismic_resolved[(event_id, relaxation)] = bool`, per station. Read back by `classify_station`. |
| drop | `earthquake_catalog.py:340-362` | For each unresolvable event, at **full and sparse** stations: `COSEISMIC_JUMP_DECAY → COSEISMIC_ONLY` (keeps the step, drops the decay) or `POSTSEISMIC_ONLY → fit=False`. Then `_rebuild_all_normal_equations`. |
| report | `earthquake_catalog.py:364-382` | Per-event table, plus a warning naming sparse stations that would have resolved a dropped event (`roles.py:221` `sparse_resolvers`). Reporting only — it cannot change the decision. |

Idempotent: the test reads observation epochs and the event date, never `jump.p.jump_type`.

### 3b — observation-date branch (`-no_ps_roles`)

`earthquake_catalog.py:261-303`

Counts stations that `postseismic.py:42` `classify_station` calls `'constraining'` — caught
the onset within `MISSING_DAYS_TOLERANCE` (5 days) **and** ran `MIN_CONSTRAINING_YEARS`
(2 yr) afterwards, waived while the event is younger than that. Needs 2, counted over
`self.stations`, demoted over `self.stations + self.sparse_stations`.

Not idempotent: `classify_station` reads `jump.p.jump_type`, which this same function
rewrites, so a dropped event can never come back.

## 4 — solve

`solver.py:28` `solve`

| step | where | what it does |
|---|---|---|
| base system | `solver.py:41` | `_build_base_normal_equations()` — each station's own contribution. |
| eligibility probe | `solver.py:52-61` | Only when `interseismic_max_inflation != 0`. Assembles the system with the co/postseismic ties but **not** the interseismic one, then `separability.apply_interseismic_eligibility`. |
| collect | `solver.py:64` → `registry.py:55` `collect_all_constraints` | Resets each constraint's equations and coefficient cache, then calls `collect_constraints`. |
| select | `postseismic.py:139` `select_stations` | `[CH]` Calls `classify_station` per station, then returns `(constraining, constraining + to_constrain)` at line 196. The two sets were disjoint before, which meant a source was never predicted by its neighbours and an event every station resolved got **no** equations at all. |
| classify | `postseismic.py:42` `classify_station` | `[CH]` Reads `stn.postseismic_resolved` (lines 76-94): `True` → `'constraining'`, `False` → `'to_constrain'`. A non-empty table with a missing entry logs a warning and returns `'to_constrain'` rather than falling through to the date rule, which would build one source set out of two criteria. Empty table → date rule, lines 96-109. |
| build rows | `base.py:84` `collect_constraints` | **If `len(constraining) > 1`** (line 111): one `ConstraintEquation` per target, design from `_build_k_matrix`, sigma `[h, h, v]` = 3/3/9 mm. **Otherwise** (line 129): `is_zero_tied = True` and every target is tied to zero at the constraint's own sigma. Then `constrain_nearby_stations` couples pairs under 5 km at 1e-4. |
| the row itself | `sw_okada.py:401` `_build_k_matrix` → `:185` `compute_constraint_coefficients` → `:289` `_compute_interpolation_coefficients` | `p_X − Σ_j w_j·p_j ≈ 0`, with `j` over `constraining` minus X (`postseismic.py:218` `_get_target_cols` drops X's own column from the source index set). `w_j` are SW-Okada weights: Sandwell–Wessel Green's functions horizontally, biharmonic spline vertically, optionally regularised toward the Okada dislocation shape (weights default 0). |
| weight, sparse, solve | `solver.py:75-94` | `adaptive_weight.apply_adaptive_weighting` → `sparse_constraint.add_sparse_contributions` (no-op unless `sparse_constraints_enabled`) → `add_all_constraints` → `np.linalg.solve` → covariance. |
| bookkeeping | `solver.py:96-110` | `lpl`, `dof`, total vpv split into observation and constraint parts. |

---

## What the mechanism actually decides

Two things, and they are not the same question.

1. **Does an event's decay column exist at all** — the network-wide drop. If no station's
   own data can estimate the amplitude, there is nothing anchoring it anywhere, and
   `collect_constraints` falls through to the zero tie, which asserts the amplitude is
   zero while the transient is still in the data.

2. **Whose parameter enters the interpolation basis** — the `constraining` list, i.e. who
   appears on the right-hand side of everyone else's equation. Since the fix at
   `postseismic.py:196` every admitted station is a target, so this does **not** decide
   how any station's own amplitude is determined. A parameter its own normal-equation
   block cannot invert is determined by the tie, which is what the joint solve does with
   it regardless of any label.

Whether (2) earns its place is an open question with a number attached, not a design
argument: run the same drop rule with every admitted station in `constraining` and see
whether sqrt(variance of unit weight), the field-to-station misfit and the far-field
decay move.
