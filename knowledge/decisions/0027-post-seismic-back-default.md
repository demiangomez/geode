# ADR-0027: One default for the ETM's postseismic look-back, 5 years, set in `ModelingParameters`

- **Status:** accepted
- **Date:** 2026-10-21 (recorded 2026-12-02)
- **Branch (if not master):** — (landed in `681a220`, 2026-10-22)

## Context

`post_seismic_back_lim` sets how far before a station's first observation large earthquakes are still
modelled, as a postseismic term only.
- It applies to M ≥ 7 events before the first observation, which can still leave a transient in the
  data. Every event inside the observation span is considered regardless of this limit.
- It is used in two places:
  - the catalogue query in `EtmConfig`, from the station's `DateStart` in the database;
  - the jump selection in `JumpManager`, from the first observation.

There were two defaults, both introduced in `9367d66`:
- `com/PlotETM.py`'s `-post_back` defaulted to 10 years. It was always passed to `EtmConfig`, even
  when the option was not given.
- `ModelingParameters.post_seismic_back_lim = 365 * 5` is the library default used by every other
  caller: `gamit/station.py`, `AlterETM.py`, `station_report.py`, `DRA.py`, `CreateEtmFunctions.py`,
  `EtmStacker.py`, and almost certainly the web back end.

So PlotETM and the website gave different ETMs.
- **Example:** SAJA's first observation is 2016-272. With 10 years the 2010 Maule M8.8 is in its ETM,
  as a decay worth −11, −10 and +73 mm in N, E and U. With 5 years it is not, and the velocities
  differ visibly.
- The default's comment said "years" for a value in days.

## Decision

- The only default is `ModelingParameters.post_seismic_back_lim = 365 * 5`, which is 5 years in days.
- `PlotETM -post_back` defaults to `None` and overrides the setting only when given. Its help text is
  derived from the library default.
- The comment now says days.
- The stacker's own absolute default (`EtmStackerConfig.post_seismic_back_lim`, `Date(1990, 1)`) is
  separate and unchanged.

## Rationale

- One source of truth means PlotETM, the scripts and the web back end cannot drift apart again.
- 5 years (the user's choice) keeps the web back end's behaviour. 10 years would have silently
  changed the website's ETMs at every affected station.

## Consequences

- PlotETM's ETMs change at stations with an M ≥ 7 event 5–10 years before their first observation:
  SAJA loses Maule. To include older events, pass `-post_back`.
- The stacker's look-back is a separate setting with different semantics, an absolute date rather
  than a window (known-issues, "ETM Stacker: weighting and catalogue").

## Alternatives considered

- **10 years everywhere:** rejected. It changes the website's ETMs and the scripts' results.
- **Keep both defaults:** rejected. That is the disagreement being fixed.
