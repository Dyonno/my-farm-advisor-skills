# Supplementary Dashboard Info — Row Crop Intelligence Data Dashboard

## Project overview

This project delivers a grower-level **Row Crop Intelligence Data Dashboard**
built with Python and Plotly. It consolidates field boundaries, Sentinel-2
NDVI, NASA POWER growing-season weather, USDA CDL crop history, SSURGO soil
properties, and DEM terrain summaries into one presentation-ready page for an
Iowa grower.

- **Grower:** `ia-demo-grower` (Iowa)
- **Farms analyzed:** every farm discovered under the grower; the demo runtime
  currently has one farm, `ia-demo-farm`
- **Fields analyzed:** all 10 fields (6,409.2 acres) in Kossuth County, Iowa
- **Analysis year:** 2023
- **Weather baseline:** 2021–2025, fixed April 1–October 31 growing season
- **Reusable skill:** [`my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`](my-farm-advisor/dashboards/row-crop-intelligence-dashboard/README.md)
- **Hosted dashboard:** <https://dashboard.renfrewgrazing.com> (Cloudflare Access, email + PIN gated; the landing page links to the single Row Crop Intelligence dashboard)
- **Generated runtime artifact:**
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023/ia-demo-grower_2023_row_crop_intelligence_dashboard.html`

The dashboard answers four portfolio questions for the grower and year:

1. Which fields led or lagged on canopy vigour, and how does the 2023 season
   compare with the five-year climate baseline?
2. Where are the soil and terrain constraints across the grower's fields?
3. Which variables appear most important in the analysis, and how strong is the
   evidence?
4. Which fields should be scouted or prioritised for soil-building first?

The analytical story is **integrated field intelligence for scouting and
prioritisation**: compare canopy performance across fields, layer in climate
and soil context, rank constraints, and turn them into a transparent action
list. It is not a yield-prediction model.

## Dataset description

All inputs are resolved from `DATA_PIPELINE_DATA_ROOT`; no raw datasets or
generated HTML are committed to Git. For `ia-demo-grower` / `2023`:

| Layer | Source / runtime files | Coverage and notes |
| --- | --- | --- |
| Field boundaries and inventory | Farm `boundary/field_boundaries.geojson`; `manifests/field-inventory.csv` | 10/10 fields; boundary `field_id` and inventory slug map to canonical `field_slug`. Multi-farm growers get `<farm>/<field>` slugs to keep keys unique. |
| Canopy / NDVI | Sentinel-2 NDVI rasters listed in each field's `satellite/sentinel/manifest.json` | 81 target-year scenes across 10 fields; 80 usable, 1 low-valid scene excluded (<10% valid pixels). Per-field usable scenes range from 4 (ia-r2) to 9. |
| Weather / climate | NASA POWER daily weather tables (`derived/tables/*weather*.csv`) | 2021–2025 daily data; fixed 214-day April 1–October 31 season. Metrics: precipitation, GDD (base 10 °C, cap 30 °C), mean temperature, days ≥30 °C, extreme-heat days ≥35 °C, heavy-rain days ≥25 mm. 10/10 fields. Weather is grid-cell data near field centroids, not on-farm sensors. |
| Soil | SSURGO summary table (`derived/tables/*ssurgo_summary.csv`) | 10/10 fields: organic matter, pH, available water capacity (`total_aws_inches`), CEC, clay/sand %, dominant soil, drainage class, erosion risk. |
| Terrain | DEM summary table (`derived/tables/*dem_summary.csv`) | 10/10 fields: elevation range and median/p95 slope. The runtime's DEM conditioning status is `skipped_backend_unavailable` for all 10 fields, so an unconditioned DEM is used and slope is a screening proxy. |
| Crop history | USDA CDL full-composition tables and crop-rotation table | 2019–2023 annual crop labels and dominant-crop purity; field-level CDL tables stop at 2023. 2023 mix: 7 Soybeans, 3 Corn; dominant-crop purity 96.8–99.6%. Rotation outlook is a heuristic, not a forecast. |

### Soil Health Score

The score is a transparent 0–100 weighted index documented in the dashboard
formula panel and `manifest.json`:

| Component | Weight | Raw input | Normalization |
| --- | --- | --- | --- |
| Organic matter | 25% | `avg_om_pct` | clip((OM% − 1) / 5, 0, 1) × 100 (1% = 0; 6%+ = 100) |
| Available water capacity | 20% | `total_aws_inches` | clip((AWC − 2) / 8, 0, 1) × 100 (2 in = 0; 10+ in = 100) |
| pH | 15% | `avg_ph` | 100 between pH 6.0 and 7.0; linear decline to 0 at 4.5 or 8.5 |
| Cation exchange capacity | 15% | `avg_cec` | clip((CEC − 5) / 25, 0, 1) × 100 (5 = 0; 30+ = 100) |
| Drainage class | 10% | `drainage_class` | Well 95; moderately well 85; somewhat poorly 70; poorly 55; excessively 70; unknown 60 |
| Erosion risk | 7.5% | `erosion_risk` | Slight/none 100; moderate 70; severe 35; unknown 60 |
| Slope (median) | 7.5% | `slope_percent_p50` | clip(100 − max(0, slope% − 1) × 15, 0, 100) |

Missing components are omitted and remaining weights renormalised;
`soil_health_coverage_pct` records available weight. The limiting component is
the one with the largest weighted gap (`weight × (100 − component_score)`).
The index is a heuristic screening and comparison tool, not a substitute for
soil lab tests or conservation planning.

## Dashboard explanation

The dashboard is one interactive HTML file (Plotly.js is inlined; charts,
tables, map field overlays, and tooltips work offline, while the optional Esri
World Imagery basemap tiles need network access at view time). The runtime
directory also contains supporting CSVs and `manifest.json`.

### Page structure

1. **Header and KPI band** — grower/farm context, field count, acres, average
   peak NDVI, average Soil Health Score, target weather, plus three story
   cards.
2. **Geospatial field map** — full-bleed SVG field boundaries over an Esri
   World Imagery basemap with five selectable metric layers (Peak NDVI, Soil
   Health Score, Season precip, Median slope, Acreage), colour legend, hover
   tooltips, pan/zoom/reset, and keyboard/touch support.
3. **Canopy, crop mix and field comparisons** — three Plotly views:
   - Seasonal NDVI curves per field across usable 2023 scenes;
   - Peak NDVI field ranking coloured by CDL crop;
   - Peak NDVI vs Soil Health Score bubble chart scaled by field acres.
   A crop-rotation heatmap (2019–2023) sits with these exploratory views.
4. **Weather and climate context** — two Plotly views (seasonal precipitation
   bars with GDD line by year, and 2023 cumulative precipitation against the
   2021–2025 baseline band) plus the five-year weather baseline table.
5. **Soil health and sustainability** — Soil Health Score stacked component
   chart with weighted points, the formula panel above, and the raw soil-input
   table.
6. **Field scorecard and priority actions** — all-field table with crop, acres,
   NDVI, weather, soil score, limiting component, rotation outlook, priority
   tier, and action text. It is also exported as CSV with `farm_slug`.
7. **Narrative, priorities and data notes** — auto-generated interpretation
   opening with **What mattered most in 2023**, followed by canopy, weather,
   soil, priority-list, coverage, methods, and limitations.

### Outputs

Written under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`:

- `ia-demo-grower_2023_row_crop_intelligence_dashboard.html` (~4.8 MB)
- `field_metrics_2023.csv`, `soil_health_components.csv`
- `weather_field_yearly_2021_2025.csv`, `weather_farm_yearly_2021_2025.csv`,
  `precip_cumulative_2023_vs_baseline.csv`
- `ndvi_scenes_2021_2025.csv`, `crop_history_2019_2023.csv`
- `manifest.json` with per-farm input paths and SHA-256 hashes, methods,
  coverage, summaries (including variable importance), warnings, limitations,
  output hashes, and the command line

### How the variable-importance synthesis works

`narrative.build_variable_importance` is deterministic and computed from the
same frames that draw the tables:

- It ranks candidate field drivers by absolute Pearson correlation with 2023
  peak NDVI across fields (minimum 3 complete pairs; here n = 10 for all).
  Candidates: Soil Health Score, available water capacity, organic matter,
  soil pH, season precipitation, growing degree days, and median slope.
- It identifies the most frequent limiting soil component.
- It records the target-year weather anomaly (precipitation, GDD, extreme-heat
  days vs baseline).
- The dashboard and manifest state explicitly that these are across-field
  screening associations, not causal proof or yield estimates.

## Analytical interpretation

### What the data show (2023, 10 fields)

- **Canopy performance:** average peak NDVI is **0.638** (range 0.517–0.689).
  Top fields are **ia-r5** (Soybeans, 0.689) and **ia-r1** (Soybeans, 0.669);
  lowest are **ia-r2** (Corn, 0.517), **ia-r9** (Soybeans, 0.632), and
  **ia-r4** (Corn, 0.638). The 2023 crop mix is 7 Soybeans and 3 Corn, so
  canopy comparisons should first be read within crop.
- **Weather context:** April–October precipitation averaged **509 mm**, −107 mm
  (−17%) versus the 2021–2025 baseline mean of 617 mm (4th wettest of the five
  years). Growing degree days averaged **1,956**, +120 GDD (+7%) over the
  1,836 baseline. Extreme-heat days (≥35 °C) averaged **11.9** versus 5.7 in
  the baseline, and heavy-rain days 5.6 versus 4.9. The target year was
  therefore **drier and hotter than the five-year average, with more heat
  stress**.
- **Soil health:** average Soil Health Score is **79.3 / 100**. Highest fields
  are **ia-r3** (88.5), **ia-r1** (86.2), and **ia-r10** (85.7); lowest are
  **ia-r9** (66.2), **ia-r7** (67.1), and **ia-r5** (68.1). All 10 fields are
  classified with poorly drained dominant soils (`drainage_class` = "Poorly
  drained"), a major constraint reflected in the index. Organic matter spans
  4.0–9.4% and available water capacity 3.4–11.7 in. **Available water capacity
  is the most frequent limiting component (6 of 10 fields)**; drainage class
  limits 3 fields and organic matter limits 1.
- **Priority actions:** the scorecard assigns **High** to **ia-r7**, **ia-r9**,
  and **ia-r2**; **Medium** to **ia-r5** and **ia-r4**; and **Maintain** to
  **ia-r1**, **ia-r3**, **ia-r6**, **ia-r8**, and **ia-r10**. High fields
  combine weak NDVI rank, low soil rank, or low AWC/organic matter. The
  heuristic rotation outlook projects 8 fields to Corn and 2 to Soybeans, with
  lower confidence on ia-r4 (verify before planning).

### Which variables appear most important

| Signal | Evidence | Reading |
| --- | --- | --- |
| Organic matter | r = −0.58 with 2023 peak NDVI (n = 10) | Strongest across-field association, negative in this small sample; drives 25% of the Soil Health Score. |
| Growing degree days | r = −0.58 (n = 10) | Fields accumulating more seasonal heat tended to show lower peak NDVI; could also track spatial/weather gradients. |
| Soil pH | r = +0.39 (n = 10) | Higher pH modestly associated with higher peak NDVI. |
| Median slope | r = +0.34 (n = 10) | Weak positive association; terrain remains a screening proxy (unconditioned DEM). |
| Season precipitation | r = +0.27 (n = 10) | Slight positive association across fields. |
| Available water capacity | r = +0.27 (n = 10); most frequent limiting soil component (6/10 fields) | Weak linear NDVI correlation but a widespread soil constraint flagged by the index. |
| Soil Health Score | r = −0.12 (n = 10) | Composite index does not linearly predict peak NDVI in this sample, reinforcing that NDVI and soil condition capture different information. |

**Decision-support reading:** the 2023 season was drier and hotter than the
baseline, and the fields flagged High (ia-r7, ia-r9, ia-r2) combine low
available water capacity with low NDVI and/or low Soil Health Score, making
them first candidates for scouting, drought-stress checks, and soil-building
investments. ia-r5 stands out for top canopy vigour but low organic matter and
a low soil score, which is a reminder to protect soil function while
sustaining yield potential.

### Important caveats

- Across-field correlations with n = 10 are **screening associations, not
  causal inference or yield predictions**. Crop mix (Corn vs Soybeans), sparse
  Sentinel scene cadence (4–9 usable scenes per field; ia-r1 and ia-r2 have the
  fewest), unmeasured management, and spatial weather gradients can confound
  them.
- NDVI is a relative canopy-vigour indicator from discrete Sentinel-2 scenes,
  not a daily measurement or a yield estimate. One low-valid 2023 scene was
  excluded.
- Weather is NASA POWER grid-cell data near field centroids, not on-farm
  sensors; GDD is air-temperature based and not crop-specific.
- CDL confirms an annual crop label, not management, variety, or yield.
- DEM conditioning backend was unavailable (`skipped_backend_unavailable` for
  all 10 fields), so terrain slope is an unconditioned-DEM proxy.
- The Soil Health Score is a heuristic comparative index; field-specific lab
  testing, drainage assessment, and conservation planning should guide final
  decisions.

## Reproducibility and hosting

Run instructions, runtime prerequisites, ingest/backfill commands, tests, and
example output are in the
[skill README](my-farm-advisor/dashboards/row-crop-intelligence-dashboard/README.md)
and the
[umbrella README](my-farm-advisor/README.md). In short:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root

# Render all farms discovered under the grower (optional --farm restricts one farm)
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --year 2023
```

The hosted site at <https://dashboard.renfrewgrazing.com> is a private,
Cloudflare Access (email + PIN) gated static portal. `build_portal.py` in the
portal workspace now publishes only the Row Crop Intelligence dashboard from
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/`;
the nine legacy farm reports and grower maps were removed from the served site.

## AI usage documentation

A concise summary is in [`AI_USAGE.md`](AI_USAGE.md). In brief, an AI coding
assistant was used for pair-programming code changes, debugging, visual
layout ideas, documentation drafting, and adversarial review prompts. All
analytical methods, numbers, and outputs were generated deterministically from
the runtime data and verified with unit tests, the repository validator,
dry-runs, runtime regeneration, and headless-browser checks; see
[`AI_USAGE.md`](AI_USAGE.md) for details.
