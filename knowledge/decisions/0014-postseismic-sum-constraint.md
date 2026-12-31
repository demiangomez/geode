# ADR-0014: The decays a station borrows must add up, over its record, to their fields

- **Status:** superseded by ADR-0019 (removed; the non-source sigma of ADR-0018 holds the same combination)
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

A station borrows a decay amplitude from the event's field when its own data do not determine
it (ADR-0011, `constraints/roles.py`). Each borrowed amplitude is tied to its own field by
`PostseismicConstraint` at the postseismic tie sigma (3 / 9 mm), separately from the others.
The station's record still sees what its borrowed decays do together. Whatever the data and
the fields disagree on was therefore shared among the decays, unrelated to which event caused
it. Two cases on the Ecuador stack:

- **Non-separable decays** (separability below `postseismic_role_tolerance`): decays of events
  long before the record, nearly straight lines over it. One common trend explained 96-100% of
  their departures from the fields at 30 of 36 stations, with the station vectors pointing one
  way for every event, against the fields, and up to 2.3 mm/yr horizontal and 5.8 mm/yr
  vertical of velocity hidden in them.
- **Decays starting in a data gap.** col.tuma has no data in 2007.9-2014.0 (usp000hj05,
  usp000jta1) or 2014.9-2017.0 (us20005j32, us10005i9n). These decays are separable but
  undetermined (own-data sigma 129-423 mm), so each was tied to its field alone. All four came
  out 3-7 mm east of their fields; at 2026.54 the station's cumulative postseismic arrow
  pointed at azimuth 125 degrees against the field's 249.

## Decision

`PostseismicSumConstraint` (`constraints/postseismic.py`, registry key `postseismic_sum`, after
`postseismic`). Per full station, over its borrowed decays (`borrowed_decays`): every decay it
models and is not a source of, whatever the reason its own data leave it undetermined -- a
column nearly straight over the record, an onset before the record or inside a data gap,
another decay or step it cannot be told from. A source keeps its own data and never enters. With delta_i the decay's tie row (amplitude minus
the leave-one-out prediction) and f_i its column over the record, the combined mismatch history
m(t) = sum_i (f_i(t) - mean f_i) delta_i has rms zero within 0.3 / 0.9 mm (`-ps_sum`, shell
`update_constraint postseismic_sum`). It is imposed as one row per eigendirection of the Gram
matrix of the centred columns, weighted by the square root of its eigenvalue (directions below
1e-6 of the largest dropped), which factors the mean square exactly. Excluded from the
interseismic eligibility probe (ADR-0013).

## Rationale

The individual ties stay and decide the split, which then follows the fields. The combination
the data see goes where it belongs: into the velocity when it is common to all the fields, into
the fields through their sources when each is off by a different amount. No velocity enters
the equation.

- Non-separable decays (commit `d9b8025`): the trend hidden in borrowed decays fell from a median
  of 0.57 to 0.06 mm/yr horizontal (maximum 2.52 to 0.49) and 0.84 to 0.21 vertical (5.90 to
  2.71); velocities moved by a median of 0.46 mm/yr; sqrt(VUW) 1.0129 -> 1.0126.
- Gap decays: tuma's four decays follow their fields within 1 mm and its arrow agrees with the
  field (azimuths 213 and 220 degrees); tuma's East velocity changes by 1.7 mm/yr, the network
  median by 0.08 mm/yr; sqrt(VUW) 1.01258 -> 1.01265.
- Every borrowed decay: the set grows from 192 decays at 40 stations (non-separable and gap
  decays) to 207 at 41, the 15 added being separable pre-record decays (S 0.016-0.054, own-data
  sigma 44 mm to 36 m, at most 1.7 mm from their fields); velocities move by a median of 0.02
  mm/yr (max 0.22); sqrt(VUW) 1.01265 -> 1.01260.

The decay counterpart of the coseismic gap constraint (ADR-0012) for offsets in a gap.

## Consequences

- At tuma the cross-gap disagreement now sits in the velocity (East 15.1 mm/yr, against 1-2
  mm/yr at col.psto inland). tuma defines the interseismic field (ADR-0013), so this reaches
  the field in the north.
- The set follows the role assignment exactly: a decay enters if and only if the station is
  not a source of its field, so there is no separate cutoff or gap threshold to keep consistent
  with the roles.

## Alternatives considered

- **One combined gap equation** for the offsets and the decays starting in a gap (the total
  step across the gap) -- not chosen; the step of the gap decays and the offsets are
  indistinguishable to the station, and tying the decays' history through the sum keeps one
  mechanism for every borrowed decay.
- **Non-separable decays only** (commit `d9b8025`) -- left out decays that are separable but
  undetermined: col.tuma's four gap decays went 3-7 mm off their fields.
- **Non-separable plus decays starting in a gap at least one relaxation time long** -- tried
  first; it still left 15 separable pre-record decays out, at an arbitrary edge (a decay at
  S = 0.012 entered, one at 0.016 did not).
