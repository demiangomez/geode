# ADR-0022: Remove the ETM Stacker variance component estimation

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** `stacker_role_selection`

## Context

`geode/etm/core/etm_stacker_vce.py` (`EtmStackerVCE`, `EtmStackerVCEEnhanced`) estimated one
variance factor per constraint group and per observation set, and rescaled the stacker's
constraint sigmas (`EtmStacker.update_weights`), station weights (`change_station_weight`) and
`NormalEquations.observation_weights` from them. Its only caller was the undocumented `vce`
command of `com/EtmStacker.py`. It was written as an experiment and was never used to set the
weights of a production stack: the tie sigmas are chosen by data fit at equal dof (see the
2026-11-30 Okada-penalty and tie-sigma checkpoint), not by VCE. It had also drifted from the
stacker: after ADR-0018 it grouped the postseismic source and non-source rows of a constraint
into one variance factor, although the two carry different sigmas (3 / 9 mm and 0.3 / 0.9 mm).

## Decision

Delete `geode/etm/core/etm_stacker_vce.py` and the `vce` shell command, together with every
live reference to it (the import in `com/EtmStacker.py`, the `solve` help line that pointed at
variance components, the comment in `geode/etm/stacker/normal_equations.py`, and the
architecture docs). Do not fix the source/non-source grouping.

## Rationale

The module had no user beyond a test command, and keeping it would mean keeping it in step with
every change to the constraint rows (source/non-source sigmas, zero ties, loose ties). Every
stacker method it called — `update_weights`, `change_station_weight`, `solve`, `solved`,
`variance`, `covariance`, `observation_weights` — has other callers (the `update_constraint`,
`reweight_station` and `solve` commands, and the WRMS report in `solver.py`), so none of them is
removed.

## Consequences

- Pickled sessions are unaffected: the `vce` command kept its `EtmStackerVCEEnhanced` object in a
  local variable and set no new attribute on the stacker or its config, so no saved stacker
  refers to the deleted module. A session that ran `vce` before it was saved holds the rescaled
  sigmas and weights as ordinary values, and loads as before.
- Weighting by VCE, if wanted again, must be designed against the current constraint rows
  (separate factors for source and non-source rows, and zero-tied constraints left out).

## Alternatives considered

- Fix the grouping and keep the command — rejected: the module had no use beyond the test.
