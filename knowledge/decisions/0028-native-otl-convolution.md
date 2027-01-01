# ADR-0028: Compute ocean tide loading natively by convolution

- **Status:** accepted (2027-01-01: the maintainer asked to switch new stations to it)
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
  (3.7 MB), so users do not need GMT. Tide heights are bilinear.
- **Inlets that FES lacks:** left out. There is load where GSHHG has ocean *and* the nearest FES node has a tide.

## Rationale

Tested with the AVISO FES2014b files, all 11 constituents, at 200 stations that were not used to choose anything:
50 around Vancouver and Patagonia, 150 random. Vertical |difference| from OSO, median / 95th percentile / maximum in mm:

| | M2 | S2 | K1 | O1 |
|---|---|---|---|---|
| random, < 10 km from the coast | 0.10 / 0.67 / 1.08 | 0.03 / 0.19 / 0.26 | 0.03 / 0.20 / 0.27 | 0.03 / 0.20 / 0.26 |
| random, 10-150 km | 0.05 / 0.11 / 0.23 | 0.02 / 0.04 / 0.06 | 0.04 / 0.06 / 0.10 | 0.02 / 0.04 / 0.07 |
| random, > 150 km | 0.05 / 0.09 / 0.10 | 0.02 / 0.03 / 0.04 | 0.03 / 0.05 / 0.06 | 0.02 / 0.03 / 0.04 |
| Vancouver and Patagonia | 0.06 / 0.49 / 0.83 | 0.02 / 0.16 / 0.25 | 0.02 / 0.18 / 0.30 | 0.02 / 0.12 / 0.20 |

- N2 stays below 0.25 mm, K2, P1 and Q1 below 0.1 mm, Mf, Mm and Ssa below 0.04 mm. M2 horizontals: 0.05 mm at the
  95th percentile.
- Regression scale against OSO: 0.989-0.995 vertical, 0.989-1.008 horizontal. Phases agree to 0.1 degrees.
- The vertical is 0.5-1% smaller than OSO's, also 150-500 km inland, where it is about 0.04 mm in M2. Not explained;
  it is not the water next to the coast.
- All 7688 valid stations of the database, vertical |difference|, 50 / 95 / 99th percentile / maximum in mm: M2 0.05 /
  0.30 / 0.70 / 2.83, S2 0.02 / 0.08 / 0.22 / 0.94, K1 0.03 / 0.10 / 0.27 / 0.52, O1 0.02 / 0.07 / 0.19 / 0.31. The 28
  stations above 1 mm are within 7 km of the coast, and GeoDE is the smaller one in all of them.
- PPP (GPSPACE) of igm1, 2010-001: same coordinates at the end of the day with GeoDE and OSO coefficients, to the
  printed mm; 1.4 mm away in the east without coefficients.
- The rule for inlets was chosen on another 200 stations, M2 vertical, 95th percentile at Vancouver and Patagonia /
  at random stations: tide extended 0.5 degrees 1.58 / 0.58 mm, one node 0.41 / 0.33, nearest node wet 0.31 / 0.21,
  only cells with four wet nodes 1.18 / 1.13. This reproduces OSO. It is not evidence that it is closer to the real
  loading: a station on a fjord missing from FES lacks that water in both.
- Halving the cells changes the result by at most 0.02 mm (measured with the earlier surrogate tide).

## Consequences

- `ScanArchive -otl`, `ArchiveService` and `LocateRinex` get the coefficients of new stations from
  `otl/coefficients.py`. `pyOTL.py` is gone; its `grdtab` call lives there as the fallback.
- `[otl] otl_engine`: `auto` (default), `native` or `grdtab`. `auto` uses `grdtab` only where the tide model is not
  installed, and says so, since those stations get FES2004. Old configuration files work unchanged.
- `OceanLoading.py -update` moves stations from `grdtab` to FES2014b. It never replaces BLQ coefficients.
- Every node needs the tide model (about 1.5 GB). `OceanLoading.py -build` and `-install` put it in
  `geode/otl/data/tides/`, ignored by git and by package builds; `[otl] otl_path` (or `-model`) uses another place.
- The model can be published and fetched with `-download`, which checks its SHA-256. Published at
  https://doi.org/10.5281/zenodo.25869212; see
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
