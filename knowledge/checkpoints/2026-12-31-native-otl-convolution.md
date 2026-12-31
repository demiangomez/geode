# Native ocean tide loading convolution

- **Date:** 2026-12-31
- **Branch:** otl-native-convolution

## Summary

GeoDE can compute BLQ ocean loading coefficients from a FES tide model, without OSO or `grdtab`.
Not used by any pipeline yet: it waits for the AVISO FES2014b files and a final comparison.

## Files / modules affected

- `geode/otl/` (new): `love_numbers.py`, `greens.py`, `grids.py`, `loading.py`, `install.py`, `data/` (Love numbers, GSHHG ocean mask)
- `com/OceanLoading.py` (new; replaces `com/OTL_FES2014b.py`), `com/ScanArchive.py` (help text), `setup.py`, `pyproject.toml`, `geode/tests/test_otl.py` (new)
- `knowledge/`: ADR-0028, known issues, CLI map, core library
- `GeoDE_User_Manual.md`: how to install the tide model

## Architectural decisions

[ADR-0028](../decisions/0028-native-otl-convolution.md).

## Tests executed and results

- `geode/tests/test_otl.py`: loads with analytic response, a disk load, published Love numbers, file formats.
- 480 stations against OSO for M2 and K1, with a surrogate tide: see the ADR.
- `com/OceanLoading.py` end to end against the database, with stand-in tide files.

## Known issues / limitations

- Not run with real AVISO files. The reader assumes `lat`, `lon`, `amplitude`, `phase`, and raises on another grid.
- S2, N2, K2, O1, P1, Q1, Mf, Mm and Ssa have not been compared with OSO.
- The BLQ output has not been fed to GPSPACE or GAMIT.

## Next steps

1. Download FES2014b `ocean_tide` from AVISO.
2. `OceanLoading.py -build FES_DIR`, then `-stn all -compare`; look at the Salish Sea first.
3. If it agrees, accept the ADR and switch `pyOTL.OceanLoading` to it.
4. Publish the built model and set its address ("Publishing the ocean tide model" in `workflows.md`).
