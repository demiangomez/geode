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
set. In the field interpolation path only (`SWOkada._compute_grid_prediction_kernels`);
the constraint path is unchanged.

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
- `has_spatial_information` is now used **only** in the constraint path
  (`_compute_interpolation_coefficients`). The interpolation path passes
  `force_balance=False` unconditionally and gets its balance from the compensator instead.
  The gate's original justification no longer applies to the path it is named for.
- The same counting argument applies to the constraint path, where the balance is still
  gated at `N >= 16` and still spends 3 degrees of freedom it does not buy back. Changing
  it would move the solution, so it was left alone. **This is the obvious next step.**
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
- **Compensator at the epicentre.** Best far-field decay (slope -0.715) and physically the
  natural place, since an earthquake has no net force. Rejected: its log singularity is
  inside the drawn region and the field peak reaches 5.5x the station amplitude.
- **Several compensating sources.** Each adds 3 unknowns against the same 3 balance rows,
  so anything beyond one leaves the system underdetermined. One is not a choice, it is the
  only number that restores squareness.
- **Tapering the drawn field at the mask edge.** Removes the visual step without touching
  the fit, but it is cosmetic: the field would still be growing outward underneath, and the
  velocities read off it would still be wrong.
