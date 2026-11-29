# Current Status

Living document — update opportunistically when priorities shift materially, not after every
commit. Keep entries short; move resolved items out rather than accumulating a history here (that
belongs in [checkpoints/](checkpoints/)).

## Active focus (as of 2026-11-16)

- **RINEX QC module** (`geode/rinex_qc/`, `com/RinexQC.py` — gnssmultipath-based MP/SNR/cycle-slip
  stats). **Phases 1-3 all done**: standalone CLI, schema, DB writer, `--incremental`/`--backfill`,
  and the `ArchiveService.py` hook — see [architecture/rinex-qc.md](architecture/rinex-qc.md).
  **Visualization backend module now built too** (`geode/rinex_qc/visualization.py`,
  `com/PlotRinexQC.py` — daily-summary time series + elevation/azimuth-vs-time heatmaps, one
  figure per constellation; see
  [checkpoints/2026-11-18-rinex-qc-visualization.md](checkpoints/2026-11-18-rinex-qc-visualization.md)).
  Still open: validation against the project's actual documented fixtures (everything so far used
  different real archive data for mechanical correctness, not the documented reference numbers),
  and time-axis downsampling for the heatmaps on multi-year spans (real moiré at render width
  past a few hundred daily columns). Needed bumping GeoDE to
  **Python ≥3.11** first (`numpy` now `2.4.6`, `basemap`/`usgs-libcomcat` removed — see
  [decisions/0002-python-311-migration.md](decisions/0002-python-311-migration.md)). Check
  `git branch`/env before assuming any of this is current if this note is stale.
- **ETM Stacker spatial-stacking stability.** Per-station velocity/postseismic-decay instability
  for sparsely-constrained stations is not resolved by reweighting the tie strength — the field a
  station ties to is itself built from other stations' independently-ambiguous fits. See
  [decisions/0001-sparse-station-stacking-approach.md](decisions/0001-sparse-station-stacking-approach.md).
  The direct-data-injection approach was implemented on branch `stacker_refactor` and is **not
  merged**; `master` currently only has detection/plotting groundwork
  (`geode/etm/stacker/sparse_station_constraints.md` is a spec, not shipped code). Check which
  branch is checked out before assuming either state. On `stacker_refactor` as of 2026-11-25 the
  sparse-injection defect is fixed, GLS is the default weighting, and the stack's variance of unit
  weight is ~1.02; what remains open is that the interseismic field is not observable
  independently of the postseismic model. See
  [checkpoints/2026-11-25-interseismic-observability.md](checkpoints/2026-11-25-interseismic-observability.md)
  and [checkpoints/2026-11-25-gls-outlier-weighting.md](checkpoints/2026-11-25-gls-outlier-weighting.md).
- **Postseismic resolvability and model validity** (branch `stacker_role_selection`, not
  merged). The postseismic ties are purely relative -- their interpolation weights sum to 1 --
  so an event's network-wide amplitude has a datum only from stations whose record spans its
  onset. Validity is now a *surface* (`GridSystem.validity_surface`): per grid point, the date
  it enters the convex hull of active stations, with the field masked where the model does not
  reach yet and cumulative displacement referenced to `model_start_date`. The far-field force
  balance is now paid for by a net-force compensator, so the interpolation is exact again
  ([decisions/0009](decisions/0009-net-force-compensator-for-sw-interpolation.md)). Open:
  events with a single anchor *after* the validity date (the single-neighbour ties and the
  separability cutoff); `determine_plane`, which still uses the unpaid balance and picks the
  steep plane for Pedernales; stations whose own data cannot determine a parameter (gap at
  the coseismic onset) used as interpolation sources; and constraint sigmas tighter than the
  measured prediction error (see [known-issues.md](known-issues.md) and
  [checkpoints/2026-11-29-okada-reassessment.md](checkpoints/2026-11-29-okada-reassessment.md),
  which also recommends the dislocation model as the coseismic interpolant's mean). See
  [checkpoints/2026-11-28-postseismic-common-mode-and-validity.md](checkpoints/2026-11-28-postseismic-common-mode-and-validity.md),
  [checkpoints/2026-11-28-stacker-switch-cleanup.md](checkpoints/2026-11-28-stacker-switch-cleanup.md)
  [checkpoints/2026-11-28-field-map-mechanisms-total.md](checkpoints/2026-11-28-field-map-mechanisms-total.md)
  and [checkpoints/2026-11-29-field-uncertainty.md](checkpoints/2026-11-29-field-uncertainty.md).
- **Multi-engine table naming migration** (`gamit_soln`→`soln_gamit` etc., see
  [architecture/database-schema.md](architecture/database-schema.md)) is fully planned
  (`database/migration_plan_engine_table_naming.md`) but **not applied**. Needed before adding a
  second PPP engine or PAGES support.

## Outstanding / roadmap items surfaced during the 2026-11 knowledge-base assessment

- `geode/metadata/` DESIGN.md's trust-tier auto-apply gating was never implemented (see
  [architecture/metadata-llm-pipeline.md](architecture/metadata-llm-pipeline.md)) — flagged, not
  scheduled.
- `geode/elasticity/elastic_gridder.py` has a dead, broken import — low priority (nothing calls
  it), cheap to fix whenever someone's in that file.
- No tests exist for `etm_engine`, `DesignMatrix`, any `AdjustmentStrategy`, or anything under
  `geode/etm/stacker/`, `geode/gamit/`, or `geode/dbConnection.py`.
- The "passive campaign planner" (`geode/campaign_planner/passive_campaign_plan_mode_instructions.md`)
  is design-only, unimplemented.
- `DLN_func.py`/`green_func.py` (newer, more rigorous dislocation Love-number model) isn't wired
  into the Stacker yet — `elastic_interpolation`/`diskload`/`rectloadhs` are what's actually used
  today.

## Known branches with architecture-relevant work (check before assuming `master` has something)

- `stacker_refactor` — sparse-station direct-injection + adaptive-weighting constraints (not
  merged; see above).
- `PRIDE`, `etm_refactor`, `etm_stacker_euler_pole`, `flicker_noise` — exist locally; not
  characterized as part of this assessment. If you're about to work on anything these names
  suggest, check their diff against `master` first rather than assuming the feature is/isn't there.
