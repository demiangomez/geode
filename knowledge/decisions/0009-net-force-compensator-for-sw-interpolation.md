# ADR-0009: Restore the far-field force balance with a compensating body force

- **Status:** accepted
- **Date:** 2026-11-28
- **Branch (if not master):** stacker_role_selection

## Context

The SW-Okada interpolation represents a seismic displacement field as body forces at the
stations. `get_qpw`'s Green's functions carry a `(3-nu)ln(r)` term, so in the far field

    sum_i (3-nu) ln(r_i) f_i  ->  (3-nu) ln(r) sum_i f_i

A non-zero **net** body force therefore gives a field that GROWS logarithmically instead of
decaying. Measured on the Ecuador stack, the fields had a far-field slope of **-0.009** --
flat; they were not decaying at all -- and at their own s-score mask edges they reached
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
- `_compute_interpolation_coefficients` (leave-one-out constraint coefficients). Pays for
  the conditions already being applied and adds none: `_FORCE_BALANCE_MIN_SITES` and
  `has_spatial_information` stay exactly as they were. Changes the solution.

Config: `EtmStackerConfig.seismic_net_force_compensator` (default True), CLI
`-no_compensator`, shell `compensator on|off`. Placement is
`SWOkada.COMPENSATOR_DISTANCE = 1.5` times the radius of the drawn region, from the
station centroid.

## Rationale

**The misfit was a degree-of-freedom deficit, and it was exactly countable.** The
interpolation is square: 3N body forces against 3N station displacements, so it inverts
and reproduces every station exactly. The balance adds 3 rows without adding unknowns,
leaving the system overdetermined by exactly 3. That -- not any property of the physics --
is the entire source of the 77% misfit.

Three rows cost three degrees of freedom, so give back three. One extra source carries
exactly 3 unknowns (fx, fy, fz). The system is square again and satisfies **both**
conditions simultaneously rather than trading between them. Measured across all 32 Ecuador
fields: worst station misfit **3.6e-09 mm**, `|sum f|` at 1e-16, far-field slope
**-0.009 -> -0.27**.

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
- `has_spatial_information` still governs the constraint path, and the measurement that
  justifies keeping it is **amplitude bias, not constraint WRMS**. Constraint WRMS is not a
  referee here: changing a tie changes its own residual definitionally, and for a field only
  one station observed there is nothing independent to be right against. The honest test is
  what the balance does to amplitudes the data cannot determine. Median postseismic
  amplitude relative to no compensator:

  | | common-mode events (anchors < 2) | anchored events |
  |---|---|---|
  | gated (shipped) | **1.001** [0.997, 1.019] | 1.001 [0.903, 1.838] |
  | gates removed | **0.591** [0.416, 0.804] | 0.961 [0.527, 2.167] |

  Removing the gates shrinks unobservable amplitudes by ~40% -- `usp0008ssb` from 23.95 to
  10.00 mm, a 58% loss -- while the variance of unit weight is 1.0121 either way. That
  shrinkage is not information; it is a bounded-field condition pulling an unobservable
  quantity toward zero, and it propagates: horizontal velocities move a median 0.633 mm/yr
  with the gates removed against 0.106 mm/yr with them kept. The compensator makes an
  assumption AFFORDABLE; it does not make it TRUE.

  The gated version leaves the common-mode amplitudes alone (ratio 1.001), which is the
  point -- a constant is not claimed to be correct, it is what is left when nothing
  observed the onset, and it is preferable to a shape invented from one parameter.

  In the interpolation path the gate is bypassed (`force_balance=False`, balance supplied
  by the compensator), because there the system reproduces every station exactly whatever
  the field looks like, so there is nothing for a gate to protect.
- In the constraint path the compensator **pays for** the existing gates rather than
  removing them. Measured by re-solving: every postseismic tie (sigma 3/9 mm, the ones
  that drive the solve) is better or unchanged -- 0 of 20 worse, 14 better, median WRMS
  4.70 -> 4.23 mm (-10.1%), best -28.9%. Coseismic ties move both ways but sit at ~0.013
  sigma either way (sigma = 1 m), so they are diagnostics, not forces on the solution.
  Velocities move a median 0.11 mm/yr horizontally, 0.46 mm/yr vertically.
- **The vertical balance was never gated by N.** On a small station cluster it had
  degenerated into "the target's vertical offset is zero" -- the leave-one-out weights
  summed to 0.0002 on several coseismic fields, against ~1 for an interpolation. That is
  a zero-tie wearing an interpolation's clothes, and it was silently shrinking vertical
  offsets. Paying for the balance restores real weights (0.33-0.88) and is where the
  0.46 mm/yr vertical velocity change comes from.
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
- **Compensator plus removing the gates in the constraint path.** Rejected: it shrinks the
  postseismic amplitudes of common-mode events to a median 0.591 of their untied value
  (`usp0008ssb` 23.95 -> 10.00 mm) with no improvement in fit, and moves horizontal
  velocities 6x more than the gated version (0.633 vs 0.106 mm/yr median). Paying for an
  assumption is free; making a new one is not.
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
