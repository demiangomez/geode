# Switch new stations to the native ocean loading (2027-01-01)

Branch `otl-native-convolution`. Decision and validation: [ADR-0028](../decisions/0028-native-otl-convolution.md).

## Changes

- New `geode/otl/coefficients.py`: `station_coefficients()` with the native engine and the `grdtab` fallback, chosen by
  `[otl] otl_engine`. `geode/pyOTL.py` removed.
- `ScanArchive.py`, `ArchiveService.py` and `LocateRinex.py` use it. These are the only programs that compute
  coefficients. `ReadPackage.py` creates stations with the coefficients of the package. The web application is in
  another repository and was not looked at.
- `pyJobServer.test_node` accepts a node with either engine and warns when it falls back.
- `OceanLoading.py -update`; `GamitSession.create_otl_list` rewritten (see known-issues).

## Tests

- `geode/tests/test_otl_coefficients.py`, with stand-ins for `grdtab`, PPP and the database.
- `create_otl_list` with the 7692 stored BLQ records: same numbers as stored, one clean entry each.
- PPP run with native, OSO and no coefficients (igm1, 2010-001).

## Not done

- GAMIT was not run: it is not on this machine. Neither was the real `grdtab`.
- `-update` was not run on the production database: 47 stations have FES2004 and 19 have none.
- `ArchiveService` was not run end to end.

## PPP (GPSPACE) recompiled

The PPP binary of this machine crashed when writing its summary ("Missing comma between descriptors") after
`libgfortran5` was upgraded from 14 to 16 (2026-12-30). Rebuilt from a clone of github.com/demiangomez/GPSPACE:

    gfortran -O2 -fno-automatic -std=legacy -o ppp gpspace.f IERS/*.F IGRF/IGRF13.F

**`-fno-automatic` is required.** Without it the program runs without any error, but igm1 2010-001 came out 0.8 m too
high. With it, the summary, positions and clocks are identical to those of the old binary before the upgrade. With
native and OSO coefficients the final coordinates agree to 0.1 mm.
