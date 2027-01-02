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
   -> a **relative within-paddock yield index**. For a farm-wide yield layer, separately standardise
   each crop-season against a defined farm reference and preserve its observation mask. Do NOT
   average raw t/ha across crops/seasons: crop and season effects are large. Keep the latest
   season's raw t/ha for reporting only. Record observed cells, permitted fills and residual
   missing cells separately.
5. **Season count** ranges 1-5 per paddock: flag single-season paddocks as noisier and consider
   down-weighting the yield group there.

## Why the yield feature carries no p10 / p90 / CV

NDVI gets median/p10/p90/CV because it has ~99 cloud-free dates per pixel. Yield has one value
per harvest, at most five seasons (10 paddocks with 5, 3 with 4, 1 with 3, 2 with 2, 5 with 1 →
only 14 of 21 yield paddocks have >= 3 seasons; 45 of 91 sites). With n <= 5 a quantile is an
order statistic (p10 ~ worst year, p90 ~ best year) and single bad harvests dominate. A CV on
the mean-zero relative index is unstable/undefined (SD/mean with mean ~ 0), unlike NDVI CV whose
mean is ~0.4. Keep the mean relative index only. If a stability feature is requested, use the
across-season SD (or p10) of the per-season z only for paddocks with >= 3 seasons and let the
per-paddock availability check drop it elsewhere; never add CV for a zero-centred index.

## Partial coverage and the stratification weight (implemented)

Yield usually covers a subset of paddocks. `paddock_design` renormalises yield weight over
available groups per paddock, but for `yield_farm` used in farm-wide zones, audit the mask through
every stage: raw cells -> allowed nearest fill -> saved feature -> block observation mask. A
paddock may pass `--yield-min-coverage` while retaining gaps; the 30 m fill does not imply all
interior cells are supported. Keep residual cells NaN, reject blocks with no observed zone
features (`selection.blocks_rejected_no_obs`; `kmeans_masked()` raises if given one), and report raw coverage, filled coverage and cell counts separately. `provenance.json`
should distinguish `yield` (within-paddock site-scoring feature) from `yield_farm` (farm-relative
zone feature); never infer that residual gaps are missing from the exported raster unless verified.

## Adding a newly onboarded field's harvest

A boundary pull does not pull harvest history. After adding a paddock boundary from Operations
Centre, check its operations for each relevant season before accepting blank yield maps:

1. Get the field ID from the farm-filtered listing (`deere-agent fields --farm NAME`) and query the agent socket for `operations(field_id, season=YYYY)`. Each operation row has `id`,
   `cropSeason` and `operationType`; a harvest op has `operationType == "harvest"`.
2. Export it with `deere-agent export --field NAME --season YYYY --type harvest --output-dir <dir>`
   (or `export-operation` for one operation ID). This writes a ZIP with the original shapefile
   companions under `doc/`.
3. Unzip the `doc/` files into `yield/extracted/<season>/<farm>/` (same naming convention as the
   archive), append the shapefile row to `catalog.csv` and the archive row to `manifest.csv`.
4. Confirm the metadata sidecar `FieldId` matches the boundary `field_id`, then rerun the full
   model (not `--reuse-features`): `provenance.json` should show the field in `yield_farm.field_stats`
   with `used=true` and finite coverage, and the yield-bearing paddock count should increase.
5. If Operations Centre has no harvest op for the field/season, record the gap explicitly: the
   paddock is a legitimate no-yield paddock, its yield maps stay blank, and its `yield_farm` is
   missing (the masked model still uses its other features).

## CLI status (implemented)

`select --yield-dir PATH` joins sidecar JSON `FieldId` to `field_id`, drops `VRYIELDMAS <= 0`
and `> --yield-max-t-ha` (15 t/ha), merges multi-crop paddock-years, aggregates 10 m cell means,
and produces two distinct outputs: `yield` is within-paddock-year-crop standardised for site
scoring; `yield_farm` is farm crop-season standardised for zone definition where supported. Verify
feature masks and fills after writing; do not assume the zone clusterer's mask support proves the
saved feature retained missingness. `--yield-file PATH --yield-column COL` remains
available for a single pre-aggregated raster/vector layer. Verified on the original five-season archive (78 files, 2.75 M points): 21 of 40 in-scope paddocks
used, Balgarup excluded (only file all-zero), load time ~30 s; after refreshing the active
boundaries and adding the newly onboarded Snakes 2026 harvest the current archive has 79 files
and 22 of 41 in-scope paddocks with yield (48 boundary fields; 41 >=5 ha). Do not hardcode these
counts without checking the current `provenance.json`: `yield.paddocks_with_yield` and
`yield_farm.field_stats` are the authority. Against a matched no-yield
baseline on the same NDVI 2022-2026/barest/soil features (`--reuse-features --skip-yield`,
94 sites), the yield run gives 91 sites: five paddocks changed count (Middle 1→2, Sunnymia
South 4→3, Wadara 3→2, Balgarup 4→3, Gravel Pit 5→4), previous sites in yield paddocks moved a
median 103 m (max 694 m) vs 0 m elsewhere, and the share of yield paddocks whose sites straddle
both sides of their yield median rose from 15/21 to 19/21. Align the NDVI window to the yield
seasons: harvest year Y pairs with May-Oct Y (2022-2026 yield ⇒ `--start 2022-05-01
--end 2026-10-31`).
