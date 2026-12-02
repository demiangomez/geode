# ADR-0016: Zero anchors on each event region's edge replace the net-force compensator

- **Status:** accepted
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

Every co- and postseismic field is built only inside its event's region (ADR-0015) and is
cut where the region ends. The net-force compensator (ADR-0009) stopped the fields from
growing outward. They still did not decay to zero inside the region, though. At each
region's inner edge a field kept a median 26% of its largest station value. Summed across
events with different regions (the cumulative postseismic and total displacement panels),
that left steps. On the Ecuador stack, 235 pairs of neighbouring grid points differed by
more than 10 mm, the largest by 34.6 mm. A station could also disagree with the summed
field around it.

ADR-0009 had tried a zero tie on the region's boundary as penalty rows, and it was
dominated: on a square system every row costs station fit. Zero values at pseudo-sites
keep the system square. That version was recorded only as a trap: the weight was inert,
and the dense sites collapsed the SW regularization offset (`known-issues.md`).

## Decision

- **Zero anchors.** The anchors are the grid nodes just outside the region, i.e. outside
  its mask with a direct neighbour inside it (`sw_okada.region_edge_nodes`). The
  coseismic region is used for steps, the postseismic region for decays. An anchor closer
  than `ANCHOR_CLEARANCE_KM` (10 km) to a station carrying the event is dropped.
- **The interpolation.** Sources are the stations plus the anchors. Observations are the
  stations' displacements, plus zero at every anchor. The system is square and is
  satisfied exactly at both (`SWOkada._station_operator`). The zero columns are dropped,
  so the kernels still map station values only.
- **Same operator for the drawn field and the ties.** Both the drawn field (grid kernels
  and `point_operator`) and every leave-one-out tie use it, for coseismic and postseismic
  constraints alike. The sparse injection inherits it through the tie coefficients.
- **The regularization offset** is computed from the stations and passed explicitly, so
  the anchors cannot move it.
- **Compensator as fallback only.** It applies only where a region has no edge on the
  grid, i.e. no anchor at all. There, a single-neighbour tie stays as it was.
- **Operator version.** `SWOkada.OPERATOR_VERSION` (2) marks the operator. A constraint
  pickled under the compensator rebuilds its grid kernels on the next solve.

## Rationale

All measurements are on the Ecuador stack, 26 fields.

**Drawn field only, solution unchanged:**

- Field at the region's inner edge: median 26% → 2.5% of the largest station value.
- Stations still reproduced exactly (3e-8 mm).
- No overshoot: the largest field value is a median 0.90 of the largest station value.
- Anchors alone and anchors plus compensator gave the same edge and overshoot
  statistics to 0.01. The anchors pin the field wherever the region has an edge on the
  grid.

**In the ties, solved on top of the co-located twin fix:**

- sqrt(VUW): 1.01313 → 1.01289.
- No station's own data misfit worse by more than 0.14%.
- The same 8 interseismic sources.
- Neighbouring grid points more than 10 mm apart in the cumulative postseismic panel:
  157 → 11. Largest jump: 31.2 → 12.9 mm.
- Stations more than 5 mm from the cumulative field: 10 → 7 (abec 24.7 → 21.2 mm).
- Largest change of any step or decay: 10 mm.

**Anchors in the drawn field alone would not be enough.** The anchors exist to say a
field is zero where the event is not detectable. That has to hold for the field that ties
the stations, not only for the picture of it.

**A single-neighbour tie becomes a real interpolation.** With one neighbour it was the
Green's function's ratio between the two distances, above 1 and growing with separation.
With anchors it is the neighbour and the zero ring (usp0008ssb, psto / riop: weight
3.06 → 0.03). It still holds the amplitudes of events long before the data near zero: no
amplitude blew up, as it did when that tie was dropped.

## Consequences

- **The data cannot referee the change.** Each field is only as good as the stations
  behind it. A field cannot be read on its own, apart from its decay toward its region's
  edge: events close in time trade amplitude with one another and with the velocity.
  What the anchors change is that decomposition, not the fit.
  - **riop moves the most.** Its 1998 decay goes from 10.0 to 19.8 mm and its East velocity
    from 1.1 to 3.4 mm/yr. That decay is undetermined by its own data, since its record
    starts in 1996.4, and the 3.06-weight tie had held it.
  - **Stations near riop follow.** The interseismic field moves eastward by up to
    2.3 mm/yr around riop, and by 1.3–1.7 mm/yr at abec, alec, prec, bhec, maec and gqec.
- **A field with few sources in a small region breaks into separate bumps.** The zero ring
  outweighs the stations. us100062hg has two sources about 120 km apart and became a bump
  around each, with near zero between them.
- **A station close to an edge with a large value now meets a steep slope instead of a
  cliff.** Before, the field was cut at the edge (31 mm just inside us7000fxq2's edge near
  ecu.bhec). That is a sign the region is small for what the station records.
- **A side where a region runs off the grid has no anchor**, and is held only by the
  stations. Adding the compensator changes the field there: by up to 29% of the largest
  station value for us60003sc0's decay (1 mm at the grid's eastern edge; its region covers
  2244 of 2909 grid points), by 4–7% for us60003sc0's step, us7000fxq2's decay and
  Pedernales' decay, and by at most 2% for the other 22 fields. The compensator is used
  only where a region has no edge on the grid at all. Using both wherever a region has
  an open side was not measured in a solve.
- **The anchors follow the grid.** They sit on grid nodes, 0–1 spacings outside the true
  region boundary, so a different `grid_spacing` moves them and the ties with them. Most
  of the operator already depended on the grid: the spline tension and the compensator's
  placement are both set from the masked grid.
- **Conditioning.** The median condition number of the normal matrix goes from 2e4 to 3e9.
  `lstsq` handles it; the stations are reproduced to 3e-8 mm.
- **The paper and technical report describe the compensator** and need updating, as does
  `geode/etm/stacker/sw_okada_methodology.md`.

## Alternatives considered

- **Anchors in the drawn field only.** Same display result, solution untouched. Rejected:
  the drawn field and the ties would then make different claims about the same event,
  and the station–field disagreement would stay.
- **Anchors plus the compensator.** Same edge and overshoot statistics, with one more
  source to place. The fields differ only where a region runs off the grid (see
  Consequences). Kept only as the fallback when a region has no edge on the grid; worth
  reconsidering for regions with an open side.
- **Anchors on the region's true contour** (from the event's `Mask`), not on grid nodes.
  This would make the anchors independent of the grid spacing. Not measured.
- **A zero tie as penalty rows** (ADR-0009's alternative). It trades station fit for
  edge reduction (78% edge for 15% misfit, 47% for 35%). The anchors give 2.5% edge for
  0% misfit.
