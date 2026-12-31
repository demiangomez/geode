# ADR-0017: The postseismic region is the 0.45 mm region of the coseismic field

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** stacker_role_selection

## Context

Under ADR-0015 (`SCORE_MASK_VERSION` 3) the postseismic region was the coseismic region's 1 mm
outline stretched to `POST_SEISMIC_SCALE_FACTOR` (1.5) times the level-1 distance, filled to
its convex hull. The stretch kept the shape of the 1 mm outline, so the near-nodal gaps of a
deep event's region moved outward unchanged. The hull filled them, which put postseismic signal
where the dislocation predicts none: usp000hj05 (M7.1, 207 km deep) has such a gap just north
of igs.riop. The user rejected the hull for that reason.

## Decision

- **The postseismic region (level 2)** is where the coseismic displacement field is at least
  `pyOkada.POST_SEISMIC_LIMIT` (0.45 mm), on the coordinates that scale the field's 1 mm
  region to the level-1 distance. It is the same field and the same grid as the coseismic
  region, so it contains it at every node. There is no stretch and no hull; `_fill_convex` is
  gone.
- **Events without a focal mechanism (level 1)** keep the disc of `POST_SEISMIC_SCALE_FACTOR`
  times the level-1 distance.
- **The candidate filters** (`s_score.ScoreTable`, `s_score.batch_score_scan`, pyOkada's
  `EarthquakeTable` and `ScoreTable`) reach `POST_SEISMIC_SEARCH_FACTOR` (2.5) times the
  level-1 distance, because the region now follows the field and is not bounded by 1.5.
- **`SCORE_MASK_VERSION` 4.** It invalidates the cached scores, the cached ETMs and the stored
  KMLs.

## Rationale

**The threshold keeps the regions' size.**
- A field decaying as 1/r^2 reaches 1/sqrt(0.45) = 1.49 times as far at 0.45 mm as at 1 mm.
- On us20005j32, us10005i9n, us100062hg, us20003k7a and usp000hj05, at 0.45 mm the region
  reaches 1.43-1.53 times the level-1 distance, and covers the same Ecuador stations as the
  1.5 stretch without the hull, except for usp000hj05 (abec, poec, prec and qvec in, cxec out).
- Other thresholds reached 1.36-1.46 times the level-1 distance at 0.5 mm, 1.51-1.63 at 0.4 mm
  and about 3 at 0.1 mm.

**The outline follows the field, so a near-nodal gap stays a gap.** usp000hj05's region is two
pieces, 17 km apart at 0.45 mm (38 km for the 1 mm region on the same grid). The gap closes
only between 0.4 and 0.1 mm.

**With the zero anchors (ADR-0016) the gap is harmless in the cumulative field.** On the
Ecuador stack rebuilt under version 4, usp000hj05's largest weighted step between neighbouring
grid nodes is 6.6 mm (2.6 mm under the hull), and the cumulative field is continuous across
the gap.

**Census over the 4617 events with a focal mechanism:**
- The region reaches a median 1.48 times the level-1 distance, more than 1.5 for 560 events
  and at most 2.35 (usp0008phb, M6.3, 87 km deep). Intermediate-depth events reach furthest.
- No region touches the edge of `Score`'s grid.
- Every region contains its coseismic region.
- 603 deep events have an empty region at both thresholds, as they had under version 3.

## Consequences

**On the Ecuador stack, rebuilt from the database under version 4 against the version-3
session:**
- sqrt(VUW) 1.01289 -> 1.01223.
- Fitted geophysical terms 351 -> 331.
- Horizontal velocities change by a median 0.31 mm/yr; the largest is ecu.foec, -1.5 mm/yr
  North.
- **us7000fxq2 (M7.5, 126 km deep) has a near-nodal gap through central Ecuador.** riop,
  erec, abec, alec, bhec, foec, gqec and tnec lose its decay.
- **The decomposition shifts with it.**
  - ecu.alec's usp000fsnz decay goes from -5.9 to 0.3 mm, and bhec drops out of that region.
  - riop and erec (2 km apart, -13 mm North) are left as usp000fsnz's only large sources.
  - Its field falls to near zero within about 40 km: 24 of the 39 cumulative steps over
    10 mm (max 18.6 mm; 11 and 12.9 mm under version 3).
  - This is the "few sources break into bumps" case in `known-issues.md`.
- Stations more than 5 mm from the cumulative field: 7 -> 11 (abec 21.2 -> 13.6, bhec
  10.2 -> 13.0).

**Other effects:**
- **A region can hold a detached patch** where the field rises above the limit again beyond a
  lobe (us10005i9n, offshore). It gets its own anchors, and no station sits in it.
- **The candidate filters reach further than before.** Station-event pairs between 1.5 and 2.5
  times the level-1 distance are not in `s_score_cache` until a scan scores them.
  `batch_score_scan` builds one `Score` per event (it had built one per station-event row).
- **Performance:**
  - `Score` evaluates the Okada model once (`surface_displacement`) and thresholds it at both
    limits.
  - It runs `okadakernel` over cache-sized chunks (`OKADA_CHUNK`).
  - It finds a point's nearest node by arithmetic on the regular grid (`RegularGridIndex`).
  - `Score(density=750)` went from 5.3-5.7 s (two passes) to 1.1-1.2 s, bit-identical.
  - A pickled event mask no longer carries a 23 MB KD-tree.
- **Sessions pickled before version 4** keep their stretched postseismic grid and its own
  lookup. `score_values` uses that lookup when it is not the coseismic one.

## Alternatives considered

- **The convex hull (ADR-0015).** Rejected by the user: fictitious postseismic signal in the
  gaps.
- **Slip on an extension of the fault** (L/4 at each end along strike, W/2 downdip, slip only
  on the extension), scaled as before. The far-field 1 mm outline is that of a point source, so
  the shape barely changed (overlap 0.97-0.99) and the gap stayed.
- **A lower threshold rescaled to 1.5 times the level-1 distance.** At 0.5 mm the shape
  changed little, and the gap stayed and widened.
- **0.4, 0.5 and 0.1 mm without rescaling.** 0.1 mm closes usp000hj05's gap but triples the
  regions. 0.4 and 0.5 mm bracket the 1.5 stretch's size.
