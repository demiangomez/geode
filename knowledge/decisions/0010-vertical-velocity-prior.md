# ADR-0010: A zero-mean prior on every station's vertical velocity

- **Status:** accepted
- **Date:** 2026-11-28
- **Branch (if not master):** stacker_role_selection

## Context

Every other stacker constraint is relative. The interseismic tie pulls a station's velocity
towards its neighbours' interpolation; the co- and postseismic ties pull each amplitude
towards its event's field. None of them fixes the level of the vertical velocity, and a
station whose record is short, or starts after an event, can trade its vertical velocity
against its own postseismic decays almost freely.

Measured on the Ecuador stack (`~/pg_osu/ecuador_all.pkl`, 52 stations) before the change:
the median vertical velocity was 3.1 mm/yr in magnitude, the 90th percentile 7.7, the largest
22 (bra.amta and bra.amtg). Several stations that started in 2023 sat at -6 to -11 mm/yr.
Formal vertical-velocity sigmas were 1-3 mm/yr at all but one station, and 9 stations had a
correlation stronger than 0.7 between their vertical velocity and one of their postseismic
vertical amplitudes (bra.amta: -0.84 against the 2016 Pedernales decay). These are not
credible secular vertical rates.

## Decision

A new constraint type, `VerticalVelocityConstraint` (`constraints/vertical_velocity.py`,
registry key `vertical_velocity`): one pseudo-observation per full station, vertical velocity
= 0 with sigma `EtmStackerConfig.vertical_velocity_sigma` (CLI `-vv`, mm/yr; shell
`update_constraint vertical_velocity <mm>`). Default 2 mm/yr. It is always applied.

- **Vertical only.** The East and North rows carry an infinite sigma: they add nothing to the
  normal equations, and `registry.constraint_rows` counts only finite-sigma rows, so the
  constraint adds one row per station to the redundancy, not three.
- **Not in the interseismic eligibility probe.** `solve` assembles the probe without it, as it
  already did without the interseismic constraint. The prior shrinks every vertical velocity's
  variance by assumption, and the probe would read that as the data separating velocity from
  decay.
- **No field.** `interpolate_fields_to_grid` skips it.

## Rationale

A soft prior acts in proportion to how poorly the data determine the parameter: a station
whose own data pin its vertical rate well below the prior sigma is barely moved, and one
whose rate is mostly trade-off is pulled towards zero. A hard rule (fixing some stations'
vertical velocity) or dropping decays would not have that property.

Sweep on the Ecuador stack (same built system, solved with each sigma; vertical fit = median
per-station vertical WRMS increment, posterior fit to own data over prior fit):

| prior sigma | median \|v_up\| | 90th pct | largest | vertical fit | r > 0.7 |
|---|---|---|---|---|---|
| none | 3.11 | 7.74 | 22.0 | 0.949 | 9 |
| 5 mm/yr | 1.99 | 4.48 | 18.5 | 0.953 | 8 |
| 3 mm/yr | 1.32 | 2.64 | 14.8 | 0.953 | 7 |
| 2 mm/yr | 0.65 | 1.70 | 10.9 | 0.954 | 7 |
| 1 mm/yr | 0.23 | 0.76 | 4.6 | 0.957 | 0 |

At 2 mm/yr the vertical fit worsens by about 0.5%; sqrt(variance of unit weight) moves from
1.01284 to 1.01304. The best-determined station, col.buen (formal 0.43 mm/yr), stays at -0.02
mm/yr at every sigma. Horizontal velocities are unchanged to the last bit: the vertical is
solved independently of the horizontal. With the constraint removed from the registry the
solution is bit-for-bit the one from before the change. The pickle is stale relative to this
branch and was used only as a fixed input.

## Consequences

- What the vertical velocities give up moves into the vertical postseismic amplitudes: at 2
  mm/yr they change by a median of 1.6 mm, at most 25 mm. The prior does not remove a signal
  from the data; it only stops it being reported as a secular rate. bra.amta still comes out
  at +10.9 mm/yr at 2 mm/yr: its record is 2.8 years long (2015.1-2017.9), and bra.amtg
  (2018.8-2024.4) carries the same velocity because stations under 5 km apart have their
  parameters linked. What drives bra.amta's rate has not been investigated.
- The prior's sigma is a statement about how large secular vertical rates can plausibly be in
  the region. 2 mm/yr is a starting value, not a calibrated one.
- A session pickled before this change cannot be rebuilt: its registry has no
  `vertical_velocity` key. Start a fresh session.

## Alternatives considered

- **Leave the vertical free** -- the trade-off above.
- **Tighten the interseismic vertical tie** -- it is relative; tightening it makes the network
  move together, it does not bound the level.
- **Put the prior inside `InterseismicConstraint`** -- `update_weights` resets every equation's
  sigma to that constraint's (h, h, v), which would overwrite the prior's, and the constraint
  table could not show it separately.
- **Add it to the normal equations directly in `solve`** -- simpler, but it would bypass the
  constraint table, the constraint residual sum and `update_constraint`.
