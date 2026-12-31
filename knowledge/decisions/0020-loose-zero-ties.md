# ADR-0020: Zero ties are loose, and a determined coseismic offset is not tied

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** stacker_role_selection

## Context

A co- or postseismic constraint with fewer than two constraining stations has no field to
interpolate. `BaseConstraint.collect_constraints` then falls back to tying each target's
parameter to zero. Until this decision that row took `row_sigma(station)`, the sigma of the
constraint's ordinary ties:

- **Postseismic.** Since ADR-0018, `PostseismicConstraint.row_sigma` gives a non-source station
  0.3 / 0.9 mm and a source 3 / 9 mm. A zero-tied postseismic constraint therefore asserted
  "this amplitude is exactly zero" ten times harder at the stations least able to resolve it
  than at the one station that could. The 0.3 / 0.9 mm sigma was chosen for "stay on the field
  your neighbours define", and here there is no field.
- **Coseismic.** Seven events on the Ecuador stack have fewer than two sources. Each tied its
  station's offset to 0 ± 20 / 40 mm. Six of those offsets are determined by the station's own
  record to 1-4 mm, so the tie was only a pull toward zero. The seventh, usc000f4ij at
  col.tuma, is not determined by its own record: its own-data sigma is 0.70 / 0.68 / 1.01 m.

Role selection also had a "stuck" branch: an event it reported as unresolvable but
`_drop_decays` could not demote was kept, with fewer than two sources. `roles.score_pairs`
scores only active `COSEISMIC_JUMP_DECAY` / `POSTSEISMIC_ONLY` jumps on full stations, which
is exactly what `_drop_decays` demotes, so the branch was unreachable. If it were ever
reached, it would have produced a zero-tied postseismic constraint without any warning.

## Decision

- **Zero ties are loose.** `BaseConstraint.zero_tie_sigma = 1.0` m, applied to E, N and U. The
  zero-tie branch takes its sigma from `zero_tie_row_sigma(station)`, never from `row_sigma`.
  `update_weights` keeps a zero-tied constraint's rows at that sigma.
- **Coseismic offsets the data determine get no zero tie.**
  `CoseismicConstraint.zero_tie_row_sigma` returns None, meaning no row, for a station that
  determines its offset (`Station.determines`). Its coseismic-only jump absorbs the step from
  its own record. A station that does not determine its offset keeps the 1 m tie, which only
  stops the parameter from leaving the system singular.
- **Postseismic:** every station of a zero-tied postseismic constraint is tied at 1 m, source
  and non-source alike.
- **Stuck events raise.** `EarthquakeCatalogMixin._check_all_demoted` raises
  `EtmStackerException` if `_drop_decays` leaves any event role selection called unresolvable.
  This applies to both stages.
- **VCE skips zero-tied constraints.** Their rows are not set by `h_sigma` / `v_sigma`, and a
  coseismic one may have no rows at all, so they have no variance factor to estimate.
- **Reporting:** the registry note reads "ZERO-TIED at 1 m". The equations column counts the
  rows that remain.

`zero_tie_sigma` is a class constant, not an `EtmStackerConfig` field or CLI option. It is a
regulariser, not a modelling choice.

## Rationale

A zero tie is not information about the deformation. It is a fallback for a parameter nothing
else holds. Giving it a constraint's tie sigma made the fallback as strong as an interpolation,
and with ADR-0018 stronger than one. A loose tie keeps the system invertible and leaves every
amplitude the data can see to the data.

The coseismic case splits on determinability because the two cases need different things.
- **A determined offset** needs nothing. Any tie only biases it toward zero.
- **An undetermined offset** needs something to hold it. A 1 m tie does that without asserting
  a value.

On the Ecuador stack, col.tuma's usc000f4ij offset has a stacked sigma of about 6 / 4 / 12 mm
with the 1 m tie. Other rows determine it in the stack (the postseismic ties of its
neighbours, the station's other parameters), so the 1 m tie is not what fixes it.

Measured on `~/pg_osu/ecuador_all.pkl` (the ADR-0018 default session), re-solved with this
change:

| | before | after |
|---|---|---|
| sqrt(variance of unit weight) | 1.01198 | 1.01262 |
| interseismic sources | 13 | 13, same stations |
| largest parameter change | | 0.44 sigma, at col.tuma; 29 of 1980 above 0.1 sigma |
| six determined single-station offsets | | moved by at most 0.09 mm, sigmas within 0.02 mm |
| col.tuma usc000f4ij offset E / N / U | 2.73 / -10.56 / 38.78 mm | 2.93 / -11.01 / 42.39 mm (sigma 5.8 / 4.5 / 11.9 mm) |
| largest velocity change | | col.tuma dE -0.066, dU +0.060 mm/yr; all others below 0.025 mm/yr |

No postseismic constraint on this stack is zero-tied: it has one relaxation and no stuck
events. The postseismic part of this decision does not change the Ecuador solution. It
matters for a session with several relaxations, where an event survives on its strongest
layer (`roles.assign`) and a weaker layer can be left with fewer than two sources.

## Consequences

- A determined single-station coseismic offset is now purely the station's own estimate. The
  six Ecuador cases moved by fractions of a millimetre.
- A parameter held only by a zero tie now reports a posterior sigma near 1 m. That is the
  honest uncertainty. No grid field is built for a zero-tied constraint
  (`interpolate_fields_to_grid` skips constraints without a dislocation model), so that sigma
  does not reach any drawn field.
- A zero-tied coseismic constraint whose stations all determine their offsets has no
  equations. The solver's WRMS report and the VCE both handle an empty constraint.
- Not addressed here: a multi-relaxation event whose weaker layer has fewer than two sources
  is still zero-tied rather than dropped, because `_drop_decays` removes all of a jump's
  layers at once. The paper describes dropping.

## Alternatives considered

- **Keep `row_sigma` for the zero tie.** Rejected: it is ten times harder on non-sources than on
  sources, and asserts zero at the strength of an interpolation.
- **A multiple of the constraint's sigma.** Rejected: there is no field for it to be a fraction
  of, so any multiple is arbitrary.
- **No tie at all for col.tuma's undetermined offset.** Rejected: its own record does not
  determine it (own-data sigma about 0.7 m), and col.tuma is an interseismic source. A
  near-singular parameter there could trade off against the velocity that defines the
  interseismic field.
- **Zero-tie the coseismic offsets too, at 1 m.** Rejected for determined offsets: the user's
  design is that a coseismic jump with no field is absorbed by the station's coseismic-only
  jump and tied to nothing.
