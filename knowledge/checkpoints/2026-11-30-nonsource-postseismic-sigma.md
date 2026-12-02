# Non-source postseismic rows at 0.3 / 0.9 mm; field-plot clipping and interseismic sources

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

**`PostseismicConstraint` rows now come in two sigmas.**
- **Non-source rows** (stations whose own data do not determine the decay amplitude) take
  their own sigma, 0.3 / 0.9 mm by default. A station that came online years after an event
  then follows the field from the event's onset, not only over its record.
- **Source rows** keep 3 / 9 mm.

On the version-4 Ecuador stack:
- stations more than 5 mm off the fields at 2026.54 go from 13 to 2;
- five short records become interseismic sources (8 -> 13);
- the data fit improves by 104 in weighted residuals.

The field plot also changed:
- a zoomed map no longer draws the fields across the panel frames;
- the Interseismic panel rings the stations that define it, with a legend entry.

## Files / modules affected

**Stacker**
- `geode/etm/stacker/data_classes.py`: `postseismic_nonsource_h_sigma` / `_v_sigma`
  (0.0003 / 0.0009). The `postseismic_h_sigma` comment now says it applies to source rows.
- `geode/etm/stacker/constraints/base.py`: `BaseConstraint.row_sigma(station)`, used by both
  branches of `collect_constraints` and by `update_weights`.
- `geode/etm/stacker/constraints/postseismic.py`:
  - `PostseismicConstraint` takes `nonsource_h_sigma` / `_v_sigma`, with class-level
    defaults for sessions pickled before the option existed.
  - `row_sigma` picks the sigma by `classify_station`.
  - `PostseismicSumConstraint`'s docstring is updated.
- `geode/etm/stacker/earthquake_catalog.py`: both construction sites pass the config values.
- `geode/etm/stacker/stacker.py`: the console summary shows the non-source sigmas.
- `geode/etm/stacker/constraints/registry.py`: the constraint table shows them next to h/v.
- `geode/etm/stacker/stacker.py`: `update_nonsource_weights(h, v)` sets the non-source sigma
  on every `PostseismicConstraint` and in the session config.
- `com/EtmStacker.py`:
  - `-ps_ns` / `--postseismic_nonsource_sigmas` for a new session;
  - shell `update_constraint postseismic_nonsource <h_mm> <v_mm>` for a loaded one;
  - the `-ps` help now says it covers the source rows.
- `geode/etm/core/data_classes.py`: `BaseDataClass.__setattr__` accepts a field the class
  declares even when the instance's captured attribute set predates it. Without this, a
  config unpickled from before the field existed refused to set it.

**Field plot**
- `geode/etm/visualization/field_plot/field_visualizer.py`:
  - `_clip_to_outline` also sets the clip box to the axes;
  - `station_sources` parameter, with `_draw_station_sources` drawing the magenta rings and
    adding the legend entry;
  - the rings are removed with the other station artists.
- `geode/etm/visualization/field_plot/data_classes.py`: `scatter_sources`.
- `geode/etm/visualization/plot_fields.py`: passes `station_sources` through.
- `geode/etm/stacker/diagnostics.py`: the interseismic mask (`is_interseismic`) for the
  Interseismic panel, None for the others.

**Tests:** `geode/tests/test_postseismic_nonsource_sigma.py` (new).

**Knowledge base**
- `decisions/0018-nonsource-postseismic-rows-follow-their-fields.md` (new).
- `studies/2026-11-30-nonsource-postseismic-sigma/` (new).
- `architecture/etm-stacker.md`: row sigmas, and a `PostseismicSumConstraint` bullet the doc
  was missing.
- `STATUS.md`, `known-issues.md`: the `roles.own_data_sigmas` entry.
- `studies/2026-11-30-okada-penalty-and-sigmas/README.md`: how to reproduce those numbers now.

## Architectural decisions

[ADR-0018](../decisions/0018-nonsource-postseismic-rows-follow-their-fields.md).

**The interseismic-source probe (`separability.velocity_sigmas`) sees the tighter rows.** It
always included `PostseismicConstraint` and excluded `PostseismicSumConstraint`. The
fields now pin those stations' decays, so their velocities become determined.

**The fit to the data decides between the variants.** The interseismic field is not
observable apart from the postseismic model, so which stations define it is a convention.

## How it was reached

1. **Extending `PostseismicSumConstraint`'s window to the validity date** gave the same
   result.
   - Once the window reaches the onsets, the decay columns are independent. The constraint
     becomes one equation per borrowed decay (88 -> 229), which is the per-event rows
     restated.
   - Its sqrt(VUW) drop came from the extra rows counted as redundancy.
2. **The per-event non-source rows at 0.3 / 0.9 mm, with the interseismic sources
   re-decided:**
   - 13 -> 2 stations off;
   - sqrt(VUW) 1.01223 -> 1.01198;
   - velocities up to 2.5 mm/yr;
   - cumulative field up to 16.7 mm.
3. **The dof dropped by 15, from five fewer interseismic tie equations.** coec, foec, qui2,
   tpec and tsec became sources. Holding the sources at the configured 8:
   - velocities move by at most 0.43 mm/yr and fields by at most 4.1 mm;
   - the data fit worsens by 58.

   So the large changes, and the better fit, come from the source switch. Freeing the five
   lowers the data residuals by 162 for 15 tie rows (about 11 per row).
4. **The 1998 and 2004 events (before the validity date) are not the driver.** Leaving their
   rows at 3 / 9 mm gives the same shifts.

## Tests executed and results

- **`pytest geode/tests/test_postseismic_nonsource_sigma.py test_stacker_sources.py
  test_postseismic_roles.py test_com_cli_help.py`:** 128 passed, 5 skipped. The new test
  covers:
  - `row_sigma` for source, non-source and unevaluated stations;
  - the fallback for old pickles;
  - collection and `update_weights`.
- **Full re-solve of `~/pg_osu/ecuador_v4.pkl` with the committed code, no patch**
  (`verify_impl.py`) reproduces the patched test exactly:
  - 230 rows at 0.3 / 0.9 mm, 99 at 3 / 9, 22 close-station links at 0.1;
  - sqrt(VUW) 1.01198, dof 218891, data 223,778.8;
  - the same 13 interseismic sources.
- **Field plot:** rendered the Interseismic panel of `ecuador_v4_borrowed_tight.pkl`, full
  and zoomed to 80.2-77.0 W, 2.5 S-0.8 N.
  - With the fix the fields stay inside each frame.
  - The previous clipping, swapped back in, reproduces the overflow across the panels.
  - The rings and the "interseismic source" legend entry show on all three panels.
- **Not tested:** an integration test that a short-record station's history before its
  record matches the fields. The re-solve above checks it on Ecuador (2 stations left, both
  without parameters for the events concerned).

## Known issues / limitations

- **Old sessions:** re-solving a session pickled before this change uses the new 0.3 / 0.9 mm
  default (class attributes). To reproduce an older solve, run
  `update_constraint postseismic_nonsource 3 9` first. On `ecuador_v4.pkl` that gives back
  sqrt(VUW) 1.01223, dof 218906 and the 8 sources exactly.
- **`roles.own_data_sigmas`** still scores sources with non-separable decays at 3 / 9 mm
  (`known-issues.md`).
- **`update_weights` and the VCE** rescale the source rows only.
- **Sparse injection** still caps postseismic coupling at `postseismic_h_sigma`.
- **`PostseismicSumConstraint`** is nearly redundant at these defaults (residual 30.2 -> 0.8)
  and is kept.
- **The source rings** mark the full stations with `is_interseismic`, as decided by the last
  solve.

## Next steps

- **Regenerate the Ecuador session** (and any KML/caches that depend on the solution) with
  the new default, since `ecuador_v4.pkl` holds the pre-ADR-0018 solve.
- **Decide on `roles.own_data_sigmas`:** re-score the sources with the non-source sigma as
  the prior, re-solve, and compare the data fit as above.
- **Optionally drop `PostseismicSumConstraint`:** re-solve without it and compare.
