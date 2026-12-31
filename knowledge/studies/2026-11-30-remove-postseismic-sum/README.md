# Removing the postseismic sum constraint (2026-11-30)

Supports [decisions/0019](../../decisions/0019-remove-postseismic-sum-constraint.md). Not
production code; nothing imports it.

1. `nosum.py` -- loads `~/pg_osu/ecuador_v4_borrowed_tight.pkl` (the ADR-0018 default, 13
   interseismic sources). Written before the removal, so it needs the code before ADR-0019.
   - It re-solves as stored, which reproduces the stored solution exactly.
   - It re-solves again with `PostseismicSumConstraint` at infinite sigma, an exact removal.
   - It reports every parameter change in its own units and in units of its posterior sigma.

   Writes `nosum.npz` (both solutions and the sigmas). Log: `nosum.log`.
2. `verify_removed.py` -- with the code after ADR-0019, loads the same pickle (which carries
   the constraint), re-solves and compares with `nosum.npz`'s infinite-sigma solution: maximum
   difference 0.0. Log: `verify_removed.log`.
3. `remeasure.py` -- with the code after ADR-0019, re-measures what earlier studies measured
   with the constraint present. The reference is the configured solve stored in
   `~/pg_osu/ecuador_v4.pkl`. Log: `remeasure.log`.
   - C: the non-source tie with the 8 sources held.
   - E: the default.
   - B and D: those two with bra.amta's and bra.amtg's vertical interseismic rows off.

   It reads two intermediate files from the session scratchpad (paths at the top):
   - `stn_vpv.pkl` from `../2026-11-30-nonsource-postseismic-sigma/stn_vpv.py`;
   - `vert.pkl` from `../2026-11-30-amta-vertical-field/extract.py`.

   Rerun those first and point the paths at their output.

Each re-solve takes about one minute with four BLAS threads.
