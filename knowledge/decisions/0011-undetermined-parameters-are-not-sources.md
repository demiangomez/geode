# ADR-0011: Parameters a station's own data cannot determine are not interpolation sources

- **Status:** accepted
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

Every co- and postseismic field is an exact interpolant: it passes through each of its
source stations' stacked values. The sources were chosen without asking whether a station's
own data could estimate the parameter:

- coseismic: every station with a fitted jump, for the leave-one-out ties and the grid field;
- postseismic: the stations that pass the separability test (`roles.decay_separability`,
  a decay against a constant and a trend only) for the ties, and every station in the
  constraint, borrowers included, for the grid field.

A gap across the onset that also holds an equipment jump puts the coseismic offset in the
null space of the station's own normal equations; two decays in one short record do the
same to a decay. The 2026-11-29 Okada study found 10 of 58 coseismic and 11 of 121
postseismic source entries singular on the Ecuador stack, with own-data "offsets" of 1-6 m
(ecu.qui1, col.popa, col.cali). Such a parameter is set by the ties it feeds. In the joint
solution its value is reasonable but its posterior sigma is the tie's: 0.7-0.9 m under the
1 m coseismic tie. Through the grid field that became the total displacement uncertainty:
median 101 mm, peak about 1.1 m at 2026.54.

## Decision

A co- or postseismic parameter is a source -- of the leave-one-out ties, of the grid field
(`SWOkada.field_station_list`, also used for sparse-station predictions) and of the plane
selection -- only if its own-data sigma is at most `EtmStackerConfig.source_sigma_limit`
(CLI `-src_sig`, default 40 mm), judged on the larger of East and North.

- The sigma is `roles.own_sigmas`: from the station's own normal equations, with the
  station's weight scale divided out; infinite in their null space. A decay the station
  cannot separate takes its value from the network, so it enters every other parameter's
  sigma with the tie it will get in the stack (`postseismic_h_sigma` / `_v_sigma`) as a
  prior, not as a free column. A parameter's own prior never counts for itself. Added
  2026-11-29 after the free flat decays of the 1991-1992 events left col.vivi's 2004
  decay undetermined (>40 mm; 5.5 mm with them tied). us7000fxq2 went from 5 to 13
  resolving stations.
- `earthquake_catalog.assign_postseismic_roles` computes it for every co- and postseismic
  parameter and stores the failures in `Station.undetermined`. A decay there does not
  resolve, whatever its separability, so it also does not count towards `MIN_SOURCES`.
- The station stays a target in every case. Its parameter is still tied to, and predicted
  by, the field.
- Dropping an event's decay removes columns, which can only lower the other parameters'
  sigmas, so the assignment repeats on the rebuilt normal equations until nothing more is
  dropped.

The same change rewrote the nodal plane selection (`FaultGeometry.determine_plane`): a
sigma-weighted, smoothed slip fit on the determined stations, with the fault lowered where
it would reach above 1 km depth (`reference_depth`).

## Rationale

The sources fall into two groups with no overlap. On the Ecuador stack, determined sources
have own sigmas up to 3.8 mm (coseismic) and 27 mm (postseismic); the rest start at 53 mm
and run to 18 m or infinite. 40 mm sits in the gap. The exact null-space test alone would
miss the near-singular cases (col.tuma, ecu.tsec, igs.qui3/qui4, per.lb01: 0.5-18 m),
which are just as uninformative.

Measured on the Ecuador stack, same pickle, same configuration:

- total displacement sigma, median / max horizontal: 9.5 / 1169 mm -> 4.8 / 17.3 mm at
  2015.0, and 101 / 1076 mm -> 8.3 / 46.7 mm at 2026.54;
- one event's decay is now dropped network-wide (usc000f4ij, M6.9 2013.11): its only two
  sources included col.tuma, whose own sigma for it is 1.2 m;
- the postseismic grid fields pass through 2-19 stations instead of 3-49: almost every
  borrower is also undetermined (the separability and sigma tests agree there).

## Consequences

- The fields and their uncertainty depend only on stations whose data support them.
- An undetermined station's own parameter keeps the tie's uncertainty (0.7-0.9 m for the
  coseismic offsets under the 1 m tie). Several offsets in one data gap are determined only
  as a sum. Their split was arbitrary until the data-gap constraint
  ([ADR-0012](0012-data-gap-constraint.md)) tied that sum to the fields.
- Fewer coseismic sources: several events are now zero-tied (0 or 1 determined station),
  which at the 1 m coseismic sigma is inert.
- The threshold is in physical units and was set on one network.

## Alternatives considered

- **Exact null-space test only.** Misses the near-singular parameters with metre-level
  sigmas.
- **Joint separability** (the decay column's variance left after projecting out every other
  column of the station's design, against the same 0.01 cutoff). Dimensionless, but it
  does not account for record length: well-determined Pedernales decays (13 mm own sigma)
  scored 1.5e-5, and 86 of 121 postseismic sources fell below 0.01.
- **Keep undetermined stations as sources but weight them by their own sigma** (a damped,
  uncertainty-weighted interpolant). Tested in the Okada study for prediction (6.7 mm
  against 415 mm for the exact operator), but it replaces the exact interpolant and its
  leave-one-out machinery; a larger change than excluding the stations.
