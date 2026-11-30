# ADR-0018: Non-source postseismic rows hold their amplitudes on the fields

- **Status:** accepted
- **Date:** 2026-11-30
- **Branch (if not master):** stacker_role_selection

## Context

`PostseismicConstraint` ties every station that models an event's decay to the event's field,
one row per station: its amplitude minus the field's prediction from the sources. Its rows are
of two kinds (`classify_station`):
- **Source rows** (`'constraining'`): the station's own data determine the amplitude.
- **Non-source rows** (`'to_constrain'`): they do not, and the station takes the amplitude
  from the field (`borrowed_decays`).

Both kinds were at `postseismic_h_sigma` / `_v_sigma`, 3 / 9 mm.

**A non-source station's record cannot see where its decays started.** The amplitude
multiplies log(1 + dt/tau) from the event's onset, so on a station that came online years
after the event:
- its record sees only the trend and curvature of the decay;
- `PostseismicSumConstraint` (ADR-0014, 0.3 / 0.9 mm) ties those to the fields over the record;
- its history before the record was held only by the 3 mm rows.

On the version-4 Ecuador stack:
- the borrowed amplitudes sat a median 0.21 mm (90%: 0.68 mm) off their fields;
- carried back to each onset (log(1 + dt/tau) reaches 3-4 by 2026.54) and summed over 4-7
  events, that put 13 stations more than 5 mm off the fields at 2026.54;
- ecu.laec, for example (record 2023.0-2025.6), was 20.3 mm off at the epoch and 0.6 mm off
  within its record.

## Decision

Non-source rows take their own sigma, `postseismic_nonsource_h_sigma` / `_v_sigma`:
- defaults 0.3 / 0.9 mm, the same as `PostseismicSumConstraint`;
- CLI `-ps_ns` / `--postseismic_nonsource_sigmas`;
- implemented in `PostseismicConstraint.row_sigma` (`BaseConstraint.row_sigma` is the hook).

Source rows keep `postseismic_h_sigma` / `_v_sigma` (3 / 9 mm). `PostseismicSumConstraint` is
unchanged and stays in the system.

The interseismic-source probe (`separability.velocity_sigmas`, ADR-0013) sees the tighter rows,
as it sees every `PostseismicConstraint` row. With the non-source decays pinned by the fields,
more short records qualify as interseismic sources.

## Rationale

Measured on `~/pg_osu/ecuador_v4.pkl`. Scripts:
[studies/2026-11-30-nonsource-postseismic-sigma/](../studies/2026-11-30-nonsource-postseismic-sigma/README.md).

| | Configured | Non-source 0.3 / 0.9, sources fixed at 8 | Non-source 0.3 / 0.9 (adopted) |
|---|---|---|---|
| Interseismic sources | 8 | 8 | 13 (+coec, foec, qui2, tpec, tsec) |
| dof | 218906 | 218906 | 218891 |
| sqrt(VUW) | 1.01223 | 1.01234 | 1.01198 |
| Data weighted residuals | 223,882.8 | 223,941.2 | 223,778.8 |
| Stations > 5 mm off the fields at 2026.54 | 13 | 2 | 2 |
| Velocity change, median / max [mm/yr] | -- | 0.09 / 0.43 | 0.50 / 2.50 |
| Cumulative field: largest change; steps > 10 mm | --; 39 | 4.1 mm; 40 | 16.7 mm; 38 |

- **With the sources fixed,** the rows only move the borrowed amplitudes onto the fields. The
  remaining two stations (ecu.qui2, bra.amta) have no parameter for the events concerned.
  Velocities move by at most 0.43 mm/yr and the fields by at most 4 mm. The data fit worsens
  by 58 (0.03%), as a tighter tie should.
- **The data fit improves once the five stations become interseismic sources:** by 104
  against the configured solve, and by 162 against the fixed-sources run for the 15
  interseismic tie rows removed, about 11 per row.
- **The interseismic field is not observable independently of the postseismic model**, so
  which stations define it is a convention. The fit to the data decides.

The dof change does not explain the lower variance. 15 fewer dof at the same weighted residuals
would raise sqrt(VUW) to 1.01226.

## Consequences

- **A non-source station's postseismic history matches the fields from each event's onset.**
  Before its record, that history comes from the fields.
- **The postseismic data now reach the fields through the non-source stations too.** A
  non-source amplitude cannot follow its own data and its field together, so the sources'
  amplitudes move a little: at most 1.1 mm with the interseismic sources fixed.
- **The source rows remain the fields' smoothing prior** (2026-11-30 tie-sigma study).
  Tightening those would pull sources onto their neighbours; this decision does not.
- **`PostseismicSumConstraint` becomes nearly redundant** at these defaults (weighted residual
  30.2 -> 0.8). It is kept: with looser non-source rows it again holds the combination the
  record sees.
- **Open: `roles.own_data_sigmas`** still enters a non-separable decay as a prior at
  `postseismic_h_sigma` when it scores which stations are sources. Switching it to the
  non-source sigma would change the source sets and has not been measured.
- **`update_weights`** (and the VCE in `etm_stacker_vce.py`, which drives it) changes the
  source rows only. The non-source rows keep their sigma.
- **Sparse-station injection** (`constraints/sparse.py`, off by default) still caps postseismic
  coupling at `postseismic_h_sigma`.

## Alternatives considered

- **Extend `PostseismicSumConstraint`'s time window from the record to the validity date.**
  Same outcome (13 -> 2 stations; velocities at most 0.41 mm/yr; fields at most 3.75 mm).
  - Once the window reaches the onsets, the decay columns are independent. It then
    contributes one equation per borrowed decay (88 -> 229 on Ecuador), so it is these
    rows restated through a Gram matrix.
  - It also adds rows that count as redundancy.
- **Substitute the fields' amplitudes after the solve (one-way).** Leaves the solve unchanged,
  but the station's ETM would then not be the solved one.
- **Per-field model-error sigmas, or the Okada penalty.** Rejected separately (2026-11-30
  tie-sigma checkpoint). Both act on the source rows and damage the fields.
