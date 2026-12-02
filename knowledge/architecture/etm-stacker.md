# ETM & Stacker (`geode/etm/`)

The Extended Trajectory Model (ETM) subsystem: per-station time series modeling, plus spatial
stacking of per-station parameters into shared reference-frame fields. This is the most actively
developed area of the codebase.

**Before relying on anything below about in-progress stacker work, check which branch you're on.**
Architectural work here has previously existed only on feature branches and been reverted/redone on
`master` — see "Sparse-station work" below and [decisions/](../decisions/).

## Directory map

- **`core/`** — `etm_engine.py` (`EtmEngine`, the per-station orchestrator), `etm_config.py`
  (`EtmConfig`), `jump_manager.py` (`JumpManager`), `s_score.py` (`ScoreTable`, earthquake
  relevance scoring), `data_classes.py` (shared dataclasses), `type_declarations.py` (enums +
  `EtmException`), `logging_config.py`, plus `etm_stacker.py` (compat re-export shim for
  `geode.etm.stacker`). The former `etm_stacker_vce.py` (Variance Component Estimation) was
  removed — see [ADR-0022](../decisions/0022-remove-stacker-vce.md).
- **`data/`** — `solution_data.py` (`SolutionData` ABC / `CoordinateTimeSeries`, loads PPP/DRA/GAMIT
  coordinate series), `etm_database.py` (`save_parameters_db`/`load_parameters_db`), `etm_params.py`
  (`EtmParams`, get/set/validate API).
- **`etm_functions/`** — design-matrix building blocks, each an `EtmFunction` (ABC):
  `polynomial.py` (velocity+), `jumps.py` (mechanical + co-/post-seismic log-decay relaxation,
  the richest of these), `periodic.py` (annual/semiannual), `stochastic.py` (`Stochastic`:
  GLS/collocation colored-noise signal *and* noise, both saved to/restored from the `etms` table
  as a `(2, n)` array per component), `auto_jumps.py` (automatic discontinuity detection).
- **`least_squares/`** — the adjustment engine, see below.
- **`stacker/`** — multi-station spatial stacking, see below.
- **`visualization/`** — `EtmPlotter` + template classes, plus `field_plot/` (interactive Cartopy
  map UI: `FieldVisualizer`, `CartopyRenderer`, `InteractionHandler`, `WidgetManager`).

`geode/etm/test.py` is a dev scratch script, not a pytest module.

## Per-station engine

`EtmEngine` loads `SolutionData`, builds a `JumpManager` (mechanical + auto-detected + earthquake
jumps, the latter scored via `s_score.ScoreTable` using the Gómez et al. 2024 empirical relation,
cached in the `s_score_cache` table), assembles a `DesignMatrix` from
`[PolynomialFunction, PeriodicFunction] + jump_functions` (+ `Stochastic` under
collocation/GLS), and wraps the fit in `EtmFit`. `run_adjustment()` tries cached DB/JSON parameters
first, else calls `fit.run_fit()`.

## Least squares (`least_squares/`)

Three `AdjustmentStrategy` implementations, selected via `AdjustmentModels` config:

- **`RobustLeastSquares`** — iteratively-reweighted LSQ with chi-square pass/fail, outlier
  downweighting past `sigma_filter_limit`.
- **`LeastSquaresCollocation`** — adds a stochastic (collocation) component via Gaussian/Cauchy
  covariance kernels (`ls_collocation.py`).
- **`NoiseCovarianceGLS`** — GLS using a noise covariance estimated in `noise_covariance.py`.
  - **The model:** power laws (α 0.5–1.5), white noise with a (0.5 mm)² floor, and periodic terms.
    The terms are found by the joint harmonic fit (default) or the stepwise grid search
    (`noise_detection` / `-pdet`, threshold `noise_snr_min` / `-snr`).
  - **Outliers:** `RobustLeastSquares` runs first to flag them. They are excluded from both the noise
    model and the GLS fit, and the strategy falls back to the robust fit if the noise model fails.
  - **Positive definiteness:** `cholesky_jitter()` does an escalating-jitter Cholesky when Σ or the
    GLS covariance isn't quite positive definite.
  - **The stochastic signal** is the periodic terms plus the power laws with α ≥ 1.
  - **Diagnostics:** the `noise_model` report (mm) and `PlotETM -plot noise`.
  - **Design records:** ADR-0024 to ADR-0026, ADR-0023 (the MATLAB reference) and
    [checkpoints/2026-12-02-noise-covariance-gls-record.md](../checkpoints/2026-12-02-noise-covariance-gls-record.md).
  - **Off for now:** the Lomb–Scargle periodogram, in every strategy (`compute_periodogram`; see
    known-issues).

Only `noise_covariance.py` has dedicated tests (`test_noise_covariance.py`,
`test_noise_covariance_jitter.py`, `test_noise_covariance_refine.py`) — `EtmFit`, `DesignMatrix`,
and the strategies themselves are untested.

## Stacker (`stacker/`) — spatial field stacking

**Problem:** make velocity / coseismic / postseismic parameters spatially consistent across many
stations' independent `EtmEngine` fits, rather than each station resolving its own
velocity-vs-decay ambiguity in isolation.

`EtmStacker` owns `stations`/`sparse_stations`, a `ConstraintRegistry`, a `GridSystem`, and
assembles/solves a combined normal-equation system (`build_system()` → `solve()`).

- `BaseConstraint` (ABC): `select_stations()` → `(constraining, to_constrain)`; builds one
  `ConstraintEquation` per constrained station via the abstract `_build_k_matrix` hook (implemented
  differently per subclass — not one shared k-matrix builder); auto-links stations <5 km apart;
  `apply_to_normal_equations()` stacks `(ke, kn, ku)` rows scaled by `1/sigma` into `K.T @ K`.
- `InterseismicConstraint` — constraining set = stations with `is_interseismic`, which
  `solve` re-decides each time from the eligibility probe: a station qualifies when its
  velocity sigma, with its own decays free and the co/postseismic ties applied, is within
  0.7 / 1.5 mm/yr (`constraints/separability.py`, ADR-0013); builds Sandwell-Wessel
  horizontal + elastic-load vertical interpolation weights.
- `CoseismicConstraint` / `PostseismicConstraint` — mutual leave-one-out constraints among stations
  sharing a geophysical jump for a given earthquake, built on the `SWOkada` mixin (shared
  leave-one-out interpolation logic) + `FaultGeometry` (Okada patch grid) for physics-based
  regularization. Which stations source a postseismic field is decided by separability
  (`constraints/roles.py`, `Station.postseismic_resolved`). A co- or postseismic parameter
  whose own-data sigma (`roles.own_sigmas`, from the station's own normal equations, with
  its non-separable decays entering as their postseismic ties rather than free) is above
  `source_sigma_limit` (CLI `-src_sig`, 40 mm) is in `Station.undetermined` and is
  never a source: not in the leave-one-out ties, not in the grid field
  (`SWOkada.field_station_list`), not in the plane selection. See
  [decisions/0011-undetermined-parameters-are-not-sources.md](../decisions/0011-undetermined-parameters-are-not-sources.md).
  Both the leave-one-out ties and the drawn field interpolate the sources together with
  zero anchors on the grid nodes just outside the event's region
  (`SWOkada._station_operator`, `sw_okada.region_edge_nodes`), so every co- and postseismic
  field reaches zero at its region's edge. A tie target's co-located twin is not among its
  neighbours. See
  [decisions/0016-zero-anchors-on-region-edges.md](../decisions/0016-zero-anchors-on-region-edges.md).
  An event's postseismic region (`pyOkada.Score.p_mask`) is the 0.45 mm region of its
  coseismic field, on the coseismic region's grid; see
  [decisions/0017-postseismic-region-from-the-field.md](../decisions/0017-postseismic-region-from-the-field.md).
  Row sigmas come from `BaseConstraint.row_sigma`. `PostseismicConstraint` gives its
  non-source rows (`classify_station` `'to_constrain'`) `postseismic_nonsource_h_sigma` /
  `_v_sigma`: 0.3 / 0.9 mm by default, CLI `-ps_ns`. Its source rows keep
  `postseismic_h_sigma` / `_v_sigma` (3 / 9 mm). So a decay a station cannot determine follows
  its field from the event's onset, not only over the station's record. See
  [decisions/0018-nonsource-postseismic-rows-follow-their-fields.md](../decisions/0018-nonsource-postseismic-rows-follow-their-fields.md).
- `PostseismicSumConstraint` (ADR-0014) was removed by
  [decisions/0019-remove-postseismic-sum-constraint.md](../decisions/0019-remove-postseismic-sum-constraint.md):
  the non-source rows above hold the combination it tied. An empty class of that name
  remains in `constraints/postseismic.py` only so older session pickles unpickle;
  `ConstraintRegistry.__setstate__` drops their entry.
- `etm_builder.antenna_gap_conflicts`: a station with an antenna change no more than
  `jump_min_days` epochs from a modelled coseismic step (typically both in one data gap)
  is not added. The free fit cannot separate the two, so either offset ends up in the
  other or in the prefit. Reported as a dropped station with the reason.
- `GapConstraint` (`constraints/gap.py`) -- across a data gap holding several coseismic
  offsets (identical step columns, so the station's data fix only their sum), the sum of
  the offsets must equal the sum of their field predictions (`gap_h_sigma`/`gap_v_sigma`,
  CLI `-gap`). Collected after the coseismic constraints, whose tie rows it sums. See
  [decisions/0012-data-gap-constraint.md](../decisions/0012-data-gap-constraint.md).
- The nodal plane comes from the event's USGS finite-fault model when ComCat has one
  (`constraints/finite_fault.py`: moment-weighted strike/dip of `basic_inversion.param`,
  matched to the nearer catalogue plane; `usgs_fault_planes`, cached per session, one
  timeout when offline). Otherwise `FaultGeometry.determine_plane` picks it by a
  sigma-weighted, smoothed slip fit (10 x 5 patches) to the determined stations'
  horizontal offsets; `FaultGeometry.plane_source` is 'usgs', 'fit' or 'default'.
  `reference_depth` lowers a fault whose top would reach above 1 km. Far-field stations
  rarely tell the planes apart (both give the same double-couple field). The plane matters
  only through the Okada penalty (off by default) and the beachball on the field map.
- `VerticalVelocityConstraint` -- a zero-mean prior on every full station's vertical velocity
  (`vertical_velocity_sigma`, CLI `-vv`); East/North rows carry an infinite sigma and are not
  counted. The only absolute constraint; see
  [decisions/0010-vertical-velocity-prior.md](../decisions/0010-vertical-velocity-prior.md).
- `ConstraintRegistry` applies constraints in a fixed order (interseismic, vertical_velocity,
  coseismic, postseismic, gap), resetting per-constraint caches before each solve. Constraint rows
  are counted per finite-sigma component (`registry.constraint_rows`).
- **Field uncertainty.** Every `EtmStackerField` keeps its observation-to-grid kernels
  (`kernels`, `kernel_columns`), and its sigma is `K C K^T` with C the source stations'
  posterior covariance (`GridSystem.propagate_field_covariance`). The summed slider panels
  (postseismic rate/cumulative, total displacement) get theirs from
  `diagnostics.FieldCovariance`, which forms the cross-field terms once and weights them per
  epoch with the same weights as the values (`diagnostics.decay_weight`, `epoch_weights`).

See [campaign-clustering-elasticity.md](campaign-clustering-elasticity.md) for how `pyOkada` and
`geode/elasticity` back this.

### Sparse-station work — branch-scoped, not on `master`

`Station.is_interseismic` + `EtmStackerConfig.min_time_span`/`min_span_completion` classify a
station as "sparse" in `EtmStacker.add_station()`. On `master`, sparse stations get no owned
normal-equation columns — they're used only by a map-click "predict this sparse station from the
already-solved field" diagnostic (`plot_constrained_sparse_etm`/`_build_sparse_etm_constraints`),
**not** fed back into the solve.

A fuller approach — direct-data-injection for sparse stations into the shared normal equations
(`constraints/sparse.py`) plus Schur-complement-corrected per-station adaptive reweighting
(`constraints/adaptive_weight.py`, removed again on `stacker_role_selection` once it no longer
prevented any instability -- see `checkpoints/2026-11-28-stacker-switch-cleanup.md`) — was
implemented on branch **`stacker_refactor`**
(commits `531d72c`, `2e2f83a`, `1894054`, 3 commits ahead of a common ancestor shared with
`master`) but is **not merged**. The commit that *is* on `master` in that lineage
(`ec6f0ff`, "Add sparse station filtering, map display, and prediction testing") deliberately kept
only the detection/plotting groundwork and reverted the constraint-building code, leaving
`geode/etm/stacker/sparse_station_constraints.md` as a **forward-looking spec**, not documentation
of shipped code. That spec records three rejected design attempts (per-epoch uniform weight;
OLS-per-phenomenon reduction, which loses velocity/postseismic correlation; `h_sigma` folded into
per-epoch variance, which crushes post-earthquake weighting) and recommends re-implementing the
per-epoch approach, with co-located-station dedup and a smoothing-tolerance term still undecided.

See [decisions/0001-sparse-station-stacking-approach.md](../decisions/0001-sparse-station-stacking-approach.md)
for the reasoning behind why pure reweighting can't fix this, carried over from prior investigation.

## Legacy relationship

- `pyETM.py` — legacy, do not modify (see [overview.md](overview.md)). Still imported directly by
  several `com/*.py` scripts; `pyStack.py` imports from it too.
- `pyStack.py` — legacy but **still actively used**, not superseded by `geode/etm/stacker/` (it
  solves a different problem: polyhedron/network combination across a day's subnetworks, not
  spatial stacking of ETM parameters). `com/DRA.py` uses the new `geode.etm` engine *and*
  `pyStack.Polyhedron`/`np_array_vertices` together.

Import split across `com/*.py` (useful when deciding which engine a given CLI touches):

- New `geode.etm.*` only: `AlterETM.py`, `EtmStacker.py`, `CreateEtmFunctions.py`,
  `PrintVelocities.py`, `PlotETM.py`.
- Legacy `pyETM` only: `FixPlate.py`, `PlotMapView.py`, `QueryETM.py`, `TrajectoryFit.py`,
  `NEQStack.py`.
- Mixed: `Stacker.py` (both `pyETM` and `pyStack`), `DRA.py` (new engine + `pyStack`).
