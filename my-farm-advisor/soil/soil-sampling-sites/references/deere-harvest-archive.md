# John Deere harvest yield archive (per-paddock point shapefiles)

What a grower's Deere harvest export looks like, how to join it to paddock boundaries, and how
to clean and aggregate it before it becomes a stratification feature.

## Archive layout

- One folder per harvest season (`YYYY/`), a subfolder per farm, then one point shapefile per
  paddock-operation:
  `<prefix>_<Farm>_<Field>_Harvest_<YYYY-MM-DD>_<HH>.shp` with the usual
  `.shx/.dbf/.prj/.cpg` companions and a `<name>-Deere-Metadata.json` sidecar.
- A top-level `manifest.csv` (`season,farm,shapefile,source_archive,companion_files_including_shp`)
  and `README.txt` (which farms were selected, which unassigned operations were excluded).
- CRS EPSG:4326, point geometry, ~20k-100k points per paddock-year (one point per ~1-2 m of pass).

## Schema

Shapefile attributes (Deere harvest):

| field | meaning |
|---|---|
| `VRYIELDMAS` | yield as mass, **t/ha** (the feature to use) |
| `WetMass` | wet mass, t/ha |
| `Moisture` | grain moisture, % |
| `DRYMATTER` | dry matter, % |
| `SWATHWIDTH` | swath width, m |
| `DISTANCE` | distance travelled from previous point, m |
| `VEHICLSPEED`, `Elevation`, `Heading`, `Crop`, `VARIETY`, `SECTIONID`, `Time`, `IsoTime`, `Machine`, `FUEL` | support fields (speed, elevation, crop id, variety, section, timestamps, machine, fuel) |

Metadata JSON (authoritative): `FieldId` (**UUID = boundary `field_id`**), `FieldName`, `FarmName`,
`CropSeason`, `CropName`, `Product.ProductName` (variety), `FieldOperationStartDate`,
`DataAttributes` (units + descriptions). Join on `FieldId`; never on paddock name — boundary
files can contain duplicate names (two "Triangle", two "Ram", two "Lost").

## Verified data-quality facts (a five-season archive, 78 files, 2.75 M points)

- Every file's `FieldId` matched a boundary `field_id`; coverage was partial: 22 of 47 paddocks,
  76% of the in-scope (>= 5 ha) area. Eighteen in-scope paddocks had no yield at all.
- Seasons were complete (Nov-Dec harvest); one recent season had 21 paddock operations.
- Crops: canola, barley, wheat (incl. White / Hard Red Spring), lupine. Clean medians: barley
  ~4.2, wheat ~3.0-3.5, canola ~2.3, lupine ~2.3 t/ha. Raw medians mix crop and season effects.
- Median ~5 points per 10 m cell; median coverage ~92% of total paddock area.

### Cleaning thresholds (data-verified)

- Drop `VRYIELDMAS <= 0`: 1.7-9.3% of points per season are header/overlap zeros.
- Drop `VRYIELDMAS > 15`: glitch outliers reach 48,860 t/ha (canola) and 113,583 t/ha (wheat);
  0.26% of points are > 20 t/ha; p99 by crop is 5.6-9.3 t/ha, so 15 removes glitches only.
- Drop paddock-years with zero valid points (an all-zero file existed).
- A paddock-year can have **two shapefiles with different `CropName`** (split paddock / header
  crop change); merge both, and normalise within paddock-year-crop.
- Coverage quirks: occasional paddock-year at 76-79% (still usable); measure coverage against
  **total paddock area**, not the eroded interior — combines record headlands, so
  `covered_ha / interior_ha` routinely exceeds 100%.

## Preparation recipe

1. **Catalog**: iterate `*.shp`; read the sidecar JSON for `FieldId`/`CropName`/`CropSeason`/
   `FarmName`; `pyogrio.read_info(shp)` for CRS and feature count; join `FieldId` to
   `boundaries.field_id`. Save a `catalog.csv` (season, farm, field, field_id, crop, points).
2. **Per paddock-year**: concat that paddock-year's files, reproject to EPSG:3577, keep points
   inside the paddock polygon (points can stray outside), drop `yield <= 0` and `yield > 15`.
3. **Aggregate** to the 10 m analysis grid: mean (median also fine) of valid points per cell;
   cells with no valid points -> NaN. Cells are the support for later z-scoring.
4. **Normalise**: z-score within paddock-year-crop, then average the available seasons per pixel
   -> a **relative yield index** (persistent within-paddock pattern, mean 0, sd 1). Do NOT
   average raw t/ha across crops/seasons: canola vs barley differ ~2x and season effects are
   large. Keep the latest season's raw t/ha for reporting only.
5. **Season count** ranges 1-5 per paddock: flag single-season paddocks as noisier and consider
   down-weighting the yield group there.

## Partial coverage and the stratification weight (implemented)

Yield usually covers a subset of paddocks. `paddock_design` renormalises the yield weight over
the remaining feature groups **for each paddock** (no-yield paddocks use NDVI 0.4375 / barest
0.25 / soil 0.3125; yield pads use 0.35 / 0.20 / 0.25 / 0.20 on the farm-wide z arrays). Yield is
never zero-filled as a neutral vote. `provenance.json` records `selection.paddock_design`
(groups used per paddock) and `yield.field_stats` (seasons, crops, coverage, raw season medians).
A paddock needs finite yield on at least `--yield-min-coverage` (default 0.8) of its interior;
interior cell gaps up to `--yield-fill-m` (default 30 m) are nearest-filled first.

## CLI status (implemented)

`select --yield-dir PATH` implements the recipe: joins sidecar JSON `FieldId` to
`field_id`, drops `VRYIELDMAS <= 0` and `> --yield-max-t-ha` (15 t/ha), merges multi-crop
paddock-years, aggregates 10 m cell means on the interior, z-scores within paddock-year-crop and
averages seasons into the relative yield index. `--yield-file PATH --yield-column COL` remains
available for a single pre-aggregated raster/vector layer. Verified on the five-season archive
(78 files, 2.75 M points): 21 of 40 in-scope paddocks used in the strata, Balgarup excluded
(only file all-zero), load time ~30 s; counts changed in 9 Mile (1→2) and Middle (1→2); the same run also activated the previously
zeroed BSI feature, so the dispersion target moved (0.40→0.51) and Balgarup/Lost Trees dropped
by one. Site positions in yield paddocks moved (median 181 m from the no-yield selection).
