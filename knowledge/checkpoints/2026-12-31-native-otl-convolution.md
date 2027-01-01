# Native ocean tide loading convolution

- **Date:** 2026-12-31
- **Branch:** otl-native-convolution

## Summary

GeoDE can compute BLQ ocean loading coefficients from a FES tide model, without OSO or `grdtab`.
Checked against OSO with the AVISO FES2014b files. Not used by any pipeline yet.

## Files / modules affected

- `geode/otl/` (new): `love_numbers.py`, `greens.py`, `grids.py`, `loading.py`, `install.py`, `data/` (Love numbers, GSHHG ocean mask)
- `com/OceanLoading.py` (new; replaces `com/OTL_FES2014b.py`), `com/ScanArchive.py` (help text), `setup.py`, `pyproject.toml`, `geode/tests/test_otl.py` (new)
- `knowledge/`: ADR-0028, known issues, CLI map, core library
- `GeoDE_User_Manual.md`: how to install the tide model

## Architectural decisions

[ADR-0028](../decisions/0028-native-otl-convolution.md).

## Tests executed and results

- `geode/tests/test_otl.py`: loads with analytic response, a disk load, published Love numbers, file formats.
- 400 stations against OSO, all constituents, with the AVISO files (200 to choose the treatment of inlets, 200 to
  check it): largest difference 1.08 mm, in M2 vertical. See the ADR.
- `com/OceanLoading.py -build` with the AVISO files and `-compare` against the database.

## Known issues / limitations

- The vertical is 0.5-1% smaller than OSO's, unexplained.
- The BLQ output has not been fed to GPSPACE or GAMIT.

## Next steps

1. Accept the ADR and switch `pyOTL.OceanLoading` to it.
2. Publish the built model and set its address ("Publishing the ocean tide model" in `workflows.md`).
3. Feed the BLQ output to GPSPACE and GAMIT.
