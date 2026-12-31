# ADR-0021: One source list per postseismic field; role test uses the non-source tie

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** `stacker_role_selection`

## Context

Two review findings about which stations are the sources of a postseismic field.

**The ties and the drawn field used different source lists.**
- The leave-one-out ties take their sources from `classify_station`
  (`constraints/postseismic.py:28-58`). It reads `Station.postseismic_resolved`, which
  `roles.assign` sets to separable AND determined (`constraints/roles.py:326-327`).
- The grid field, its covariance (K C Kᵀ), the point operator and the sparse-station
  predictions took theirs from `SWOkada.field_station_list` (`constraints/sw_okada.py`).
  That list only excludes `Station.undetermined`, the determinability test.
- So a decay that is determined but not separable was a non-source row in the solve, tied to
  the field at 0.3 / 0.9 mm (ADR-0018). Yet it was also a source of the drawn field. Its value
  is the field's own prediction, so as a source it re-asserted that prediction. The sparse
  path (`constraints/sparse.py:build_fields`) did the same.
- Coseismic was already consistent. `CoseismicConstraint.select_stations` and
  `field_station_list` both use `Station.determines(event)`.
- The plane fit is not involved. `FaultGeometry` fits only coseismic offsets the station
  determines (`constraints/fault_geometry.py:118-119`), and the postseismic constraints share
  that object (`earthquake_catalog.py:517,543`). No decay enters the plane fit.

**The role test assumed the old 3 / 9 mm non-source tie.**
- `roles.own_data_sigmas` gives each non-separable decay a prior when it computes the other
  parameters' own-data sigmas. The prior was `postseismic_h_sigma` / `_v_sigma` (3 / 9 mm).
- A non-separable decay is never a source, because `assign` requires separability. So the
  solve always ties it at `postseismic_nonsource_h_sigma` / `_v_sigma` (0.3 / 0.9 mm,
  `PostseismicConstraint.row_sigma`).
- The looser prior inflated the other parameters' own-data sigmas against the 40 mm
  `source_sigma_limit`. That could demote sources, or drop events that qualify under the real
  tie.

## Decision

The user chose all three points.

1. **One source list: separable AND determined.** `PostseismicConstraint.field_station_list`
   overrides the `SWOkada` property. It returns the stations `classify_station` calls
   'constraining', which is the list `select_stations` hands the ties. The grid operator,
   K C Kᵀ, the point operator and `sparse.build_fields` all read this property, so they now
   use the same sources as the ties. `SWOkada.OPERATOR_VERSION` goes to 3, so a pickled
   session rebuilds its grid operators on the next solve.
2. **Non-separable decays enter the role test at the non-source tie.** `own_data_sigmas`
   uses `postseismic_nonsource_h_sigma` / `_v_sigma` (0.3 / 0.9 mm) as their prior.
3. **Separable decays stay prior-free**, including the ones that turn out undetermined and
   are then tied as non-sources in the solve.

## Rationale

- The paper (`joint_etm_stacker.tex`, line 594) states that the same sources define the
  leave-one-out constraints, the gridded field and the plane fit. The plane fit uses
  coseismic offsets, which were already consistent. Choosing the narrower list
  (separable AND determined) for the field keeps the role test unchanged and makes the
  field match the rows that the solve treats as sources.
- The prior in the role test should be the tie the solve applies. A non-separable decay has
  only one possible role, so its tie is known before the test runs.
- A separable decay's role is what the test decides. A prior that depended on the outcome
  would make each verdict depend on its neighbours' verdicts. Without it the test is
  conservative: freer columns can only raise the other sigmas.

## Consequences

Measured on `~/pg_osu/ecuador_all.pkl` (the ADR-0020 session). Role assignment was re-run,
every grid operator was rebuilt, and the stack was solved with the code before and after.
Re-running role assignment with the old code reproduced the pickled roles exactly.

| | before | after |
|---|---|---|
| sqrt(variance of unit weight) | 1.01262 | 1.01262 |
| interseismic sources | 13 | 13, same stations |
| postseismic roles (resolved / undetermined) | | unchanged for every station and event |
| largest parameter change | | 0 (solution and sigmas bit-for-bit identical) |
| leave-one-out sources per event | | unchanged |

Field sources (determinability alone → now the leave-one-out sources). Only five events
change. The grid-operator count is after co-located stations are removed.

| event | field sources | grid operator | removed |
|---|---|---|---|
| us20005j32 (Pedernales) | 11 → 9 | 10 → 8 | col.vivi, ecu.foec |
| us10005i9n | 6 → 5 | 5 → 4 | ecu.foec |
| us2000jlfv | 10 → 9 | 9 → 8 | ecu.tpec |
| us60003sc0 | 8 → 7 | 7 → 6 | ecu.tpec |
| us7000fxq2 | 16 → 13 | 16 → 13 | ecu.dpec, ecu.tpec, ecu.tsec |

The other 12 events already had matching lists. The solve does not change, because only the
drawn fields, their sigmas and the sparse predictions read `field_station_list`. Sparse
stations are off in this session.

The role-test prior (point 2) moved 211 of 375 finite own-data sigmas by more than 0.01 mm.
The largest drops were at the non-separable decays themselves, such as ecu.tpec usp0008ssb,
841 → 789 mm. No sigma crossed the 40 mm limit. The closest were ecu.tpec us2000jlfv
(38.1 → 35.9 mm) and ecu.dpec us7000fxq2 (39.8 mm). Both were already below the limit, and
both are non-separable. They are the decays this ADR removes from the drawn fields. Five decays
changed between finite and infinite: igs.qui3 / igs.qui4 for usp0008ssb and usp000fsnz,
and ecu.tsec for usp0008ssb. All five are non-separable, so their role cannot change.

Not covered by this measurement:
- Events the session dropped when it was built. Their columns are gone from the pickle, so
  re-running roles cannot restore them. A fresh `build_system` is needed to see whether the
  tighter prior keeps an event the old one dropped. That needs the database.
- Sessions with several relaxations, or with sparse stations.

Other consequences:
- A pickled session rebuilds its co- and postseismic grid operators on the next solve
  (`OPERATOR_VERSION` 3).
- Re-running roles through `add_earthquake` / `remove_earthquake` still leaves the other
  events' operators built on their old sources (known-issues.md).

## Alternatives considered

- **Determined only, for both the ties and the field.** Rejected: an inseparable decay would
  become a source tied at 3 / 9 mm, although its own record cannot tell it from the
  velocity.
- **Keep 3 / 9 mm in the role test and fix only the docstring.** Rejected: the test would
  keep modelling a tie the solve does not apply.
- **Iterate the role test to a fixed point**, giving each undetermined separable decay the
  non-source prior in the next pass. Rejected for now: closer to the solve, but a decay that
  gets promoted loses its prior and raises its neighbours' sigmas again, so the iteration
  can oscillate and needs a cap.
