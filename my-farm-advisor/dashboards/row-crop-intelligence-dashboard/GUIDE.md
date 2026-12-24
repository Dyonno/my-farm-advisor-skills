# Row Crop Intelligence Dashboard Guide

## What the page is for

This grower-level dashboard answers an agricultural investigation question for
one grower and one analysis year:

> **How did soil water/nutrient constraints, crop differences, and the hot/dry
> 2023 season relate to canopy development — and what should be investigated
> first?**

It is an evidence-building tool, not a yield predictor. The presentation is
built around **show, don’t tell** and **progressive disclosure**:

1. **Overview** — a farmer should understand the season and identify priority
   fields in about 15–30 seconds: four indicators, a priority map, a
   crop-relative comparison and a short priority table.
2. **Investigation** — an agronomist selects one field: paired spatial maps,
   an integrated weather timeline, soil comparisons and one short recommended
   action.
3. **Evidence** — a relationship scatter with a compact evidence strip and a
   hypothesis matrix; statistical details are expandable.
4. **Methodology** — formulas, thresholds, sample rules, sources and dataset
   details live in a dialog behind one click, with a separate **Detailed data**
   dialog for tables and supporting charts.

By default every farm under `growers/<grower>/farms/` is discovered and all of
their fields are analyzed together (pass `--farm` to restrict to one farm).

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
- rotation outlook → `<farm>_crop_rotation.csv` (optional, context only)
- NDVI scenes → each field's `satellite/sentinel/manifest.json`

Each Sentinel scene's `ndvi_tif` path is read relative to the runtime root. If
the manifest path is missing, the loader falls back to the year folder's
`sentinel_<YYYYMMDD>_ndvi.tif`. Scene statistics are computed from the valid
masked pixels of each raster.

## Metrics

### NDVI and canopy metrics

- **Scene mean**: mean of finite, unmasked pixels in the Sentinel NDVI raster.
- **Usable scene**: at least one valid pixel and `valid_pct >=
  --ndvi-min-valid-pct` (default 10%). Low-valid scenes are excluded from NDVI
  metrics, charts, and narrative with a warning.
- **Peak NDVI**: maximum usable scene mean for the target year; the peak date
  is that scene's date.
- **Season mean NDVI**: mean of usable scene means whose month is April–October
  (falls back to all usable scenes if none fall in season).
- **Peak NDVI p95**: maximum scene-level 95th-percentile NDVI across usable
  target-year scenes.
- **Seasonal integral**: area under the NDVI curve interpolated **only between
  observed scenes**; no extrapolation beyond the observed scene window.
- **Post-peak decline**: observed peak to last post-peak scene, expressed per
  30 days (`post_peak_decline_per_30d`, positive magnitude) with scene count
  and days.
- **Canopy persistence**: days at `>= 80%` of peak NDVI; censored (marked `+`)
  when the canopy is still above threshold at the last usable scene and
  recorded in `canopy_persistence_censored`.
- **Within-field IQR** (from the spatial module): IQR of the within-field
  median NDVI surface across usable scenes.

### Observation confidence and suppression

Each field receives **High / Medium / Low** observation confidence from a
0–100 score combining usable scene count (maximum at 8+ scenes), observed
window span, peak bracketing (scenes both before and after peak), median valid
pixel coverage, and low-valid exclusions.

Low-confidence fields (fewer than 5 usable scenes, or an unbracketed peak at
sparse cadence) have post-peak decline, canopy persistence, and related
persistence fields **suppressed at source**:
`post_peak_metric_status = suppressed_low_confidence`, values NaN, and the
field is flagged. Peak NDVI and seasonal integral remain. Low-confidence fields
are routed to **Verify** rather than production investigation.

### Crop-relative performance

Every field is compared only with fields growing the same dominant CDL crop:

- `crop_peak_median` and `crop_season_mean_median` — same-crop medians.
- `crop_peak_ndvi_dev` = field peak − same-crop median peak.
- `crop_season_mean_ndvi_dev` = field season mean − same-crop median.
- `crop_peak_rank` — within-crop rank.
- `crop_performance_label` — Above crop median / Near crop median / Below crop
  median / Descriptive only (small corn sample).

Crop-relative peak deviation replaces whole-farm peak ranking as the primary
canopy comparison. Corn (n=3) is described but never treated as a crop-specific
statistical sample.

### Materiality priorities

The overview does not flag a field merely because it is slightly below its
crop median. Priority classification is centralized in `narrative.py`:

| Category | Colour | Rule |
| --- | --- | --- |
| **Verify** | Purple | Low observation confidence or `<5` usable scenes |
| **Priority** | Red | Persistent low-canopy area `≥15%`, or crop-relative peak `≤−0.05` NDVI, or `≥3` moderate signals |
| **Concern** | Amber | At least one moderate signal |
| **Positive benchmark** | Green | Crop-relative peak `≥+0.025` with adequate observation confidence |
| **Monitor** | Grey | No material trigger; soil-score limitation alone stays in field detail/data |

Moderate signals are:

- crop-relative peak `≤−0.025` NDVI;
- within-field IQR `≥ same-crop median + 0.05`;
- post-peak decline `≥ same-crop median + 0.02 NDVI/30 d`;
- persistent low-canopy area `≥ max(8%, Q75)`.

Low-confidence fields always get **Verify** first. A near-median peak difference
never triggers a production concern by itself. Thresholds are recorded in
`manifest.json` (`summaries.materiality_validation`) with a near-median guard
check and strict/looser sensitivity counts. The overview priority table shows
all Verify / Priority / Concern fields plus the single top Positive benchmark;
the full field evidence register lives behind **Detailed data**.

### Weather and climate baseline

All years use a fixed **April 1 – October 31** season (214 days):

- **Precipitation**: `PRECTOTCORR` clipped at zero, summed over the season.
- **GDD**: daily `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)`, summed.
- **Heat days**: days with `T2M_MAX >= 30 °C`; **extreme heat** `>= 35 °C`.
- **Heavy rain days**: precipitation `>= 25 mm`.
- **Dry spell**: `>= 7` consecutive observed days with `< 1 mm` rain.
- **Coverage**: observed season days / 214.

The 30 °C and 35 °C thresholds are **temperature exposure indicators**, not
crop- or stage-specific heat-stress criteria. The overview indicators compare
2023 with the full 2021–2025 baseline (e.g. rainfall 509 mm vs 617 mm reference;
extreme-heat days 11.9 vs 5.7). The reference excluding the target year is
retained in detailed data/methodology and in the H3 interval evidence. The
cumulative precipitation chart compares the target year's accumulation from
April 1 against the baseline mean and min–max envelope by season day.

The runtime has only **three distinct seasonal weather profiles** across the
ten fields, so cross-field weather inference is suppressed; weather is assessed
temporally through scene intervals and timelines.

### Spatial structure and persistence

`spatial_metrics.py` computes per-scene spatial statistics only for fields
whose usable target-year scenes share the same raster grid (width, height, CRS,
and affine transform):

- Per scene: median, P10/P90, IQR, crop-relative benchmark (80% of crop peak),
  percent area below benchmark, valid pixels/percentage, and developed / above
  peak flags.
- A cell is **persistent low** when below the benchmark in `>= 60%` of
  qualifying canopy-developed observations (`>= 3` scenes).
- **Stress-induced low area** is low after peak but not before; **chronic
  persistence** is persistent low area as a share of the field.
- Fields without at least three aligned canopy-developed scenes are marked
  `spatial_available = False` with an unavailable reason.

The Field investigation tab shows two inline SVG maps on the same extent:
within-field canopy NDVI and persistent low-canopy areas, with synchronized
cell hover. Fields without aligned surfaces show `No aligned spatial surface
for this field.` Soil and terrain are field-level context only (not aligned
pixel-by-pixel), shown in the soil characteristics chart.

### Soil Health Score

The score is a transparent 0–100 weighted composite of seven components:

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

- **Missing components**: omitted and remaining weights renormalized;
  `soil_health_coverage_pct` records available weight.
- **Largest soil score limitation**: component with largest weighted gap,
  `weight × (100 - component_score)`. This is score accounting, not a
  demonstrated production constraint.
- **Potential production constraint**: only labelled where a low component
  (`score < 70`, gap `>= 5` weighted points) coincides with weak crop-relative
  canopy, unusually fast post-peak decline, or high persistent low-canopy area,
  with adequate observation confidence.
- The score formulas live in `soil_metrics.py` and appear in the Methodology
  dialog and manifest.

### Crop history and rotation outlook

`summarize_crop_history` picks the dominant CDL crop by pixel count per
field-year up to the analysis year, recomputing purity as
`100 × dominant_pixels / total_pixels`. The crop-history heatmap appears in
Detailed data. Rotation outlook is retained in outputs and context only; next
crop prediction is removed from the primary scorecard and main views.

### Relationships, hypotheses, and sample rules

`relationships.py` enforces sample-size guardrails:

| Complete pairs | Allowed analysis |
| ---: | --- |
| `>= 6` | Pearson and Spearman correlation, leave-one-out sensitivity, low-confidence exclusion sensitivity |
| 4–5 | Descriptive scatter and medians only; no correlation coefficient |
| `< 4` | Descriptive summaries only |
| Corn (n=3) | Descriptive comparison only; never a crop-specific correlation or trend line |

- Correlations also require at least seven pairs for leave-one-out checks.
- Explanatory variables are **not ranked by correlation strength**.
- The Relationship analysis tab shows a compact evidence strip — correlation,
  result excluding low-confidence field(s), sample size and evidence status
  (Stable / Sensitive / Descriptive only) — plus one explanatory sentence and
  expandable statistical details.
- The hypothesis matrix maps plain-language questions to the relationship chart
  or timeline. H1/H2/H4 configure the scatter; H3 switches to the Field
  investigation timeline and reveals its interval evidence and stage caveat.
- H1: greater AWC → smaller post-peak decline and longer persistence.
- H2: higher Soil Health Score → stronger crop-relative canopy.
- H3: post-peak scene intervals following dry or `>= 35 °C` exposure show faster
  NDVI decline. The stage/timing check downgrades to **Partially supported /
  Low** when stressed intervals start much earlier and at much higher NDVI than
  unstressed intervals and no early unstressed control exists.
- H4: stronger crop-relative performance → lower within-field IQR and
  persistent low area (expected direction negative).

### Priority actions and detailed categories

`narrative.build_field_actions` assigns the materiality category, primary
signal, evidence, short action (≤20 words) and detailed action for every field.
`narrative.build_recommendations` also keeps four detailed categories for
export and the Detailed data dialog:

- **Production investigation** — Priority/Concern fields.
- **Soil score limitation** — largest weighted gap `>= 6` points.
- **Potential production constraint** — low soil component(s) alongside
  material canopy/spatial evidence (exploratory, not causal).
- **Data verification** — Verify fields (low observation confidence).

## Reading the dashboard

### Farm overview

- **Indicators**: four compact reference visuals — rainfall, extreme-heat days,
  average peak canopy, imagery confidence.
- **Farm map**: defaults to Investigation priority categories with text labels
  and legend; layer buttons switch to crop-relative canopy, AWC, organic matter,
  within-field variability, persistent low area, Soil Health Score or median
  slope. Drag to pan, scroll/buttons to zoom, home to fit. Clicking a field or
  label opens its Field investigation.
- **Crop-relative canopy**: diverging bars sorted by peak NDVI deviation from
  same-crop median. Purple hatched clipped bar marks low-confidence `ia-r2`; the
  axis scale is based on adequately observed fields.
- **Investigation priorities**: one row per actionable field with status,
  primary signal and one next action; click a row to open the field.

### Field investigation

Field selector in the top bar updates every panel. Four metrics show peak NDVI,
crop median, persistent low area and Soil Health Score with short context.
Below:

1. Paired spatial maps (canopy + persistent low) with linked cell hover; an
   explicit unavailable state when aligned rasters are missing.
2. Three-panel seasonal timeline on a shared Apr 1–Oct 31 axis: NDVI vs crop
   peers, rainfall or cumulative deficit, daily maximum temperature with 30/35 °C
   reference lines; observed points, interpolation between observations only, no
   extrapolation; dry spans and ≥35 °C periods shaded; synced hover.
3. Soil characteristics comparison chart with selected-field dot, farm median
   marker and target bands (pH 6.0–7.0; slope ≤2% screening band).
4. Recommended action (≤20 words) with expandable evidence.

### Relationship analysis

Select explanatory and response variables; the chart and evidence strip update
together with the active crop. Descriptive-only pairs show points/medians and
no trend line. The evidence strip shows correlation, without-low-confidence
result, sample size and evidence status. The hypothesis matrix configures the
chart or timeline when a question is selected. All statistical caveats are
revealed in the expandable evidence details; detailed guardrails live in
Methodology.

### Dialogs

- **Methodology** includes data sources, formulas, materiality thresholds,
  coverage, warnings, limitations and identifiers/timestamp.
- **Detailed data** includes canopy metrics table, field evidence register,
  soil inputs, weather baseline, recommendation categories and supporting
  charts.

## Worked example: ia-demo-grower, 2023

The default Iowa demo run covers 10 fields and 6,409.2 acres in Kossuth County,
Iowa:

- **Overview indicators**: seasonal rainfall **509 mm** (↓17% vs 617 mm
  reference), extreme-heat days **11.9** vs 5.7 reference (↑108%), average peak
  canopy **0.64 NDVI** (0.52–0.69 range), imagery confidence **9/10** medium or
  high (Low: `ia-r2`).
- **Crop mix (2023 CDL)**: 7 Soybeans, 3 Corn; dominant-crop purity 96.8–99.6%.
- **NDVI**: 80 usable 2023 scenes out of 81. Average peak NDVI 0.638, led by
  `ia-r5` (0.689) and lowest on `ia-r2` (0.517). Observation confidence is High
  7, Medium 2, Low 1 (`ia-r2`, 4 usable scenes, peak unbracketed; decline and
  persistence suppressed).
- **Weather**: 2023 precipitation 509 mm (−17% vs full baseline 616.6 mm;
  −21% vs reference excluding 2023, 643.5 mm). GDD 1,955.6 (+6.5% vs full
  baseline; +8.3% vs excluding-2023 mean 1,805.6). Extreme-heat days 11.9 vs
  5.7 (4.2 excluding 2023). Only 3 distinct field weather profiles exist.
- **Spatial**: persistence available on 8/10 fields; `ia-r5` and `ia-r8` lack a
  shared aligned grid. Five fields have 3 developed aligned scenes (Medium
  persistence confidence); `ia-r6` and `ia-r10` have 2 (Low); `ia-r2` has 1 and
  is Low observation confidence. `ia-r9` has **29.9% persistent low-canopy area**
  (45.1% stress-induced), IQR 0.247; `ia-r10` has IQR 0.222 and decline 0.30
  NDVI/30 d but persistent low area unavailable (2 developed scenes).
- **Soil**: average Soil Health Score 79.3/100. `ia-r3` leads at 88.5; `ia-r9`
  is lowest at 66.2. All ten fields are `Poorly drained` and `moderate` erosion
  risk. AWC is the largest score limitation on 6/10 fields, drainage on 3,
  organic matter on 1 (`ia-r5`). Only `ia-r9` combines a low component with
  canopy/spatial evidence to make a potential production constraint (Organic
  matter; Available water capacity, still exploratory).
- **Materiality priorities**:
  - **Verify** `ia-r2` — Only 4 usable scenes → Verify canopy observations.
  - **Priority** `ia-r9` — 29.9% persistent low-canopy area → Inspect affected zones and compare soil moisture with stronger areas.
  - **Concern** `ia-r10` — High canopy variability (IQR 0.22) → Check establishment uniformity and compare canopy variability across the field.
  - **Positive benchmark** `ia-r5` — Highest relative peak NDVI → Review successful practices.
  - `ia-r1` is also positive in the comparison chart (+0.025) but not in the top overview row; `ia-r3`, `ia-r4`, `ia-r6`, `ia-r7`, `ia-r8` are Monitor on overview (soil-score gaps remain in detailed data).
- **Materiality validation**: near-median peak fields (`ia-r3`, `ia-r4`,
  `ia-r6`, `ia-r7`, `ia-r8`, `ia-r9`, `ia-r10`) produce no peak-only flags;
  `ia-r10` is flagged by high IQR and faster decline, `ia-r9` by persistent low
  area. Stricter thresholds change `ia-r1`; looser thresholds change `ia-r8`
  and `ia-r10` — documented in `manifest.json`.
- **Hypotheses**:
  - **H1 Unsupported / Low** — AWC vs post-peak decline r=+0.04 (n=9); vs
    persistence r=−0.05 (n=9); no meaningful directional signal.
  - **H2 Partially supported / Low–moderate** — Soil Health Score vs
    crop-relative season mean r=+0.23 (n=10; Soybeans r=+0.29, n=7), but vs
    crop-relative peak r=−0.11 (n=10), sensitive to individual fields.
  - **H3 Partially supported / Low** — stressed post-peak intervals decline
    faster (median −0.233/30 d, n=22) than unstressed (−0.004/30 d, n=10), but
    stressed intervals start at median NDVI 0.60 (Aug 22) vs 0.10 (Oct 21) and
    all intervals starting above 0.25 NDVI were stressed; senescence
    confounding.
  - **H4 Partially supported / Low** — within-field IQR vs crop-relative peak
    r=+0.31 (n=8), LOO −0.59 to +0.43, excluding `ia-r2` flips to −0.59;
    Soybeans r=−0.60 (n=6).
- **Relationship example**: Organic matter vs peak NDVI — correlation −0.58,
  excluding `ia-r2` −0.17, n=10, evidence Sensitive; “The apparent relationship
  weakens considerably when ia-r2 is removed.”
- **Terrain**: median slope ranges roughly 1.7–2.5%. The optional DEM
  conditioning backend was unavailable, so slope/risk proxies use the
  unconditioned DEM.

## Reusing the workflow

The modules are importable without the CLI. A caller can:

- resolve a grower's farms with `inputs.resolve_grower_inputs(...)` (or one
  farm with `inputs.resolve_inputs(...)`)
- load layers with `inputs.load_*`
- compute soil scores with `soil_metrics.compute_soil_health(...)`
- summarize NDVI with `ndvi_metrics.summarize_target_year(...)`,
  `ndvi_metrics.add_crop_relative_metrics(...)`, and
  `ndvi_metrics.farm_ndvi_curve(...)`
- compute spatial structure with `spatial_metrics.compute_spatial_metrics(...)`
- compute weather baselines with
  `weather_metrics.compute_field_year_weather(...)`,
  `compute_farm_yearly_weather(...)`, and `compute_cumulative_precipitation(...)`
- build the relationship matrix and verdicts with
  `relationships.build_relationship_matrix(...)` and
  `relationships.evaluate_hypotheses(...)`
- build materiality priorities, actions, recommendations and narrative with
  `narrative.build_field_actions(...)`, `narrative.materiality_sensitivity(...)`,
  `narrative.build_recommendations(...)`, and `narrative.build_narrative(...)`
- render figures with `plotting.py`, and browser panels with
  `timeline_panel.py`, `relationship_panel.py`, `spatial_panel.py`, and
  `map_panel.py`.

`row_crop_dashboard.prepare(...)` returns a `PreparedDashboard` with all frames,
payloads, and figures inputs, and `write_outputs(...)` renders the HTML, CSVs,
and manifest. Keep score formulas centralized in `soil_metrics.py`, sample rules
in `relationships.py`, and materiality thresholds in `narrative.py`.

## Extension points

- Change the analysis year or baseline with `--year`, `--baseline-start`, and
  `--baseline-end`; labels and manifest fields follow automatically. Use
  `--farm` to analyze one single farm.
- Add map layers in `map_panel.LAYER_SPECS` (and the matching payload field);
  add the columns to `PreparedDashboard.fields` first.
- Adjust Soil Health Score weights or thresholds only in `soil_metrics.py` and
  update its docstring, tests, and the Methodology dialog.
- Adjust sample-size guardrails or hypothesis rules only in `relationships.py`
  and update tests and docs.
- Adjust materiality thresholds only in `narrative.MATERIALITY_THRESHOLDS`; the
  manifest sensitivity report and analytics update automatically.
- Add new decision rules in `narrative.build_field_actions` and
  `build_recommendations`; keep evidence and short-action strings aligned.
- Export new supporting CSVs in `write_outputs` so every chart has an auditable
  table beside it.
