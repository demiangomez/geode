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
  reach yet and cumulative displacement referenced to `model_start_date`. Each co- and
  postseismic field, in the drawn field and in the ties alike, reaches zero at its event
  region's edge through exact zero anchors
  ([decisions/0016](decisions/0016-zero-anchors-on-region-edges.md)); they replace the
  net-force compensator of
  [decisions/0009](decisions/0009-net-force-compensator-for-sw-interpolation.md), which
  remains the fallback for a region with no edge on the grid. The postseismic region is the
  0.45 mm region of the coseismic field, with no stretch or hull
  ([decisions/0017](decisions/0017-postseismic-region-from-the-field.md)).
  Parameters a station's own data cannot determine are no longer interpolation sources
  ([decisions/0011](decisions/0011-undetermined-parameters-are-not-sources.md)); the
  coseismic offsets in one data gap are tied to their fields through their sum
  ([decisions/0012](decisions/0012-data-gap-constraint.md)); the interseismic sources are
  the stations whose velocity sigma is within 0.7 / 1.5 mm/yr
  ([decisions/0013](decisions/0013-interseismic-sources-by-velocity-sigma.md)), which on
  Ecuador leaves the coast without one; and the
  nodal plane is chosen by a sigma-weighted smoothed slip fit with the fault kept below
  ground. Open: events with a single anchor *after* the validity date (the single-neighbour
  ties and the separability cutoff); far-field stations barely telling the two nodal planes apart for the events
  without a USGS finite-fault model; and the dislocation
  model as the coseismic interpolant's mean (see [known-issues.md](known-issues.md) and
  [checkpoints/2026-11-29-okada-reassessment.md](checkpoints/2026-11-29-okada-reassessment.md)).
  The Okada penalty (with or without the rake) and per-field tie sigmas from prediction error
  were both measured on the version-4 stack and rejected; the Okada weights stay at 0 and
  the sigmas at 3 / 9 and 20 / 40 mm
  ([checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md](checkpoints/2026-11-30-okada-penalty-and-tie-sigmas.md)).
  The 3 / 9 mm applies to the source rows. The postseismic rows of stations that do not
  determine a decay are at 0.3 / 0.9 mm, so those decays follow their fields from each
  onset; five more short records then qualify as interseismic sources (8 -> 13). The lower
  sqrt(VUW) that follows is almost entirely bra.amta's vertical. That 2.8-year record, 729 km
  outside the sources, pulls the vertical interseismic field through its tie in both solves.
  With its tie off, the 13-source default fits 9.6 better than the configured solve
  (known-issues.md, "A vertical interseismic target far outside the sources pulls the field").
  The postseismic sum constraint is removed: the non-source rows hold what it tied, and no
  parameter moved by more than 0.44 sigma
  ([decisions/0019](decisions/0019-remove-postseismic-sum-constraint.md))
  The `vce` shell command and `geode/etm/core/etm_stacker_vce.py` are removed
  ([decisions/0022](decisions/0022-remove-stacker-vce.md)).
  Zero ties are loose: a constraint with fewer than two sources ties at 1 m. A coseismic
  offset the station determines is not tied at all. Role selection raises instead of keeping
  an event it cannot demote. The seven single-station coseismic events moved by at most
  0.09 mm, except col.tuma's undetermined usc000f4ij offset, which moved by 3.6 mm in U
  ([decisions/0020](decisions/0020-loose-zero-ties.md))
  A postseismic field interpolates from its leave-one-out sources only (separable and
  determined), and the role test applies the 0.3 / 0.9 mm non-source tie to non-separable
  decays. On Ecuador the solve is unchanged. The drawn fields of five events lose 1-3
  determined-but-inseparable sources
  ([decisions/0021](decisions/0021-one-source-list-per-postseismic-field.md))
  ([decisions/0018](decisions/0018-nonsource-postseismic-rows-follow-their-fields.md),
  [checkpoints/2026-11-30-nonsource-postseismic-sigma.md](checkpoints/2026-11-30-nonsource-postseismic-sigma.md)).
  See
  [checkpoints/2026-11-29-stacker-sources-gaps-planes.md](checkpoints/2026-11-29-stacker-sources-gaps-planes.md),
  [checkpoints/2026-11-29-sources-and-plane.md](checkpoints/2026-11-29-sources-and-plane.md),
  [checkpoints/2026-11-28-postseismic-common-mode-and-validity.md](checkpoints/2026-11-28-postseismic-common-mode-and-validity.md),
  [checkpoints/2026-11-28-stacker-switch-cleanup.md](checkpoints/2026-11-28-stacker-switch-cleanup.md)
  [checkpoints/2026-11-28-field-map-mechanisms-total.md](checkpoints/2026-11-28-field-map-mechanisms-total.md)
  and [checkpoints/2026-11-29-field-uncertainty.md](checkpoints/2026-11-29-field-uncertainty.md).
- **Multi-engine table naming migration** (`gamit_soln`→`soln_gamit` etc., see
  [architecture/database-schema.md](architecture/database-schema.md)) is fully planned
  (`database/migration_plan_engine_table_naming.md`) but **not applied**. Needed before adding a
  second PPP engine or PAGES support.

## Noise-model GLS: open items waiting on pgamit (as of 2026-12-02)

These items are in [known-issues.md](known-issues.md); see also
[checkpoints/2026-12-02-noise-covariance-gls-record.md](checkpoints/2026-12-02-noise-covariance-gls-record.md).
- A safeguard for isolated end blocks (IGS.PECE): Σ is indefinite and the σ optimistic.
- How the joint fit's spectrum should treat lags without pairs inside the fitted range.
- IGM1 PPP: poor N/E fits, and an ~8-day signal outside the detection band.

Open on the GeoDE side only:
- the reference's `dsep` refinement guard, missing from `JointHarmonicFit.refine`;
- the periodogram, which is still off.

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
