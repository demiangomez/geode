# ADR-0013: Interseismic sources are chosen by their velocity sigma, not by an inflation ratio

- **Status:** accepted
- **Date:** 2026-11-29
- **Branch (if not master):** stacker_role_selection

## Context

The interseismic field is interpolated from the stations whose velocity is taken to be the
interseismic rate (`Station.is_interseismic`). `etm_builder.create_station` decides that by
data availability -- does the record start before the first earthquake -- which admits almost
nobody in a subduction margin. `constraints/separability.py` replaced it with a posterior
test on a probe system (base normal equations plus the co/postseismic ties, without the
interseismic tie, the vertical velocity prior and the postseismic sum): the inflation ratio

    R = sqrt([N_b^-1]_vv * (N_b)_vv)

over the station's velocity and decay columns, everything else held fixed, admitted when
R <= `interseismic_max_inflation` (`-is_inflation`, used at 4 on the Ecuador stack).

On the solved Ecuador session R <= 4 admitted 14 stations, nine of them 2.6-2.9-year records,
and the interseismic field had a low in the centre of the network. ecu.alec, ecu.cuec and
ecu.prec, all sources, had velocities of (0.8, 3.8), (-2.5, 5.7) and (-3.2, 4.8) mm/yr
against igs.riop's (1.1, 6.7). ecu.erec, 2 km from riop, only carried riop's velocity
through the co-location link. The decay of the 2021 M7.5 event (us7000fxq2), which those
three stations resolve themselves from records starting 1.1 years after it, absorbed 1.6-3.5
mm/yr of their eastward trend.

R ranks the stations backwards. Its denominator, the velocity sigma with the decays known,
is 0.01-0.05 mm/yr for a long record and about 0.5 mm/yr for a 2.6-year one, and a borrowed
decay enters the block as a prior at the 3 mm postseismic tie around a field held fixed:

| station | record (yr) | R | velocity sigma E/N (mm/yr) |
|---|---|---|---|
| ecu.alec | 2.6 | 3.93 | 2.30 / 2.05 |
| ecu.cuec | 2.6 | 3.26 | 1.39 / 1.25 |
| ecu.prec | 2.9 | 2.95 | 1.34 / 1.25 |
| col.zarz | 5.4 | 1.90 | 1.40 / 0.71 |
| bra.amta | 2.8 | 1.02 | 0.89 / 0.42 |
| igs.riop | 30.1 | 1.15 | 0.07 / 0.06 |
| col.neva | 19.5 | 11.98 | 0.18 / 0.14 |
| col.psto | 19.8 | 18.58 | 0.39 / 0.23 |
| col.tuma | 18.5 | 38.38 | 0.46 / 0.38 |
| ecu.ljec | 16.6 | 13.06 | 0.49 / 0.39 |
| col.vivi | 18.6 | 7.89 | 0.52 / 0.52 |

## Decision

A station may define the interseismic field when its formal velocity sigma on the same
probe, with its own decay amplitudes free, is within `interseismic_max_h_velocity_sigma`
(the larger of East and North) and `interseismic_max_v_velocity_sigma` (Up):
`separability.velocity_sigmas`, the numerator of the former ratio. The station's data enter
at their own weight (its block of the base system divided by its weight scale, as
`roles.own_sigmas` does) and the constraint contribution as it is. Defaults 0.7 and
1.5 mm/yr; CLI `-is_sigma h v`; shell `interseismic_eligibility <h> <v>`. A limit of 0
skips that component, and with both at 0 the pre-event-data rule stands.

The ratio is removed: `separability.velocity_inflation`, `interseismic_max_inflation` and
`-is_inflation`. The shell fills in config defaults when it starts, so a loaded session
that predates the limits uses them at its next solve instead of failing.

## Rationale

What the interseismic field needs from a source is an accurate velocity, which is an
absolute quantity. The sigma already marginalizes the station's decays, so it carries the
entanglement the ratio was meant to measure, without dividing it by a number that is tiny
precisely for the best records.

Lowering the ratio threshold does not help. At R <= 2.5 the set becomes riop, erec, qui4,
zarz and amta: it drops the three stations above, but never admits neva, psto, tuma, ljec
or vivi, and keeps amta (2.8 years, +13.4 mm/yr vertical) and zarz (5.4 years, no decay it
resolves itself).

At 0.7 / 1.5 mm/yr the sources are igs.riop, igs.qui3, igs.qui4, col.neva, col.psto,
col.tuma, col.vivi and ecu.ljec (10-30 years, horizontal sigma 0.07-0.51 mm/yr). No
2.6-2.9-year record qualifies (0.87-2.9 mm/yr). The margins are not wide: horizontally the
limit sits between ecu.qui2 (0.63) and bra.amta (0.87), vertically between col.vivi (1.45)
and ecu.qui2 (1.76), so qui2 (2005.8-2011.8) is excluded by its vertical alone. Measured on
the Ecuador session:

- alec, cuec and prec move to (1.1, 7.2), (0.7, 7.5) and (1.2, 8.0) mm/yr, next to riop
  (1.4, 6.5) and their non-source neighbours; the central low is gone. Most of the change
  comes out of the 2021 M7.5 decay (cuec's East amplitude 9.7 -> 2.4 mm).
- The median horizontal sigma of the field falls from 0.57 to 0.40 mm/yr, and the largest
  station horizontal velocity sigma, sqrt(sigma_E^2 + sigma_N^2), from 2.99 to 0.94 mm/yr.
- sqrt(VUW) 1.01263 -> 1.01258.
- Before the ratio was removed, a re-solve at R <= 4 reproduced the stored solution exactly
  (max |dx| = 0); the old session re-solved with the new defaults reproduces the
  0.7 / 1.5 mm/yr solution exactly.

## Consequences

- **The coast has no interseismic source.** Nearly every station on the Ecuadorian coastal
  plain is a 2.6-2.9-year record, and the longest, ecu.njec (6.7 years), has a horizontal
  sigma of 0.97 mm/yr. Their velocities now come from the interior field, and lose 4-17 mm/yr
  of eastward motion (ecu.qvec 21.1 -> 4.1, ecu.gqec 11.8 -> 2.2, ecu.poec 12.8 -> 4.4) at
  equal fit. Even igs.qui3 and igs.qui4, sources in both solutions with a probe sigma of
  0.2 mm/yr, move 3.8 mm/yr West, because the postseismic fields they share change. The trend moves mainly into the decay of the 2023 M6.8 event (us7000jl3s; at
  qvec its East amplitude goes from -10.8 to +4.5 mm, about 0.7 mm/yr of trend per mm), and
  partly into the Pedernales decay. These records cannot split their trend between velocity
  and that decay, although they pass the separability cutoff for it. Which split is right
  depends on the interseismic coupling gradient at the coast, which needs information from
  outside this network (pre-2016 coastal velocities, the campaign stations). See
  `known-issues.md`.
- **The sigma is optimistic for a station whose decays the fields supply**, like the ratio
  before it: each borrowed decay enters the probe as a prior at the postseismic tie sigma
  around a prediction taken as exact. Constraint sigmas derived from the prediction error of
  each field would make it honest.
- The limits were set on one network. A different network, catalogue or weighting can put
  stations near either limit.

## Alternatives considered

- **Lower the ratio threshold** -- rejected; see Rationale.
- **Full marginal sigma** (every other parameter of the probe free, from its inverse) --
  same ordering and somewhat larger values on Ecuador (riop 0.35, neva 0.23, alec 2.60
  mm/yr). Not chosen: it needs the inverse of the whole probe, where the block needs one
  small inverse per station.
- **Probe with tie sigmas from the leave-one-out residuals** -- residuals taken from the
  solved system are shrunk by the tie itself (2-5 mm against 13-25 mm measured held out), so
  the result barely moved. Needs a held-out prediction error first.
- **Velocity leakage**, the sum over borrowed decays of the velocity's sensitivity times the
  field error -- same dependency on a realistic field error.
