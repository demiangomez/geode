# Paper and technical report: the non-source postseismic tie; where the fit gain comes from

- **Date:** 2026-11-30
- **Branch:** stacker_role_selection

## Summary

**The paper and the technical report now describe ADR-0018.** That is the tie that holds a
borrowed decay to its field at 0.3 / 0.9 mm. Both documents give its equation and its logic:
- the fields stay consistent with each other and with the stations from each event's onset;
- the station's data then act on the fields or stay in its residuals, instead of bending its
  borrowed decays.

**Splitting the data residuals by station corrected ADR-0018.** The lower sqrt(VUW) with the
13 interseismic sources is almost entirely bra.amta's vertical (-99.7 of -104.0). The
vertical interseismic field extrapolated there rose by 8 mm/yr. The five new sources gain
only 7.9 themselves.

## Files / modules affected

**Documents** (Dropbox `Joint ETM Paper/`; earlier versions kept in the session scratchpad as
`*.before_nonsource.tex`)

`joint_etm_stacker.tex` / `.pdf`:
- new section 5.3 "A borrowed decay before the record", with eq. (14), the per-row sigma;
- the constraints table, the abstract, the introduction and the conclusions;
- the source/target paragraph, the sigma-v caveat and the observability discussion;
- "Constraint uncertainties": a tie states consistency, the field's covariance carries the
  interpolation error;
- the Ecuador configuration note: the results shown use 3 / 9 mm for every row;
- a row in the effects table;
- an appendix paragraph: the sum constraint over a window from the onsets equals the
  tight tie.

`joint_etm_stacker_technical_report.tex` / `.pdf`:
- vocabulary (borrowed decay; source and non-source row);
- the registry table;
- the postseismic constraint: row sigmas, knobs, why, the measurements table, the
  interseismic sources and bra.amta, the extended-window alternative;
- the eligibility caveat, the own-data note and the postseismic-sum note;
- the configuration, shell and validation tables, and the limitations.

**Knowledge base**
- `studies/2026-11-30-nonsource-postseismic-sigma/`: `stn_vpv.py`, `stn_vpv.log`, `amta.py`,
  `amta.log`; README items 7-8.
- `decisions/0018-...md`: the "data fit improves" bullet corrected.
- `known-issues.md`: new entry "The vertical interseismic field far from its sources moves
  with the source set".
- `STATUS.md`: the ADR-0018 line no longer says the fit improves.

## Architectural decisions

None. The correction to ADR-0018 is to its rationale, not to the decision.

## Tests executed and results

**Per-station data residuals** (`stn_vpv.py`): Ω_s − 2x_s'c_s + x_s'N_s x_s per component.
The per-station sums equal each solver's `obs_vpv` to 0.1 in all three pickles (223882.8,
223941.2, 223778.8).
- **Sources fixed:** +58.4, with 43 of 47 stations worse. The largest are col.tuma +11.8 and
  ecu.tnec +6.7. This matches the user's observation of slightly more disagreement in the time
  series.
- **Sources re-decided:** -104.0, made of:
  - bra.amta -99.7 (vertical -98.6);
  - the five new sources -7.9;
  - the other 41 stations +3.6.

**bra.amta / bra.amtg** (`amta.py`):
- the vertical interseismic field at the station: 3.67 -> 11.91 mm/yr;
- bra.amta's vertical velocity: 7.30 -> 12.56 mm/yr;
- the interseismic tie residual: -3.63 -> -0.65 mm/yr;
- the vertical velocity prior residual: 7.30 -> 12.56 mm/yr.

**Builds:** both documents build with tectonic (`/home/demian/miniconda3/envs/tex/bin`, outside
the sandbox for its cache). There are no overfull boxes from the new text. The new pages were
rendered and read.

## Known issues / limitations

- **The paper's Ecuador results** (figures, the eight interseismic sources, every number in
  section 7) are from the 3 / 9 mm solve. Section 7.1 says so. The new tie appears only in
  section 5.3 and the effects table.
- **Why the vertical field at bra.amta moves by 8 mm/yr** is not investigated (`known-issues.md`).
- **The user's hypothesis** for the extra time-series disagreement is not tested per station:
  stations whose model lacks events that their free fit has.

## Next steps

- **Find why the vertical interseismic field at bra.amta changes with the source set** (SVD
  truncation 6 -> 10, or extrapolation weights). Then decide whether sqrt(VUW) can rank the 8-
  and 13-source solves.
- **Then regenerate the paper's Ecuador section** (figures and numbers) from the chosen solve
  (`~/pg_osu/ecuador_v4_borrowed_tight.pkl` is the default-configuration solve).
