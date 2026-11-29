# ADR-0012: The coseismic offsets in a data gap must add up to their fields' predictions

- **Status:** accepted
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

The stacker's ETMs keep a coseismic jump for every event, with collision checks off. A step
column is 0 before its date and 1 after, so every jump inside one data gap has the same
column over the station's epochs. The station's data then fix only their sum, its
displacement across the gap, and none of them individually (ADR-0011 makes them targets
only).

Each offset is tied to its own field at the coseismic sigma, 1 m. That tie is too loose to
carry the sum anywhere. Whatever part of the displacement across the gap the fields do not
predict was shared among the offsets in equal parts. On the Ecuador stack, col.popa's
2008.67-2021.0 gap holds three events: each offset came out as its field prediction plus
the same (9.3, -9.9, -14.9) mm. The Pedernales vector at popa pointed against the field.
ecu.qui1 (five events in 2009.59-2023.0) did the same. Lowering the coseismic sigma does
not change the split: all the ties scale together.

That remainder, (28, -30, -45) mm at popa, is information. The data say that some model
-- a field, the station's velocity over 12 years, its decays -- does not explain the
displacement across the gap.

## Decision

`GapConstraint` (`constraints/gap.py`). For every full station, every data gap holding two
or more fitted coseismic steps and no free step gets one equation per component:

    sum_i offset_i - sum_i prediction_i = 0   (+/- gap_h_sigma, gap_v_sigma)

`prediction_i` is the leave-one-out interpolation from event i's sources, the same one the
individual tie uses. The row is the sum of the individual tie rows, each normalised to
offset - prediction; a zero-tied event contributes its offset alone. The individual ties
stay and only decide the split.

- Defaults: 3 / 9 mm, the postseismic tie's values (`gap_h_sigma`, `gap_v_sigma`; CLI
  `-gap`; shell `update_constraint gap <h> <v>`).
- It runs after the coseismic constraints in the registry, whose coefficients it reuses.
- After each solve, a table reports each gap's residual.

## Rationale

The station's own normal equations already tie the sum of the offsets to its data. This
constraint ties the same sum to the fields, so the data pull on whatever must change, in
proportion to how well each part is determined.

Measured on the Ecuador stack against the same code without it:

- **At 3 / 9 mm:**
  - Gap residuals are at most 1.2 mm horizontal and 2.7 mm vertical.
  - popa's offsets are within about 1 mm of their predictions; Pedernales is
    (-2.9, -1.2, -2.0) mm against (-3.4, -0.9, -1.1).
  - The remainder went mostly into popa's decay amplitudes for the events inside the gap.
    Each decay has grown to 2.3-3.1 times its amplitude by the end of the gap
    (log(1 + dt/0.5 yr)), so a few mm of amplitude covers 10-20 mm. For example, the 2010
    event's vertical amplitude went from -3.3 to -9.2 mm, within the 9 mm vertical tie.
  - popa's velocity moved by (0.07, -0.19, 0.08) mm/yr, about 1-2 mm over the gap.
  - No determined coseismic offset moved by more than 0.73 mm.
  - Velocities over all stations moved by a median of 0.03 mm/yr, max 0.51.
  - sqrt(variance of unit weight) stayed at 1.013.
- **At 20 / 40 mm:** about two thirds of the remainder stays in the offsets (popa's gap
  residual (18.8, -17.5, -25) mm), each offset again about 6 mm off its field.

## Consequences

- Undetermined offsets follow their fields, and the displacement across a gap is explained
  by the models rather than hidden in arbitrary offsets.
- The tension shows up where it belongs. In this case it is the borrowed decays, which now
  depart from their postseismic fields by up to about 6 mm, and in the reported gap
  residuals.
- Where the remainder lands is the least-squares choice by cost, not a physical
  attribution. Here postseismic deformation during the gap is plausible, but a wrong
  velocity or an unmodelled equipment change would be absorbed the same way if it were
  cheaper.
- A single offset in a gap is still estimated freely from the data on either side, and is
  a source. That value also contains whatever the models miss over the gap.

## Alternatives considered

- **A free step in the gap** (tried, then removed). It absorbs the remainder, so each
  offset equals its prediction, but it throws the remainder away: nothing checks the
  models against the station's displacement across the gap.
- **A tighter coseismic tie alone.** It does not change the split. Tight enough, it forces
  the remainder into the velocity without any statement that the sum is what is being
  constrained.
