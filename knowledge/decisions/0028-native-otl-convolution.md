# ADR-0028: Compute ocean tide loading natively by convolution

- **Status:** proposed (accept once checked against OSO with the AVISO FES2014b files)
- **Date:** 2026-12-31
- **Branch (if not master):** otl-native-convolution

## Context

FES2014b coefficients come from manual requests to the OSO service (formerly `com/OTL_FES2014b.py`, now `OceanLoading.py -request` and `-import`). New
stations get FES2004 from `grdtab` until someone does it. The replacement must agree with the
~7700 OSO records already stored, or new and old stations would be inconsistent.

## Decision

`geode/otl/` convolves the tide model with a load Green's function on a polar grid centred at each
station (Farrell 1972), and `com/OceanLoading.py` builds the inputs and computes or compares stations.

- **Earth model:** PREM without ocean. Its load Love numbers are computed by `love_numbers.py`
  (table in `geode/otl/data/`), not the ones in `geode/elasticity/data`.
- **Frame:** CE (no CMC), which is what the database holds.
- **Sea water:** 1030 kg/m^3; a uniform layer is subtracted so that the tide carries no net mass. Both as OSO.
- **Coast:** GSHHG full resolution at 15", rasterised with GMT and shipped in `geode/otl/data/ocean_mask.npz`
  (3.7 MB), so users do not need GMT. Tide heights are bilinear, and
  extended from the nearest wet cell up to 0.5 degrees to reach that coast.

## Rationale

Tested with M2 and K1 at 480 stations. AVISO files were not available, so the tide was recovered by
inverting the NASA loading grid (spherical harmonics to degree 2699). That surrogate carries a load
3.0% (M2) and 2.5% (K1) larger than OSO's, measured from the centre-of-mass term, which does not
depend on the Earth model; it was divided out. Vertical |difference| from OSO, median / 95th percentile in mm:

| | M2 native | M2 NASA grid | K1 native | K1 NASA grid |
|---|---|---|---|---|
| random, < 10 km from the coast | 0.15 / 0.98 | 0.45 / 1.86 | 0.04 / 0.41 | 0.24 / 0.72 |
| random, 10-150 km | 0.06 / 0.41 | 0.15 / 0.85 | 0.03 / 0.17 | 0.19 / 0.57 |
| random, > 150 km | 0.05 / 0.17 | 0.09 / 0.37 | 0.02 / 0.05 | 0.12 / 0.34 |
| Vancouver and Patagonia | 0.29 / 2.20 | 0.84 / 3.29 | 0.14 / 0.83 | 0.56 / 1.45 |

- The NASA grid columns are as published, without the scale correction.
- After the correction the regression scale against OSO is 1.000 for the M2 horizontals and 1.012 for
  the vertical. With the Love numbers of `geode/elasticity/data` the horizontals were 1.5% larger.
- The largest misses (up to 5 mm) are in the Salish Sea. The surrogate does not resolve the Strait of
  Juan de Fuca (M2 at Neah Bay 1.06 m, gauge 0.78 m), so this is expected to improve with the real
  files, but that is not shown.
- Halving the cells changes the result by at most 0.02 mm.

## Consequences

- Nothing is wired into `pyOTL.OceanLoading` yet: `ScanArchive`, `ArchiveService` and `LocateRinex`
  still use `grdtab`. That is the switch to make once this is accepted.
- Every node needs the tide model (about 1.5 GB). `OceanLoading.py -build` and `-install` put it in
  `geode/otl/data/tides/`, ignored by git and by package builds; `-model` uses another place.
- The model can be published and fetched with `-download`, which checks its SHA-256. Not published yet: see
  "Publishing the ocean tide model" in [workflows.md](../workflows.md), also for the licence.
- Building the tide model needs `h5py`; computing does not. GMT is only for regenerating the shipped mask
  (`OceanMask.build()`) when GSHHG changes.
- Other FES releases (FES2022) can be built the same way.

## Alternatives considered

- NASA/IMLS 2' displacement grid (Petrov) -- 18% of 2228 stations within 10 km of the coast differ from OSO by
  more than 1 mm in M2 up; fine inland.
- LoadDef, MALO, PRIDE PPP-AR code -- GPL-3.0/GPL; GeoDE is MIT.
- SPOTL -- Fortran 77, and FES2014b is not among its models.
- TU Graz FES2014b harmonics -- degree 180 is too coarse near the coast.
