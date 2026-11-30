# Postseismic s-score region from the coseismic field (version 4); faster Score

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

The postseismic s-score region is now the 0.45 mm region of the coseismic displacement field,
on the coseismic region's grid. It replaces the 1.5 stretch and the convex hull, which put
postseismic signal in a deep event's near-nodal gaps
([ADR-0017](../decisions/0017-postseismic-region-from-the-field.md), `SCORE_MASK_VERSION` 4).
`pyOkada.Score` is about 4.7 times faster at density 750 and gives bit-identical regions. The
Ecuador stack was rebuilt under version 4 with every database write blocked, compared with the
version-3 session, and saved to `~/pg_osu/ecuador_v4.pkl` (1.70 GB). The stored KMLs and the
`s_score_cache` rows were then regenerated under version 4.

## Files / modules affected

- `geode/pyOkada.py`:
  - Constants `POST_SEISMIC_LIMIT`, `POST_SEISMIC_SEARCH_FACTOR` and `OKADA_CHUNK`.
  - `Score.surface_displacement` (one Okada evaluation, largest and average over the planes).
  - `compute_disp_field(displacement=)`, `grid_geographic` and `save_masks(geo=)`.
  - `RegularGridIndex` / `grid_index`, and a leaner `okadakernel`.
  - `_fill_convex` removed.
  - `EarthquakeTable` and `ScoreTable` filter candidates with the search factor.
- `geode/etm/core/s_score.py`: both candidate filters use `POST_SEISMIC_SEARCH_FACTOR`;
  `batch_score_scan` builds one `Score` per event.
- `geode/tests/test_stacker_sources.py`: field-threshold region, usp000hj05's gap, search
  reach, grid lookup against a KD-tree.
- Knowledge base:
  - ADR-0017, with ADR-0015 marked superseded in part.
  - `known-issues.md`: decays moved near riop; `test_com_cli_help` erroring on empty stderr.
  - `STATUS.md`, `architecture/etm-stacker.md`, `architecture/external-django-app.md`.

## Architectural decisions

[ADR-0017](../decisions/0017-postseismic-region-from-the-field.md). The alternatives explored
before it, at the user's direction, are listed there:
- slip on a fault extension;
- lower thresholds rescaled to 1.5;
- 0.1, 0.4 and 0.5 mm without rescaling.

## Tests executed and results

- **Unit tests.** `pytest test_stacker_sources.py test_postseismic_roles.py`: 84 passed.
  `test_com_cli_help` errored once on `PlotETM.py` under load; it is skipped when run alone
  (`known-issues.md`).
- **Speed-ups, bit-identical.**
  - Ten cases (five events, a 627 km event, an empty-region event, usp000hj05 at 250 and
    750, one without a mechanism): masks, scores, grids and point scores are identical to
    the first version-4 implementation.
  - On five events at density 750, the plotted regions differ at 0 of 562,500 nodes.
  - KML text is identical apart from simplekml's process-wide element ids.
  - The grid lookup matches a KD-tree's distances exactly at 380,000 points per event; the
    node differs only at exact ties.
  - `Score(750)` went from 5.3-5.7 s to 1.1-1.2 s.
- **Census over the 4617 events with a focal mechanism.** The region reaches a median 1.48
  and at most 2.35 times the level-1 distance. None touches `Score`'s grid edge, and every one
  contains its coseismic region. 603 deep events are empty.
- **Ecuador stack rebuilt from the database under version 4** (dbguard: s_score_cache and KML
  writes dropped), against the version-3 session:
  - sqrt(VUW) 1.01289 -> 1.01223; 351 -> 331 fitted geophysical terms.
  - usp000hj05's gap is harmless (largest weighted step 6.6 mm).
  - The cumulative steps over 10 mm go 11 -> 39, 24 of them from usp000fsnz around riop
    (ADR-0017 Consequences, `known-issues.md`).
- **Old pickles.** On the 19 version-3 masks of `ecuador_all.pkl`, `score_values` matches
  `HEAD` at 22,909 points each.
- **Regeneration, at the user's request, after the stack test.**
  - All 903 stored KMLs: 296 s, 6 processes, none failed.
  - All 46,432 `s_score_cache` rows (2,121 events): 75 s. 3,311 changed classification
    (coseismic or postseismic in or out); none failed.
  - Afterwards no KML lacks the version-4 tag and no cache row has another hash.

## Known issues / limitations

- usp000fsnz's field is a bump around riop/erec once us7000fxq2's gap removes eight stations'
  decays (`known-issues.md`).
- us10005i9n's region has a detached offshore patch.
- Station-event pairs between 1.5 and 2.5 times the level-1 distance enter `s_score_cache`
  only when a scan scores them.

## Next steps

- Decide whether usp000fsnz's bump around riop needs action: field sigmas from prediction
  error, or more sources.
- Re-run the paper extraction from `ecuador_v4.pkl` if version 4 is kept for the paper.
