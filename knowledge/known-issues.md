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

## `ScanArchive.py`: undefined name `station_info` (found 2026-11-17)

`pyflakes com/ScanArchive.py` reports `undefined name 'station_info'` in the RINEX scan (the
`StationInfo(... Rinex.date, h_tolerance=...)` call) and a few lines later: the module imports
`StationInfo` and `StationInfoException` directly, and only `stninfo_insert` imports
`geode.metadata.station_info as station_info` locally. Present on `master` (548 and 620 at
d00aaab). Those paths raise `NameError` when they run. Not fixed: out of scope of the station
package work.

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
  from 3 to 0. The eligibility probe overrides it at every solve while either interseismic
  velocity-sigma limit is set (the default, ADR-0013); the proxy decides only with both at 0.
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
diagnostic ETM constraints) and by `do_export` (`do_test` and `do_overlay` compute each
field's parameter from the interpolation coefficients, `geode/etm/stacker/prediction.py`,
since 2026-12-01). Station parameters come from the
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
  16. That exactness is what the zero anchors rely on (ADR-0016): they need no weight.

Two further traps in the same place, both of which look like the constraint working:

- The SW regularization offset is derived from the median site spacing, so added sources
  on a dense ring collapse it (78-114 km to 12-40 km here) and rewrite the field
  everywhere, not just near them. Pass `local_reg` explicitly from the real stations.
- Sampling the field at the grid point nearest a station is not a reproduction metric. At
  25 km grid spacing it reported 0.5 -> 14 mm of misfit for a field that reproduces every
  station exactly. Evaluate the forward operator at the station's own coordinates.

## Co-located stations tied only to each other (fixed 2026-11-29)

**Where:** `sw_okada._compute_interpolation_coefficients`

**Fix:** a leave-one-out target that is itself a source no longer has its co-located twins
among its neighbours (`sparse.drop_colocated_with`). Measured on the Ecuador stack:

- igs.qui3 is predicted from coec 0.34, foec 0.27, riop 0.21 and psto 0.04.
- Quito's 2016 decays went from 42.1 / 14.5 / 1.5 mm to 18.3 / 4.2 / 2.4 mm, and their
  East sum from -27.6 to -23.1 mm.
- The stations that borrow from Quito followed, for example ecu.epec's Pedernales decay
  36.1 -> 16.3 mm.
- Quito's East velocity changed by -0.9 mm/yr, and sqrt(VUW) from 1.01299 to 1.01313.
- With zero anchors on top, the split moved by at most 4 mm, against 20 mm without the
  fix.

The original problem, as found:

`dedup_colocated_stations` merges co-located stations among the neighbours of a
leave-one-out tie, but the target's own twin stays in that list. igs.qui3 is predicted
from igs.qui4, 0 km away, with weight 1.00 and 0 on every other station, and the reverse
(us10005i9n, us100062hg, us20005j32 on the Ecuador stack). `qui3 = qui4` holds whatever
the pair's common value is, so the pair is tied to nothing else in the network.

For the three 2016 decays at Quito only their sum is determined by the data. The split
among them is free, and any change to the ties moves it. With zero anchors in the ties
(experiment, 2026-11-29) it went from Pedernales 42.1 / us10005i9n 14.5 / us100062hg
1.5 mm to 27.7 / 20.2 / 20.4 mm. The East sum barely moved (-27.6 -> -27.1 mm), and
us100062hg's two-source field peaked at 16 mm because Quito was one of its sources.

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

**Resolved where the event's region has an edge on the grid (ADR-0016).** With zero
anchors a single-neighbour tie interpolates the neighbour and the zero ring. It is still
not 1, and the pair is still pulled toward zero, but by geometry rather than by the
Green's function's growth. Where a region has no edge on the grid, the tie is unchanged.

Before the anchors the ties were left as they were, deliberately. Two fixes were
measured:

- A compensator at `N_other == 1` gives weights of 0.07 - 0.59. Still not 1, so the pair is
  still pulled toward zero, by an amount set by where the compensator was placed.
- Dropping the tie lets the amplitudes of events long before the data blow up: usp0004zbt
  col.buen 0.3 -> 3582 mm and col.neva 0.1 -> 2123 mm, usp0005fha the same with the
  opposite sign (the two cancel), usp00089q2 ecu.ljec vertical 6 -> 282 mm. Stations that
  borrow from those pairs inherit it (ecu.tsec 2 -> 138 mm), moving vertical velocities by
  up to 11 mm/yr, while the overall fit does not change -- the data cannot tell those
  amplitudes apart.

usp0008ssb is also such a pair (col.psto / igs.riop, horizontal weight 3.06). With zero
anchors that tie's weight is 0.03. No amplitude blew up as it did when the tie was dropped
(with the twin fix, the largest change anywhere is 10 mm). But riop's 1998 decay, which
its data cannot separate from its velocity (its record starts 1996.4), moved from 10.0 to
19.8 mm and its East velocity from 1.1 to 3.4 mm/yr.

The root cause for those events is that both stations started recording 6 - 14 years
after the event, so over their data the decay is almost a straight line: separability
0.010 - 0.012 for col.buen, col.neva and ecu.ljec, against a cutoff of 0.01. They are the
"transient long before the data starts" case and arguably should not be estimated at all;
raising `postseismic_role_tolerance` would drop them, but it changes which events every
station carries and needs its own measurement. Until then these ties, wrong as an
interpolation, are what holds those amplitudes near zero. Where the pair does resolve the
event (usc000f4ij, inside the data; riop's tie for usp000fsnz) dropping the tie moved
amplitudes by tens of mm or less.

## A region that runs off the grid has no zero anchors on that side

**Where:** `sw_okada._station_operator`, `region_edge_nodes` (ADR-0016)

Zero anchors exist only where a grid point lies outside the region next to one inside it.
Where a region runs past the grid's rectangle or its offshore cut, the field on that side
is held only by the stations. The net-force compensator is added only when a region has no
edge on the grid at all, so it does not cover that side either. Adding it changes the field
there by up to 29% of the largest station value: us60003sc0's decay, 1 mm at the grid's
eastern edge (its region covers 2244 of 2909 grid points). The change is 4-7% for
us60003sc0's step, us7000fxq2's decay and Pedernales' decay, and at most 2% for the
other 22 fields. Using both wherever a region has an open side has not been measured in a
solve.

## A field with few sources in a small region breaks into separate bumps

**Where:** `sw_okada._station_operator` (ADR-0016)

With zero anchors around a small region, the zero ring outweighs a handful of sources, so
each source becomes a bump of its own with near zero between them. us100062hg (M6.3,
2016.52) has two sources, ecu.coec and Quito, about 120 km apart, inside a region about
230 by 330 km. Its field is a bump around each, and coec's own decay for it turned to
about 3.6 mm East. Such a field says little on its own. The sum of the 2016 decays
is what the data determine, not the split among them.

## A station close to its region's edge with a large value meets a steep slope

**Where:** event regions (ADR-0015), zero anchors (ADR-0016)

The field must reach zero within one grid spacing outside the region. A station 35 km
inside the edge with 17.6 mm (ecu.bhec, us7000fxq2's decay) gives a slope of about 10 mm
per 25 km. Without the anchors it was a 31 mm cliff at the edge. Either way the region
looks small for what that station records.

## s-score version 4 moves decays between events near igs.riop (2026-11-30)

Under `SCORE_MASK_VERSION` 4 (ADR-0017), us7000fxq2 (M7.5, 126 km deep) has a near-nodal gap
through central Ecuador.
- **Stations that lose its decay:** riop, erec, abec, alec, bhec, foec, gqec and tnec.
- **How the decomposition shifts:**
  - ecu.alec's usp000fsnz decay goes from -5.9 to 0.3 mm.
  - riop and erec (2 km apart) are left carrying -13 mm North.
  - usp000fsnz's field becomes a bump around them, with 24 cumulative steps over 10 mm
    (max 18.6 mm).
- **Why the data cannot referee it:** those stations' records are explained just as well
  either way (sqrt(VUW) 1.01289 -> 1.01223).
- **What would change it:** more sources for usp000fsnz.
- **What does not:**
  - A sigma for each field from its prediction error (8.7 mm for usp000fsnz) makes the
    bump worse: 17 -> 24 weighted steps over 10 mm.
  - The Okada penalty flattens it only by taking the fields off their stations.
  - See [checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md](checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md).

## Source roles are scored with non-separable decays at the source-row sigma (2026-11-30)

**Where:** `roles.own_data_sigmas`

When it scores which stations are sources, a decay the station cannot separate enters as a
prior at `postseismic_h_sigma` / `_v_sigma` (3 / 9 mm). Since ADR-0018 the solve ties those
decays at `postseismic_nonsource_h_sigma` / `_v_sigma` (0.3 / 0.9 mm). The prior stands for
"what the stack ties it to", so the non-source sigma would be the consistent choice.

It was left at 3 / 9 mm because ADR-0018 was measured with the source sets fixed. A tighter
prior lowers every other parameter's own-data sigma at such stations, which would admit more
sources and change the fields. Measure that before switching.

## A vertical interseismic target far outside the sources pulls the field (2026-11-30)

**Where:**
- `InterseismicConstraint` vertical rows (the `spline2d` weights of
  `GridSystem.compute_vertical_interpolant_at_point`);
- `GridSystem._determine_svd_truncation`.

Study: [studies/2026-11-30-amta-vertical-field/](studies/2026-11-30-amta-vertical-field/README.md).

**The pair.** bra.amta and bra.amtg (69.9 W, 4.2 S) are targets of the interseismic field,
729 km or more from every source. bra.amta's 2.8-year record wants +13.6 mm/yr vertical.
Its tie, at 1 mm/yr and with weights far from an interpolation's, pulls the sources' vertical
velocities. The ties are mutual pseudo-observations, so a target's data reach the sources
through its weights.

**8 sources (configured).** The weights are ecu.ljec +0.83, col.vivi +0.61, igs.riop -0.51.
- bra.amta holds at +7.30 against a field of +3.67.
- The tension costs 115 in data residuals.
- It lifts ecu.ljec's vertical velocity from 0.22 to 2.80 mm/yr. ecu.ljec is
  one of the four long records that the paper's interseismic section reports rising at
  1.4-2.6 mm/yr.
- With bra.amta's and bra.amtg's vertical ties off: ljec 0.22, riop -0.88 (was -2.07), vivi
  -1.46 (was -0.20), field at amta 0.03.

**13 sources (ADR-0018 default).** The weights grow to ecu.tpec +2.69 and ecu.foec -2.30
(sum of absolute values 9.2, against 2.3), two sources 165 km apart.
- A 2.5 mm/yr rise of tpec and a 1.7 mm/yr fall of foec lift the field at amta to 11.91, so
  the tie no longer resists.
- With the ties off: tpec 0.54, foec 0.19, field at amta 0.51.

**This explains the data fit of ADR-0018.** Relieving that tension is most of the -104.

With both ties off:

| | 8 sources, 3/9 | 8 sources, 0.3/0.9 | 13 sources, 0.3/0.9 |
|---|---|---|---|
| sqrt(VUW) | 1.01201 | 1.01213 | 1.01195 |
| Data residuals | 223,768.0 | 223,825.4 | 223,761.5 |

So the default fits 6.5 better than the configured solve, not 104. The tightening costs +57,
and the five extra sources recover -64. Where that -64 lies has not been split by station.

These three runs had the postseismic sum constraint. Re-measured after ADR-0019 removed it,
with the ties off (`studies/2026-11-30-remove-postseismic-sum/remeasure.py`):
- 8 sources, 0.3/0.9: 223,821.8;
- 13 sources: 223,758.4.

The default then fits 9.6 better than the configured solve (which keeps its own run) and 63.4
better than the 8 sources.

**The truncation makes the extrapolation unstable.** At bra.amta, 13 sources, fixed
velocities, the prediction varies with the number of singular values kept:

| k | 6 | 7 | 9 | 10 (rule) | 12 |
|---|---|---|---|---|---|
| mm/yr | 0.5 | 5.8 | 6.4 | 11.9 | 40 |

With 8 sources it was 3.3-3.7 for k = 4-7.

**Related drift in `_determine_svd_truncation`:**
- Its docstring promises at most seven times the input uncertainty. The code keeps 80 % of the
  singular values, a kept condition number of 30 (8 sources) and 83 (13).
- igs.qui3 and igs.qui4 share a position, so their identical rows add a zero singular value
  that the 80 % counts as a source.

**Not decided.** Options:
- leave vertical targets outside the sources' coverage untied, or tie them at a sigma that
  includes the field's uncertainty there;
- a truncation by condition number;
- de-duplicating co-located sources in the vertical basis.

## `test_pyrinex_header.py` fails inside a sandbox that blocks writes to `/tmp`

Eight tests fail with `FileNotFoundError` on `production/rinex/<uuid>/<file>.log`. The
directory exists (`ReadRinex.create_temp_dirs`, `geode/pyRinex.py:599-605`); the missing file
is the JSON log that `gfzrnx_lx` writes (`RunGfzrnx`, `geode/pyRinex.py:713-728`).
`/usr/local/bin/gfzrnx_lx` is a perl2exe-packed binary that unpacks itself into
`/tmp/p2xtmp-<pid>/` at start-up. Where `/tmp` is not writable it exits with "Can't create
/tmp/p2xtmp-N/auto/re/re.so" and writes no log. This is the case in Claude Code's Bash sandbox,
where `$TMPDIR` is redirected but the binary ignores it. Run outside the sandbox, all 8 pass
(2026-12-02). Not a `pyRinex` defect. An earlier entry, observed 2026-11-28, put this in the
`build_etm` family; that was wrong. Side effect: `RunGfzrnx` does not check the exit code, so a
`gfzrnx_lx` that cannot start shows up as a missing-log `FileNotFoundError` instead of a
`pyRinexException`.

## `update_constraint interseismic <event> ...` matches nothing (2026-11-30)

**Where:** `EtmStacker.update_weights`, `com/EtmStacker.py` `do_update_constraint`

The shell accepts an event id for `interseismic`, but `update_weights` filters by event only
among coseismic and postseismic constraints, so the call changes nothing and prints "no
matching constraints found" instead of being refused as `gap` and `postseismic_nonsource`
are. Found while fixing review finding 4.

## The field plot's linked zoom undoes scripted zooms under a non-interactive backend

`FieldVisualizer._setup_linked_zoom` copies each panel's new limits to the other two and
calls `fig.canvas.draw_idle()`. On a GUI backend that draw is deferred, so the toolbar's
zoom (x and y limits set, then one draw) works. On Agg -- headless scripts, saving a zoomed
figure -- `draw_idle` draws immediately, inside the `xlim_changed` callback, before
`set_ylim` has run. The panels are `adjustable='datalim'` with a fixed aspect, so that draw
widens x back out to match the old y range and the zoom is lost. A script that wants a
zoomed figure has to set both limits on every panel with `_syncing_views = True` first.
Observed 2026-11-28 while checking that the focal-mechanism beachball keeps its size.


## Far-field stations barely tell the two nodal planes apart

**Where:** `FaultGeometry.determine_plane`

Both nodal planes give the same double-couple displacement far from the fault, so the
station fit rests on finite-fault effects that mostly stations near the rupture see. Since
2026-11-29 the plane comes from the event's USGS finite-fault model when ComCat has one
(`constraints/finite_fault.py`, `usgs_fault_planes`). On the Ecuador stack that covers 5
of 19 events and moves us2000jlfv (fit chose 158/26, model 307/70) and usp000e09h
(default plane 0, model 344/40) to plane 1. The other 14 events still use the station fit
(6) or plane 0 by default (8), and the weak fit choices stand: us10005i9n 0.48 against
0.50. A forward model with the catalogue moment and rake on a uniform fault gives misfits
within 2% for every event. The plane matters through the Okada penalty (off by default),
the beachball, and any future dislocation mean.

## The constrained ETM refit prints data-only uncertainties

**Where:** `RobustLeastSquares.adjust` (`covariance_matrix = inv(aw.T @ aw) * so^2`)

The refit after stacking reproduces the stacked parameters
(`LeastSquares.constraint_data_ratio`), but the uncertainties in its plot header come
from the data alone, without the constraints. Where the station's own design is singular
(several jumps in one data gap) they are a placeholder (`+/- 1000.00`); elsewhere they
are the station's free-fit uncertainties, not the stack's.

## Cherry-picked events below the s-score limit get no column before a station's record

**Where:** `etm_builder.apply_config` (`pre_record_min_magnitude = earthquake_magnitude_limit`)

The stacker admits an event that predates a station's record at the s-score magnitude
limit, which covers every event the scan finds. An event added by hand below that limit
(`-s_score` help: "cherry-picked ... that fall outside of s_score_mag_limit") still gets
no decay column at stations whose record starts after it. Its signal then lands in those
stations' velocities. Using no limit at all for catalogue events would cover it.
Observed 2026-11-29.

## The per-event postseismic panel's uncertainty view is not scaled like its values (fixed 2026-11-30)

**Fixed:** `DiagnosticsMixin.postseismic_panel_sigma` propagates the panel's own weighted
sum over the event's relaxations through `FieldCovariance`, cross-relaxation covariance
included, for both the sigma mode and the value mode's uncertainty toggle. The original
report follows.


**Where:** `diagnostics.plot_grid_result` (`sigma_data.append(ifield.enu_sigma)`)

The per-event postseismic panel draws the amplitude field times
`log(1 + max(relaxation) / relaxation)`, but its uncertainty view shows the unscaled
amplitude sigma. With a single relaxation of 0.5 yr the two differ by a factor ln 2
(0.69). The summed panels (postseismic rate, cumulative, total displacement) are not
affected. Found while writing the technical report, 2026-11-29.

## The vertical spline tension is not one setting

**Where:** `grid_system.interpolate_field` (`_find_tension`), `SWOkada.spline_tension`

The interseismic vertical constraint uses `EtmStackerConfig.tension` (0.10). The gridded
interseismic vertical field instead picks its own tension by scanning 0.01-0.99 for the
lowest misfit at the stations, so the drawn field and the constraint can use different
operators. The co- and postseismic vertical interpolation uses the `SWOkada`
constructor default (0.10), not the config value. Found while writing the technical
report, 2026-11-29.

## Smaller drift found while writing the technical report (2026-11-29)

- `roles.anchors` is not called anywhere in the pipeline.
- The interseismic constraint does not de-duplicate co-located sources (the SW-Okada path
  does, `sparse.dedup_colocated_stations`). The drawn interseismic field does since
  2026-11-30 (`EtmStackerField.create_field`); the ties
  (`InterseismicConstraint.compute_constraint_coefficients`) still do not.
- `com/EtmStacker.py` help says the Okada weights default to 1.0 (the config default is 0).
- A docstring in `earthquake_catalog.py` gives a 10-day collision window; the code uses
  15 days.
- `architecture/etm-stacker.md` says sparse injection is not on this branch
  (`constraints/sparse.py` implements it, off by default).
- `geode/etm/stacker/sw_okada_methodology.md` predates the compensator, the zero anchors
  (ADR-0016) and the zero Okada defaults.
- ADR-0011 and the entries above still cite the 1 m coseismic tie (default 20 / 40 mm).
- The technical report's Appendix A lists these with references
  (`Joint ETM Paper/joint_etm_stacker_technical_report.tex`).

## ~~`PlotETM.py --help` test failed once with an IndexError~~ (2026-11-30; fixed 2026-12-02)

`geode/tests/test_com_cli_help.py::test_help_renders[PlotETM.py]` failed once with an
`IndexError` during a `-x` run of `geode/tests`, then passed in the full run and alone, with no
change to `com/PlotETM.py`. Found while removing the stacker VCE (ADR-0022); the traceback was
not kept and the cause was not looked for. Same cause as the `test_com_cli_help` empty-stderr
entry above, fixed 2026-12-02.

## Interseismic sources by velocity sigma: the coast has no source (2026-11-29)

With the interseismic sources chosen by velocity sigma (ADR-0013, 0.7 / 1.5 mm/yr), the
Ecuador stack's sources are eight records of 10-30 years, none on the Ecuadorian coastal
plain, where nearly every station is a 2.6-2.9-year record (the longest, ecu.njec at 6.7
years, has a horizontal velocity sigma of 0.97 mm/yr). The coastal velocities then come from the
interior field and lose 4-17 mm/yr of eastward motion against the ratio-selected solution
(ecu.qvec 21.1 -> 4.1, ecu.gqec 11.8 -> 2.2), at the same fit (sqrt(VUW) 1.01263 ->
1.01258). The trend goes mainly into the decay of the 2023 M6.8 event (us7000jl3s; East
amplitude at qvec -10.8 -> +4.5 mm) and partly into the Pedernales decay. These records pass
the separability cutoff for the 2023 event but cannot split their trend between it and the
velocity, so neither solution is supported by the network's own data. Deciding it needs the
interseismic coupling gradient at the coast from outside the network: published pre-2016
coastal velocities, or the campaign stations held out of the solve.

## s-score regions: stale KML polygons, and fields absent at a region's edge (2026-11-29)

- `pyOkada.Mask` stores each event's KML polygons (`c_kml`, `cp_kml`) in the `earthquakes`
  table and reuses them; the web app draws them. Until 2026-11-29 nothing invalidated them, so
  they showed whatever regions the code had when each event was first masked. The KML now
  carries `KML_VERSION_TAG` (the `SCORE_MASK_VERSION`), and `Mask` rebuilds a stored KML without
  the current tag. All 903 stored polygons were regenerated under version 3 on 2026-11-29 and
  under version 4 on 2026-11-30; the web app may keep its own copy until its cache is cleared.
- Resolved 2026-11-29: a station that scored just inside an event's postseismic region could
  have no grid node of that region near it, so `get_values_geo`, which interpolated between
  nodes, returned nothing. Co- and postseismic fields are now computed at the point from their
  interpolation operator (`sw_okada.point_kernels`), and a station whose ETM carries the
  event's parameter skips the region check (`EtmStackerField.get_values_at_station`), since
  the check on the density-750 mask can disagree with the station's density-250 score at the
  edge (ecu.jnec and us10005i9n). The two densities still decide region membership slightly
  differently within about one coarse cell of a boundary.


## Re-running role assignment leaves the other events' grid operators stale (2026-11-30)

- `EarthquakeCatalogMixin._recompute_affected_stations` (called by `add_earthquake` and
  `remove_earthquake`) re-runs `assign_postseismic_roles` (`earthquake_catalog.py:600-601`)
  but keeps every existing co- and postseismic constraint. `SWOkada.compute_constraint_coefficients`
  rebuilds a constraint's grid operator only when `dislocation_model` is None or
  `OPERATOR_VERSION` changed (`constraints/sw_okada.py`), so an event whose sources changed
  keeps drawing its field from the old source list while its leave-one-out ties use the new
  one -- the mismatch ADR-0021 removed for a fresh build. Clearing `dislocation_model` on the
  constraints after the role re-run would fix it. Found while fixing ADR-0021; not fixed.
- `constraints/sparse.py:_field_h_v_sigma` caps a sparse station's injection of a
  postseismic field at `postseismic_h_sigma` / `_v_sigma` (3 / 9 mm, the source-row sigma).
  A sparse station owns no decay parameter, so it is never a source; the full-station
  non-source rows have been at `postseismic_nonsource_h_sigma` / `_v_sigma` (0.3 / 0.9 mm)
  since ADR-0018. Sparse constraints are off by default; not measured.

## NoiseCovarianceGLS can move the annual term into the stochastic signal (2026-12-02)

igs.qui3 (2016.0-2026.5, 3199 PPP epochs), North, fitted with
`etm_builder.apply_config` and `gls_for_all_stations` (`ecuador_paper.pkl`): the GLS
annual amplitude is 10.6 +- 2.6 mm (sin/cos 7.86 / -7.09 mm); the robust fit of the same
configuration gives 2.3 +- 0.04 mm (-1.99 / -1.11 mm), as does the station's standalone
ETM. The raw North has no 10 mm annual. The GLS stochastic signal (25.8 mm peak to peak)
carries the opposite oscillation, so data minus (deterministic model + signal) is fine,
but the deterministic part alone is not: data minus the deterministic model shows an
11.6 mm annual sinusoid with constant phase every year. Anything that uses the
deterministic periodic terms of a GLS fit on its own inherits it: `test`'s nuisance
removal, while its reference ETM followed gls_for_all_stations, subtracted it from qui3's
data (stack residual North RMS 8.5 mm, against
a North normalized RMS of 0.83 with the standalone robust ETM), and the GLS sigma sqrt(c(0)) of 9.2 mm
then hid it in z. `prediction.build_reference_etm` now always fits robust least
squares. Not checked: whether stack stations fitted with GLS carry the same
split into the stack.

Cause: the joint harmonic fit admitted a candidate near the annual whose surviving fraction
(projected cosine at lag 0) passed `jhf_keep_min` (0.5), then `JointHarmonicFit.refine`
shifted it by up to one 1/N bin onto 366.2 d, where the fraction is ~0.002, without
re-checking the threshold. The covariance fit only sees `w_p * c`, so `w_p` grew to
71.5 mm^2 (12 mm amplitude); the GLS covariance uses the unprojected cosine at that
variance, which made the ETM annual nearly unestimable (sigma 0.04 -> 1.8 mm) and split it
with the stochastic signal. Fixed: `refine` skips shifts below `jhf_keep_min`, and the final
check filters its peaks by the same rule (`geode/tests/test_noise_covariance_refine.py`).
The stepwise grid search has no `jhf_keep_min`-style filter at all; not checked whether it
can do the same. qui3 has not been re-run.

Against the MATLAB reference vectors the fix changed one case: igm1_e, whose MATLAB final
check found a peak at 0.992 cpy (~368 d, on the annual) that GeoDE now filters out. The same
rule was added to the MATLAB reference (`joint_harmonic_fit.m`) and the vectors regenerated
(ADR-0023); igm1_e passes. The rule also changes igm1's N fit in the cross vectors
(`igm1_cross_{ne,nu}`, N on the epochs common to N, E, U): 372.6 d (w_p 0.138 mm^2) becomes
378.3 d (0.064 mm^2), with the power laws and the cross rate correlation shifting slightly
(PLX -0.1999 -> -0.1985). Regenerating with the pre-rule `joint_harmonic_fit.m` reproduces the
October cross vectors to 2e-9, so the rule is the only cause.

## MATLAB noise test vectors: refine tie on a zero-variance candidate (2026-12-02)

After `jhf_taper_alpha` was added with a default of 0.75 (cefa0d7), the reference tests ran
every joint case with a taper the MATLAB reference does not apply (34 `test_joint_*`
failures), unnoticed because the tests skipped without the external vectors. Fixed: the
test reads `set_jhf_taper_alpha` (falling back to 0), and the vectors and their generator
now live in the repository (ADR-0023).

`test_joint_candidates[naus_u]` fails independently, on code back to before 2026-11-21:
candidate 7 (3.377 cpy) has zero variance in the joint fit, so every refine shift gives
the same chi2 to ~1e-14, and the +1 bin shift wins on rounding (3.439 cpy; MATLAB keeps
3.377). Strict `<` in `JointHarmonicFit.refine` makes the outcome depend on floating-point
noise; the candidate is dropped later, so the later naus_u tests pass. The test marks this
case as a non-strict xfail.

## Isolated end blocks make the noise model's Σ indefinite and its σ optimistic (2026-10-30)

IGS.PECE (PPP) has three epochs in 2002, then nothing until 1425 days later. The noise model
takes N = t[-1]+1 = 8734 days and Tmax = N/2.
- **The fitted lags are fine:** every one has at least 1225 pairs.
- **The long lags are not:** Σ (`estimate_noise_model`, the `gamma_covariance` step) uses the model
  covariance at every lag up to N−1. Beyond ~7300 d the only pairs join those three days to the end
  of the series, and such a pair average is not a valid covariance function. That is what made Σ
  indefinite in N and E.
- **The rate σ is optimistic:** the same three days anchor the GLS trend through a long-lag
  covariance that no data constrains.

ADR-0026's jitter (1% here) treats the symptom. The experiment, run offline with the same inputs:

| PECE | N [d] | Σ jitter | χ²/dof | rate ± σ [mm/yr] |
|---|---|---|---|---|
| N, all epochs | 8734 | 1% | 0.11 | 9.87 ± 1.84 |
| N, without 2002 | 7307 | none | 0.71 | 8.72 ± 2.73 |
| E, all epochs | 8734 | 1% | 0.33 | 11.40 ± 1.58 |
| E, without 2002 | 7307 | none | 1.17 | 13.78 ± 2.58 |
| U, all epochs | 8734 | none | 1.75 | −0.58 ± 1.57 |
| U, without 2002 | 7307 | none | 1.73 | 0.99 ± 2.43 |

**Proposed and not decided.** Treat an isolated block at either end like outliers: exclude it from
the noise model *and* the GLS, report its residuals, and flag it.
- Example threshold: a gap over 1 year and under 1% of the epochs. PECE has 0.06% after 1425 d.
- **A parameter only the block determines** (a jump inside it) would need the robust fallback or a
  rule to keep the block.
- This departs from the spec (N = t[-1]+1, Tmax = N/2), so pgamit has to agree first.

Rejected options:
- dropping the block from the noise model only: fixes Σ, keeps the optimistic σ;
- capping Tmax by pair counts: no help at PECE, whose fitted lags are fine.

## A gap inside the noise model's fitted range silences the joint harmonic fit (2026-10-30)

Found by reading the code; not observed on real data.
- **The case:** a series in two separate clusters (say 2000–2002 and 2020–2022) has lags ≤ Tmax with no
  observed pairs, where `gamma` is NaN.
- **The covariance fits are fine:** they drop such lags (`valid` in `estimate_noise_model`).
- **The detection is not:** `JointHarmonicFit.misfit_ratio` takes an FFT over every lag 1..Tmax, so
  one NaN makes the whole spectrum NaN. `local_peaks` then finds nothing, and the detection silently
  returns no periodic terms, with no flag.
- **Proposed:** treat those lags as zero misfit and flag the series. Not done, because it changes the
  method; pgamit should agree.

## `JointHarmonicFit.refine` lacks the reference's `dsep` guard (2026-12-02)

pgamit's `CHANGES_joint_harmonic_fit.md` §6, written after GeoDE's review, added a guard to both
refinements. A trial shift that lands within `dsep = 1/(2 Tmax)` of another frequency in the fit is
skipped.
- **The reference has it:** `refine_freqs` in
  `geode/tests/reference/matlab/toy_arma/joint_harmonic_fit.m`, which reports the count as
  `jhf_n_skip`.
- **GeoDE does not:** `JointHarmonicFit.refine` (`noise_covariance.py`) skips only the shifts below
  `jhf_keep_min`, and no test reads `jhf_n_skip`.
- **It hasn't mattered yet:** the guard fires in the vectors (`igm1_n` 1, `igm1_u` 1, `naus_u` 3
  skipped shifts) without the skipped shift being the winner, so every vector test still passes.
- **The risk:** an added period refined to almost the same frequency as a kept one gives two nearly
  collinear columns. Example: CORD E, where 179.55 d was refined to 1.14 dsep from the kept 174.86 d.
  It is unrelated to the `naus_u` xfail above, whose winning +1 shift is 1.6 dsep from its nearest
  neighbour.

## The joint fit's final check refines added periods without re-testing them (2026-10-21)

Spec step 6, followed by both GeoDE and the reference:
1. peaks of the misfit spectrum are added at once;
2. the weakest added term is pruned until every added term has SNR ≥ 8;
3. the added terms are refined, and not tested again.

After the refinement an added period can drop below SNR 8, or a kept one can reach variance 0.
- It did not happen in 27 component series: the 9 vectors plus SAJA, NAUS, IGM1, MPL2, CORD and RWSN
  from the database. The final check added two periods: IGM1 E 368 d (SNR 8.43) and CORD E 178 d
  (15.7).
- GeoDE proposed one more removal pass after refining (variance 0 first, then the weakest added term
  below 8, no second refinement). pgamit adopted the `dsep` guard and kept "not re-tested".
- **Nothing flags it.** The `*` in the SNR-final column and the `final_snr` flag come from
  `NoiseModelResult.weak_final_snr`. That property requires a finite harmonic-fit SNR, which an added
  period does not have (NaN). The added period's SNR does show in the SNR-final column, unmarked.

## The ETM periodogram is temporarily off (2026-10-21)

`AdjustmentStrategy.compute_periodogram = False` (`least_squares.py`) skips every Lomb–Scargle
periodogram: the robust fit's one, and two each in `LeastSquaresCollocation` and `NoiseCovarianceGLS`
(on the residuals and on the stochastic signal).
- **The cost it saves:** about 0.7 s per periodogram on 23 years, 0.26 s on 9. A full IGM1
  `-lsq gls` run went from 28.9 s to 21.6 s.
- **The effect on the results:** `spectral_index_random_noise` / `_stochastic_noise` stay 0 and the
  periodogram arrays stay empty, in the results and in the JSON. Nothing in GeoDE reads them; the
  web app might.
- **To restore:** set it back to `True`.

## IGM1 PPP: N/E noise-model fits are poor, and there is an ~8-day signal outside the band (2026-10-20)

`arg.igm1` PPP from the database:
- **χ²/dof of the weighted fits:** 31 (N) and 37 (E) with the stepwise grid search, 31 and 35 with
  the joint fit. U is 2.2; the IGS20 IGM1 vectors give about 1.3. NAUS N is 3.0.
- **The N misfit:** at lags of 0.1–2 years the empirical covariance is about 1.3 mm², against a
  fitted 0.1 mm², and it is below the sampling band at 3–5 years. The unweighted fit follows the
  data; it is the Σ weighting that pulls the fit away.
- **The 8-day signal:** 62–76% of the lag-to-lag zigzag in N/E is a ~7.8-day oscillation (plus
  ~8.2 d). It is a narrow band, not a single sinusoid.
  - It lies outside both detection bands (stepwise 0.2–4 cpy; joint up to 1/`jhf_p_min`), so it is
    never modelled.
  - Removing 7.80 and 8.16 d sinusoids drops χ²/dof to 19 (N) and 16 (E), but does not fix the N
    misfit.

So the GLS rate σ for N/E there (0.17 / 0.20 mm/yr) is probably too small. This is a method
question for pgamit, not a GeoDE bug: short-period signals outside the band, and long-lag structure
the weighted fit ignores.

## `WeeklyCombination.py` cannot start: it imports the old `pyGamitConfig` module (2026-12-31)

`com/WeeklyCombination.py:24` does `from geode import pyGamitConfig`, which no longer exists (the
class is now in `geode/gamit/gamit_config.py`), so the script dies with an `ImportError` before
argparse. `test_com_cli_help.py` reports it as a skip, not a failure. Found while fixing the
`com/` tests that failed in CI because `geode` is not installed there.

## `otl.list` labels CE coefficients as CM, and the BLQ import hard-codes its header (2026-12-31)

- `GamitSession.create_otl_list` writes a fixed header saying `M -> CM` and `CMC:  YES`
  (`geode/gamit/gamit_session.py:234`, `:261`) above whatever coefficients the stations hold.
- `import_blq` discards the header of the file it reads and writes a fixed one with `CMC:  NO`
  (`geode/Utils.py:1277-1312`, `:1325`), so a file requested with CMC would be stored as if it had none.
  `OceanLoading.py -import` now refuses such files; other callers of `import_blq` are not protected.
- Checked on this date against the 2018 OSO files labelled `CMC: YES` (34 shared stations) and the
  CM grid of the NASA mass loading service (M2 and K1, 7692 records): the stored FES2014b values are
  CE, except usa.grbs, usa.p080, usa.p081 and usa.nvsv. Those four are CM (their stored header says
  `CMC:  YES`) and need to be requested again without CMC.
- So the `otl.list` header contradicts its values, except for those four. Whether GAMIT acts on that label was not
  verified (no GAMIT source on the machine used). The difference is up to about 5 mm for K1.

## Fixed: `create_otl_list` mixed up stations in `otl.list` (2027-01-01)

- Stations with HARPOS (`grdtab`) coefficients got the lines of the previous station, or raised an error if they
  were the first. They are now left out, and GAMIT takes them from `otl.grid`.
- 3415 of 7692 stored BLQ records end without a newline, which put the next station's name on the same line
  (`$$  PATN`); others end with another station's name. Only the comments, coordinates and six rows are written now.
- In nine old sessions the glued stations were in `otl.list`. What GAMIT did with them was not determined.

## `ScanArchive -otl` also processes stations that were not asked for (2027-01-01)

`com/ScanArchive.py`, `process_otl`: the `WHERE` is `auto_x is null OR ... OR "Harpos_coeff_otl" is null AND
... IN (list)` without parentheses, so the station list filters only the last condition. Stations with a null
coordinate anywhere in the database, including the `?` networks, are processed too.

## `compute_diskload` ignores the Love numbers passed to it (2026-12-31)

`geode/elasticity/diskload.py:505-511`: with `love_file=None` it always loads the bundled table, so
`h_love`, `l_love` and `k_love` have no effect and the `elif` that checks them is unreachable. Call
`diskload_with_geoid` directly to use other Love numbers.
