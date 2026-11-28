# Postseismic column deletion, role selection, and dissolving the sparse class

- **Date:** 2026-11-27
- **Branch:** stacker_role_selection (branched from stacker_refactor, **nothing committed**)

## Summary

Chasing whether sparse stations can be injected at full data strength led somewhere else:
every missing postseismic decay column in the stack comes from one mechanism, that
mechanism decides using full stations only and applies its decision to sparse stations
too, and deleting a column a station is sensitive to biases that station's velocity
rather than cleaning it up. Promoting every sparse station to full and tying every
station carrying a parameter to every other one — no constraining/to_constrain
distinction — takes the events with a surviving postseismic decay from 8 of 20 to 23 of
25, improves field-to-station agreement from 0.097 to 0.064, and leaves station fits
unchanged.

## Files / modules affected

All uncommitted on `stacker_role_selection`:

- `geode/etm/stacker/constraints/roles.py` — **new**. `decay_separability`,
  `score_pairs`, `assign`, `summarize`, `MIN_SOURCES = 2`.
- `geode/etm/stacker/earthquake_catalog.py` — `assign_postseismic_roles`, used in place
  of `drop_unconstrainable_postseismic` when `postseismic_role_tolerance` is non-zero.
- `geode/etm/stacker/constraints/postseismic.py` — `classify_station` consults the role
  table (via `getattr`, so pre-branch pickles still load); `select_stations` returns
  targets that include the sources.
- `geode/etm/stacker/data_classes.py` — `Station.postseismic_roles`,
  `EtmStackerConfig.postseismic_role_tolerance`.
- `geode/etm/visualization/station_event_timeline.py` — **new**; coverage/role timeline,
  see below.

Defaults are inert (`postseismic_role_tolerance = 0.0`). The `select_stations` change is
**not** gated and alters behaviour on this branch even with role selection off.

## What was established by measurement

Scripts and pickles in the session scratchpad (`sparse_strength/`), listed at the end.

1. **One mechanism, not five.** All 92 missing (station, event) decay columns come from
   `drop_unconstrainable_postseismic`. `jumps._validate_jump_configuration`, the
   least-squares window guard and the rank-deficiency path contribute **zero**.
2. **It drops 13 of 20 events**, i.e. 92 of 216 admitted pairs, including M8.2 (1994),
   M8.4 (2001) and M8.0 (2007).
3. **The decision is a one-way ratchet.** `classify_station` reads `jump.p.jump_type`,
   which the drop itself mutates (`COSEISMIC_JUMP_DECAY` → `COSEISMIC_ONLY`), so
   re-running can never restore an event however many resolving stations are added.
   `_recompute_affected_stations` calls the drop after every rebuild, so a session can
   only ever lose events.
4. **It decides on full stations and applies to sparse ones.**
   `earthquake_catalog.py:269` counts over `self.stations`; the demotion at line 277
   runs over `self.stations + self.sparse_stations`. `usp000fmtk` (2007.69, M6.8) has
   **four** sparse stations that caught the onset with 18 years of post-event record
   (col.buen, col.cali, col.popa, col.tuma) and is dropped because none of them is full.
5. **The sole strict interseismic anchor is the most biased station.** `ecu.qui2` has
   zero fit decay columns and four dropped, two of which fell inside its own record. It
   is eligible *because* the drops made it look clean.
6. **Source stations were never targets.** `PostseismicConstraint.select_stations`
   returned the two sets disjoint, contradicting its own docstring and
   `CoseismicConstraint`, which returns the same list twice. An event every station can
   resolve therefore got **no constraint equations at all** — `us7000jl3s`: 16
   constraining, 0 targets, 0 equations.
7. **An unresolvable event's zero-tie does not hold.** Retaining all events with no field
   for 12 of them left 26 of 70 columns past their 3 mm tie, worst 37 mm at `bra.amta`.
8. **Borrowing needs no new machinery.** Tightening a flat-column station's tie from the
   3 mm field tolerance to 0.01 mm changed sqrt(vuw), beta, rel and the worst WRMS
   increment by **nothing** across a 300x range — the existing mutual constraint already
   supplies the amplitude, because nothing pulls against it. (Scoped to events that have
   a field; a zero-tie is a different regime, see 7.)
9. **The completeness gate protects against nothing.** Promoted stations (22 of them,
   down to col.vivi at 24% complete) fit at WRMS median 0.976, max 1.151.

## Results

Sparse off throughout unless stated; `off` is `stacker_refactor` behaviour.

```
mode             stns     vuw   WRMSmed  WRMSmax  fields  beta med  beta>0  rel med
off                31   1.0117    0.927    1.147       5    -0.406     2/5    0.097
allfull            53   1.0152    0.953    1.237      17    -0.132    7/17    0.109
allfull_mutual     53   1.0145    0.951    1.217      23    -0.083   10/23    0.064
```

`allfull_mutual` = every sparse station promoted (`min_span_completion = 0`) and every
station both source and target. Events with a surviving decay: **23 of 25**, against 8 of
20 for `off`. The catalogue grew from 20 to 25 events because promoted stations
contribute their own s-score events.

The stations worst affected by one-way sparse injection improved as peers:
`ecu.piec` 2.095 → 0.875, `bra.amta` 1.694 → 0.973, `ecu.qvec` 1.655 → 0.954.

## Architectural decisions

**The same error appears in three places: a data-availability property deciding a
modelling question, resolved by deletion.** `is_interseismic` (has pre-event data →
is the velocity trustworthy), `drop_unconstrainable_postseismic` (did anyone catch the
onset → does the column exist), `min_span_completion` (% of days present → does the
station get parameters). In every case the constraint system already answers the question
correctly: a station that cannot determine a parameter takes its value from the
neighbours through the tie that already exists. Deletion is the one option that pushes
the signal into the velocity instead.

**The constraining/to_constrain distinction does not earn its place.** Every station with
a matching parameter should carry one equation tying it to all the others, leave-one-out.
`_get_target_cols` already excludes the target from its own source list and
`compute_constraint_coefficients` is already documented leave-one-out, so the machinery
needs no change — only the same list passed for both. Not promoted to an ADR yet: one
network, one configuration, and the far-field question below is unresolved.

## Tests executed and results

Every run: Ecuador stack, mag >= 6.5, relaxation 0.5, `interseismic_max_inflation = 4`,
8 workers. Pickles under
`/tmp/claude-1001/-home-demian-geode/b7b57068-90ce-4be0-b64c-3ec5a16e5db7/scratchpad/sparse_strength/`
(session-scoped — **rebuild rather than rely on these**).

- `off` / `capped` / `half` / `full` — sparse injection at four strengths. Full strength
  degrades full stations (WRMS max 2.29 vs 1.14) and halving the weight recovers almost
  none of it. Superseded: the whole comparison was run on the broken column structure.
- `nodrop` — all events retained, nothing borrowed. Source of result 7.
- `mutualonly` / `mutualroles` — isolates the un-gated `select_stations` change from role
  selection. The beta shift is the `select_stations` change, not role selection.
- `allfull`, `allfull_mutual` — the table above.
- No pytest run. The branch has no tests for `roles.py`.

## Known issues / limitations

- **Far-field decay is unresolved and is the open question.** 10 of 23 fields have
  beta > 0 under `allfull_mutual`. This is *not* a regression — the baseline is 2 of 5,
  the same proportion — but it is now visible across more events. Four of the six worst
  are below `_FORCE_BALANCE_MIN_SITES = 16`, so the net-force condition is never applied
  to them; plausible but unverified.
- **`us60003sc0` does not fit that explanation**: M8.0, 34 stations, above the
  force-balance threshold, beta −0.406 → +0.595 while `rel` improved 0.223 → 0.077. The
  field tracks its stations better and grows with distance simultaneously. Unexplained.
- `min_time_span` (2.5 yr) still excludes 14 stations and has not been tested. By the
  argument above the real gate should be whether a station's design can be formed at all
  (rank), not span or completeness.
- `postseismic_role_tolerance` may be vestigial. With the mutual design every station is
  a source, so the separability cutoff only decides the drop gate, which reduces to "are
  there two stations with this column".
- If the mutual design holds, `constraints/sparse.py` is largely unnecessary — free fits,
  Schur-eliminated local intercepts and tempered injection weights all exist to handle
  stations that could simply be full ones with constraint-dominated parameters.
- Session caveat: a prototype tightening borrowers' ties hard-pinned 21 stations to a
  zero-tie before the guard was added. Any scheme that tightens a tie must skip
  zero-tied constraints.

## Next steps

1. **Diagnose `us60003sc0`.** It is the one result that contradicts the picture.
2. **Test the force-balance hypothesis** for the low-N fields by lowering
   `_FORCE_BALANCE_MIN_SITES` and re-measuring beta.
3. **Decide the fate of the sparse class.** If mutual + promote holds on a second
   network, delete the completeness gate and most of `constraints/sparse.py`.
4. **Replace `min_span_completion`/`min_time_span` with a rank test.**
5. Add tests for `roles.decay_separability` — in-record and pre-record events, and the
   zero-epochs-after case.
