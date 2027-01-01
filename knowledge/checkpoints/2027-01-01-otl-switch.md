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
- The PPP binary of this machine fails when writing its summary since `libgfortran5` was upgraded from 14 to 16
  (2026-12-30): "Missing comma between descriptors", `gpspace.f:32448`. The comparison uses the `.pos` file.
