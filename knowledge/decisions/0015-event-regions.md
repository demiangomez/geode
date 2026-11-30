# ADR-0015: Event regions: the coseismic region is the detectable area, the postseismic region its convex hull

- **Status:** superseded in part by ADR-0017 (the postseismic region is the 0.45 mm region of the coseismic field, no hull); the coseismic region and the cache keys stand
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

`pyOkada.Score` decides, per event, which stations get a coseismic step (coseismic region)
and a decay (postseismic region), and the stacker builds and draws each event's fields only
inside those regions. The coseismic region is where a uniform-slip fault on either nodal plane
(Wells-Coppersmith dimensions) gives more than 1 mm; the postseismic region is that area
stretched by `POST_SEISMIC_SCALE_FACTOR` (1.5) about the epicentre. By definition the
postseismic region contains the coseismic one. On the Ecuador stack:

- Commit `681a220` (2026-10-22) made the area horizontal-only. Above a deep source the
  horizontal displacement vanishes, so a deep event's area became a ring and the stretched
  region no longer contained it (56 grid points of usp000jta1, 35 of usp000hj05 coseismic but
  not postseismic).
- The `s_score_cache` hash covered only the formula constants, so station scores from before
  that commit survived it: 23 of 506 cached pairs disagreed with the code, igs.riop carrying a
  step and decay of usp000hj05 outside both regions.
- Even in 3D, a deep event's area splits into lobes along near-nodal directions of the
  uniform-slip model. usp000hj05 (M7.1, 207 km) has two, with a band between them just north
  of igs.riop. The postseismic field, cut to zero in that band, removed about 20 mm of
  eastward cumulative displacement 25-50 km from riop while riop, a source of the field, kept
  it: the station pointed at azimuth 338 degrees, the field around it at about 300.

## Decision

- The area uses the 3D displacement again (`681a220` reverted for both the mask and the
  score value).
- The coseismic region is that area, unchanged: it decides which stations get a step.
- The postseismic region is the convex hull of the stretched area, together with the coseismic
  region, both in the stored grid and at every query (`Score.__init__`, `Score.score_values`,
  `_fill_convex`).
- `SCORE_MASK_VERSION` (3) is part of the cache hash (`s_score.score_cache_hash`) and of the
  cached-ETM signature, so a change to the regions recomputes cached scores and ETMs.

## Rationale

How postseismic deformation is distributed around an event was never tied to the coseismic
lobes, so cutting the postseismic field at them has no basis, and the gaps it leaves are
artefacts in the cumulative field. The coseismic region keeps the model's shape: a station in a
near-nodal gap would get a step where the model predicts less than 1 mm.

Measured on the Ecuador stack against version 2: postseismic areas grow by 10-20% for most
events (up to 57%, usc000f4ij); 53 station-event pairs gain a decay and none a step.

## Consequences

- The KML polygons stored in the `earthquakes` table (`c_kml`, `cp_kml`), which the web app
  draws, carry the version (`KML_VERSION_TAG`) and are rebuilt by `Mask` when it is stale; the
  903 stored before this change were regenerated (`known-issues.md`).
- Sessions and cached ETMs built under an earlier version keep their event lists until rebuilt.

## Alternatives considered

- **Convex hull for both regions** -- rejected by the user: the coseismic s-score region stays
  as it is. It would have given 28 stations a step on top of their decay and 9 a step and a
  decay, many where the dislocation predicts less than 1 mm.
- **A disc to the farthest extent** -- larger than the hull for elongated events.
- **Keep the lobes and only stop the display from painting across them** -- the display fix
  was made anyway (`field_visualizer.coverage_mask`), but the cumulative field would keep the
  stripes.
