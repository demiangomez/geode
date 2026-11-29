# Known Issues: Doc/Code Drift, Dead Code, Gaps

Technical findings only — purely factual, no session narrative. Append new findings as they're
confirmed; remove an entry once it's actually fixed (and note the fix in a checkpoint, not here).

## Naming drift: Parallel.GAMIT → GeoDE (mostly fixed 2026-11-13)

The project was renamed from "Parallel.GAMIT" to "GeoDE," and further restructured from an even
older `pgamit` package layout. Most of the fallout was fixed as part of the knowledge-base
initiative (see `knowledge/checkpoints/2026-11-13-knowledge-base-bootstrap.md`):

- `docs/modules.rst` toctree title fixed ("Parallel.GAMIT" → "GeoDE").
- `docs/pgamit.rst` renamed to `docs/geode.rst` (its toctree reference in `modules.rst` said
  `geode`, but the file was literally named `pgamit.rst` — a broken toctree entry). Dead entries
  removed (`geode.StationList`, `geode.cluster`, `geode.dbConnection_old`, `geode.plots`, and an
  entire stale `pgamit.*` series pointing at a package that no longer exists). 11 entries with a
  confident current 1:1 top-level equivalent were renamed (`pyOTL`, `pyOkada`, `pyOptions`,
  `pyPPP`, `pyParseAntex`, `pyProducts`, `pyRinex`, `pyRinexName`, `pyRunWithRetry`, `pyStack`,
  `snxParse`).
- `docs/com.rst` had 2 dead entries (`CompareDBs`, `gamit_stats` — neither corresponds to a real
  `com/` script) removed, and 10 real scripts that had never been documented added
  (`CampaignPlanner`, `ConvertMetadata`, `CreateEtmFunctions`, `EtmStacker`, `MergeStation`,
  `ModelProcessing`, `PrintVelocities`, `StationKmz`, `StationReport`, `SyncMetadata`). The newly
  added entries only have the `.. automodule::` block, not the `.. sphinx_argparse_cli::` block
  the other entries have — **someone should verify each of these 10 scripts actually exposes a
  `main()` function matching the expected signature before adding that block** (not verified here).
- `README.md`'s "Support" link fixed (`Parallel.GAMIT` → `geode`).

**Deliberately deferred, not done:** `docs/geode.rst` still only documents flat `geode/` modules
(as it always did) — it has no entries at all for the `etm/`, `gamit/`, `metadata/`,
`campaign_planner/`, `clustering/`, `elasticity/`, `reports/` subpackages (60+ files). A handful of
entries with no confident current equivalent were deleted rather than guessed at
(`pyGamitConfig`/`pyGamitSession`/`pyGamitTask`/`pyGlobkTask` — now `geode/gamit/*`;
`pyStation`/`pyStationInfo`/`pyZTD`/`pyParseZTD` — now `geode/gamit/station.py` /
`geode/metadata/station_info.py` / `geode/gamit/ztd.py` / `parse_ztd.py`; `pyVoronoi`,
`pyTerminal`, `pyTrimbleT0x`, `pyStatic1d`). A proper fix is to run `sphinx-apidoc` fresh against
the current `geode`/`com` packages (Sphinx isn't installed in this environment, so this wasn't
attempted) and manually re-merge the `sphinx_argparse_cli` blocks per `com/` script, since
`sphinx-apidoc` doesn't know about those custom directives.

## Repo hygiene

- Two stale duplicate `*.egg-info` directories exist: `geode.egg-info` (old package name `geode`)
  alongside the current `geode_gnss.egg-info` (`geode-gnss`, matching `pyproject.toml`). Both are
  gitignored build artifacts — harmless, but `geode.egg-info` is leftover cruft from before the
  PyPI package rename and can be deleted without consequence whenever someone's cleaning up.

- `com/EtmStacker.py --help` currently crashes before argparse even runs: `geode/etm/stacker/stacker.py:9`
  does `import numpy.linalg.linalg`, a private submodule numpy 2.x removed (`ModuleNotFoundError:
  No module named 'numpy.linalg.linalg'`). Found incidentally while verifying the CLI help-formatting
  fix below (`SmartHelpFormatter`) on every `com/` script — unrelated to that fix (confirmed via
  `git diff`: this file wasn't touched) and not fixed here. The call site needing the actual numpy
  symbol should import it from `numpy.linalg` directly instead.

## NumPy 2.x migration fallout (numpy 1.26.4 -> 2.4.6, commit 3c65737)

- `geode/pyETM.py:2311-2334` (`process_covariance`) has the same bug that was fixed in
  `geode/etm/least_squares/least_squares.py:1147-1170`: `cov = np.zeros((3, 1))` makes each
  `cov[k]` a 1-element 1-D array rather than a scalar, and assigning that into a true scalar slot
  (`self.covar[0, 1] = cov[0]`) raises `ValueError: setting an array element with a sequence.`
  under numpy>=2.x (numpy 1.x silently squeezed it). **Not fixed** — `pyETM.py` is legacy and must
  not be modified (see `CLAUDE.md`). Hits whenever `NoiseCovarianceGLS` output chi2/dof check
  triggers the N/E/U covariance step on a station processed through the legacy path (e.g. old
  `PlotETM.py` call paths still wired to `pyETM.py` instead of `geode/etm/`).
- No test in `geode/tests/` exercises `process_covariance` / `NoiseCovarianceGLS`'s
  N-E/E-U/N-U covariance step directly, which is why this wasn't caught until it was hit live for
  station `igs.rmbo`. Worth adding regression coverage for `LeastSquares.process_covariance` with
  non-trivial per-component outlier flags.
- `np.row_stack` (deprecated alias for `np.vstack`) is still used in `com/NEQStack.py`,
  `com/FixPlate.py`, and `geode/pyStack.py`. It still works in numpy 2.4.6 (emits
  `DeprecationWarning`) but is scheduled for removal in a future numpy release. Low priority —
  `pyStack.py` is legacy-but-load-bearing (see `knowledge/architecture/etm-stacker.md`), and the
  `com/` call sites are simple one-line swaps to `np.vstack` whenever someone's in that code.
- A grep sweep for other numpy 2.0 breaking changes (removed scalar aliases like `np.float`/
  `np.int`/`np.bool`/`np.object`/`np.string_`/`np.unicode_`, removed `np.product`/`np.alltrue`/
  `np.msort`, `copy=False` semantics, `np.matrix`, `ndarray.newbyteorder`, private `np.core`
  imports) found no other hits as of 2026-11-16. Full test suite (`pytest geode/tests`) passes
  (208 passed, 127 skipped) after the `least_squares.py` fix.

## Dead/broken code

- `geode/elasticity/elastic_gridder.py` imports `from elastic_interpolation import
  interpolate_at_points` — missing the `geode.elasticity.` package prefix (the function does exist,
  just at the wrong import path). Would raise `ModuleNotFoundError` if ever executed. Currently
  dead: no other module in the repo imports `elastic_gridder`.

## Doc/code drift

- `geode/metadata/DESIGN.md`'s "Trust model" section (per-source auto-apply trust tiers, e.g.
  official IGN-Ar/RAMSAC logs auto-applying INSERT/UPDATE) is **not implemented**. Current code
  applies pending INSERT findings uniformly regardless of source
  (`com/StationInfoEdit.py --apply-pending`). See
  [architecture/metadata-llm-pipeline.md](architecture/metadata-llm-pipeline.md).
- `AdjustmentResults.spectral_index_stochastic_noise` (`geode/etm/core/data_classes.py`) is
  mislabeled: it's set from `compute_plomb(results.stochastic_signal, ...)`
  (`geode/etm/least_squares/least_squares.py`, `NoiseCovarianceGLS.adjust()`), i.e. it's the
  spectral index of the collocation-predicted **signal**, not the noise. This predates (and is
  distinct from) the `stochastic_noise`/`stochastic_signal` split added 2026-11-16 (see
  [checkpoints/2026-11-16-stochastic-signal-noise-split.md](checkpoints/2026-11-16-stochastic-signal-noise-split.md));
  not renamed here to avoid an unrelated behavior change to existing JSON/report consumers of that
  field name.

## Stale references after dbConnection.py migration split (2026-11-20)

- `database/migration_plan_engine_table_naming.md` (pending, not-yet-applied plan for the
  `gamit_soln`→`soln_gamit`/`ppp_soln`→`soln_gpspace`/`stacks`→`stacks_gamit` rename) references
  specific `geode/dbConnection.py` line numbers (e.g. "line 836", "lines 150-172", "lines 254-292",
  "lines 294-330") and describes "replacing in place" specific blocks inside the old monolithic
  `_run_db_migrations()`. That function was split into one file per migration under
  `geode/database_migrations/NNN_name.py` (see
  [architecture/database-schema.md](architecture/database-schema.md)); the line numbers are now
  wrong and the "replace this block in place" instructions should instead mean "edit
  `009_create_gamit_antenna_residuals.py`/`010_create_ppp_antenna_residuals.py`/
  `005_ppp_soln_hash_to_bigint.py`". Not rewritten here — whoever picks up that plan should update
  its file/line references against the current `geode/database_migrations/` layout before
  following it literally.

## Modern ETM module: no VERSION-based cache invalidation outside JumpFunction (2026-11-21)

`geode/etm/data/etm_database.py`'s `load_parameters_db()` decides whether to reuse a station's
stored `etms` parameters purely by comparing a hash sum against what's currently computed
(`geode/etm/data/etm_database.py:57-68`). As of
[ADR-0007](decisions/0007-postseismic-decay-natural-log.md), `JumpFunction.rehash()`
(`geode/etm/etm_functions/jumps.py:303-307`) folds in `VERSION` (tied to the installed package
version via `setuptools_scm`, so it changes on every commit), matching the pattern the legacy
`pyETM.py` has always used. `PeriodicFunction.rehash()` (`etm_functions/periodic.py:145-148`),
`PolynomialFunction.rehash()` (`etm_functions/polynomial.py:95-98`), `StochasticFunction.rehash()`
(`etm_functions/stochastic.py:70-`), and `SolutionData.compute_hash()`
(`geode/etm/data/solution_data.py:291-304`) still do not — their hashes depend only on
config/data characteristics, never on code version. A logic change to any of those function types
(e.g. a periodic-model formula change) will not auto-invalidate stored parameters; they'll be
silently reloaded as if nothing changed. Scoped out of ADR-0007 deliberately (that change only
needed jump/decay parameters invalidated); revisit if another logic change to one of those four
needs the same treatment.

## Postseismic grid files predate the natural-log decay switch (2026-11-21)

`com/TrajectoryFit.py` and `com/PlotMapView.py` read previously-computed postseismic
amplitude grids from disk (`np.loadtxt(g)`, see `com/TrajectoryFit.py` around line 293) and feed
them into a fresh ETM as a fixed external model (`postseismic=[...]` kwarg, consumed by
`pyETM.ETM.apply_postseismic_model`, `geode/pyETM.py:2090-2110`). Grid files produced before
[ADR-0007](decisions/0007-postseismic-decay-natural-log.md) encode amplitudes in the old log10
basis; nothing detects or converts this — a grid generated pre-change, fed into the post-change
code, is silently off by ~ln(10) ≈ 2.303 for that term. No DB hash covers this path since it's a
file, not an `etms` row. Anyone rerunning those scripts with an older grid needs to regenerate it
first.

## Dependency bookkeeping

- `pyproject.toml` and `environment.yml` both declare dependencies independently; nothing keeps
  them in sync automatically. When adding/removing a dependency, update both or expect drift.

## Database

- `run_db_migrations()` (`geode/dbConnection.py`) is the only schema-change mechanism and has no
  version table — purely existence-checked idempotent DDL. Verify its call site is actually active
  before assuming new migrations will run; it has been observed commented out in the past.
- `gamit_antenna_residuals`'s FK to `gamit_stats` (`(project, subnet, year, doy, system)`) only
  declares `ON DELETE CASCADE`, not `ON UPDATE CASCADE` — the same shape that caused
  `ppp_antenna_residuals` -> `ppp_soln` to crash `station_merge` (fixed 2026-11-13, see
  [checkpoints/2026-11-13-ppp-antenna-residuals-fk.md](checkpoints/2026-11-13-ppp-antenna-residuals-fk.md)).
  Currently harmless because `gamit_stats` is not in `station_merge.TIME_TABLES` and nothing
  `UPDATE`s its key columns in place. Revisit if `gamit_stats` ever becomes mutable by a
  merge-like code path.

## ETM Stacker: interseismic field observability

Confirmed 2026-11-25 on the Ecuador stack (branch `stacker_refactor`, 31 full stations,
`-s_score 7.3`); see
[checkpoints/2026-11-25-interseismic-observability.md](checkpoints/2026-11-25-interseismic-observability.md).

- **Exactly one station (`ecu.qui2`) carries no postseismic term at all.** Every other
  velocity in the network is entangled with a decay amplitude only the postseismic model
  can supply, so the interseismic field is not observable independently of that model. This
  is a property of the network and the earthquake catalogue, not of any one code path, and
  it is not currently reflected anywhere in the reported covariance.
- **`etm_builder.create_station`'s `is_interseismic` test is a data-availability proxy for a
  model-adequacy question** ("does this station have clean pre-event data" standing in for
  "is its velocity the interseismic rate"). It is too generous when a pre-onset decay column
  has been dropped from the fit — the transient's gradient moves into the velocity and the
  station is promoted anyway — and it saturates to zero eligible stations as the earthquake
  catalogue gets more complete. Lowering `-s_score` from 7.3 to 7.0 takes the eligible set
  from 3 to 0.
- **`validation.max_condition_number` does not catch velocity/decay collinearity.**
  `ecu.jnec` reached a design-matrix condition number of 7.0e6 against a threshold of 15 in
  the stacker (8 on the standalone `PlotETM`/`PrintVelocities` path) without the check
  firing, producing a velocity of -3507/+3946/+3672 mm/yr with postseismic amplitudes of
  +576 m / -2071 m / +1656 m cancelling each other.
- **Session pickles predating the 2026-11-24 `master` merge cannot be loaded.** `3aacd4b`
  renamed `etm_functions/stochastic_signal.py`/`StochasticSignal` to
  `stochastic.py`/`Stochastic`, and `Stochastic.p.params` changed shape, so a module alias
  is not sufficient. Rebuild affected `.pkl` sessions rather than shimming them.

## ETM Stacker: weighting and catalogue (2026-11-25)

Confirmed on the Ecuador stack (branch `stacker_refactor`); see
[checkpoints/2026-11-25-gls-outlier-weighting.md](checkpoints/2026-11-25-gls-outlier-weighting.md).

- **`EtmStackerConfig.post_seismic_back_lim` is an absolute `Date(1990, 1)`, not a window.**
  `jump_manager.py:74-77` branches on the type: a `Date` is used verbatim, an int is
  subtracted from the station's own `date_min` (`ModelingParameters`' default, `365 * 5`).
  So every station in a stack admits catalogue events back to 1990 regardless of when it
  came online, and `earthquakes_cherry_picked` additionally admits them without the
  per-station magnitude check. `bra.amta` (799 solutions, 2015-036 to 2017-332) receives
  decay columns for events in 1994, 2001, 2005 and 2007 — flat over its own span and
  collinear with each other and the intercept. The unresolvable-event drop
  (`assign_postseismic_roles`) and `etm_builder.sync_geophysical_jumps` both clean up after
  this rather than preventing it.
  A per-station window, or a floor tied to the network's validity epoch, is the real fix.
  The drop only reaches the ETMs that exist when it runs: a sparse station's free fit is
  never subject to it, and any ETM rebuilt from the config afterwards re-admits every
  dropped event. Three sites have needed the drop replayed explicitly so far
  (`diagnostics._run_constrained_etm`, sparse free fits, and
  `earthquake_catalog._recompute_affected_stations`); a per-station window would remove the
  need for all of them. See
  [checkpoints/2026-11-26-stacker-ordering-audit.md](checkpoints/2026-11-26-stacker-ordering-audit.md).
- **`interpolate_field` and `predict_seismic_deformation` docstrings misstate the
  covariance order.** Both return `concatenate((en_cov, nu_cov, eu_cov))`, while the
  docstrings say `"en, e-u, n-u"` and `"en, eu, nu"` respectively. Harmless at present --
  `field_visualizer` reads index 0 (E-N) only -- but any future consumer of index 1 or 2
  will be wrong. `col.abcc`, `col.abpd`, `col.gara` and `col.zarz` carry decay columns for
  1991/1992/2004 events against data that starts in 2020.
- **A rank-deficient design discards the entire model, not the offending columns.**
  `least_squares.py:1069-1079` catches `DesignMatrixException` by setting
  `FitStatus.UNABLE_TO_FIT`, blanking `results`, and setting `fit = False` on *every*
  function — polynomial and periodic included. A station with one unresolvable decay
  column therefore reports "Not enough solutions to fit an ETM" and plots blank even with
  a complete time series. The message names the wrong cause.
- **The JSON cache quantizes the GLS noise model, so `-load_json` and GLS are mutually
  exclusive.** `etm_engine.py:~389` serializes with `round_digits=6`;
  `noise_covariance_lag` is in m² (order 1e-6, set in `least_squares.py:784` as
  `nm.c_lag_final / s ** 2`) and is absent from `no_round_fields`, so rounding destroys
  positive-definiteness — observed min eigenvalue -8.6e-05, failing as
  `ecu.abec E is not positive definite even with a jitter of 1`. `stochastic_signal` and
  `stochastic_noise` carry the same units and are also absent from the list. The comment
  one line above the assignment ("in mm: the JSON output rounds to 6 decimals") shows the
  rounding was designed for mm-unit diagnostics and then applied to an m²-unit array.
- **The stacker does not use the estimated inter-component covariance.** `master`'s
  `4f45d96` added N-E/N-U/E-U cross-covariance (`EtmFit.cross_covariance`), but
  `normal_equations._create_normal_equations` loops `for i in [1, 0, 2]` building an
  independent `N` per component, and `_build_base_normal_equations` lays those out as three
  separate diagonal blocks. There is also no cross-*station* term anywhere, by construction,
  so common-mode error is invisible to the weighting.

## ETM Stacker: grid_spacing is not purely cosmetic (2026-11-26)

`EtmStackerConfig.grid_spacing` nominally controls the interpolation/display grid, and
nothing in the solve reads the interpolated field -- `self.fields` is built after
`solve()` and consumed only by `diagnostics.py` (the map, and the sparse stations'
diagnostic ETM constraints) and by `do_export`/`do_test`. Station parameters come from the
normal equations, and the constraint equations use station-to-station coefficients
(`compute_constraint_coefficients`), not the grid.

It leaks in anyway, by one path: `grid_system.create_from_stations` sets
`pad_deg = (grid_spacing / 2 * 4) / 111`, so the grid's lon/lat extent depends on the
spacing; `_compute_spline_responses` derives `length_scale` from that extent
(`max - min ... / 50`) and the spline tension `p` from `length_scale`; and `p` is what
builds `stations_vertical_response` and the `av` block of the SW-Okada system, both of
which enter the solve.

Measured on the Ecuador stack (velocities against the 25 km result):

| grid_spacing | grid points | sqrt(var) | median change | max change |
|---|---|---|---|---|
| 25 (default) | 2909 | 1.0117 | - | - |
| 35 | 1612 | 1.0117 | 0.053 | 0.089 mm/yr |
| 50 | 921 | 1.0117 | 0.215 | 0.335 mm/yr |
| 75 | 497 | 1.0117 | 0.384 | 0.609 mm/yr |

`sqrt(var)` does not move, so this is not a fit-quality change -- it is the spline tension
being silently reparameterised. Deriving `length_scale` from the station extent instead of
the padded grid extent would make the grid a pure display parameter; that is a one-time
change in results and has not been made.

## matplotlib is capped below 3.10 by ContourSet.collections (2026-11-26)

`geode/etm/visualization/field_plot/field_visualizer.py` tears down its contour artists
through `ContourSet.collections` (lines 789 and 834). That attribute was deprecated in
matplotlib 3.8 -- the warning says "will be removed two minor releases later" -- and is
gone in 3.10, so `pyproject.toml` and `environment.yml` both cap matplotlib at `<3.10`.

The replacement is to remove the `ContourSet` itself: since 3.8 it is a single
`Collection`, so `cs.remove()` does what the loop over `cs.collections` was for. Doing
that lifts the cap. Until then the project cannot move to matplotlib 3.10 or later.

The lower bound, `>=3.8.4`, is the version the project is developed and tested on
alongside its pinned `numpy==2.4.6`. Earlier 3.8.x releases are untested against numpy 2
rather than known to fail; PyPI metadata does not distinguish them, since every 3.8.x and
3.9.x wheel declares only `numpy>=1.21`.


## The completeness gate can still remove the only stations that resolve an event

The unresolvable-event drop (now `earthquake_catalog.assign_postseismic_roles`) used to
count resolving stations over `self.stations` while demoting over `self.stations + self.sparse_stations`, so an
event only sparse stations could resolve was dropped and those same stations lost the
column. The asymmetry is no longer silent -- `assign_postseismic_roles` scores the sparse
stations too (`roles.sparse_resolvers`), names them in the per-event table and warns when
a dropped event has enough sparse resolvers to have survived -- but it is still real:
a sparse station owns no decay parameter, so it cannot keep an event alive however long
its record is.

Measured on the Ecuador stack at mag >= 6.5: `usp000fmtk` (2007.69, M6.8) has four sparse
stations that caught the onset with 18 years of post-event record (col.buen, col.cali,
col.popa, col.tuma). The fix is not in the drop rule, which is behaving correctly given
the partition -- it is that `min_span_completion` should not be making the partition. See
`knowledge/checkpoints/2026-11-27-postseismic-role-selection.md`.

## `etm_builder.build_station_job` ignores the config file its caller opened

The parallel worker opens its own database handle with a hardcoded relative path,
`Cnn('gnss_data.cfg')` (`etm_builder.py:504`), rather than being handed the connection
details the parent process used. `EtmStacker` scripts that pass an explicit config (for
example `Cnn('/home/demian/pg_osu/gnss_data.cfg')`) therefore build every station
successfully at `parallel_workers=1` and fail every one of them at `parallel_workers>1`,
unless a file called `gnss_data.cfg` happens to sit in the working directory. The failure
surfaces as `worker exception ... FileNotFoundError: gnss_data.cfg` repeated once per
station, and the run then continues with zero stations rather than stopping.

Two things to fix: pass the config path through the job tuple, and make
`add_stations_parallel` abort rather than report an empty stack when every worker raised.

## `build_etm` writes diagnostic plots to `./production/` without creating it

`etm_builder.build_etm` sets `plotting_config.filename` to
`./production/{network}.{station}_unconstrained` (line 330) and
`./production/{network}.{station}_stacker` (lines 366, 404), then plots. If the working
directory has no `production/` subdirectory the save raises `FileNotFoundError`, which in
a parallel run is caught as a worker exception and drops the station entirely -- a
diagnostic side effect deciding whether a station enters the stack. The directory should
be created on demand, or the plot skipped when it cannot be written.

## `determine_plane` still uses the unpaid far-field force balance

**Where:** `fault_geometry.FaultGeometry.determine_plane`, through the `force_balance`
default of `_compute_sw_okada_system`

ADR-0009 replaced the far-field force balance in both SWOkada systems (the field kernels
and the leave-one-out tie coefficients) with a paid form: one compensating source keeps
the square system square, so the balance and the station fit both hold exactly. Plane
selection still builds its systems with the old penalty form:

- `mu_h * C_h.T @ C_h` at `N >= _FORCE_BALANCE_MIN_SITES` (16), with
  `mu_h = 1e4 * ||ah.T @ ah||_F / (2N)` -- effectively a hard constraint spending degrees
  of freedom the square system does not have. Used for the field interpolation, the same
  penalty missed its own stations by up to 36.8 mm on ~20 mm amplitudes (usp0008ssb).
- `mu_z * C_z.T @ C_z` at every N -- on a small cluster it degenerates into a vertical
  zero-tie (leave-one-out vertical weights summing to 0.0002 when the ties used it).

It only chooses between the two nodal planes, by horizontal RMS, so it affects which plane
is used rather than any amplitude directly. It was left alone so that removing the
measurement switches stayed behaviour-preserving. Open question: does any event's plane
choice change if determine_plane uses the compensated balance?

## Constraining a square Green's-function interpolation costs the fit, exactly

**Where:** `geode/etm/stacker/constraints/sw_okada.py`, `fault_geometry.py`

The SW-Okada interpolation solves for one body force per site, so it is square: 3N body
forces against 3N station displacements. It inverts, and it reproduces every station
exactly. Two consequences that are easy to get wrong:

- **A condition added as rows costs degrees of freedom one for one.** The far-field force
  balance is 3 rows, so it leaves the system overdetermined by 3 -- which is the whole of
  its 77% station misfit, not a property of the physics. Give back the 3 unknowns (see
  ADR-0009) and it is free.
- **A condition added as pseudo-SITES is inert.** Each site adds a column as well as a
  row, so the system stays square and satisfies the condition exactly at any weight. A
  zero-amplitude boundary tie built that way gave identical fields at weights 0.25 through
  16.

Two further traps in the same place, both of which look like the constraint working:

- The SW regularization offset is derived from the median site spacing, so added sources
  on a dense ring collapse it (78-114 km to 12-40 km here) and rewrite the field
  everywhere, not just near them. Pass `local_reg` explicitly from the real stations.
- Sampling the field at the grid point nearest a station is not a reproduction metric. At
  25 km grid spacing it reported 0.5 -> 14 mm of misfit for a field that reproduces every
  station exactly. Evaluate the forward operator at the station's own coordinates.

## A leave-one-out tie with a single neighbour is not an interpolation

**Where:** `sw_okada._compute_interpolation_coefficients` with `N_other == 1`, i.e. an event
with exactly two constraining stations once co-located stations are merged

With one neighbour there is nothing to interpolate: the tie's weight is the Green's
function at the separation divided by its value at zero distance. It comes from the
Green's function, not from data.

- **Horizontal:** the SW Green's function grows like ln(r), so the weight is above 1 and
  grows with separation -- 1.47 at 13 km, 2.65 at 156 km, 2.67 at 218 km, 2.92 at 402 km,
  3.13 at 658 km on the Ecuador stack.
- **Vertical:** the spline Green's function is exactly 0 at zero distance, so the
  one-source block is singular and the weight is 0.

Each station of the pair gets one such tie from the other, `A = w*B` and `B = w*A`. Unless
`w = 1` both can only hold at `A = B = 0`, so every such pair is pulled toward zero
amplitude.

Affected on the Ecuador stack (8 constraints, 15 ties): usp0004zbt and usp0005fha
(col.buen / col.neva), usc000f4ij (col.neva / col.tuma), usp00089q2 and usp000e09h
(per.iqts / ecu.ljec), usp000fmtk (col.popa / col.psto, coseismic), us7000pv06 (ecu.esec /
ecu.esmr, coseismic), and one of usp000fsnz's three ties -- igs.riop predicted from ecu.qui1
and ecu.qui2, which are the same site.

**Left as they are, deliberately.** Two fixes were measured:

- A compensator at `N_other == 1` gives weights of 0.07 - 0.59. Still not 1, so the pair is
  still pulled toward zero, by an amount set by where the compensator was placed.
- Dropping the tie lets the amplitudes of events long before the data blow up: usp0004zbt
  col.buen 0.3 -> 3582 mm and col.neva 0.1 -> 2123 mm, usp0005fha the same with the
  opposite sign (the two cancel), usp00089q2 ecu.ljec vertical 6 -> 282 mm. Stations that
  borrow from those pairs inherit it (ecu.tsec 2 -> 138 mm), moving vertical velocities by
  up to 11 mm/yr, while the overall fit does not change -- the data cannot tell those
  amplitudes apart.

The root cause for those events is that both stations started recording 6 - 14 years
after the event, so over their data the decay is almost a straight line: separability
0.010 - 0.012 for col.buen, col.neva and ecu.ljec, against a cutoff of 0.01. They are the
"transient long before the data starts" case and arguably should not be estimated at all;
raising `postseismic_role_tolerance` would drop them, but it changes which events every
station carries and needs its own measurement. Until then these ties, wrong as an
interpolation, are what holds those amplitudes near zero. Where the pair does resolve the
event (usc000f4ij, inside the data; riop's tie for usp000fsnz) dropping the tie moved
amplitudes by tens of mm or less.

## `test_pyrinex_header.py` fails when run from the repository root

Eight tests fail with `FileNotFoundError` on `production/rinex/<uuid>/<file>.log`: the code
writes a per-run log under `./production/rinex/<uuid>/` and that directory is never created.
`./production/` itself exists. Same family as the `build_etm` entry above. Observed
2026-11-28 with `pytest geode/tests` (292 passed, 189 skipped, 8 failed).


## The field plot's linked zoom undoes scripted zooms under a non-interactive backend

`FieldVisualizer._setup_linked_zoom` copies each panel's new limits to the other two and
calls `fig.canvas.draw_idle()`. On a GUI backend that draw is deferred, so the toolbar's
zoom (x and y limits set, then one draw) works. On Agg -- headless scripts, saving a zoomed
figure -- `draw_idle` draws immediately, inside the `xlim_changed` callback, before
`set_ylim` has run. The panels are `adjustable='datalim'` with a fixed aspect, so that draw
widens x back out to match the old y range and the zoom is lost. A script that wants a
zoomed figure has to set both limits on every panel with `_syncing_views = True` first.
Observed 2026-11-28 while checking that the focal-mechanism beachball keeps its size.


## The constraint table never flags a zero-tied constraint

`ConstraintRegistry.collect_all_constraints` builds each table row as
`[type, event, relax, from, tied, equations, h/v sigma, note]` and then looks for
`'ZERO-TIED'` in `r[6]`, which is the sigma column; the note is `r[7]`. The warning that
lists zero-tied constraints after the table therefore never fires. The note column itself
is correct. Observed 2026-11-28 while adding the vertical-velocity constraint.


## `determine_plane` picks the steep plane for Pedernales, and Okada faults can breach the surface

`FaultGeometry.determine_plane` fits each nodal plane to the stations' own jump estimates,
unweighted, and keeps the lower horizontal misfit. Undetermined offsets (gap at the onset,
metre-level values at ecu.qui1 and col.popa) dominate that misfit, and for Pedernales it
picks plane 0 (183/75) over the interface (26/16). Leave-one-out prediction picks the
interface. Separately, `_compute_okada_horizontal`/`_vertical` pass the event depth with
each patch's up-dip offset and ignore the per-patch depths `_build_patch_grid` computes, so
a steep plane reaches above the ground (Pedernales plane 0 top at -3.1 km, usp000d8gx at
-0.2 km), where Okada 1985 does not apply. It uses the Okada penalty at its defaults (10/5)
although every constraint has it at 0. Consumers: the (disabled) penalty and the beachball
highlight. See `checkpoints/2026-11-29-okada-reassessment.md`, finding 4.

## Interpolation sources include parameters their own data cannot determine

10 of 58 coseismic and 11 of 121 postseismic constraining station-entries have a singular
own system on the Ecuador stack. Coseismic makes every station with a jump a source, so a
gap at the onset makes one; postseismic role selection scores each decay alone and misses
several decays collinear in one record. The SW interpolant is exact, so such a source drives
every prediction near it. See `checkpoints/2026-11-29-okada-reassessment.md`, finding 1.
