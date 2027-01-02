# Soil Sampling Site Selection — Guide

## What problem this solves

A soil test is only as good as the sites it comes from, and a paddock that varies in soil,
productivity, or yield needs more than one. This workflow selects **1-5 sites per paddock**
(the count follows that paddock's own measured variability, with an area floor) using Sentinel-2 NDVI, barest-earth
blue reflectance, modelled soil properties, and — when supplied — harvest yield. It writes down
why each site and count was chosen so an agronomist can review or change them.

It is a stratification aid for planning: it narrows each paddock to a few defensible locations;
the lab result remains the evidence.

## Data sources and why they matter

| Layer | Source | Role in the selection |
|---|---|---|
| NDVI metrics | Sentinel-2 L2A via Planetary Computer STAC, May-Oct of each year (2021-2025 by default), cloud-masked with SCL | Productivity level (`ndvi_median`), chronic low-performance (`ndvi_p10`), peak biomass (`ndvi_p90`), stability (`ndvi_cv`). |
| Barest-earth blue | DEA Sentinel-2 Barest Earth (`s2_barest_earth`, 10 m) blue band, plus Bare Soil Index; DEA gaps filled by a Sentinel-2 bare-soil blue composite | Bare-soil colour/iron-oxide and residual organic-matter signal once vegetation is removed. The blue band is short enough to respond to soil colour differences that NDVI misses. |
| Soil | SLGA/ASF v2 (AU) or SoilGrids 250 m (elsewhere), 0-5 & 5-15 cm slabs weighted to 0-10 cm | Texture (clay, sand), organic carbon, pH(CaCl2), CEC — the modelled soil template for the strata. |
| Yield | User-supplied raster or vector, kg/ha or t/ha | Within-paddock harvest variation. |

### Barest Earth notes (AU)

- Product: `s3://dea-public-data/bare-earth/summary/s2_barest_earth/<TILE>/s2be-<TILE>.tif`
  (CC-BY-4.0), 10 m, EPSG:3577, int16 reflectance × 10000, nodata −999. Bands (this product,
  order per tile metadata): blue, green, red, red_edge_1, red_edge_2, red_edge_3, nir_1, nir_2,
  swir_2, swir_3.
- The composite is a per-pixel bare-earth summary over 2017-2020 Sentinel-2; it is static, so
  it is a soil-template covariate, not a current-season observation.
- Tile footprints are irregular (roughly 150 × 126 km). The workflow resolves the covering tile
  from a cached extent index. **Tiles can contain internal nodata bands** (observed: 17% of the
  Greater Burrandong interior, five paddocks with zero coverage inside a "covering" tile). Those
  pixels are filled from a Sentinel-2 L2A bare-soil blue composite: the mean blue reflectance
  over each pixel's bottom-quartile NDVI observations from the same 2021-2025 stack. The fill is
  recorded in `provenance.json` under `barest.gap_fill` (coverage before/after, filled pixels).
  `bare_bsi` is left missing (neutral z=0) where the DEA composite has no data.
- DEA's STAC API (`explorer.dea.ga.gov.au/stac`) currently 301-redirects to a tech-alert page —
  do not depend on it.
- Field evidence: farm-level blue medians near 540 raw (0.054 reflectance) on WA sandy
  wheatbelt soil are plausible (blue > red on iron-poor sand).

## Method

### 1. Grid and masks

- Boundaries are reprojected to EPSG:3577 (Australian Albers, metres).
- Grid: `--res-m` (default 10 m) snapped to the farm bbox plus padding.
- `field_idx` rasterises paddocks; `interior` is **each paddock** eroded by
  `headland_m + plot_radius_m`, so a sampling plot never touches a fence line, track, or dam
  margin by construction.
- Paddocks under `--min-area-ha` (default 5 ha) are excluded (feedlots and holding pens dominate
  small polygons in mixed grazing farms). The count of dropped paddocks is logged.

### 2. NDVI metrics

- STAC search: `sentinel-2-l2a`, bbox, `eo:cloud_cover < --max-cloud` (default 40). The
  `--start/--end` season is queried **per year** (May-Oct each year for the default WA season);
  a single multi-year range includes every winter in between. Multiple MGRS tiles on one date
  are collapsed to the tile with the largest bbox overlap.
- Per scene: B04/B08 bilinear, SCL nearest, reprojected onto the grid with explicit
  `src_nodata`/`dst_nodata`; SCL classes 0,1,3,8,9,10,11 are masked out, red and nir must be > 0.
- Per pixel over the stack: median, p10, p90, CV; pixels with fewer than `--min-obs` (default 5)
  observations are masked.
- Scenes are cached as `.npy` under `<out>/cache/ndvi/`; reruns only fetch missing scenes.
- **Match the NDVI years to the yield years.** A harvest in year Y reflects the May-Oct growing
  season Y. Using 2021-2025 NDVI against 2022-2026 yield leaves the two supports offset by a
  year; pass `--start 2022-05-01 --end 2026-10-31` (the default) so both cover 2022-2026.

### 3. Barest earth + BSI (+ gap fill)

- Read blue, green, red, nir_1, swir_2 from the covering tile, resample to the grid; auto-scale
  raw int16 by 1e-4 when the median raw value exceeds 5.
- `barest_blue` = blue reflectance; `bare_bsi = ((swir2 + red) − (nir + blue)) / ((swir2 + red) + (nir + blue))`.
- If `barest_blue` covers < 98% of the paddock interior (or no DEA tile is available), build the
  Sentinel-2 bare-soil blue composite (B02 per scene, bottom-quartile NDVI observations, min 3
  observations) and fill the gaps; DEA values are kept where present. Cached under
  `<out>/cache/blue/`.

### 4. Soil

- **AU**: `australia_soil.clip_field(..., source="dap")` for CLAY, SAND, CARBON (→ SOC),
  PHCALCIUMCHLORIDE, CEC at 0-5 cm and 5-15 cm; depth-weighted average
  `(5·slab0_5 + 5·slab5_15)/10` approximates the standard 0-10 cm sampling depth. Provenance
  (URL, DOI, license) is saved next to each clip.
- **Other countries**: `soilgrids_global.clip_bbox(band, "0-5cm", ...)` with `apply_scale` for
  clay, sand, soc, phh2o, cec. SoilGrids pH is H2O (pH(CaCl2) ≈ pH(H2O) − 0.5..1.0); interpret
  accordingly, or pass `--soil-source` explicitly.
- Country routing follows [../soil-routing.md](../soil-routing.md): boundary `country` property,
  `--country` override, else US per contract with a warning. Never fill across borders.

### 5. Yield (optional, two input modes)

**Single layer** (`--yield-file`, `--yield-column`): raster read/reprojected onto the grid, or a
vector point/polygon layer (polygon values use representative points; points on the same 10 m
cell are averaged, then nearest-neighbour filled up to 80 m). Units: median > 2500 is treated as
kg/ha and converted to t/ha; otherwise assumed t/ha.

**Multi-year Deere harvest directory** (`--yield-dir`): folder of per-paddock-year point
shapefiles with sidecar metadata JSON (join `FieldId` = boundary `field_id`; schema/cleaning
facts in [references/deere-harvest-archive.md](references/deere-harvest-archive.md)). Per
paddock:

- merge all files for a paddock-year (a paddock-year can hold two crops);
- keep points with `0 < VRYIELDMAS <= --yield-max-t-ha` (default 15 t/ha; removes header zeros
  and glitch spikes);
- aggregate valid points to 10 m cell means, restricted to the paddock interior;
- z-score cells within paddock-year-crop (`median`/`IQR`, clip ±3.5);
- average the season z-scores per pixel → **relative yield index** (mean ≈ 0, not t/ha);
- fill interior cell gaps up to `--yield-fill-m` (default 30 m) by nearest cell;
- the paddock uses the yield group only if finite yield covers at least `--yield-min-coverage`
  (default 0.8) of its interior; otherwise its yield feature stays NaN.

For a matched "effect of yield" comparison, rerun the same feature cache with
`--reuse-features --skip-yield` into a separate `--out`: it drops the yield group but keeps
NDVI/barest/soil identical (the farm-wide dispersion target still moves, because yield changes
it). Record the no-yield run's site count next to the yield run in reporting.

Raw t/ha medians by season/crop are kept in `provenance.json` (`yield.field_stats`) for
reporting. A paddock without yield re-normalises the NDVI/barest/soil group weights for that
paddock (see §6) — it never gets a neutral yield vote. NDVI p90 remains a *productivity proxy*,
not yield; do not present it as yield.

### 5b. Terrain from harvest Elevation (DEM) — absolute, farm-wide

When `--yield-dir` points at Deere harvest shapefiles, the `Elevation` column (metres) is reused as
a DEM:

- per paddock (`FieldId` = `field_id`): per-file 10 m cell median elevation → median across files
  (cross-season cell SD ~0.4 m; overlapping-season differences <1 m);
- interior gaps ≤ 50 m nearest-filled, then Gaussian smoothing σ = 10 m;
- `elev_abs` = smoothed **absolute** elevation (m); `slope_pct` = 100 × gradient magnitude;
- a paddock needs elevation on ≥80% of its interior from harvest files; otherwise (and for
  paddocks without harvest files) the gap is filled from **Copernicus GLO-30** (cop-dem-glo-30,
  all intersecting tiles mosaicked), offset-matched to the harvest datum by
  `median(harvest − CopDEM)` on overlap (+5.4 m on this farm). Here 21 paddocks are harvest and
  19 CopDEM-filled, so terrain covers 40/40 paddocks;
- `--no-yield-dem` disables terrain entirely; `--no-dem-fill` keeps only harvest-Elevation paddocks.

Validated on the Burrandong archive against Copernicus GLO-30 (30/90 m): raw 10 m cell medians
r = 0.9997, mean offset +5.4 m, 0.48 m SD. This is paddock-scale relief (~20–30 m), not
centimetre depressions; `slope_pct` is a smoothed 10 m gradient. `provenance.json` (`terrain`)
records sources, coverage, the alignment offset and per-paddock stats.

### 6. Feature design and weights

- Group weights (default): NDVI 0.35, barest 0.20, soil 0.25, yield 0.20.
  Within groups: NDVI (0.30 median, 0.30 p10, 0.25 p90, 0.15 CV); barest (0.65 blue, 0.35 BSI);
  soil equal across clay/sand/soc/ph/cec; yield 1.0.
- Each feature is robustly standardised **over the whole farm's interior pixels**
  (`z = (x − median) / IQR`), winsorised to ±3.5, NaN→0, then multiplied by `sqrt(weight)` so
  squared Euclidean distance equals weighted squared z-distance. Farm-wide standardisation (not
  per-paddock) preserves the relative size of each feature's within-paddock variation. Feature
  statistics use **finite values only**: a feature with gaps must not poison its own median/IQR
  (that once turned BSI's z-array into all zeros).
- Group weights are re-normalised **per paddock** over the groups actually available there
  (`paddock_design`): with the full stack (yield + terrain) NDVI 0.30 / barest 0.17 / soil 0.21 /
  yield 0.17 / terrain 0.15; without yield but with terrain 0.361 / 0.205 / 0.253 / 0.181;
  without either 0.441 / 0.25 / 0.309. Terrain carries `elev_abs` 0.65 and `slope_pct` 0.35 (absolute, not paddock-centred).
  The z arrays stay farm-wide; only the weights change, so variance stays on one scale. A
  paddock's used groups are recorded in `provenance.json` (`selection.paddock_design`,
  including `yield_used` and `terrain_used`).

### 6b. Hybrid farm-wide zone design (default)

`--design hybrid` gives every in-scope paddock `--min-per-paddock` anchors (default 1; multiple
anchors supported) and allocates the rest of the hard `--total-sites` budget across farm-wide zones
(all input pixels and sites are restricted to paddock interiors; interior erosion is `--headland-m`
default 36 m only; plot radius 20 m is not added):

- `--total-sites` (default 90) is a hard upper limit. Requested anchors = in-scope paddocks ×
  `--min-per-paddock`; remaining budget = total − requested anchors and is allocated across K zones
  by `--zone-allocation area|equal`, with an optional mandatory `--min-zone-sites` floor per stratum
  (default 0). The minimum feasible budget is anchors + strata × `--min-zone-sites`; infeasible
  budgets fail before placement with the required total and shortfall. The current Burrandong
  canonical run is 59 sites = 41 in-scope paddock anchors + 18 zone sites (3 per stratum at K=6
  no-soil; equal allocation).
- Anchors are placed in each paddock's dominant zone nearest that zone's centroid; they are
  reported separately from the zone-stratum sample (`zone_rows`: `zone_sites`, `anchor_sites`; use
  `zone_sites` for zone estimates). If a buffer/clearance fallback puts an anchor in another
  stratum, `zone_id` is the actual stratum, `dominant_zone_id` is the intended stratum, and
  `constraints_relaxed` records `dominant_zone`.
- Farm-wide zones: **masked k-means** on 40 m block means over the whole interior using NDVI,
  barest-earth, soil, elevation, slope and **`yield_farm`** when included; blocks with no observed
  feature of positive weight are rejected before clustering (pixels stay `-1`). K defaults to an
  inertia elbow over k=2..24 (`--farm-zones` overrides); the auto elbow picked K=8 here, but the
  seed/bootstrap stability audit selected **K=6** (seed median ARI 0.998 vs 0.919 at K=8), which is
  the current canonical run.
- Extra sites are allocated by area or equally across zones with the optional `--min-zone-sites`
  floor; within a zone the default site is the pixel nearest the zone centroid (± local
  heterogeneity penalty). `--site-placement random` and `spatial_balanced` are seeded alternatives
  and record `placement`, `candidate_pixels` and approximate inclusion probability. Spacing tries
  the requested `--site-separation-m` or half only; every site records `separation_used_m` and
  `constraints_relaxed` (`separation_half` if relaxed); already selected pixels are always excluded,
  even when `--site-separation-m 0`. Relaxing a requested `--site-buffer-m` is opt-in via
  `--allow-buffer-relax` (default off: an anchor with no buffer-cleared pixel is reported as
  unplaced rather than placed inside the buffer; when allowed it records `site_buffer`). Narrow or
  zero-interior paddocks excluded from the anchor budget are listed in
  `selection.budget.excluded_paddocks` and the report. Requested versus achieved anchors, stratum
  counts, total sites and any spatial shortfalls are recorded in `selection.budget`,
  `zone_rows[].shortfall_sites` and `report.md`; shortfalls are never silently treated as met.
- `sites.csv` records `zone_id` (1..K; actual stratum), `dominant_zone_id` for anchors, `role`
  (`anchor`/`zone`), `separation_used_m` and `constraints_relaxed`. `--design zones` drops anchors;
  `--design per_paddock` is the legacy per-paddock design.

### 6b-2. Validating SLGA layers against existing soil tests

Before trusting the soil strata, check any farm soil-test results against the SLGA rasters at the same
points (`soil_tests_vs_slga.csv`, `out/slga_vs_soil_tests.png` in the Burrandong run). Burrandong
2023 had 15 sites with only TOC; Development 2025 had 5 sites with pH/OC/Col P; one duplicate
coordinate (Burrandong Site 16 = Development OC) left 20 unique locations. Results: SLGA SOC vs
measured topsoil TOC r=0.62 (Burrandong), bias +0.81% measured above SLGA (depth 0-10 vs SLGA 0-30
and method differences); SLGA pH vs CaCl2 n=5, bias -0.27, r~0; no numeric measured clay/sand/CEC
or SLGA P, so those cannot be validated. Most points are headlands, so this is weak evidence:
treat SLGA pH with caution, SOC as useful but biased, and do not reweight soil layers on it.

### 6c. Trying different weightings (sensitivity sweeps)

Group weights are **priors, not fitted**. To explore them cheaply, reuse the cached feature stack
and write each variant to its own folder (one run ≈ 40–70 s; a full rebuild is only needed if the
feature definitions change):

```bash
cp out/features.npz out/features_meta.json var_w_equal/
python src/soil_sampling_sites.py select --boundaries boundaries.gpkg --out var_w_equal \
  --country AU --farm "Greater Burrandong" --min-area-ha 5 \
  --start 2022-05-01 --end 2026-10-31 --reuse-features \
  --weights '{"ndvi":0.2,"barest":0.2,"soil":0.2,"yield":0.2,"terrain":0.2}'
```

`--weights` takes **group** weights (keys ndvi, barest, soil, yield, terrain; yield also sets
`yield_farm` in zones). Internal feature weights are fixed in `FEATURE_GROUPS`. Hold K fixed with
`--farm-zones 8` when comparing weights, otherwise the inertia elbow may change K and confound the
comparison. Compare variants on: K and `selection.k_diagnostics`, per-layer variance explained,
separation of an independent outcome (here the within-paddock `yield` index), zone-label ARI and
% of sites within 100 m of the baseline, and min/max sites per zone. There is no single "better":
in the Burrandong sweep, equal weights were almost identical to the default (K=8, ARI 0.74, 83% of
sites within 100 m); yield-heavy (0.40) raised yield separation (η² 0.40 vs 0.25) but lowered
soil/NDVI/terrain variance explained; terrain-heavy lowered layer separation. Pick weights for the
intended use and validate with a pilot; do not tune to maximise yield separation if yield is also
a zone feature (circular).

### 7. Per-paddock stratification (count = 1..max_sites, legacy)

For **every paddock independently**:

1. Select its interior pixels and design rows.
2. Compute 40 m block means of the design features (`--strata-res-m`); clustering on block means
   instead of noisy 10 m pixels keeps strata coherent. **All dispersion numbers below are on
   these block means** so they are comparable.
3. Fit k-means (scikit-learn, n_init 5-10, seed 42) for k = 1..k_cap, where
   `k_cap = min(--max-sites, floor(interior_ha / --min-ha-per-site))` (default 5 and 2 ha). The
   area cap stops a 2 ha interior from receiving 5 sites.
4. Dispersion of a k-stratum solution = RMS distance from pixels (blocks) to their cluster
   centroid in weighted z units: `rms_k = sqrt(inertia_k / n_blocks)`.
5. **Dispersion rule (default, `--k-rule dispersion`).** The target is
   `--dispersion-target`; by default the farm median of each paddock's k=1 dispersion
   (`rms_1`, computed on the same block means). `k_dispersion` is the smallest k with
   `rms_k <= target`. Then the area floor applies:
   `k = max(k_dispersion, ceil(area_ha / --ha-per-site))`, capped at k_cap.
   `--ha-per-site` defaults to 30 ha (one site per 30 ha minimum; lower it to sample more).
6. **Legacy rule (`--k-rule silhouette`).** Highest-silhouette k with silhouette ≥ 0.18 and
   variance explained ≥ 0.45; else the smallest k within 0.03 of the best silhouette; else 1.
   Kept only for continuity: these are *relative* tests and can invert the count (a large
   two-phase paddock scores silhouette at k=2 while a small noisy one needs k=5 to clear the
   variance bar).
7. `k_selection_by_paddock.csv` records every k's inertia, variance explained, silhouette,
   `rms` and the chosen flag, so every count is auditable. `--n-sites N` forces a fixed count
   per paddock (still area-capped).

**Worked evidence (Greater Burrandong, 2026-12).** Under the legacy rule, Development (109 ha,
highest dispersion `rms_1` 0.77, k=2 already explained 57% of its variance with the best
silhouette) received 2 sites, while 9 Mile (21 ha, `rms_1` 0.39, below the farm median) needed
5 clusters to reach 45% variance and received 5 — the opposite of the ground reality. The
dispersion rule now gives Development 4 (k_dispersion 4, area floor 4) and 9 Mile 1
(k_dispersion 1, area floor 1); Gravel Pit (24 ha but `rms_1` 0.61) gets 4 because variability
lifts it above its area floor of 1.

### 8. Choosing the actual pixel in each stratum

For each stratum within the paddock (ordered by share):

- Candidates = interior pixels in that stratum.
- Score = squared distance to the stratum centroid in weighted feature space
  + 0.5 × local heterogeneity (mean over features of |z − 3×3 mean(z)|, median-normalised).
  The first term keeps the site representative; the second avoids a transition edge.
- Spacing: `min(--site-separation-m (default 250 m), 0.7 * sqrt(interior_ha * 10000 / k))`,
  floor 40 m. This spreads sites in large paddocks and stays feasible in small ones.
- If no pixel satisfies the spacing, it is halved, then ignored; the relaxation is recorded in
  `constraints_relaxed`. The interior mask already enforces `headland_m + plot_radius_m` from
  the fence.
- Site = argmin score. Plot polygon = buffer of `--plot-radius-m` (default 20 m) around the point.
- `dist_to_boundary_m` is recomputed from the site point to the paddock polygon and written to
  `sites.csv` as an independent check.

## Output schema

`sites.csv` columns: `site_id, farm, field, field_id, paddock_area_ha, interior_ha,
n_sites_in_paddock, site_in_paddock, stratum_share_pct, plot_radius_m, dist_to_boundary_m, score,
constraints_relaxed, lon, lat` plus one column per feature (`ndvi_median`, `ndvi_p10`, `ndvi_p90`,
`ndvi_cv`, `barest_blue`, `bare_bsi`, `clay`, `sand`, `soc`, `ph`, `cec`, and `yield` when
supplied). `stratum_share_pct` is the share of that paddock's interior in the site's stratum.
`zone_id` is 1..K for every site (the actual strata label; anchors included); `dominant_zone_id` records the anchor's intended dominant stratum, and `role` is `anchor` or `zone`.
`elev_abs` and `slope_pct` are absolute and complete (CopDEM fill where harvest data is absent).
When `--yield-dir` is used the `yield` column is the multi-year within-paddock relative index
(z units) and `yield_farm` is the farm-relative index used in zones; when `--yield-file` is used
it is physical t/ha.

`paddock_summary.csv` columns: `field, field_id, area_ha, interior_ha, n_sites, rms1,
rms_chosen, k_dispersion, k_area, variance_explained, silhouette, min_site_boundary_dist_m`.

`k_selection_by_paddock.csv` columns: `field, field_id, k, inertia, variance_explained,
silhouette, rms, chosen`.

`features/*.tif` are float32 GeoTIFFs in EPSG:3577 at the grid resolution; NaN is nodata.
`provenance.json` holds scene ids, soil URLs/DOIs, tile id, gap-fill stats, weights, k rows, and
parameters.

## Sanity checks after a run

1. Every site point is inside its paddock polygon and every plot buffer is inside (interior mask).
2. `sites.csv` group counts per `field_id` equal `n_sites_in_paddock` and `paddock_summary.n_sites`.
3. `min_site_boundary_dist_m` ≥ `headland_m + plot_radius_m` (allowing 1 m rounding).
4. Feature values at sites are plausible (NDVI −0.2..0.95; clay+sand ~100%; pH 3-9; reflectance
   0-1; growing-season median NDVI on a cropped WA paddock typically 0.2-0.5).
5. `map_sites.png` panels are not blank and the "sites per paddock" legend spans 1-5.
6. `provenance.json` scene count > 0, soil URLs/DOIs present, gap-fill coverage recorded.
7. With `--yield-dir`: sites in yield paddocks have finite `yield`; yield-less paddocks show
   `yield_used: false` in `provenance.json`; `yield.field_stats` carries the raw season medians.
8. With harvest elevation: `terrain.paddocks_with_terrain` is 40/40 with CopDEM fill (21 harvest,
   19 filled); `terrain.copernicus_fill.offset_m_applied` is ~+5.4 m; every site has finite
   `elev_abs`/`slope_pct`. Spot-check one paddock's DEM against Copernicus GLO-30 (r > 0.99).
9. Zone/hybrid runs: `selection.mode=zones|hybrid`, achieved total sites ≤ `--total-sites`, requested
   versus achieved anchors/zone sites and any spatial shortfalls are in `selection.budget` and
   `zone_rows`, `sites.csv` has `zone_id` (actual stratum), `selection.k_diagnostics` shows the K
   sweep, and terrain/yield features plus weights are listed in `selection.zone_features` /
   `zone_weights`. Do not assume every zone has a site unless `--min-zone-sites` requires it and the
   placement met it.

## Gotchas learned in development

- **DEA STAC is gone for now** (`explorer.dea.ga.gov.au/stac` → tech-alert page). Resolve the
  barest-earth tile from the S3 tile index (`bare-earth/summary/s2_barest_earth/<TILE>/…`), and
  cache the index; enumerating 544 tile extents from YAML takes a few minutes once.
- **Tile extents come from YAML `transform` × `shape`**; the y-extent must use the pixel height
  (`|transform[4]|`), not the origin northing.
- **A covering tile can still have nodata inside it** — check coverage, not just the extent.
- **SLGA `clip_field(source="dap")`** returns physical units (no scale); CEC is uint16 with
  nodata 65535; clip outputs EPSG:4326 and is reprojected to the 3577 grid.
- **`rasterio.warp.reproject` zero-fills destinations by default** — always pass `src_nodata`
  and `dst_nodata` (the helper here uses −9999 internally and converts to NaN).
- **SCL is 20 m, B04/B08 are 10 m** — reproject all three onto the target grid before computing
  NDVI so band grids line up.
- **A multi-year `datetime=a/b` STAC range is continuous** — it includes every winter between
  a and b. Query the growing season per year (the helper `_season_windows` does this); the
  symptom of getting it wrong is summer fallow scenes (NDVI ~0.1) dragging medians down.
- **Yield monitor points are not a grid** — aggregate to cells and fill gaps explicitly; keep
  the fill distance visible in provenance.
- **Relative variance/silhouette targets invert the count** — variance explained and silhouette
  are measured against the paddock's own total, so a large two-phase paddock can look "solved"
  at k=2 while a small noisy paddock is pushed to k=5 to reach 45%. Use the absolute dispersion
  target (default) and treat silhouette as diagnostic only. The self-test pins both rules.
- **Dispersion must be measured on the same support as the clustering** — pixel-level RMS and
  40 m block-mean RMS differ by ~20%; mixing them makes the target and `rms_k` inconsistent.
  Pass 1 of the run computes `rms_1` on block means, the same Xb used for k-means.
- **Duplicate paddock names are real** — the Burrandong boundary file has two `Triangle`, two
  `Ram`, two `Lost`. Join harvest files and DEM by `FieldId`/`field_id`, never by name.
- **Barest-earth is a 2017-2020 snapshot**: paddocks that were plantation (or otherwise non-cropped) when the
  DEA composite was built show non-soil reflectance. `--barest-replace-fields "A,B"` substitutes the
  recent Sentinel-2 bare-soil blue composite (level-matched) and drops BSI there; `--barest-mask-fields "C"`
  sets both barest layers missing in named paddocks with no substitute when even the recent composite
  still shows canopy (e.g. tree plantation). Masked k-means and `paddock_design` re-normalise over the
  remaining features (Lost Trees therefore uses NDVI/soil/terrain only).
- **Zones include farm-relative yield where present** — `yield_farm` (22/41 paddocks; current canonical coverage recorded in provenance)
  enters masked k-means; blocks without yield use the other features with weights re-normalised, no
  imputation. The within-paddock `yield` index still weights site scoring only. Do not use raw yield
  in zones or compare yield levels across paddocks from it.
- **Harvest elevation is GPS height, not a survey** — per-file offsets can reach ~20 m when a
  file covers a different paddock with the same name; overlapping-season diffs are <1 m. Mosaic
  by `field_id`; CopDEM fill is offset-matched before use. Terrain is absolute farm-wide by
  default (see §5b).
- **Yield is a Python keyword** — in analysis scripts read the column as `sites["yield"]`, never
  `sites.yield` (SyntaxError).
- **Join Deere harvest files on `FieldId`, never paddock name** (the boundary file has duplicate
  paddock names: two Triangle, two Ram, two Lost). A paddock-year may hold two crops; normalise
  within paddock-year-crop. Yield covers a subset of paddocks — re-weight per paddock, don't
  zero-fill.
- **Align NDVI years to yield years** — harvest year Y pairs with the May-Oct growing season Y;
  an offset window (e.g. 2021-2025 NDVI vs 2022-2026 yield) conflates a year of conditions with
  the yield effect.
- **Raw t/ha is not a within-farm covariate** — canola and barley differ ~2× and seasons differ;
  use the per-paddock-year-crop z index and keep raw t/ha for reporting.
- **Do not delete the cache dir mid-run**: NDVI `.npy` files and the barest-earth tile index are
  the resumable state.

## Runtime

Typical WA wheatbelt farm (~2,000 ha, 40 paddocks) at 10 m:
- 99 May-Oct Sentinel-2 dates × 3 bands: ~3-5 min on first run (network-bound), cached after.
- Barest-earth tile index (first run only): ~2-3 min for 544 tile headers.
- S2 bare-soil blue gap fill: ~2-4 min (99 B02 reads + per-pixel bottom-quartile composite).
- SLGA clips: ~10 s per property/depth (10 clips).
- Yield directory (78 shapefiles, 2.75 M points): ~30 s (read, clean, 10 m cell means, multi-year index).
- Harvest DEM (same files, Elevation): ~30 s extra (read, 10 m medians, smoothing, `elev_abs`, `slope_pct`); CopDEM
  fill adds ~10 s when needed.
- Per-paddock k-means + site pick: ~1-2 min for 40 paddocks.
- Maps + report: seconds.

## Files

- `src/soil_sampling_sites.py` — the CLI/module (fetch, design, per-paddock selection, outputs, selftest).
- `examples/README.md` — example invocation and expected artifacts.
- Validation — run `selftest` and the destination repo tests (for `agent-skills`: `python tests/test_skills.py` and `pytest -q tests/test_soil_sampling.py`).


## Greater Burrandong current decision (2027-01-02)

The five SLGA soil attributes are excluded from the zonal model (`--weights '{"soil":0}'`) because the SLGA ~90 m 5th-95th prediction intervals are much larger than the between-stratum differences; the no-soil K=6 run is the current canonical `run_burrandong/out/`. SLGA remains a post-hoc/pilot covariate, not a zone driver. Re-enable it with a non-zero soil weight only for a deliberate sensitivity comparison.


## Site buffer

`--site-buffer-m 20` (Greater Burrandong current setting) constrains site centres to headland + plot radius = 56 m from the paddock boundary while keeping the stratum-definition interior at 36 m. This is a site-placement constraint only, not a change to zone features/areas.


## Current build (59 sites)

Canonical Greater Burrandong run: `--total-sites 59 --farm-zones 6 --weights '{"soil":0}' --zone-allocation equal --site-buffer-m 20 --prefer-yield-paddocks`, giving 41 in-scope paddock anchors + 3 zone sites per stratum (18 zone sites), 41 paddocks, 56 m centre clearance. `--zone-allocation equal` splits the extra-site budget as evenly as possible across strata; pass `--min-zone-sites 3` if that per-stratum minimum is mandatory. Prior runs and historical 58-site settings are superseded; do not copy the old total without recomputing the budget.


## Yield-paddock preference

`--prefer-yield-paddocks` (current canonical) prefers zone-site locations in paddocks with harvest-yield data, without changing strata or anchors. All 18 zone sites in the current run are in 10 yield-bearing paddocks; each zone site records `placement_preference` (`yield_paddock` or `fallback`).


## Current boundary refresh (2027-01-02)

Active boundaries refreshed from John Deere Operations Centre for the 47 fields labelled Burrandong (30), Murroomba (11), Crookys (6); 42 additional active fields 20–30 km north/east of these farm extents were excluded (see `run_burrandong/boundaries_refresh_20270102.md`). The refreshed model run is `out_deere_20270102/` (promoted to `out/`); prior run preserved at `out_pre_deere/`.


## Snakes boundary addition (2027-01-02)

User confirmed Snakes (66.8 ha, 2026 seeding canola) belongs to Crookys. Added to `boundaries.gpkg` (now 48 fields: Burrandong 30, Murroomba 11, Crookys 7), rerun canonical 59 sites = 41 anchors + 18 zone sites (3 per stratum), min clearance 56.4 m; prior run at `out_pre_snakes/`.


## Snakes yield added (2027-01-02)

Pulled Snakes 2026 harvest operation (Deere op `af63a97f-cbec-4e8a-b5cd-3a71fbb78ac5`) via deere-agent, extracted to `yield/extracted/2026/Crookys/`, updated catalog/manifest, reran canonical model. Snakes yield coverage 91.6%, one 2026 canola season, `yield_farm=0.64` at anchor S59; yield paddocks 22/41. Prior run `out_pre_snakes_yield/`.
