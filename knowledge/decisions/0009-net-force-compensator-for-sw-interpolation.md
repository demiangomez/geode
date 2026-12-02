# ADR-0009: Restore the far-field force balance with a compensating body force

- **Status:** superseded by ADR-0016 (zero anchors on each region's edge); the compensator remains the fallback for a region with no edge on the grid
- **Date:** 2026-11-28
- **Branch (if not master):** stacker_role_selection

## Context

The SW-Okada interpolation represents a seismic displacement field as body forces at the
stations. `get_qpw`'s Green's functions carry a `(3-nu)ln(r)` term, so in the far field

    sum_i (3-nu) ln(r_i) f_i  ->  (3-nu) ln(r) sum_i f_i

A non-zero **net** body force therefore gives a field that GROWS logarithmically instead of
decaying. Measured on the Ecuador stack over a ring outside the mask, out to 5R, the fields
had a far-field slope of **+0.071 horizontal and +0.109 vertical** -- growing, on 20 of 20
postseismic fields -- and at their own s-score mask edges they reached
0.4-26 mm, in several cases ABOVE their own stations' amplitude. Drawn cumulatively across
events with different masks, that reads as a sharp step in postseismic deformation, which
is what prompted this work.

The far-field force balance (`sum fx = sum fy = sum fz = 0`) is the condition that kills
it, and it already existed. It had been switched off in the interpolation path and gated
at `N >= 16` in the constraint path because it fought the data: applied at every N it left
the coseismic fields missing their own stations by **77-80%** of field amplitude, visible
on the map as station vectors disagreeing with the field they sit in.

It was also gated by `SWOkada.has_spatial_information` -- off where fewer than two stations
span an event's onset, because the field is then a network-wide constant, a constant has
maximal net body force, and the condition distorted it into a lobed pattern (`usp0008ssb`
missing its own stations by up to 36.8 mm on ~20 mm amplitudes).

## Decision

Add **one** compensating body force outside the drawn region, carrying whatever net force
the stations' own forces come out with, and apply the balance over the augmented source
set. In **both** paths that build an SW-Okada system:

- `_compute_grid_prediction_kernels` (field interpolation). No gate to respect; the
  balance is simply on. Changes only what is rendered.
- `_compute_interpolation_coefficients` (leave-one-out constraint coefficients). The
  balance applies to every field, except a tie built from a single neighbour, which is
  left as it was (see `known-issues.md`). Changes the solution.

Unconditional: there is no switch. The on/off switches that existed while this was being
measured (`seismic_net_force_compensator` / `-no_compensator` / `compensator`, and
`seismic_force_balance_gated` / `-gated_balance` / `balance_gates` for the legacy gates)
were removed once the result was settled, along with `SWOkada.has_spatial_information`.
Placement is `SWOkada.COMPENSATOR_DISTANCE = 1.5` times the radius of the drawn region,
from the station centroid.

`FaultGeometry.determine_plane` still builds its systems with the unpaid, gated balance
(`_compute_sw_okada_system`'s `force_balance` default, `_FORCE_BALANCE_MIN_SITES`). It
only chooses between the two nodal planes, and changing it would change which plane is
picked, so it was left alone.

## Rationale

**The misfit was a degree-of-freedom deficit, and it was exactly countable.** The
interpolation is square: 3N body forces against 3N station displacements, so it inverts
and reproduces every station exactly. The balance adds 3 rows without adding unknowns,
leaving the system overdetermined by exactly 3. That -- not any property of the physics --
is the entire source of the 77% misfit.

Three rows cost three degrees of freedom, so give back three. One extra source carries
exactly 3 unknowns (fx, fy, fz). The system is square again and satisfies **both**
conditions simultaneously rather than trading between them. Measured across all 32 Ecuador
fields: worst station misfit **3.6e-09 mm**, `|sum f|` at 1e-16 horizontal and vertical,
and the far-field slope goes negative on every field -- median **+0.071 -> -0.609**
horizontal and **+0.109 -> -0.696** vertical.

Those slopes are measured OUTSIDE the mask (a ring out to 5R). A slope fitted inside the mask measures the field still rising toward its own maximum, not the asymptotic decay, and understates the effect: in-mask the same fields read -0.009 -> -0.27 horizontal
and +0.109 -> +0.064 vertical, which made the vertical look unfixed when it is not.

**Placement matters and is the only real tuning.** A point force has a log singularity at
its own location, so a compensator inside the drawn region gets that singularity rendered:
the field peak went to 5.5x the station amplitude at the epicentre and 14.8x at the station
centroid, against 1.95x untied. Outside the region it is 1.82x -- below untied. Closer is
better for the far field, since the cancellation only takes hold beyond the compensator
(edge amplitude 54/58/63/68% of untied at 1.2/1.5/2/3 R), and the answer barely moves with
the direction chosen (62.8/65.3/64.4% at 0/90/180 degrees). 1.5 R is the compromise.

**It retires the constant-field special case in this path.** The compensator absorbs the
net force a spatially constant field demands, so the constant is reproduced exactly like
anything else rather than being distorted into lobes. `usp0008ssb`, the field that started
this: station scatter 0.048 (a genuine common mode), field magnitude CV 0.055 -> 0.245 and
direction spread 1.1deg -> 4.4deg, with the stations hit exactly. Still recognisably a
common mode, no lobing, against the old condition's 36.8 mm misfit. The residual gradient
is the compensator's own distant field and is not supported by data -- it is small and
bounded, which the `ln(r)` growth was not.

## Consequences

- The field interpolation needs no weight and no tuning: the compensator is free, so there
  is nothing to trade and nothing to sweep.
- **The legacy gates are gone.** Both were calibrated when the condition was
  unaffordable and existed to contain the damage; the compensator removes the reason for
  them, and the interpolation path never had a gate to apply -- leaving them on meant the
  rendered field and the station parameters rested on different assumptions for the same
  event.

  What they change is the postseismic amplitude of events no station anchored. Median
  amplitude relative to no compensator, for events with fewer than two anchors: **1.001**
  gated, **0.591** ungated (`usp0008ssb` 23.95 -> 10.00 mm). Anchored events barely move
  either way (0.96).

  The data cannot referee it -- sqrt of the variance of unit weight is 1.0121 every way
  round -- but that is indifference, not symmetry: a postseismic field that crosses the
  network without decaying is not a physically possible elastic field, and one that decays
  is. The velocity that moves with it (0.63 mm/yr horizontal median, against 0.11 gated)
  is a decomposition convention between decay and linear rate, not a measurement being
  damaged.

- **How much of the shrinkage is physics and how much is parameterization.** The decay is
  required; its rate comes from the SW Green's function and from where the compensator
  sits, which are modelling choices. Sweeping `COMPENSATOR_DISTANCE` over a 2.5x range:

  | distance | common-mode amplitude ratio (median) | range | velocity dh |
  |---|---|---|---|
  | 1.2 R | 0.633 | 0.361 - 0.758 | 0.691 mm/yr |
  | 1.5 R | 0.591 | 0.416 - 0.804 | 0.633 |
  | 2.0 R | 0.630 | 0.477 - 0.866 | 0.529 |
  | 3.0 R | 0.674 | 0.552 - 0.912 | 0.439 |

  The ~40% shrinkage is robust -- it is a consequence of requiring decay, not of the
  placement. The spread per event (0.36 - 0.91) is wider than the spread of the median
  across placements (0.59 - 0.67), so a single event's amplitude carries real placement
  sensitivity even though the network-level answer does not.

- `dislocation_model` is deliberately built WITHOUT the compensator:
  `grid_system.predict_seismic_deformation` uses it for the field covariance, which should
  keep reflecting what the stations alone support.
- The Okada annihilator is padded with zeros for the compensator -- it is defined on
  station forces and has nothing to say about a source that is not a station.

## Alternatives considered

- **Zero-amplitude tie on the s-score boundary** (implemented, measured, then removed in
  the same session). Says the field is zero where the event is not detectable. It works,
  but it is a penalty on a square system, so it buys edge reduction by spending station
  fidelity: 78% edge for 15% misfit at weight 0.25, 47% for 35% at parity. The compensator
  gets 61% edge for 0% misfit -- better on both axes and free. Removed as strictly
  dominated. Two traps found while building it are recorded in `known-issues.md`.
- **Force balance with no compensator, ungated.** 24% edge, but 77% station misfit. This is
  the state that was already rejected and that the gating existed to contain.
- **Keeping the legacy gates in the constraint path** (shipped briefly, then reversed).
  The argument for keeping them was that removing them shrinks unanchored amplitudes ~40%
  with no fit improvement, so the shrinkage is unsupported. That is wrong: the fit statistic
  being indifferent does not make a non-decaying field and a decaying one equally valid.
  Only one of them is a possible elastic field. Rejected in favour of the physical
  constraint; the gates were later removed outright.
- **Compensator plus gating the vertical by N as well.** Tested: it touches only the N>=16
  fields (-9.7% median WRMS there, everything else byte-identical) but leaves the
  degenerate vertical zero-tie in place at small N, which is a real defect rather than a
  conservative choice. Rejected in favour of fixing it.
- **Compensator at the epicentre.** Best far-field decay (slope -0.715) and physically the
  natural place, since an earthquake has no net force. Rejected: its log singularity is
  inside the drawn region and the field peak reaches 5.5x the station amplitude.
- **Several compensating sources.** Each adds 3 unknowns against the same 3 balance rows,
  so anything beyond one leaves the system underdetermined. One is not a choice, it is the
  only number that restores squareness.
- **Tapering the drawn field at the mask edge.** Removes the visual step without touching
  the fit, but it is cosmetic: the field would still be growing outward underneath, and the
  velocities read off it would still be wrong.
