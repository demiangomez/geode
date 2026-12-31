# Why the vertical interseismic field at bra.amta moves with the source set (2026-11-30)

Follows [studies/2026-11-30-nonsource-postseismic-sigma/](../2026-11-30-nonsource-postseismic-sigma/README.md).
That study found the field at bra.amta rising from 3.67 to 11.91 mm/yr when five stations
joined the interseismic sources. Summary in
[checkpoints/2026-11-30-amta-vertical-field.md](../../checkpoints/2026-11-30-amta-vertical-field.md).
Not production code; nothing imports it.

**Inputs:** in `~/pg_osu`:
- `ecuador_v4.pkl` (configured: 8 sources, every postseismic row at 3 / 9 mm);
- `ecuador_v4_borrowed_tight_fixed_is.pkl` (non-source 0.3 / 0.9, sources fixed at 8);
- `ecuador_v4_borrowed_tight.pkl` (the default: non-source 0.3 / 0.9, 13 sources).

Each re-solve takes about one minute with four BLAS threads.

1. `extract.py` -- per full station from the three pickles:
   - lon/lat and `vertical_response`;
   - the interseismic flag;
   - the solved velocity and its sigma;
   - bra.amta's vertical interseismic coefficients.

   Writes `vert.pkl` next to the script.
2. `decompose.py` -- recomputes bra.amta's vertical weights with
   `GridSystem.compute_vertical_interpolant_at_point`; they match the stored ones exactly. It
   then prints:
   - the contribution of each source;
   - the cross terms (old/new weights times old/new velocities);
   - a sweep of the SVD truncation k.

   Log: `decompose.log`.
3. `velocities.py` -- vertical velocities and sigmas of the stations involved. Log:
   `velocities.log`.
4. `untie.py` -- re-solves with the vertical interseismic rows of bra.amta and bra.amtg at
   infinite sigma. Their 0.1 mm/yr co-location link and their horizontal rows are unchanged.
   Log: `untie.log`.
   - Its `cfg` half is not the configured solve. `ecuador_v4.pkl` re-solves at the 0.3 / 0.9
     mm default and picks 13 sources, so both halves converge to the same solution.
   - Only its `tight` half is used.
5. `untie8.py` -- 8 sources fixed (eligibility probe skipped, as `FIXIS=1` in
   `borrowed_tight.py`):
   - A0: 3 / 9 mm, ties on. Reproduces 1.01223.
   - A: 3 / 9 mm, ties off.
   - B: 0.3 / 0.9 mm, ties off.

   Log: `untie8.log`.
