# Row Crop Intelligence Dashboard Guide

## What the page is for

The field-year dashboard answers a timing question for one field. This
grower-level dashboard answers a portfolio question for one grower and one
analysis year: **how do canopy performance, weather, soil, and terrain line up
across every field, and where should management attention go first?**

By default every farm under `growers/<grower>/farms/` is discovered and all of
their fields are analyzed together (pass `--farm` to restrict to one farm). The
layout is fixed:

1. Header, KPI band, and three story cards
2. Field-boundary map with selectable metric layers
3. Canopy and crop-mix exploratory views
4. 2021–2025 weather/climate baseline views
5. Soil health score chart, formula panel, and raw-input table
6. All-field decision-support scorecard
7. Auto-generated narrative with a lead **“What mattered most”** variable
   importance synthesis, priorities, and limitations

The default analysis year is 2023 with a 2021–2025 weather baseline; both are
CLI options.

## How the inputs are resolved

`inputs.py` resolves all paths from `DATA_PIPELINE_DATA_ROOT`; nothing is
hard-coded to a checkout. `resolve_grower_inputs` discovers every farm under the
grower (or one farm when `--farm` is supplied) and resolves each farm with
`resolve_inputs`. Field slugs come from `manifests/field-inventory.csv`
(falling back to `fields/` directory names); boundary `field_id` values and
slugs both map to a canonical `field_slug`. When a grower has more than one
farm, slugs are prefixed `<farm>/<field>` so joins and outputs cannot collide;
single-farm growers keep their original slugs.

Farm-level tables are preferred, with per-field fallbacks:

- soil summary → `soil/ssurgo_summary.csv` per field
- terrain summary → per-field `derived/tables/dem_terrain_summary.csv`, because
  it carries slope percentiles and risk proxies
- daily weather → per-field `weather/daily_weather.csv`
- CDL composition → `<farm>_cdl_<year>_full_composition.csv`
- rotation outlook → `<farm>_crop_rotation.csv` (optional)
- NDVI scenes → each field's `satellite/sentinel/manifest.json`

Each Sentinel scene's `ndvi_tif` path is read relative to the runtime root. If
the manifest path is missing, the loader falls back to the year folder's
`sentinel_<YYYYMMDD>_ndvi.tif`. Scene statistics are computed from the valid
masked pixels of each raster.

## Metrics

### NDVI

- **Scene mean**: mean of finite, unmasked pixels in the Sentinel NDVI raster.
- **Usable scene**: at least one valid pixel and `valid_pct >=
  --ndvi-min-valid-pct` (default 10%). Low-valid scenes are excluded from NDVI
  metrics, charts, and narrative with a warning.
- **Peak NDVI**: maximum usable scene mean for the target year; the peak date is
  that scene's date.
- **Season mean NDVI**: mean of usable scene means whose month is April–October
  (falls back to all usable scenes if none fall in season).
- **Peak NDVI p95**: maximum scene-level 95th-percentile NDVI across usable
  target-year scenes.
- **Cadence**: usable and total scene counts per field are shown on the
  scorecard. Fields with fewer than six usable scenes are flagged in the
  narrative because peak timing is less certain.

### Weather and climate baseline

All years use a fixed **April 1 – October 31** season (214 days) so fields,
years, and growers are comparable. Per field-year:

- **Precipitation**: `PRECTOTCORR` clipped at zero, summed over the season.
- **GDD**: daily `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)`, summed.
- **Heat days**: days with `T2M_MAX >= 30 °C`.
- **Extreme heat days**: days with `T2M_MAX >= 35 °C`.
- **Heavy rain days**: days with precipitation `>= 25 mm`.
- **Coverage**: observed season days / 214.

Farm-year values are the mean across reporting fields. Anomalies subtract the
mean across baseline years (2021–2025 by default, including the target year).
The cumulative precipitation chart compares the target year's farm-mean daily
precipitation accumulated from April 1 against the baseline mean and min–max
envelope by season day.

### Soil Health Score

The score is a transparent 0–100 weighted composite of seven components. Each
raw input is normalized to a component score, multiplied by its weight, and
summed:

| Component | Weight | Raw input | Normalization to 0–100 |
| --- | ---: | --- | --- |
| Organic matter | 25% | `avg_om_pct` | `clip((OM% - 1) / 5, 0, 1) × 100` (1% = 0, 6%+ = 100) |
| pH | 15% | `avg_ph` | 100 between 6.0 and 7.0; linear decline to 0 at 4.5 or 8.5 |
| Available water capacity | 20% | `total_aws_inches` | `clip((AWC - 2) / 8, 0, 1) × 100` (2 in = 0, 10+ in = 100) |
| Cation exchange capacity | 15% | `avg_cec` | `clip((CEC - 5) / 25, 0, 1) × 100` (5 = 0, 30+ = 100) |
| Drainage class | 10% | `drainage_class` | Well drained 95; moderately well 85; somewhat poorly 70; poorly 55; excessively 70; unknown 60 |
| Erosion risk | 7.5% | `erosion_risk` | Slight/none 100; moderate 70; high 50; severe 35; unknown 60 |
| Median slope | 7.5% | `slope_percent_p50` | `clip(100 - max(0, slope% - 1) × 15, 0, 100)` |

Additional rules:

- **Missing components**: omitted and the remaining weights are renormalized;
  `soil_health_coverage_pct` records the available weight share so partial data
  never silently produces a zero.
- **Limiting component**: the component with the largest weighted gap,
  `weight × (100 - component_score)`, reported with its component score.
- The formulas live in `soil_metrics.py` and are repeated on the dashboard and
  in `manifest.json`.

### Crop history and rotation outlook

`summarize_crop_history` picks the dominant CDL crop by pixel count per
field-year up to the analysis year, recomputing purity as
`100 × dominant_pixels / total_pixels`. The crop-history heatmap shows 2019–2023
with dominant crop and purity in each cell. The rotation table's next-crop and
confidence fields, when available, appear on the scorecard and in the narrative
with lower-confidence fields called out.

### Priority scouting and decisions

`narrative.build_field_actions` ranks fields by 2023 peak NDVI and by Soil
Health Score. It assigns a tier:

- **High**: both low NDVI and low soil rank, or the lowest/second-lowest NDVI
  rank, or the lowest/second-lowest soil rank.
- **Medium**: one or more flags (bottom ~30% NDVI, bottom ~30% soil score, low
  AWC component score `< 55`, organic matter component score `< 70`).
- **Maintain**: no flags; the field becomes a within-farm benchmark.

Action text is deterministic and tied to the specific flags (scout canopy and
stress, build soil function, watch drought stress, protect organic matter,
conserve erosion-prone ground). The narrative lists the top priority fields and
the rotation outlook.

### Variable importance synthesis

`narrative.build_variable_importance` summarizes what appears to matter most in
the target year without fitting a causal or yield model:

- **Ranked associations**: absolute Pearson correlation between 2023 field peak
  NDVI and available drivers (Soil Health Score, available water capacity,
  organic matter, pH, season precipitation, GDD, median slope) across fields
  with at least three complete pairs.
- **Soil constraint**: the most frequent limiting component from the Soil
  Health Score.
- **Weather backdrop**: target-year precipitation and GDD anomalies and
  extreme-heat days versus baseline.
- **Caveat**: across-field correlations are screening clues; crop mix, sparse
  Sentinel cadence, and unmeasured management can confound them. The dashboard
  and `manifest.json` both state that these are not causal proof or yield
  estimates.

## Reading the dashboard

### KPI band and story cards

The KPI band gives the farm-level headline numbers plus a data-coverage card.
The three story cards summarize the leading NDVI field, how the target year
compared with the climate baseline, and the average soil score with its leading
and trailing fields. All copy is generated from the computed frames, so it stays
in sync when inputs or parameters change.

### Field-boundary map

Use the layer buttons in the map toolbar to switch between Peak NDVI, Soil
Health Score, season precipitation, median slope, and acreage. Hover a field for
crop, CDL purity, acres, peak NDVI, soil score, precipitation, and slope. Drag
to pan; use the scroll wheel or the +/- controls to zoom, and the home button to
fit all fields. Boundaries are drawn in WGS84 from `field_boundaries.geojson` as
an SVG overlay over Esri World Imagery basemap tiles; the overlay still renders
if the tiles are unavailable.

### Canopy and crop mix

- **NDVI seasonal curves**: one line per field with a dashed black farm average.
  Use the dropdown to isolate a field against the farm average. Hover shows
  scene date, NDVI, cloud cover, and valid-pixel percentage. Curves are
  observed scene means, not daily interpolation.
- **Peak NDVI ranking**: horizontal bars colored by target-year crop, labeled
  with peak NDVI and hoverable for acres and season mean.
- **NDVI vs Soil Health Score**: bubble scatter colored by crop with bubble area
  scaled by acres, field labels, farm-average marker, and a Pearson correlation
  annotation when three or more fields are present.
- **CDL crop history**: field × year heatmap of dominant crop with purity text.

### Weather and climate

- **Seasonal precipitation and GDD**: paired bars and line for each baseline
  year, with dotted baseline mean lines on each axis and the target year
  highlighted.
- **Cumulative precipitation**: target-year accumulation against the baseline
  mean and min–max band.
- **Baseline table**: all years with precipitation, anomalies, GDD, heat days,
  extreme heat days, and heavy-rain days; the target year row is highlighted.

### Soil health

- **Stacked weighted-component chart**: each bar sums to the field's score and
  segments are colored by component. Labels show the total; hover shows the
  component score, raw input, and weighted points.
- **Formula panel**: lists every component, weight, and normalization rule.
- **Raw-input table**: fields ranked by total score with each raw value, its
  normalized component score badge, total, and limiting component.

### Scorecard and narrative

The scorecard places each field's crop, acres, canopy metrics, usable/total
scene counts, weather, soil score, organic matter, AWC, rotation outlook,
priority tier, and priority action in one row (with a `farm_slug` column in the
CSV export). The narrative opens with **What mattered most in the target year**,
then repeats the key interpretation in prose and bullets, lists priority
fields, and ends with data coverage, methods, and limitations.

## Worked example: ia-demo-grower, 2023

The default Iowa demo run covers 10 fields and 6,409 acres in Kossuth County,
Iowa:

- **Crop mix (2023 CDL)**: 7 Soybeans, 3 Corn; dominant-crop purity 96.8–99.6%.
- **NDVI**: 80 usable 2023 scenes out of 81 (one low-valid scene excluded).
  Average peak NDVI 0.638, led by `ia-r5` (0.689) and lowest on `ia-r2`
  (0.517). `ia-r1` (5 scenes) and `ia-r2` (4 scenes) have sparse cadence.
- **Weather**: 2023 season precipitation averaged 509 mm, −107 mm (−17%) versus
  the 2021–2025 baseline mean of 617 mm. GDD reached 1,956 (+120, +7%) and
  extreme-heat days averaged 11.9 versus 5.7 in the baseline. The baseline is
  anchored by much wetter, cooler 2024 and 2025 seasons.
- **Soil**: average Soil Health Score 79.3 / 100. `ia-r3` leads at 88.5 (11.7 in
  AWC, but poorly drained); `ia-r9` is lowest at 66.2. All ten fields are
  `Poorly drained` and `moderate` erosion risk; available water capacity is the
  most common limiting component (6 of 10 fields).
- **Terrain**: median slope ranges roughly 1.7–2.5%. The runtime's optional DEM
  conditioning backend was unavailable, so slope/risk proxies use the
  unconditioned DEM; the narrative and manifest record this status.
- **What mattered most**: strongest across-field peak-NDVI associations in 2023
  were organic matter (r = −0.58), GDD (r = −0.58), and soil pH (r = +0.39);
  available water capacity was the most frequent limiting soil component
  (6/10 fields), with a drier and hotter season than the baseline. These are
  screening associations across 10 fields, not causal proof.
- **Priorities**: `ia-r7`, `ia-r9`, and `ia-r2` are High; `ia-r5` and `ia-r4`
  are Medium; the remaining fields are Maintain. The heuristic rotation outlook
  projects 8 fields to Corn and 2 to Soybeans, with lower confidence on `ia-r4`.

## Reusing the workflow

The modules are importable without the CLI. A caller can:

- resolve a grower's farms with `inputs.resolve_grower_inputs(...)` (or one
  farm with `inputs.resolve_inputs(...)`)
- load layers with `inputs.load_*`
- compute soil scores with `soil_metrics.compute_soil_health(...)`
- summarize NDVI with `ndvi_metrics.summarize_target_year(...)` or
  `ndvi_metrics.farm_ndvi_curve(...)`
- compute weather baselines with
  `weather_metrics.compute_field_year_weather(...)`,
  `compute_farm_yearly_weather(...)`, and `compute_cumulative_precipitation(...)`
- build actions, variable importance, and narrative with
  `narrative.build_field_actions(...)`, `narrative.build_variable_importance(...)`,
  and `narrative.build_narrative(...)`
- render figures with the builders in `plotting.py`

`row_crop_dashboard.prepare(...)` returns a `PreparedDashboard` with all frames
and figures inputs, and `write_outputs(...)` renders the HTML, CSVs, and
manifest. Keep the score formulas centralized in `soil_metrics.py` so the
dashboard, manifest, and docs agree.

## Extension points

- Change the analysis year or baseline with `--year`, `--baseline-start`, and
  `--baseline-end`; labels and manifest fields follow automatically. Use
  `--farm` to analyze a single farm instead of all farms under the grower.
- Add map layers in `map_panel.LAYER_SPECS` (and the matching payload field);
  add the columns to `PreparedDashboard.fields` first.
- Adjust Soil Health Score weights or thresholds only in `soil_metrics.py` and
  update its docstring, tests, and the formula panel text.
- Add new decision rules in `narrative.build_field_actions`; keep the rationale
  strings so the scorecard and narrative explain each tier.
- Add new supporting CSVs in `write_outputs` so every chart on the page has an
  auditable table beside it.
