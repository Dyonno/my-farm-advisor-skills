# Row Crop Intelligence Dashboard Guide

## What the page is for

This grower-level dashboard answers an agricultural investigation question for
one grower and one analysis year:

> **How did soil water/nutrient constraints, crop differences, and the hot/dry
> 2023 season relate to canopy development — and what should be investigated
> first?**

It is an evidence-building tool, not a yield predictor. It tests explicit
hypotheses, reports confidence, separates score accounting from production
claims, and turns the result into field-specific next checks.

By default every farm under `growers/<grower>/farms/` is discovered and all of
their fields are analyzed together (pass `--farm` to restrict to one farm). The
page is organised as a five-section investigation plus an executive brief and
methodology appendix:

1. Header, KPI band, and **executive brief** answering What happened? / What
   might explain it? / How confident are we? / What should be investigated
   next?, followed by four explicit hypothesis cards (H1–H4).
2. **01 / Farm overview** — field-boundary map with selectable metric layers,
   interpretation, and the crop-relative field portfolio scorecard.
3. **02 / Crop performance and variability** — NDVI curves, crop-relative
   deviation, CDL history, within-field variability, chronic vs stress-induced
   low-canopy area, canopy metrics with observation confidence, and the
   field-linked spatial pattern explorer.
4. **03 / Environmental influences** — field-linked NDVI/rainfall/temperature
   timeline, the H3 weather-timing verdict, seasonal precipitation/GDD,
   cumulative precipitation, and the 5-year baseline table.
5. **04 / Soil constraints and relationships** — largest soil score limitation,
   score limitation vs production constraint, weighted soil components,
   formula, relationship explorer with sample-size guardrails, sensitivity
   findings, and the raw soil-input table.
6. **05 / Management priorities** — Production investigation, Soil score
   limitation, Potential production constraint, and Data verification lists,
   plus the field-level action sequence and "Recommended investigation by
   field".
7. Expandable **Methodology, sample rules & data notes** and limitations.

The default analysis year is 2023 with a 2021–2025 weather baseline; both are
CLI options. A crop selector (**All crops / Soybeans / Corn**) filters crop
rows, map fields, relationship traces, and recommendation counts.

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

### Observation confidence and low-confidence suppression

Each field receives **High / Medium / Low** observation confidence from a
0–100 score combining usable scene count (maximum at 8+ scenes), observed
window span, peak bracketing (scenes both before and after peak), median valid
pixel coverage, and low-valid exclusions.

Low-confidence fields (e.g. fewer than 5 usable scenes or an unbracketed peak
at sparse cadence) have post-peak decline, canopy persistence, and related
persistence metrics **suppressed at source**:
`post_peak_metric_status = suppressed_low_confidence`, values NaN, and the
field is flagged in the canopy table, scorecard, and recommendations. Peak
NDVI and seasonal integral remain. Low-confidence fields are excluded from
production-investigation triggers and get a Data verification recommendation
instead.

### Crop-relative canopy performance

Every field is compared only with fields growing the same dominant CDL crop:

- `crop_peak_median` and `crop_season_mean_median` — same-crop medians.
- `crop_peak_ndvi_dev` = field peak − same-crop median peak.
- `crop_season_mean_ndvi_dev` = field season mean − same-crop median.
- `crop_peak_rank` — within-crop rank.
- `crop_performance_label` — Above crop median / Near crop median / Below crop
  median / Descriptive only (small corn sample).

Crop-relative peak deviation replaces whole-farm peak ranking as the primary
canopy comparison. Corn (n=3) is described but never ranked or correlated as a
crop-specific statistical sample.

### Weather and climate baseline

All years use a fixed **April 1 – October 31** season (214 days) so fields,
years, and growers are comparable. Per field-year:

- **Precipitation**: `PRECTOTCORR` clipped at zero, summed over the season.
- **GDD**: daily `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)`, summed.
- **Heat days**: days with `T2M_MAX >= 30 °C`.
- **Extreme heat days**: days with `T2M_MAX >= 35 °C`.
- **Heavy rain days**: days with precipitation `>= 25 mm`.
- **Dry spell**: `>= 7` consecutive observed days with `< 1 mm` rain.
- **Coverage**: observed season days / 214.

The 30 °C and 35 °C thresholds are **temperature exposure indicators**, not
crop- or stage-specific heat-stress criteria. Farm-year values are the mean
across reporting fields. The dashboard compares the target year with both the
full baseline mean and the **reference excluding the target year** (2021–2025
baseline; reference excluding 2023 uses 2021, 2022, 2024, 2025). The cumulative
precipitation chart compares the target year's accumulation from April 1
against the baseline mean and min–max envelope by season day.

The runtime has only **three distinct seasonal weather profiles** across the
ten fields, so cross-field weather inference is suppressed
(`cross_field_weather_inference = suppressed_small_profile_count`). Weather is
assessed temporally through scene intervals and timelines, not by correlating
field weather values across fields.

### Spatial structure and persistence

`spatial_metrics.py` computes per-scene spatial statistics only for fields
whose usable target-year scenes share the same raster grid (width, height, CRS,
and affine transform):

- Per scene: `spatial_median_ndvi`, `spatial_p10_ndvi`, `spatial_p90_ndvi`,
  `spatial_iqr_ndvi`, `crop_benchmark_ndvi` (80% of the crop peak benchmark),
  `pct_below_crop_benchmark`, valid pixels and percentage, and whether the
  scene is canopy-developed (`>= 65%` of benchmark) and above/following peak.
- A cell is **persistent low** when below the crop-relative benchmark in
  `>= 60%` of qualifying canopy-developed observations (`>= 3` scenes).
- **Stress-induced low area** is low after peak but not before; **chronic
  persistence** is persistent low area as a share of the field.
- Fields without at least three aligned canopy-developed scenes are marked
  `spatial_available = False` with **Spatial persistence unavailable** and a
  reason (e.g. usable scenes do not share a common raster grid).

The spatial explorer displays a downsampled 28×28 within-field surface (SVG
cells; chronic cells highlighted) with field metadata, soil context (dominant
soil, drainage, AWC, organic matter, slope), and clarity that soil/terrain are
aligned at field level only, not pixel-by-pixel. Fields without an aligned
surface show an explicit unavailable message.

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
- **Largest soil score limitation**: the component with the largest weighted
  gap, `weight × (100 - component_score)`, reported with its component score
  and weighted gap points. This is **score accounting**, not a demonstrated
  production constraint.
- **Potential production constraint**: only labelled where a low component
  (score `< 70`, gap `>= 5` weighted points) coincides with weak crop-relative
  canopy, unusually fast post-peak decline, or high persistent low-canopy
  area, with adequate observation confidence.
- The formulas live in `soil_metrics.py` and are repeated on the dashboard and
  in `manifest.json`.

### Crop history and rotation outlook

`summarize_crop_history` picks the dominant CDL crop by pixel count per
field-year up to the analysis year, recomputing purity as
`100 × dominant_pixels / total_pixels`. The crop-history heatmap shows 2019–2023
with dominant crop and purity in each cell. The heuristic rotation outlook is
retained in outputs and context only; **next-crop prediction is not part of the
primary scorecard**.

### Explicit hypotheses, relationships, and sample rules

`relationships.py` enforces sample-size guardrails:

| Complete pairs | Allowed analysis |
| ---: | --- |
| `>= 6` | Pearson and Spearman correlation, leave-one-out sensitivity, low-confidence exclusion sensitivity |
| 4–5 | Descriptive scatter and medians only; no correlation coefficient |
| `< 4` | Descriptive summaries only |
| Corn (n=3) | Descriptive comparison only; never a crop-specific correlation or trend line |

- Correlations also require at least seven pairs for leave-one-out checks.
- Explanatory variables are **not ranked by correlation strength**. The page
  reports prespecified pairs and their sensitivity, not a "most important
  variable" leaderboard.
- Default exploratory X variables: Soil Health Score, available water capacity,
  organic matter, pH, CEC, drainage score, median slope, within-field IQR,
  persistent low area, and stress-induced low area. Y variables include
  crop-relative peak/season-mean deviation, peak and season mean NDVI, post-peak
  decline, canopy persistence, within-field IQR, and persistent low area.
- Hypothesis cards report **Supported / Partially supported / Unsupported /
  Insufficient evidence**, confidence, evidence bullets, caveats, and sample
  rule.

Hypothesis definitions:

- **H1** — greater AWC → smaller post-peak decline and longer persistence
  (directional signals are declared to support when correlation sign matches
  the expected direction with `|r| >= 0.20`, survive leave-one-out, and are not
  reversed by low-confidence exclusion).
- **H2** — higher Soil Health Score → stronger crop-relative canopy.
- **H3** — post-peak intervals following dry or `>= 35 °C` exposure show
  faster NDVI decline than unstressed post-peak intervals. Only
  `phase == "post_peak"` intervals are used. A phenology/stage check flags when
  stressed intervals start much earlier and at much higher NDVI than unstressed
  intervals and no early unstressed control exists; the verdict is downgraded
  to **Partially supported / Low** when confounded with normal senescence.
- **H4** — stronger crop-relative performance → lower within-field IQR and
  less persistent low-canopy area (signals declared to oppose when higher
  performance would require lower variability).

### Priority actions and recommendation categories

`narrative.build_field_actions` assigns `High`, `Medium`, or `Maintain` tiers
and field-specific next checks from crop-relative and spatial evidence:

- **Production investigation trigger**: unusually fast crop-relative decline
  (`post_peak_decline_per_30d >= same-crop median + 0.02 NDVI/30 d`) together
  with a weak crop-relative peak (`<= -0.025` NDVI) or high persistent
  low-canopy area (`>= max(8%, Q75)`). Low-confidence fields are excluded.
- **Data verification trigger**: Low observation confidence (or fewer than 5
  usable scenes); the field is flagged for scene/cloud-mask verification
  before any production interpretation.
- **Soil score limitation trigger**: largest weighted soil score gap `>= 6`
  points; labelled as score accounting only.
- **Potential production constraint**: requires the ceiling conditions above
  and matching low component scores; still exploratory, not causal.

`narrative.build_recommendations` returns four explicit lists — **Production
investigation**, **Soil score limitation**, **Potential production
constraint**, and **Data verification** — each with field, crop, priority,
trigger, evidence, confidence, and next check. A field can appear in more than
one category when different evidence applies. The executive summary draws its
"what next" answer from the first item in each non-empty category.

## Reading the dashboard

### Header, executive brief, and hypotheses

The header gives grower/farm/year chips, acres, field count, average peak
NDVI, average Soil Health Score, target-season weather, and data coverage. The
executive brief answers four questions in four cards:

- **What happened?** target-season precipitation and ≥35 °C days versus the
  full reference and the reference excluding 2023; crop mix; observed peak NDVI
  range.
- **What might explain it?** H1–H4 verdicts, crop-relative comparison and
  observation-confidence caveat, and the leading/lagging adequately observed
  fields on crop-relative canopy.
- **How confident are we?** observation-confidence counts and low-confidence
  fields; only three distinct weather profiles so weather evidence is temporal;
  spatial persistence coverage.
- **What should be investigated next?** first data-verification, production,
  potential-constraint, and soil-score-limitation checks.

Hypothesis cards show the verdict badge, confidence, summary, evidence bullets,
and expandable caveats. The H3 card and weather-section verdict carry the same
stage/timing caveat.

### 01 / Farm overview

- **Field-boundary map**: drag to pan, scroll or use +/- to zoom, home to fit.
  Layer buttons switch between crop-relative NDVI deviation, available water
  capacity, organic matter, within-field IQR, persistent low area, Soil Health
  Score, median slope, and acreage. Hover shows crop, CDL purity, acres, peak
  NDVI, crop-relative deviation, soil score, and layer value. Clicking a field
  updates the linked scorecard label, timeline, and spatial explorer.
- **Field portfolio scorecard**: crop-relative peak/season metrics, confidence,
  spatial availability, soil score, largest score limitation, and action
  priority. Rows are clickable; the crop selector filters rows.

### 02 / Crop performance and variability

- **NDVI seasonal curves**: observed scene means per field, not daily
  interpolation; a field-focus dropdown isolates one field.
- **Crop-relative peak NDVI deviation**: bars show peak minus same-crop median,
  coloured by crop, hover for crop rank and confidence.
- **CDL crop history (2019–2023)**: field × year heatmap with purity labels.
- **Within-field canopy variability**: P10 / median / P90 ranges by field with
  IQR hover.
- **Chronic vs stress-induced low-canopy area**: persistent low area compared
  with low area appearing only after peak.
- **Canopy metrics table**: peak (date), crop-relative deviation, seasonal
  integral, post-peak decline/30 d, persistence, within-field IQR, observation
  confidence badge, and suppression flags.
- **Spatial pattern explorer**: selected-field P10/median/P90, IQR, area below
  crop-relative benchmark, chronic and stress-induced low area, persistence
  confidence, soil and terrain context, and the 28×28 cell surface with chronic
  cells highlighted. Unavailable fields show `No aligned spatial surface...`.

### 03 / Environmental influences

- **Field-linked timeline**: three stacked panels share a date axis:
  - **NDVI**: dashed interpolated line **only between observed scenes** (never
    extrapolated), distinct observed Sentinel markers, same-crop peer benchmark
    with peer count on hover, selected-field peak marker, and the selected
    field's crop; the default field prefers a spatial-available field with the
    strongest crop-relative canopy.
  - **Rainfall**: daily rainfall bars plus optional cumulative rainfall deficit
    toggle (hides rainfall bars and updates the axis title to `Deficit (mm)`).
  - **Temperature**: daily maximum temperature with `>= 35 °C` exposure markers.
  - The shared visible date axis is fixed to Apr 1–Oct 31; any out-of-season
    observed scenes remain outside the visible range rather than extrapolated.
  - the timeline field selector, map, scorecard rows, and metric table all
    update the same selected field.
- **H3 weather-timing verdict**: verdict, confidence, interval contrast
  (stressed vs unstressed medians), and phenology caveat.
- **Seasonal precipitation & GDD by year**: bars/line for the baseline years
  against reference means, target year highlighted.
- **2023 cumulative precipitation vs baseline**: target accumulation against
  the baseline mean and min–max band.
- **5-year growing-season baseline table**: precipitation, anomalies, GDD, heat
  days, extreme heat days, heavy-rain days; target year highlighted.
- **Weather profile table**: distinct field weather profiles with field counts
  and the cross-field inference suppression note.

### 04 / Soil constraints and relationships

- **Largest soil score limitation by field**: horizontal stacked/limiting
  display making clear which component contributes the largest weighted gap.
- **Score limitation vs production constraint**: explains the terminology and
  lists where canopy/weather/spatial evidence does or does not elevate a score
  limitation into a potential production constraint.
- **Soil Health Score components**: stacked weighted points summing to the
  score; hover shows component score, raw input, and weighted points.
- **Formula panel**: every component, weight, and normalization.
- **Exploratory relationships with sample-size guardrails**: X/Y selectors,
  crop filter, Pearson/Spearman, sample size, leave-one-out range, exclusion
  sensitivity, and a plot that shows a trend line only when correlation is
  allowed; Corn shows points and descriptive counts only with no trend line.
- **Pre-specified sensitivity findings**: key prespecified pairs with `n`,
  Pearson/Spearman, LOO range, most influential field, low-confidence exclusion
  result, and whether the sign flipped.
- **Soil inputs table**: field, crop, raw OM / pH / AWC / CEC / drainage / slope,
  component scores, soil health score, limiting component, and weighted gap.

### 05 / Management priorities

Four recommendation sections (**Production investigation**, **Soil score
limitation**, **Potential production constraint**, **Data verification**) with
counts, field/crop/priority, trigger, evidence, confidence, and next check.
Below them are the field-level action sequence table and the
"Recommended investigation by field" table with recommended action text and
rationale. Recommendation counts respect the crop selector.

## Worked example: ia-demo-grower, 2023

The default Iowa demo run covers 10 fields and 6,409.2 acres in Kossuth County,
Iowa:

- **Crop mix (2023 CDL)**: 7 Soybeans, 3 Corn; dominant-crop purity 96.8–99.6%.
- **NDVI**: 80 usable 2023 scenes out of 81 (one low-valid scene excluded).
  Average peak NDVI 0.638, led by `ia-r5` (0.689) and lowest on `ia-r2`
  (0.517). Observation confidence is High 7, Medium 2, Low 1; `ia-r2` is Low
  (4 usable scenes, peak not bracketed) so its post-peak decline and
  persistence are suppressed.
- **Weather**: 2023 season precipitation averaged 509 mm, −107 mm (−17%) versus
  the 2021–2025 baseline mean of 616.6 mm, and −134.3 mm (−21%) versus the
  reference excluding 2023 (643.5 mm). GDD reached 1,955.6 (+120, +6.5% vs the
  full baseline; +149.9, +8.3% above the excluding-2023 reference mean of
  1,805.6). Extreme-heat days averaged 11.9 versus 5.7 in the baseline (4.2
  excluding 2023). The baseline is anchored by wetter, cooler 2024 and 2025
  seasons. Only 3 distinct weather profiles exist across the 10 fields.
- **Spatial**: persistence available on 8/10 fields; `ia-r5` and `ia-r8` lack
  usable scenes on a shared aligned grid. Five fields (`ia-r1`, `ia-r3`,
  `ia-r4`, `ia-r7`, `ia-r9`) have 3 canopy-developed aligned scenes (Medium
  persistence confidence); `ia-r6` and `ia-r10` have only 2 (Low); and `ia-r2`
  has 1 (Low) and is also excluded from post-peak persistence by low
  observation confidence.
- **Soil**: average Soil Health Score 79.3 / 100. `ia-r3` leads at 88.5; `ia-r9`
  is lowest at 66.2. All ten fields are `Poorly drained` and `moderate` erosion
  risk. Available water capacity is the largest score limitation on 6 of 10
  fields, drainage class on 3, and organic matter on 1 (`ia-r5`). These are
  score limitations; only `ia-r9` combines a low component with weak canopy and
  spatial evidence, producing the sole **Potential production constraint**
  (`Organic matter; Available water capacity`, still exploratory).
- **Terrain**: median slope ranges roughly 1.7–2.5%. The optional DEM
  conditioning backend was unavailable, so slope/risk proxies use the
  unconditioned DEM; the narrative and manifest record this status.
- **Hypotheses**:
  - **H1 Unsupported / Low** — AWC vs post-peak decline (r = +0.04, n = 9) and
    persistence (r = −0.05, n = 9) show no meaningful directional signal;
    leave-one-out ranges straddle zero.
  - **H2 Partially supported / Low–moderate** — Soil Health Score vs
    crop-relative season mean is positive (r = +0.23, n = 10; Soybeans
    r = +0.29, n = 7), but vs crop-relative peak it is near zero/negative
    (r = −0.11, n = 10) and sensitive to individual fields.
  - **H3 Partially supported / Low** — post-peak stressed intervals decline
    faster (−0.233/30 d, n = 22) than unstressed intervals (−0.004/30 d, n = 10),
    but stressed intervals start at median NDVI 0.60 (Aug 22) versus 0.10
    (Oct 21) for unstressed and every interval starting above 0.25 NDVI was
    stressed; no early unstressed control exists, so the signal is confounded
    with phenology/senescence.
  - **H4 Partially supported / Low** — within-field IQR vs crop-relative peak
    (r = +0.31, n = 8) is sign-sensitive: leave-one-out −0.59 to +0.43 and it
    flips to −0.59 excluding low-confidence `ia-r2`. Soybeans alone shows
    r = −0.60 (n = 6).
- **Recommendations**: Production investigation 2 (`ia-r9`, `ia-r10`), Soil
  score limitation 5 (`ia-r2`, `ia-r4`, `ia-r5`, `ia-r7`, `ia-r9`), Potential
  production constraint 1 (`ia-r9`), Data verification 1 (`ia-r2`). Field-level
  priorities: `ia-r9` and `ia-r2` are High (production investigation and data
  verification respectively); `ia-r10`, `ia-r5`, `ia-r4`, and `ia-r7` are
  Medium; `ia-r1`, `ia-r3`, `ia-r6`, and `ia-r8` are Maintain.
- **Rotation outlook**: retained in outputs as heuristic context; the primary
  scorecard does not predict a next crop.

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
- build actions, recommendations, executive summary, and narrative with
  `narrative.build_field_actions(...)`, `narrative.build_recommendations(...)`,
  `narrative.build_executive_summary(...)`, and `narrative.build_narrative(...)`
- render figures with the builders in `plotting.py`, and browser panels with
  `timeline_panel.py`, `relationship_panel.py`, `spatial_panel.py`, and
  `map_panel.py`.

`row_crop_dashboard.prepare(...)` returns a `PreparedDashboard` with all frames,
payloads, and figures inputs, and `write_outputs(...)` renders the HTML, CSVs,
and manifest. Keep the score formulas centralized in `soil_metrics.py` so the
dashboard, manifest, and docs agree; keep sample rules centralized in
`relationships.py` so the browser and narrative apply the same thresholds.

## Extension points

- Change the analysis year or baseline with `--year`, `--baseline-start`, and
  `--baseline-end`; labels and manifest fields follow automatically. Use
  `--farm` to analyze a single farm instead of all farms under the grower.
- Add map layers in `map_panel.LAYER_SPECS` (and the matching payload field);
  add the columns to `PreparedDashboard.fields` first.
- Adjust Soil Health Score weights or thresholds only in `soil_metrics.py` and
  update its docstring, tests, and the formula panel text.
- Adjust sample-size guardrails or hypothesis rules only in `relationships.py`
  and update tests and the README/GUIDE tables.
- Add new decision rules in `narrative.build_field_actions` /
  `build_recommendations`; keep the rationale strings so the scorecard,
  recommendations, and narrative explain each trigger.
- Export new supporting CSVs in `write_outputs` so every chart on the page has
  an auditable table beside it.
