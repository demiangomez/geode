# CLI → Subsystem Quick Map

Which library subsystem each `com/*.py` script actually touches, for fast triage ("which doc do I
need for this script"). Full usage/examples are in `GeoDE_User_Manual.md`; this is a dependency
lookup, not a usage guide.

| Script | Primary subsystem(s) | Notes |
|---|---|---|
| `ArchiveService.py` | `pyArchiveStruct`, `pyOptions`, `geode/rinex_qc/` (local import, see [rinex-qc.md](rinex-qc.md)) | Archive ingestion (locks, visit files); runs a RinexQC pass by default at the end (`--no_rinex_qc` to skip) |
| `DownloadSources.py`, `DownloadSourcesFill.py` | `proto_download`, `pyOptions` | Raw data retrieval |
| `ScanArchive.py` | `pyArchiveStruct`, `pyPPP`, `otl.coefficients` | RINEX+PPP+OTL ingestion; precursor to `ParallelGamit.py` |
| `RinexQC.py` | `geode/rinex_qc/`, `pyRinex`, `pyProducts` | Per-signal/per-bin RINEX QC (multipath/SNR/cycle-slips) via `gnssmultipath`; standalone JSON/CSV output in this phase, see [known-issues.md](../known-issues.md) for what's still ahead |
| `IntegrityCheck.py` | `dbConnection`, `pyArchiveStruct` | DB/archive consistency checks + fixes |
| `ParallelGamit.py` | `geode/gamit/`, `network.py`, `geode/clustering`, `pyJobServer` | Main GAMIT/GLOBK orchestrator |
| `ModelProcessing.py` | `geode/clustering` | Subnetwork sizing / runtime estimation |
| `Ztd2trp.py` | `geode/gamit/ztd.py` (via `gamit_ztd` table) | BERNESE `.TRP` export |
| `PlotETM.py`, `AlterETM.py`, `CreateEtmFunctions.py`, `PrintVelocities.py` | `geode/etm/` (new engine) | — |
| `EtmStacker.py` | `geode/etm/stacker/` | Spatial field stacking |
| `FixPlate.py`, `PlotMapView.py`, `QueryETM.py`, `TrajectoryFit.py`, `NEQStack.py` | `pyETM` (legacy) | Do not extend `pyETM.py` itself — see [etm-stacker.md](etm-stacker.md) |
| `Stacker.py` | `pyETM` + `pyStack` (both legacy) | DRA-era stacking pipeline |
| `DRA.py` | `geode.etm.core.*` (new) + `pyStack` (legacy) | Mixed: new per-station fitting, legacy polyhedron combination |
| `SyncMetadata.py` | `geode/metadata/comparator.py` | LLM-assisted discovery only, never applies |
| `StationInfoEdit.py` | `geode/metadata/planner.py` | LLM-assisted apply (planner is the conflict-fallback, not the default path) |
| `ConvertMetadata.py`, `CloseStationInfo.py` | `geode/metadata/igslog.py`, `station_info.py` | No LLM involved despite the package |
| `CampaignPlanner.py` | `geode/campaign_planner/planner.py` | No LLM involved (today) |
| `MergeStation.py` | `station_merge.py` | — |
| `StationReport.py`, `StationKmz.py`, `GenerateKml.py` | `geode/reports/` | — |
| `GenerateSinex.py`, `WeeklyCombination.py`, `NEQStack.py` | `pyStack`/`snxParse` | Legacy stacking lineage |
| `S-score.py` | `pyOkada` (s-score) | — |
| `LocateRinex.py` | `pyPPP` | Single-RINEX PPP wrapper |
| `ConvertTrimble.py` | `geode/ConvertRaw.py` (library module — no standalone `com/` script wraps it) | Raw→RINEX conversion |
| `SyncOrbits.py` | `pyProducts` | — |
| `ConvertDate.py` | `pyDate` | — |
| `OceanLoading.py` | `otl` | Native OTL coefficients and comparison with the stored ones; `-update` stores them for stations without BLQ coefficients; `-request`/`-import` for the OSO service (`-import` writes to `stations`). Replaces `OTL_FES2014b.py` |
| `UpdateEarthquakes.py` | `dbConnection`, `earthquakes` table | Refreshes the `earthquakes` table (feeds `s_score.ScoreTable`, see [etm-stacker.md](etm-stacker.md)) |
| `ApplyCountryCode.py` | `Utils` (country lookup) | — |
| `DownloadSourcesFill.py` | `proto_download` | FTP-server probing variant of `DownloadSources.py` |
| `ReadPackage.py` | `dbConnection` | Reads archive packages created by another GeoDE instance |

For anything not listed (it changes as scripts are added/removed), grep the script's own imports —
this table is a shortcut, not a substitute for checking.
