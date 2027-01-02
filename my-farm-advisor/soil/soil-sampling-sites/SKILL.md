---
name: soil-sampling-sites
description: "Select soil sampling sites: zones and absolute layers."
license: MIT
metadata:
  author: Boreal Bytes
  version: "1.34.0"
  category: geospatial
  tags: [soil-sampling, ndvi, barest-earth, yield, stratification, australia, slga]
---

# Soil Sampling Site Selection

_Pick defensible soil-test sites from satellite, soil, yield and harvest-DEM evidence._

Default design is a **hybrid farm-wide covariate-strata screen** (`--design hybrid`): `--min-per-paddock` purposive anchors per in-scope paddock (default one; multiple supported) in the paddock's dominant farm-wide class plus zone-allocated extra sites. `--total-sites` is a hard upper limit; the minimum feasible budget is `in-scope paddocks × min-per-paddock + strata × min-zone-sites`. Anchors and zone extras are budgeted separately, so final counts including anchors are not necessarily proportional to class area. Centroid-nearest locations are not probability samples; assigning anchors a class label does not make them unbiased class replicates. Call these labels covariate strata unless contiguous, actionable management units and soil-property contrasts have been validated. K defaults to a max-distance-to-chord inertia heuristic over k=2..24; it is a project rule, not evidence that the data contain natural classes. When a seed/bootstrap stability audit shows a lower K is materially more reproducible, prefer that lower stable K and document the choice (the current Greater Burrandong canonical run is `--farm-zones 6 --weights '{"soil":0}' --total-sites 59 --zone-allocation equal --site-buffer-m 20 --prefer-yield-paddocks` (41 paddocks incl. Snakes on Crookys with 2026 harvest added; 41 anchors + 18 zone sites = 3 per stratum; 22/41 paddocks have yield); K=8 came from the auto elbow but K=6 had seed median ARI 0.998 vs 0.919). `--design zones` drops anchors; legacy `--design per_paddock` uses one site per local stratum. None of these designs alone supports unbiased means, confidence intervals, or soil-property maps.

## Start here

- For a new property, start with [references/next-farm-runbook.md](references/next-farm-runbook.md): boundary pull/filter/audit, harvest history check, generic model command, packaged zone-guide scripts (`scripts/zone_report.py`, `scripts/make_zone_page.py`) and the K-stability audit (`scripts/audit_k_stability.py`, `scripts/audit_slga_uncertainty.py`).
- When copying this skill into another skills checkout (for example `agent-skills`), follow the packaging checklist at the end of [references/next-farm-runbook.md](references/next-farm-runbook.md): copy the whole skill, rewrite relative links, register it in `AGENTS.md` and `README.md`, add its runtime dependencies to the destination requirements file (for `agent-skills`: `pandas`, `geopandas`, `scikit-learn`, `matplotlib` plus `rasterio`/`scipy`/`requests` in `requirements-skills.txt`), then run both the skill/link tests and the destination workflow test. **Integrate, do not duplicate, the Australian SLGA provider when the destination has the Australian soil-data workflow:** `_repo_soil_provider()` uses `farm_workflows.soil` (`clip_bbox`, `PRODUCTS`, `source`); bundle only the SoilGrids fallback (`providers/soilgrids-global/src/soilgrids_global.py`) or an `australia-soil` fallback where no destination workflow exists. A metadata/link pass alone does not validate the workflow.
- Read [GUIDE.md](GUIDE.md) for the method, data sources, and output schema. GUIDE's opening
  paragraph and §6 first weight bullet still quote the legacy per-paddock defaults; GUIDE §1 grid/masks
  and §8 still say the interior is eroded by headland + plot radius, but the current rule is
  `--headland-m` only plus a separate `--site-buffer-m` site-centre clearance (56 m in the
  current run). This SKILL and [references/weights-and-sensitivity.md](references/weights-and-sensitivity.md) are current.
- Read [AGENTS.md](AGENTS.md) for local edit rules.
- When the user supplies existing soil-test CSVs or asks whether SLGA matches measured soil,
  follow [references/soil-test-validation.md](references/soil-test-validation.md): inspect
  populated analytes, dedupe by coordinates, test interior/zone/spacing before snapping sites,
  and report the SLGA bias/MAE with depth-method caveats rather than reweighting from tiny n.
- Before reviewing whether the sites can support **zone means or a soil map**, load the
  `precision-agriculture` skill (Bryce, *PA in Practice III*, GRDC 2024) and follow
  [references/design-review-gate.md](references/design-review-gate.md).
- When the user asks what the zones represent or why sites are placed there, build the per-zone
  profiles and illustrated guide: [references/zone-explanation-guide.md](references/zone-explanation-guide.md).
  Use the packaged `scripts/zone_report.py` and `scripts/make_zone_page.py` with
  `--run-dir/--out-dir/--boundaries` rather than copying Burrandong-path scripts; they derive
  K, features, weights and site counts from `provenance.json`. Heatmap convention for this user: **red = low, blue = high**
  (`RdYlBu`, not `RdYlBu_r`); update the prose to match.
- When auditing whether the strata differ in soil properties relative to model error, or fetching
  SLGA 5th/95th percentile layers, follow [references/slga-prediction-intervals.md](references/slga-prediction-intervals.md):
  fetch the `_05_`/`_95_` DAP components, depth-weight to 0-10 cm, and compare zone-mean range with
  the median interval half-width before treating modelled soil differences as real.
- When refreshing the model boundary file from John Deere Operations Centre active boundaries,
  follow [references/deere-active-boundaries.md](references/deere-active-boundaries.md): direct farm filtering is available in the updated Deere client/agent (`deere-agent farms`, `deere-agent fields --farm NAME`/`--farm-id`; fields include `farms`, `farm_id`, `farm_name`, using Fields API `embed=farms`; standalone Farms API may 403), pull the active-boundary GeoJSON from the deere-agent socket, keep boundaries whose `field_id` belongs to the farm field list, cross-check old farm labels and audit excluded active fields spatially (an organization can contain other distant farms), write a clean single-layer GPKG, and rerun
  the full model because boundary geometry changes alter masks and cached features. After adding
  a newly onboarded field, check Operations Centre for its harvest operations too: a boundary
  does not pull its yield history, and a missing harvest archive leaves that paddock blank in the
  yield layers until the operation is exported into `yield/extracted` (see the harvest-archive
  reference).
- Read the soil routing table at [../soil-routing.md](../soil-routing.md) and the provider guides
  ([../australia-soil/GUIDE.md](../australia-soil/GUIDE.md), [../soilgrids-global/GUIDE.md](../soilgrids-global/GUIDE.md))
  when the working location is outside Australia.

## Review before calling a design complete

For every zone/site plan, state the target first: covariate coverage, a farm/paddock mean, mean by stratum, operational management units, or a spatial soil map. These require different estimators and site layouts. When asked whether a proposed count is cost-effective, do not infer adequacy from density or sample count alone: separate exploratory validation, paddock coverage, stratum estimation, and variable-rate prescription objectives; compare lab + field travel costs against required analytes/depths, replication, precision, and operational resolution. A hybrid total of 41 purposive paddock anchors plus zone extras (18 in the current 59-site run) is not a set of independent stratum replicates. Before delivering, audit the actual output and code path—not only the method description—in this order:

1. Verify native support, units, depth, time window, uncertainty and provenance for each layer; resampling a coarse model to 10 m does not make it 10 m evidence.
2. Trace missingness end-to-end from source to feature raster, block matrix and zone assignment. Check that permitted fills are distinguished from measured cells and residual gaps remain missing; never infer correct masking from metadata alone.
3. Reconcile zone areas, extra-site targets, anchors and final sample counts. If anchors are added after area allocation, do not call final counts area-proportional or include anchors in class means without a defensible estimator.
4. Quantify class contiguity/fragmentation, effective native resolution, composite-plot zone overlap, tail coverage, and the sample support within every class. A raster label is not automatically a management unit.
5. Distinguish purposive centroid/typical-point selection from probability sampling. Do not report unbiased means/SEs from purposive sites. For design-based estimates, use a random or spatially balanced design with known inclusion probabilities and appropriate weights.
6. Test K with stability/resampling and alternatives; an elbow is a documented heuristic, and custom masked inertia/variance explained is not standard K-means variance explained. Hold K fixed in weight comparisons and compare class labels and site locations separately.
7. Reconcile claims against PA in Practice III and the relevant topical references. Label project choices, calculated diagnostics, assumptions, and limitations; do not claim a soil map without independent validation.

For this workflow, follow [references/design-review-gate.md](references/design-review-gate.md). Verify that the `yield_farm` path preserves NaN beyond the permitted fill: `_fill_yield_gaps()` leaves residual gaps missing and records `remaining_missing_cells`; inspect the raster and per-paddock stats rather than trusting the mask, and keep a gap-beyond-radius regression test.

## When to use this workflow

- You have paddock boundaries and need a sampling plan: how many sites per paddock, and where.
- You want sampling sites justified by NDVI, barest-earth blue reflectance, soil grids, and
  (if available) yield, repeated identically across paddocks.
- You want a repeatable stratification map plus provenance for an agronomist or auditor.


## Required decisions for a new property (record in provenance/report)

Before running, an agent must explicitly decide and record each of these; none is universal:

1. **Objective / estimand** — covariate-span screen, zone-mean sampling, operational management units, or soil map. The default hybrid design is not automatically any of these; state it before choosing budgets or calling results zone means.
2. **Farm-to-field scope** — use the Deere farm-filtered field listing (`deere-agent farms`, `fields --farm NAME`/`--farm-id`; Fields API `embed=farms`), verify field IDs, audit any excluded active field spatially, and check newly added fields for harvest operations before/after boundary refresh.
3. **Boundary source and mask** — current Operations Centre boundaries, single-layer GPKG, previous backup; `--headland-m` (36 m default) and whether a site-centre buffer applies (`--site-buffer-m`, e.g. 20 m for a 20 m plot => 56 m clearance). The headland is the stratum-definition mask; the site buffer is placement-only.
4. **Sites and allocation** — `--total-sites` is a hard upper limit; set `--min-per-paddock` (multiple anchors per in-scope paddock are supported), `--zone-allocation area|equal`, and `--min-zone-sites` for an explicit mandatory minimum additional sites per stratum (default 0; never assume Burrandong’s 3). The minimum required budget is `in-scope paddocks × min-per-paddock + strata × min-zone-sites`; infeasible budgets fail before placement with the required total and shortfall. Update the total when paddock count changes; do not silently short a requested allocation.
5. **Exchangeability / stratum count** — `--farm-zones K` and K-selection evidence (elbow vs `audit_k_stability.py` seed/bootstrap ARI); prefer the lower stable K when reproducibility materially improves. K remains a project choice.
6. **Feature set and weights** — `--weights` group values and feature-level implications; SLGA soil include/exclude after `audit_slga_uncertainty.py` (exclude via `--weights '{"soil":0}'` when prediction intervals swamp stratum differences); property-specific barest `--barest-replace-fields` / `--barest-mask-fields` only after inspection; NDVI tree/pasture caveats and yield coverage/overlap.
7. **Yield inclusion and preference** — harvest archive/seasons, single-season paddock flags, whether `--prefer-yield-paddocks` is used, and how missing yield is handled (masked k-means, never zero-filled). Check every stratum still reaches target and report per-stratum yield coverage.
8. **Site placement and field protocol** — `--site-placement centroid|random|spatial_balanced`, `--site-separation-m`, plot radius/composite core count/depth/lab protocol; centroid sites are purposive, not probability replicates.
9. **Output checks** — selftest and validator, site total = paddocks + zone budget, all paddocks represented, clearance = headland + site buffer, per-stratum counts, yield coverage, zone guide regenerated from current K/features/weights, and caveats stated in the report.

## Quick start

```bash
python src/soil_sampling_sites.py selftest          # offline algorithm check (no network)

python src/soil_sampling_sites.py select \
  --boundaries farm_paddocks.gpkg \
  --out "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/soil-sampling-sites/burrandong" \
  --country AU --farm "Burrandong" \
  --start 2022-05-01 --end 2026-10-31
```

Set `--start/--end` to the same seasons as your yield years: harvest year Y pairs with the May-Oct growing season Y. For a matched "effect of yield" comparison, rerun with `--reuse-features --skip-yield` into another `--out` (see GUIDE §5).

Outputs stay outside Git (the `--out` directory); nothing is written into the skill tree.

Dependencies: `pip install numpy pandas geopandas shapely rasterio pyproj scikit-learn matplotlib pystac-client planetary-computer requests` (a scratch venv can be pruned between sessions; recreate from this list).

## Inputs

| Input | Required | Notes |
|---|---|---|
| Field boundaries | yes | GeoJSON/GPKG/shapefile polygon layer, any CRS. `field` (or `--name-column`) names paddocks; `field_id` disambiguates duplicate names; `country` drives soil routing. |
| Yield | no | `--yield-dir` = folder of per-paddock-year Deere harvest shapefiles + metadata JSON (join `FieldId` = `field_id`; cleaned, 10 m cell means, per paddock-year-crop z averaged into a multi-year relative yield index). Or `--yield-file`/`--yield-column` for one raster/vector layer (kg/ha auto-converts to t/ha). Use `--skip-yield` (with `--reuse-features`) to produce a matched no-yield baseline from the same feature stack. Schema, cleaning thresholds and normalisation: [references/deere-harvest-archive.md](references/deere-harvest-archive.md). Above the chat attachment limit, ask for a 10 m GeoTIFF, a slim zipped CSV/GPKG, a download URL, or a workspace path; poll the file size and `unzip -t` before parsing. |
| Barest-earth exclusion | no | `--barest-replace-fields "A,B"` replaces DEA barest blue (drops BSI) in named paddocks with the recent Sentinel-2 bottom-quartile-NDVI blue composite, level-matched to DEA. `--barest-mask-fields "C"` sets both barest layers missing in named paddocks (no substitute) — use when even the recent composite still shows non-soil canopy (e.g. tree plantation); masked k-means and per-paddock design re-normalise over remaining features. Recorded in `provenance.json` -> `barest.replaced_fields` / `barest.masked_fields`. |
| Weights | no | `--weights '{"ndvi":0.3,"barest":0.17,"soil":0.21,"yield":0.17,"terrain":0.15}'` overrides group weights (defaults: NDVI 0.30 / barest 0.17 / soil 0.21 / yield 0.17 / terrain 0.15). Setting a group to 0 removes it from zone/design features. For Greater Burrandong the soil group is set to 0 (`--weights '{"soil":0}'`) because SLGA ~90 m prediction intervals are much wider than between-stratum soil differences (see precision_agriculture_review/remediation_addendum_2027-01-02.md); use the no-soil K=6 run as the current zonal model and treat SLGA as a post-hoc / pilot covariate. |
| Terrain (DEM) | no | Derived automatically from the `Elevation` column (metres) of the harvest shapefiles when `--yield-dir` is given: 10 m cell medians per file, median across files, light Gaussian smoothing; **`elev_abs` is absolute (m) farm-wide** — paddocks without harvest elevation are filled from Copernicus GLO-30, offset-matched (+5.4 m) — plus `slope_pct` (%). Disable with `--no-yield-dem`; disable only the fill with `--no-dem-fill`. Method/validation: [references/harvest-elevation-dem.md](references/harvest-elevation-dem.md). |
| Design / budget | no | **Default `--design hybrid`**: `--total-sites` is a hard upper limit (default 90; current Burrandong canonical 59 = 41 anchors + 18 equal zone sites = 3 per stratum). Requested anchors = in-scope paddocks × `--min-per-paddock` (default 1; multiple supported); remaining budget = total − requested anchors, allocated across farm-wide zones by area or evenly with `--zone-allocation equal`, with an optional mandatory `--min-zone-sites` floor per stratum (default 0). Minimum feasible budget = anchors + strata × `--min-zone-sites`; infeasible budgets fail before placement with the required total and shortfall. Zone count `--farm-zones` defaults to automatic: inertia elbow over k=2..24 (the auto elbow picked K=8 here; the current canonical run uses `--farm-zones 6` after a stability audit showed K=6 is much more reproducible), or set it to override. `--design zones` drops the anchors; legacy `--design per_paddock` uses `--max-sites` (5), `--ha-per-site` (30), `--dispersion-target`, `--n-sites`, `--min-ha-per-site`, `--k-rule silhouette`. `--headland-m` defaults to 36 m; interior erosion = headland only. `--site-buffer-m` adds a separate site-centre clearance on top of the headland (e.g. 20 m when the 20 m plot must stay out of the headland => 56 m centre clearance), leaving the stratum definition unchanged. `--site-placement` defaults to `centroid` (purposive typical pixel; explanatory), or `random` / `spatial_balanced` (seeded probability-style / Halton-balanced zone-extra placement with spacing; records approximate inclusion probability). |

## Outputs

| File | What it is |
|---|---|
| `sites.geojson`, `sites.csv` | Every selected site: paddock, `n_sites_in_paddock`, `site_in_paddock`, stratum share, `zone_id` (1..K for every site, anchors included), `role` (`anchor`/`zone`), `dominant_zone_id`, `placement_preference` (`yield_paddock`/`fallback`), `separation_used_m`, `constraints_relaxed`, boundary clearance, per-feature values. |
| `site_plots.geojson` | `plot_radius_m` circular sampling plots around each site. |
| `paddock_summary.csv` | One row per paddock: area, interior area, **n_sites**, closest site to boundary; legacy per-paddock runs also fill dispersion before/after, `k_dispersion`, `k_area`, variance explained, silhouette. |
| `k_selection_by_paddock.csv` | Full k diagnostics per paddock (legacy `--design per_paddock` runs; absent in hybrid). |
| `map_sites.png` | Feature maps + "sites per paddock" choropleth with the sites. |
| `map_zones.png` | Farm-wide zones (Z1..ZK) with every site + sites-per-zone bar chart (zones/hybrid designs). |
| `features/zones.tif` | 10 m zone-id raster for the farm-wide zones (same designs). |
| `features/*.tif` | 10 m feature grids (NDVI metrics, barest blue, BSI, soil, yield — relative yield index when `--yield-dir`; `elev_abs`, `slope_pct` when harvest Elevation is present). |
| `report.md` | Per-paddock table, sites table, data sources, caveats, sampling protocol. |
| `provenance.json` | Sources, scene ids, soil URLs/DOIs, parameters, weights, k rows. |
| `features.npz` | Feature cache for `--reuse-features` reruns. |

## Method in one paragraph

A 10 m grid in EPSG:3577 is built over the boundaries; each paddock is eroded by
`headland_m` (default 36 m, the production headland width only; `plot_radius_m` 20 m is plot size and is not added) to an interior. Per-pixel NDVI median, p10, p90 and CV come from a
cloud-masked (SCL) Sentinel-2 L2A growing-season series queried **per year** (May-Oct).
Barest-earth blue (DEA Sentinel-2 Barest Earth) plus a Bare Soil Index carry the bare-soil
colour signal; DEA coverage gaps are filled from a Sentinel-2 bottom-quartile-NDVI blue
composite. Soil comes from SLGA/ASF (AU) or SoilGrids (elsewhere), depth-weighted to 0-10 cm;
optional yield is either a Deere harvest directory (cleaned 0<yield≤15 t/ha, 10 m cell means,
per paddock-year-crop z averaged across seasons → relative yield index) or one raster/vector layer
resampled to the grid. When the harvest shapefiles carry `Elevation`, those GPS heights are also
mosaicked into a farm-wide absolute 10 m DEM (paddocks without harvest elevation filled from
Copernicus GLO-30, offset-matched) and used as `elev_abs` (m) and `slope_pct`. Features are robustly standardised (median/IQR over finite values,
clipped ±3.5) and weighted. **Default (`--design hybrid`)**: masked k-means on 40 m block means of the
groups defines K farm-wide zones — NDVI, barest, soil, elevation, slope plus farm-relative
`yield_farm`; blocks without yield use the other features with weights re-normalised, no
imputation. Each paddock's anchor is placed in its dominant zone (largest area share, nearest
that zone's centroid); the remaining sites are allocated across zones by area (optional mandatory `--min-zone-sites` floor, default 0),
each site the pixel nearest its zone centroid with spacing constraints (see Selection rules).
`--design zones` drops the anchors. **Legacy (`--design per_paddock`)**: for each paddock independently, cluster 40 m block
means with k-means for k = 1..`k_cap`; dispersion is the RMS distance to the cluster centroid in
weighted z units; k is the smallest value that brings within-stratum dispersion down to the
dispersion target (default: the farm-median paddock's total dispersion), then floored by area:
`k = max(k_dispersion, ceil(area_ha / --ha-per-site))`, capped at `--max-sites`; one site per
stratum is the pixel closest to the stratum centroid, penalised for local heterogeneity, with
adaptive spacing and at least `headland_m` from the fence.

## Selection rules worth knowing

- **Legacy per-paddock design: count is per paddock and variability-led.** k rises while within-stratum dispersion is above
  the target, then an area floor guarantees at least one site per `--ha-per-site` (default 30 ha).
  `n_sites` differs paddock by paddock; `paddock_summary.csv` records dispersion before/after,
  `k_dispersion`, `k_area`, variance explained and silhouette.
- **Why not variance-explained/silhouette?** Those are relative tests: a large two-phase paddock
  can score a high silhouette at k=2 while a small noisy paddock needs k=5 to reach a 45%
  variance bar — inverting the count. The dispersion rule compares absolute variability on the
  same scale and the legacy rule is only for continuity (`--k-rule silhouette`).
- **Hybrid farm-wide zone design is the default.** `--design hybrid` gives `--min-per-paddock` anchors per in-scope paddock (default 1; multiple supported) placed in the paddock's **dominant zone** (largest
  area share, pixel nearest that zone's centroid); anchors get `zone_id` but are reported separately from the area-allocated zone-stratum sample (`zone_rows`: `zone_sites` vs `anchor_sites`).
  It allocates the remaining budget (`--total-sites` minus requested anchors, never exceeding `--total-sites`) across K farm-wide
  absolute zones (40 m block means of NDVI, barest, soil, elevation, slope, **farm-relative
  yield**), proportional to zone area or evenly per `--zone-allocation`, with optional mandatory `--min-zone-sites` per stratum (default 0). Every in-scope paddock is allocated an anchor by default; placement shortfalls are reported as requested vs achieved, not silently filled;
  anchors are assigned to their zone (`zone_id`, `role=anchor`) but reported separately from the area-allocated zone-stratum sample (`zone_sites` vs `anchor_sites`).
  Anchor spacing is enforced against all existing sites, including across paddock fences —
  without that, neighbouring anchors can land ~95 m apart. `--design zones` drops the anchors
  (no per-paddock minimum). K is set with `--farm-zones`; the automatic inertia elbow over k=2..24 picked K=8 here
  (52% custom weighted variance explained; table in `selection.k_diagnostics`), but the
  stability audit selected **K=6** (seed median ARI 0.998 vs 0.919 at K=8), which is the
  current canonical run. Prefer the lower stable K when reproducibility improves materially; K
  remains a project decision, not a budget formula. `yield_farm` is
  the farm crop-season standardised yield (retains between-paddock level and within-paddock
  pattern); blocks without yield use the other features with weights re-normalised — masked
  k-means, no imputation (yield-bearing paddocks here: 22/41). Every site is inside the `headland_m` interior; `--site-buffer-m 20` (current canonical) additionally keeps centres ≥ headland + plot = 56 m from the boundary. Without a site buffer, 36 m is only a hard minimum with no edge penalty, so centroid-near sites naturally cluster just inside it (min 39.7 m, 20/90 within 56 m in the 36 m-only run) — a feature of the rules, not a bug. With a site buffer, if a small paddock has no cleared pixel in its dominant stratum, the anchor may use a cleared pixel in another stratum (records `constraints_relaxed: dominant_zone`) while still meeting the buffer. If no buffer-cleared pixel exists anywhere in the paddock, the anchor is left unplaced and reported; relaxing the buffer requires `--allow-buffer-relax` (default off), which records `constraints_relaxed: site_buffer`. Selected pixels are always excluded from later candidates, even with `--site-separation-m 0`, so the same pixel cannot be selected twice. Zones may span paddocks. Each site is the pixel nearest its zone
  centroid (+ heterogeneity penalty) keeping ≥`--site-separation-m` from every other site.
  `provenance.json` -> `selection.zone_rows`, `zone_features`, `k_method`; `sites.csv` -> `zone_id`
  (1..K). `--design hybrid` supports multiple anchors via `--min-per-paddock`; `--design zones` drops anchors and `--design per_paddock` is the old design.
- **Zone count is chosen statistically, not from the site budget.** `--farm-zones` defaults to
  an inertia elbow (max distance to chord, Kneedle-style) over masked k-means fits k=2..24;
  the auto elbow picked K=8 here (52% custom weighted variance explained), but a seed/bootstrap
  stability audit showed K=8 median seed ARI 0.919 (min 0.573) versus K=6 0.998, so the current
  canonical run is `--farm-zones 6` with SLGA soil excluded. `selection.k_diagnostics` stores inertia and
  variance-explained for every k; `--farm-zones K` overrides. On continuous covariates
  silhouette/CH favour very few clusters and variance explained rises smoothly (0.22 at k=2 to
  0.67 at k=24), so the elbow is a stated criterion, not proof of discrete classes. Inspect the
  curve: an automatic K at the endpoint or a jump usually means the elbow normalisation or the
  chord arithmetic is wrong (normalise decreasing inertia with a signed denominator, not
  `max(eps, negative)`). Choose the lowest stable k that still meets the within-zone SD target and the
  budget (K x n_min <= total, n_min >= 3); do not default to the elbow endpoint when a lower K is
  materially more stable. Protocol and numbers: design-review-gate.md §4b.
- **Farm-relative yield belongs in zone definition; within-paddock yield does not.**
  `--yield-dir` writes both `yield` (per paddock-year-crop z, mean 0 per paddock — within-paddock
  pattern only, used for site scoring) and `yield_farm` (10 m cell yield standardised to the
  farm crop-season median/IQR, averaged across seasons — retains between- and within-paddock
  differences). Zones use `yield_farm`; blocks in paddocks without yield (current Greater Burrandong: 22/41 paddocks have yield; blocks without yield are clustered by masked k-means: distance uses observed features with weights
  re-normalised, centroids update from observed entries; never zero-fill. Check yield adds
  signal beyond NDVI (Spearman ~0.27 with NDVI median, 0.31 with p90) and report coverage.
- **Masked features must stay missing in the zone matrix.** `assemble_design` fills NaN→0 in
  `z_arrays`; for any zone feature masked by an option (`--barest-mask-fields`, e.g. barest in
  tree-plantation paddocks), rebuild `Zpix` with NaN where the raw feature is non-finite before
  block aggregation. Otherwise those pixels vote 0 (farm median) and count as observed; masked
  k-means must see them as missing and re-normalise that block's weights. Check the paddock's
  `groups_used` excludes the masked group and its sites carry NaN for those features.
- **Zone means are planned, not yet measured.** The current canonical run has 6 farm-wide
  strata (K=6, no SLGA soil); `zone_rows` separates the equal-allocated stratum sample
  (`zone_sites`, 3 here = 18 total) from paddock-coverage anchors (`anchor_sites`; 5–13 total sites per
  stratum including anchors). Several
  strata have fewer than the n≥3–5 replicates needed for a mean, and all 41 paddocks have ≥1
  site. Zones are feature-space strata (not guaranteed contiguous) and centroid-near sites are
  not random replicates. For formal zone means: choose K and n with n≥3 (preferably 5), replace the
  centroid-near placement with seeded random/maximin spread within zones, write the depth/lab
  protocol, and report means ± CI for the sampled properties. Checklist:
  [references/design-review-gate.md](references/design-review-gate.md).
- **Absolute, not per-paddock relative, is the default for covariates.** Between-paddock
  variation usually exceeds within-paddock variation (Burrandong p5-p95 medians: pH 0.33 vs
  0.10, SOC 1.04 vs 0.51, elevation 60 vs 25 m). Per-paddock centring hides the larger contrast
  and can spend lab tests on in-paddock splits that differ little in absolute terms. Only yield
  (crop/season effects) is relative by necessity; add a paddock-level yield summary if yield
  should rank paddocks. Clustering per paddock is translation-invariant, so switching a feature
  between absolute and relative does not change its strata — the allocation rule does.
- **Yield gaps are never zero-filled.** `_fill_yield_gaps()` nearest-fills only within `--yield-fill-m`; cells still missing remain NaN and have `remaining_missing_cells` recorded per paddock. The selftest checks within-radius filling and beyond-radius NaN preservation.
- **Anchors are coverage, not zone replicates.** `zone_rows` reports `zone_sites` and `anchor_sites` separately; use `zone_sites` for area-stratified zone estimates and report anchors separately unless a weighted joint estimator is defined.
- **Yield-paddock preference is a placement rule, not a model change.** `--prefer-yield-paddocks` prefers zone-site candidates in paddocks whose interior has finite `yield_farm` on ≥50% of pixels; if a stratum lacks such candidates it falls back to any eligible pixel and records `placement_preference` (`yield_paddock`/`fallback`) in `sites.csv`. Keep strata, K and weights unchanged; check every stratum still reaches its target zone-site count and inspect per-stratum yield coverage before promoting.  Current Burrandong run: all 18 zone sites fall in 10 yield paddocks, with 41 anchors still covering all 41 paddocks.
- **Spatially balanced placement is probability-style, not yet exact.** `--site-placement spatial_balanced` orders candidates by a seeded Halton/BAS-style sequence within each zone and applies the same headland/spacing constraints; `random` picks a seeded feasible pixel. Both record `placement`, `candidate_pixels` and `approx_inclusion_prob` (`target / zone candidate pixels`). Hard spacing changes inclusion probabilities, so do not report design-based SEs from `approx_inclusion_prob` without exact or Monte-Carlo inclusion probabilities; anchors remain separate coverage sites.
- **SLGA prediction intervals can exceed stratum separation.** Auditing the five soil attributes against the SLGA 5th-95th bands showed zone-mean ranges that are only 5-40% of the median interval half-width (clay 0.05, pH 0.10, sand 0.11, CEC 0.30, SOC 0.40). Treat SLGA as a broad modelled prior, not evidence that strata differ in soil; when the zone differences sit inside the prediction intervals, exclude SLGA from the primary strata and use the no-soil model (current Greater Burrandong canonical: `--farm-zones 6 --weights '{"soil":0}'`), carrying SLGA as a post-hoc/pilot covariate. The retrieval, ratio calculation and pixel-weighting options are in [references/slga-prediction-intervals.md](references/slga-prediction-intervals.md).
- **NDVI includes in-paddock trees; yield is not a clean substitute.** Sentinel-2 NDVI sees any green canopy (crop, pasture, weeds, shelterbelts, scattered trees, plantations); SCL masks cloud, not vegetation, and the 36 m headland removes many fence lines but not internal trees. Lowering NDVI weight is reasonable where tree canopy is known, but do not move that weight wholesale to yield: yield covers only 22/41 paddocks and per-stratum finite coverage can be tiny (current K=6 zones 2-99%; one 'high-yield' stratum only 2% yield coverage). Shift to equal-ish weights or terrain/barest, report per-stratum yield coverage alongside any yield character, and do not call a stratum high-yield when support is negligible. Do not split the farm into yield/no-yield models as the primary design: yield availability is confounded with paddock size and landscape (yield paddocks mean 67.6 ha vs 28.9 ha, NDVI 0.35 vs 0.44, elevation 321 vs 302 m), creates two non-comparable strata, and leaves the no-yield group too small for K=6. Keep one farm-wide model and overlay yield inside observed paddocks. See [references/weights-and-sensitivity.md](references/weights-and-sensitivity.md).
- **Yield is partial and re-weighted per paddock.** Only paddocks with finite yield on ≥80% of
  their interior get the yield group (weight 0.17). Paddocks without yield re-normalise the
  remaining groups in `paddock_design` instead of receiving a neutral yield vote — with terrain
  present NDVI 0.361 / barest 0.205 / soil 0.253 / terrain 0.181; with neither yield nor terrain
  0.441 / 0.25 / 0.309; `provenance.json` records the groups used per paddock.
- **Terrain is absolute and farm-wide.** Harvest-GPS elevation covers the harvest-bearing
  paddocks; the rest are filled from Copernicus GLO-30 (median alignment offset +5.4 m, applied
  to two tiles), validated at r = 0.9997 (0.48 m SD). The terrain group (weight 0.15) carries
  `elev_abs` 0.65 and `slope_pct` 0.35. It resolves paddock-scale relief, not centimetre
  depressions.
- **Gate before delivery.** Check the allocation against paddock size *and* dispersion: if a
  large, high-dispersion paddock receives fewer sites than a small, low-dispersion one, the k
  criterion is mis-specified. Reject the run, switch to the dispersion rule, and report the
  before/after counts rather than defending the model.
- **In the legacy per-paddock design, one site per stratum is a covariate-span screen, not a zone estimate.** With `n_sites = k`
  every stratum gets exactly one site, so the output cannot estimate a zone mean with
  uncertainty, test within- vs between-zone spread, or be interpolated into a soil map. Do not
  call strata "management zones" or imply a map. For zone estimates: 2-5 zones per paddock and
  2-3 area-weighted repeat samples per zone (PA in Practice III p. 57). State the objective
  (covariate span / zone means / map) in the report; if zone means or a map are wanted, stop
  and redesign. Report `variance_explained` (the between-stratum share; 0 for k=1) and how many
  paddocks have one site. Checklist: [references/design-review-gate.md](references/design-review-gate.md).
- **Single-season paddocks.** Yield history ranges 1-5 seasons; paddocks with only one harvest
  have a noisier yield index — flag them in reporting or lower the yield group weight.
- **No p10/p90/CV for yield.** Yield has at most five seasonal observations per pixel, so
  percentiles are near worst/best-year order statistics and CV = SD/mean is unstable on a
  mean-zero relative index. Keep the mean relative index; if stability is wanted use
  across-season SD (or p10) only where >=3 seasons exist. Detail in the Deere reference.
- **Test feature redundancy before dropping a metric.** NDVI p10 correlates with NDVI CV
  (Spearman -0.86), not soil colour (barest blue -0.24, BSI -0.05, clay/sand/SOC ~0), so do not
  drop p10 as a soil-colour proxy. Remove the duplicate member of the pair instead: keep p10 and
  drop or down-weight CV, or keep CV and drop p10. Always run a drop-test (counts changed, share
  of baseline sites within 100 m) before removing a weighted feature. Protocol and Burrandong
  numbers: [references/weights-and-sensitivity.md](references/weights-and-sensitivity.md).
- **Weights are priors, not fitted.** With the full stack the group order is NDVI 0.30 > soil
  0.21 > barest 0.17 = yield 0.17 > terrain 0.15, but at feature level the single `yield` column
  (0.170) outweighs any single NDVI metric (0.090) only because the NDVI group weight is split
  across four metrics. Never describe yield as weighted above NDVI. Run a quick sensitivity check
  (equal groups; one shifted weighting, `--reuse-features` in a variant dir) and report the
  range of counts/movement instead of defending one weighting. Rationale, levels and the
  sensitivity protocol: [references/weights-and-sensitivity.md](references/weights-and-sensitivity.md).
- **Narrow paddocks are explicit exclusions.** Paddocks with fewer than the required interior pixels for 40 m block clustering (including paddocks with zero interior pixels after headland/site-clearance masking) are excluded from the anchor budget and listed in `selection.budget.excluded_paddocks` and the Sampling budget section of `report.md` with field, field_id, area, interior pixels, required minimum and reason. They are not silently omitted.
- **Budget feasibility is checked numerically before placement, and spatial feasibility is reported separately.** `--total-sites` is never exceeded. If spacing, clearance or available stratum area prevents a requested anchor or zone site, `selection.budget.unfulfilled_constraints`, `zone_rows[].shortfall_sites`, and `report.md` report the requested-versus-achieved shortfall; `selection.budget` records requested/achieved totals, anchors, zone sites, per-stratum minimum and shortfall, and `report.md` includes the per-stratum and per-paddock requested/achieved table; verify `total_sites_achieved <= total_sites_requested` and treat any shortfall as unfulfilled.
- **Spacing relaxation is bounded and recorded.** Site placement tries only the requested separation or half of it (no deeper silent halving). Every site records `separation_used_m` and `constraints_relaxed` (`separation_half` where relaxed); `provenance.json` -> `selection.unplaced_anchors` / `unplaced_zone_sites` lists any target that could not be placed. A shortfall is not a met target: inspect it before field work.
- **Anchor zone labels are actual, with the intended dominant zone separate.** Anchors pick the dominant stratum first; if buffer/clearance forces a fallback to another assigned pixel, `zone_id` is the stratum where the site actually lands, `dominant_zone_id` records the intended dominant stratum, and `constraints_relaxed` includes `dominant_zone`. `zone_rows` counts anchors using actual `zone_id`; never report an anchor as dominant-zone when its pixel is elsewhere.
- **Audits must use the saved raster grid, not reconstruct one.** `zone_report.py`, `audit_k_stability.py` and `audit_slga_uncertainty.py` call `grid_from_raster(features/zones.tif)` and `assert_grid_alignment(grid, features, zones)`; they read `res_m`/`strata_res_m` from provenance and fail if the saved raster resolution or feature/zone shapes disagree.  Never hardcode `make_grid(..., 10, 80)` for post-run audits; that breaks on other resolutions/padding and silently misaligns evidence.
- **K-stability audits must retain the original zone labels when testing a smaller K.** Build block labels from the saved zone raster using its full `original_K` (`zones.max()+1`) before comparing any alternative `k`; truncating labels to the tested `k` discards higher original labels and corrupts ARI. Record `original_k`/`tested_k` in the stability summary.
- **Blocks with no observed zone features are rejected before clustering.** In hybrid zone clustering, a 40 m block is valid only if at least one observed feature has a **positive effective weight** (`obs & (zone_weights > 0)`): an all-missing block, or one observed only on a zero-weight feature (e.g. `yield_farm` when yield is excluded), is dropped before diagnostics/k-means and its pixels remain unassigned (`zones.tif = -1`); `kmeans_masked()` also raises `ValueError` for any row without a positive-weight observation. `provenance.json` -> `selection.blocks_rejected_no_obs` records the count. Do not silently assign such a block to cluster 0 via the `max(wsum, 1e-9)` distance fallback.
- **Zero-weight groups must be skipped everywhere.** Setting a group to 0 (`--weights '{"soil":0}'`) must remove it from the design/zone feature list and from `paddock_design`; guard both with `float(gw.get(grp, 0.0)) <= 0` and check `selection.zone_features` omits it. Without the guard the code raises `KeyError` on a feature absent from `z_arrays`. Removing soil changed the Burrandong partition materially (K=8 zone ARI 0.525 vs with-soil; K=6 ARI 0.41 vs with-soil, 49/90 sites within 100 m), so SLGA layers are not neutral.
- **Changing the interior mask invalidates cached features.** `elev_abs`, `slope_pct` and
  `yield_farm` are built on the eroded interior and gated on finite coverage (0.95 for terrain,
  0.30 for yield_farm in `zone_features`). Widen or narrow `--headland-m` and cached
  `features.npz` was not built for the new mask: a `--reuse-features` run can silently drop
  terrain (or yield) from `selection.zone_features` while still producing 90 sites. After any
  change to headland/plot-erosion geometry, rerun without `--reuse-features` and check the zone
  feature list.
- **Feature-cache reuse must not overwrite current provenance.** `--reuse-features` may copy cached feature metadata, but must never replace the current run's `params`, `farm`, `boundaries` or `generated` timestamp; record cached parameters separately under `feature_cache` and assert `params_preserved_from_current_run`. Refuse reuse when cached geometry parameters (`res_m`, `headland_m`, `plot_radius_m`, `min_area_ha`) or feature shapes disagree with the current grid, with a clear error telling the operator to rebuild.
- **Keep the grid extent fixed when changing the headland.** `make_grid` padding must not grow
  with `--headland-m` (cap it, e.g. `max(80, headland + plot_radius + 20)`); otherwise the grid
  shape changes and cached NDVI scene arrays/rasters fail with broadcast errors on
  `--reuse-features`. A grid-shape change is a full cache rebuild; a mask-only change still
  needs a full rerun (previous bullet).
- **Area cap.** k is capped at `floor(interior_ha / --min-ha-per-site)` so a 2 ha interior
  cannot get 5 sites.
- **Spacing** inside a paddock is `min(--site-separation-m, 0.7·sqrt(interior_ha·10000/k))`,
  with a 40 m floor; if no feasible pixel remains the spacing is relaxed and the relaxation is
  recorded per site in `constraints_relaxed`.
- Paddocks under `--min-area-ha` (default 5 ha; feedlots, holding pens) get no sites.
- Gridded soil layers are **model estimates**, not a soil survey. The map stratifies sampling;
  the lab result is the evidence.

## Reporting a change between runs

When a rerun adds a feature or changes a rule, the user expects a before/after explanation —
usually a self-contained **HTML info page with images** (`index.html` + `images/` + `README.md`).

- Preserve the previous run first: copy `sites.*`, `paddock_summary.csv`, `report.md`,
  `map_sites.png`, `provenance.json` to `out_no_yield/` before the new run overwrites `--out`.
- Compare per-paddock counts and site displacement (previous site → nearest new site in the same
  paddock), split by whether the new feature applies. `python scripts/compare_runs.py --old
  out_no_yield --new out` writes `compare_sites_by_paddock.csv` and the summary lines.
- Control for confounds: if the same run changed standardisation or the dispersion target, say so
  and use the feature-absent paddocks' movement as the control; never attribute that movement to
  the new feature.
- Deliver a **single self-contained `index.html`**: embed every figure as a base64 data URI
  (`src="data:image/png;base64,..."`). Relative `images/` paths do not render when the file is
  opened standalone or in the workspace viewer; keep `index_linked.html` only as an optional
  served copy.
- Page structure, figure specs, QA and matplotlib pitfalls:
  [references/change-review-and-info-page.md](references/change-review-and-info-page.md).

## Data sources (verified live December 2026)

- Sentinel-2 L2A NDVI: Microsoft Planetary Computer STAC (keyless, signed assets), May-Oct per year.
- Barest Earth: DEA `s2_barest_earth` 10 m COGs on `dea-public-data` (S3, CC-BY-4.0); tile index
  built once and cached. DEA's STAC web API currently redirects to a tech-alert page, so tile
  resolution uses the cached S3 index. Tiles can contain nodata bands — those pixels are filled
  from the Sentinel-2 bare-soil blue composite (flagged in `provenance.json`) and level-matched
  to the DEA tile's distribution (robust median/IQR affine on overlapping pixels); without the
  match the fill shows as a visible reflectance seam and biases the strata. An upload into the
  workspace can be read before it finishes: poll the file size until stable, run `unzip -t` on
  archives, and never parse an incomplete file.
- Soil (AU): SLGA/ASF v2 via the keyless CSIRO DAP mirror. In a repo with the Australian soil-data workflow, `_repo_soil_provider()` uses `farm_workflows.soil` (`clip_bbox`, shared `PRODUCTS`/`source` registry); otherwise it falls back to a sibling `australia-soil` module. Do not duplicate the Australian provider when `farm_workflows.soil` is present.
- Soil (other): SoilGrids 250 m (`soilgrids-global`), available as a sibling module or the bundled `providers/soilgrids-global/` fallback in this skill.
- Terrain: derived from the `Elevation` field of the user-supplied Deere harvest shapefiles
  (metres, all 78 files); paddocks without harvest elevation are filled from Copernicus GLO-30
  (cop-dem-glo-30, two tiles here), offset-matched. Cross-season cell scatter ~0.4 m; agreement
  with Copernicus GLO-30 r = 0.9997 (mean offset +5.4 m, 0.48 m SD).
  See [references/harvest-elevation-dem.md](references/harvest-elevation-dem.md).
- Yield: user-supplied (no public field-level yield source is invented). `yield_farm` is a
  farm crop-season z of 10 m cell yield averaged over seasons (between- and within-paddock),
  used only in zone definition; `yield` remains the within-paddock-year-crop index for site scoring. `--yield-dir` reads a
  John Deere harvest archive into a multi-year relative index; `--yield-file` accepts one
  raster/vector layer. Schema, cleaning thresholds and normalisation:
  [references/deere-harvest-archive.md](references/deere-harvest-archive.md).

## Validation

- `python src/soil_sampling_sites.py selftest` — exercises the legacy synthetic 3-zone field and the **default hybrid farm-wide design** (2 paddocks, K=2, 8 sites = 2 anchors + 6 equal zone sites, actual-zone labels/dominant-zone flags, spacing fields), plus budget feasibility (insufficient anchor/stratum budgets), multiple anchors per paddock, spatial-shortfall reporting, yield-gap NaN preservation and zero-observation block rejection.
- With a harvest directory: `provenance.json` -> `terrain.paddocks_with_terrain` (40/40 with
  CopDEM fill), `terrain.copernicus_fill`, `terrain.field_stats[*].coverage`; every site has finite
  `elev_abs`/`slope_pct`, and `selection.zone_features` includes `elev_abs` and `slope_pct` when
  terrain passes the 0.95 interior-coverage gate. Hybrid runs: `selection.mode=hybrid`, `anchors` = paddock count, `extra_sites` = total − anchors, `zone_rows[*].total_sites` sums to the total and equals `zone_sites + anchor_sites`; `selection.zone_estimand` states anchors are separate from the area-allocated stratum sample. Every in-scope paddock should have its requested anchors unless reported in `selection.unplaced_anchors`; every anchor's `zone_id` is the actual stratum at its pixel (check `zones.tif`), `dominant_zone_id` is the intended dominant zone, and any difference is flagged in `constraints_relaxed` with `dominant_zone`. With `--site-placement random` or `spatial_balanced`, each zone site records `placement`, `candidate_pixels` and `approx_inclusion_prob`; spacing constraints make that probability approximate, not exact. `--design zones` runs show
  `anchors=0` and paddocks may have none. In both, `sites.csv` `zone_id` is 1..K for every site,
  `role` is `anchor`/`zone`, `features/zones.tif` stores 0..K-1 (check `raster == zone_id - 1`)
  and `-1` outside the eroded interior, and `map_zones.png` must show every zone.
- Every site must be inside its paddock, ≥ `headland_m + site_buffer_m` from the boundary (56 m in the current canonical run; allow half a 10 m cell for rasterisation), minimum spacing ≥ `--site-separation-m`, and `sites.csv` must show a per-paddock count consistent with `paddock_summary.csv`.
- After a boundary refresh, `boundaries.gpkg` must expose a single layer (usually `active_field_boundaries`) and a current `export_date`; compare area and geometry IoU against the backup; a vertex change with unchanged areas can still alter 40 m blocks and zone labels, so require a full feature rebuild and compare zone ARI/site displacement.
- Validation: run the offline `selftest` and, in a destination repo, its tests. In `agent-skills`, `python tests/test_skills.py` only checks registration/metadata/links; also run `pytest -q tests/test_soil_sampling.py`, which invokes the offline selftest including the hybrid farm-wide design and budget regressions. Ensure `requirements-skills.txt` includes the runtime dependencies (pandas, geopandas, scikit-learn, matplotlib plus rasterio/scipy/requests) so a clean install can run it. A metadata/link pass alone does not establish workflow correctness.
- Post-run audits (`zone_report.py`, `audit_k_stability.py`, `audit_slga_uncertainty.py`) must derive the grid from saved `features/zones.tif` (`grid_from_raster`) and verify `features`/zone alignment plus recorded `res_m`/`strata_res_m`; never reconstruct with hardcoded `make_grid(..., 10, 80)`.
- With `--barest-mask-fields`: `provenance.json` -> `barest.masked_fields` lists the paddocks;
  `barest_blue` and `bare_bsi` are NaN over their interiors in `features/*.tif`; their
  `paddock_design` `groups_used` omits `barest`; and sites in those paddocks report NaN barest
  values (e.g. Lost Trees uses NDVI/soil/terrain only).
