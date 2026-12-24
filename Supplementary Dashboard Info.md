# Supplementary Dashboard Info — Row Crop Intelligence Data Dashboard

## Project overview

This project delivers a grower-level **Row Crop Intelligence Data Dashboard**
built with Python and Plotly, reworked into an agricultural investigation. It
consolidates field boundaries, Sentinel-2 NDVI and within-field canopy
structure, NASA POWER growing-season weather, USDA CDL crop history, SSURGO
soil properties, and DEM terrain summaries into one presentation-ready page for
an Iowa grower.

- **Grower:** `ia-demo-grower` (Iowa)
- **Farms analyzed:** every farm discovered under the grower; the demo runtime
  currently has one farm, `ia-demo-farm`
- **Fields analyzed:** all 10 fields (6,409.2 acres) in Kossuth County, Iowa
- **Analysis year:** 2023
- **Weather baseline:** 2021–2025, fixed April 1–October 31 growing season,
  with the target year also compared against the reference excluding 2023
- **Reusable skill:** [`my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`](my-farm-advisor/dashboards/row-crop-intelligence-dashboard/README.md)
- **Hosted dashboard:** <https://dashboard.renfrewgrazing.com> (Cloudflare
  Access, email + PIN gated; the landing page links only to the Row Crop
  Intelligence dashboard, and the nine legacy dashboards were removed)
- **Generated runtime artifact:**
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023/ia-demo-grower_2023_row_crop_intelligence_dashboard.html`

The central investigation question is:

> **How did soil water/nutrient constraints, crop differences, and the hot/dry
> 2023 season relate to canopy development — and what should be investigated
> first?**

The page explicitly tests four hypotheses and reports each as **Supported**,
**Partially supported**, **Unsupported**, or **Insufficient evidence**:

| ID | Hypothesis | Primary evidence used |
| --- | --- | --- |
| H1 | Greater available water capacity sustained canopy vigour longer | AWC vs post-peak decline and canopy persistence, all fields and Soybeans |
| H2 | Higher Soil Health Scores translated into stronger canopies | Soil Health Score vs crop-relative peak and season-mean NDVI |
| H3 | Heat and rainfall deficits accelerated canopy decline | Post-peak NDVI change in scene intervals grouped by dry / ≥35 °C exposure |
| H4 | Better-performing fields showed less within-field variability | Crop-relative peak vs within-field IQR and persistent low area |

The analytical story is **integrated field intelligence for investigation and
prioritisation**: compare canopy performance within crop, layer in weather and
soil context, state confidence, separate score accounting from production
claims, and turn the result into field-specific next checks. It is not a
yield-prediction model and it does not rank explanatory variables by
correlation strength.

## Dataset description

All inputs are resolved from `DATA_PIPELINE_DATA_ROOT`; no raw datasets or
generated HTML are committed to Git. For `ia-demo-grower` / `2023`:

| Layer | Source / runtime files | Coverage and notes |
| --- | --- | --- |
| Field boundaries and inventory | Farm `boundary/field_boundaries.geojson`; `manifests/field-inventory.csv` | 10/10 fields; boundary `field_id` and inventory slug map to canonical `field_slug`. Multi-farm growers get `<farm>/<field>` slugs to keep keys unique. |
| Canopy / NDVI | Sentinel-2 NDVI rasters listed in each field's `satellite/sentinel/manifest.json` | 81 target-year scenes across 10 fields; 80 usable, 1 low-valid scene excluded (<10% valid pixels). Per-field usable scenes range from 4 (`ia-r2`) to 9. Scene-level mean of valid masked pixels; observed-location only, no extrapolation. |
| Spatial NDVI structure | Same Sentinel NDVI rasters, read per pixel only when usable scenes share an aligned grid (width, height, CRS, affine transform) | 8/10 fields have aligned spatial persistence (`ia-r5` and `ia-r8` do not share a common grid). Per-scene P10/median/P90, IQR, share below the crop-relative benchmark, canopy-developed flag, and persistent-low / stress-induced-low surfaces. 28×28 downsampled display surface. |
| Weather / climate | NASA POWER daily weather tables (`derived/tables/*weather*.csv`) | 2021–2025 daily data; fixed 214-day April 1–October 31 season. Metrics: precipitation, GDD (base 10 °C, cap 30 °C), mean temperature, days ≥30 °C, extreme-heat days ≥35 °C, heavy-rain days ≥25 mm, dry spells ≥7 days with <1 mm. 10/10 fields. Only **3 distinct seasonal weather profiles** exist across the ten fields, so cross-field weather inference is suppressed and weather is assessed temporally. |
| Soil | SSURGO summary table (`derived/tables/*ssurgo_summary.csv`) | 10/10 fields: organic matter, pH, available water capacity (`total_aws_inches`), CEC, clay/sand %, dominant soil, drainage class, erosion risk. |
| Terrain | DEM summary table (`derived/tables/*dem_summary.csv`) | 10/10 fields: elevation range and median/p95 slope. The runtime's DEM conditioning status is `skipped_backend_unavailable` for all 10 fields, so an unconditioned DEM is used and slope is a screening proxy. |
| Crop history | USDA CDL full-composition tables and crop-rotation table | 2019–2023 annual crop labels and dominant-crop purity; field-level CDL tables stop at 2023. 2023 mix: 7 Soybeans, 3 Corn; dominant-crop purity 96.8–99.6%. Rotation outlook is retained as heuristic context only; next-crop prediction is not in the primary scorecard. |

### Soil Health Score

The score is a transparent 0–100 weighted index documented in the dashboard
formula panel and `manifest.json`:

| Component | Weight | Raw input | Normalization |
| --- | ---: | --- | --- |
| Organic matter | 25% | `avg_om_pct` | clip((OM% − 1) / 5, 0, 1) × 100 (1% = 0; 6%+ = 100) |
| Available water capacity | 20% | `total_aws_inches` | clip((AWC − 2) / 8, 0, 1) × 100 (2 in = 0; 10+ in = 100) |
| pH | 15% | `avg_ph` | 100 between pH 6.0 and 7.0; linear decline to 0 at 4.5 or 8.5 |
| Cation exchange capacity | 15% | `avg_cec` | clip((CEC − 5) / 25, 0, 1) × 100 (5 = 0; 30+ = 100) |
| Drainage class | 10% | `drainage_class` | Well 95; moderately well 85; somewhat poorly 70; poorly 55; excessively 70; unknown 60 |
| Erosion risk | 7.5% | `erosion_risk` | Slight/none 100; moderate 70; severe 35; unknown 60 |
| Slope (median) | 7.5% | `slope_percent_p50` | clip(100 − max(0, slope% − 1) × 15, 0, 100) |

Missing components are omitted and remaining weights renormalised;
`soil_health_coverage_pct` records available weight. The component with the
largest weighted gap (`weight × (100 − component_score)`) is labelled the
**largest soil score limitation**. That phrase describes score accounting; a
**potential production constraint** is only asserted where canopy, weather or
spatial evidence also aligns. The index is a heuristic screening and comparison
tool, not a substitute for soil lab tests or conservation planning.

## Dashboard explanation

The dashboard is one interactive HTML file (Plotly.js is inlined; charts,
tables, map field overlays, and tooltips work offline, while the optional Esri
World Imagery basemap tiles need network access at view time). The runtime
directory also contains supporting CSVs and `manifest.json`.

### Page structure

The page is a five-section investigation, opened by an executive brief and
closed by expandable methodology notes.

1. **Header, KPI band and executive brief** — grower/farm context, field
   count, acres, average peak NDVI, average Soil Health Score, target weather,
   and data coverage. The brief answers **What happened?**, **What might
   explain it?**, **How confident are we?**, and **What should be investigated
   next?**, followed by four explicit hypothesis cards (H1–H4) with verdict,
   confidence, evidence, caveats, and the sample rule applied.
2. **01 / Farm overview** — full-bleed SVG field map over Esri World Imagery
   with selectable layers (crop-relative NDVI deviation, available water
   capacity, organic matter, within-field IQR, persistent low-canopy area, Soil
   Health Score, median slope, acreage), interpretation panel, and crop-relative
   field portfolio scorecard. A crop selector (**All crops / Soybeans / Corn**)
   filters crop rows, map fields, relationship traces, and recommendation
   counts.
3. **02 / Crop performance and variability** — NDVI seasonal curves,
   crop-relative peak NDVI deviation, 2019–2023 CDL crop-history heatmap,
   within-field P10/median/P90 variability, chronic vs stress-induced
   low-canopy area, canopy metrics table with observation confidence and
   low-confidence suppression, and a field-linked spatial pattern explorer.
4. **03 / Environmental influences** — field-linked three-panel timeline
   (NDVI / daily rainfall / daily maximum temperature) on a shared date axis,
   with interpolated segments drawn only between observed scenes, distinct
   observed markers, same-crop peer benchmark and peer count, selected-field
   peak marker, optional cumulative rainfall deficit, and the H3 weather-timing
   verdict; plus seasonal precipitation/GDD by year, 2023 cumulative
   precipitation vs baseline band, 5-year baseline table, and weather-profile
   table.
5. **04 / Soil constraints and relationships** — largest soil score limitation
   by field, score limitation vs production constraint panel, weighted Soil
   Health Score components, formula panel, exploratory relationship explorer
   with sample-size guardrails, pre-specified sensitivity findings, and raw soil
   inputs table.
6. **05 / Management priorities** — four recommendation categories
   (**Production investigation**, **Soil score limitation**, **Potential
   production constraint**, **Data verification**) with evidence, confidence,
   and next check, plus the field-level action sequence and "Recommended
   investigation by field" table.
7. **Methodology, sample rules & data notes** — expandable `<details>` with
   fixed season, weather thresholds, canopy metrics, observation confidence,
   sample-size guardrails, spatial persistence method, Soil Health Score
   formula, coverage snapshot, runtime warnings, and limitations.

### Interactive behavior

- The crop selector filters all `[data-crop-row]` tables, map field
  visibility, relationship-plot traces, and recommendation counts. Selecting
  **Corn** shows a descriptive-only warning: `Corn has n=3; descriptive
  comparison only — no correlation or trend line.`
- Selecting a field via the map, scorecard row, canopy-metrics row, or timeline
  selector updates the shared `[data-field-label]` headings, the timeline (NDVI,
  rainfall, temperature, peak, dry spells), and the spatial explorer.
- The timeline's three panels share an Apr 1–Oct 31 axis; the NDVI axis is
  `matches: x3` and the base date axis carries `range: [season_start,
  season_end]`, so interpolation is never extrapolated beyond the observed
  scene window. The cumulative-deficit toggle hides the daily rainfall bars,
  shows the deficit line, and retitles the axis `Deficit (mm)`.
- The spatial explorer is inline SVG (not Plotly): a 28×28 grid of cells with
  chronic persistent-low cells highlighted (`rect.chronic-cell`), field
  metadata, soil/terrain context, and an explicit unavailable message for
  fields without aligned rasters.
- The relationship explorer shows Pearson/Spearman, leave-one-out range, and
  low-confidence-exclusion result only when sample rules allow; Corn displays
  points/counts with no trend line. No variable-importance ranking is produced.

### Outputs

Written under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`:

- `ia-demo-grower_2023_row_crop_intelligence_dashboard.html` (~5.9 MB)
- `field_metrics_2023.csv`, `soil_health_components.csv`
- `weather_field_yearly_2021_2025.csv`, `weather_farm_yearly_2021_2025.csv`,
  `precip_cumulative_2023_vs_baseline.csv`
- `ndvi_scenes_2021_2025.csv`, `crop_history_2019_2023.csv`
- `spatial_scene_metrics_2023.csv`
- `weather_event_metrics_2023.csv`, `weather_scene_intervals_2023.csv`
- `relationship_sensitivity_2023.csv`, `hypotheses_2023.csv`
- `manifest.json` with per-farm input paths and SHA-256 hashes, methods,
  coverage, summaries (including hypotheses, recommendation counts, key
  sensitivity findings, observation-confidence counts, weather profiles),
  warnings, limitations, output hashes, and the command line

That is 12 supporting CSVs plus the HTML dashboard and `manifest.json`
(14 files).

## Analytical interpretation

### What happened (2023, 10 fields)

- **Canopy performance:** average 2023 peak NDVI is **0.638**
  (range 0.517–0.689). Top fields are **ia-r5** (Soybeans, 0.689) and
  **ia-r1** (Soybeans, 0.669); lowest are **ia-r2** (Corn, 0.517), **ia-r9**
  (Soybeans, 0.632), and **ia-r4** (Corn, 0.638). Because the mix is 7 Soybeans
  and 3 Corn, the primary comparison is within crop: relative to same-crop
  medians, `ia-r5` leads (+0.05) and `ia-r1` (+0.03) also sits above median,
  while `ia-r2` (−0.12, Corn) and `ia-r9` (−0.01, Soybeans) trail. Corn is
  descriptive only (n=3).
- **Weather context:** April–October precipitation averaged **509 mm**, −107 mm
  (−17%) versus the 2021–2025 reference mean of 616.6 mm and −134.3 mm (−21%)
  versus the reference excluding 2023 (643.5 mm). Growing degree days averaged
  **1,955.6**, +120 GDD (+6.5%) vs the full baseline and +149.9 GDD (+8.3%)
  vs the excluding-2023 mean of 1,805.6. Extreme-heat days (≥35 °C) averaged
  **11.9** versus 5.7 in the baseline (4.2 excluding 2023), and heavy-rain days
  5.6 versus 4.9. The target year was **drier and hotter than reference**,
  anchored by wetter, cooler 2024 and 2025 seasons. Only three distinct
  seasonal weather profiles exist across fields, so weather is evaluated in
  time rather than across fields.
- **Spatial canopy structure:** aligned spatial persistence is available on
  **8/10 fields** (`ia-r5` and `ia-r8` lack a shared raster grid). Persistent
  low-canopy area is highest on **ia-r9** (29.9% chronic; 45.1% stress-induced
  after peak), consistent with its weak crop-relative canopy. `ia-r1` has low
  chronic persistence (1.3%) but 19.0% stress-induced low area; `ia-r7` has
  6.3% chronic and 18.9% stress-induced. Most fields have 3 canopy-developed
  aligned scenes (Medium persistence confidence); `ia-r6` and `ia-r10` have 2
  (Low) and `ia-r2` has 1 (Low, also low observation confidence).
- **Soil health:** average Soil Health Score is **79.3 / 100**. Highest fields
  are **ia-r3** (88.5), **ia-r1** (86.2), and **ia-r10** (85.7); lowest are
  **ia-r9** (66.2), **ia-r7** (67.1), and **ia-r5** (68.1). All 10 fields are
  classified with poorly drained dominant soils. Available water capacity is the
  largest soil score limitation on **6/10 fields**, drainage class on 3, and
  organic matter on 1 (`ia-r5`). These are score-accounting limitations, not
  automatically production constraints.
- **Observation confidence:** High 7, Medium 2, Low 1. `ia-r2` is Low (4
  usable scenes; peak not bracketed by scenes before and after), so its
  post-peak decline and persistence metrics are suppressed at source
  (`post_peak_metric_status = suppressed_low_confidence`) and it is routed to
  Data verification rather than production investigation.

### Explicit hypothesis outcomes

| ID | Verdict | Confidence | Evidence summary |
| --- | --- | --- | --- |
| H1 | **Unsupported** | Low | AWC vs post-peak decline r = +0.04 (n=9) and vs persistence r = −0.05 (n=9); leave-one-out ranges straddle zero and no directional signal reaches `|r| >= 0.20`. Soybeans subsets are similarly null. |
| H2 | **Partially supported** | Low–moderate | Soil Health Score vs crop-relative season mean r = +0.23 (n=10; Soybeans r = +0.29, n=7), but vs crop-relative peak r = −0.11 (n=10; Soybeans −0.17, n=7) with LOO ranges crossing zero; direction sensitive to individual fields. |
| H3 | **Partially supported** | Low | Post-peak stressed intervals decline faster (median −0.233/30 d, n=22) than unstressed intervals (−0.004/30 d, n=10; acceleration +0.229), and dry/heat subsets agree. However stressed intervals start at median NDVI 0.60 (Aug 22) vs 0.10 (Oct 21) for unstressed, and every interval starting above 0.25 NDVI was stressed — no early unstressed control exists, so senescence timing confounds the result. |
| H4 | **Partially supported** | Low | Within-field IQR vs crop-relative peak r = +0.31 (n=8), but leave-one-out −0.59 to +0.43 and excluding low-confidence `ia-r2` flips it to −0.59; Soybeans alone r = −0.60 (n=6). Persistent low area adds a second, mixed signal. |

### What should be investigated first

Recommendations are split across four categories (counts from the runtime
manifest):

- **Production investigation (2):** `ia-r9` (High) — slow/weak crop-relative
  canopy (−0.01 vs soybeans median 0.64), post-peak change 0.28 NDVI/30 d,
  29.9% persistent low-canopy area → scout canopy uniformity, stand
  establishment, and stress timing. `ia-r10` (Medium) — below crop-relative
  expectation (−0.00) with 0.30 NDVI/30 d decline and high observation
  confidence.
- **Soil score limitation (5):** `ia-r2`, `ia-r4`, `ia-r5`, `ia-r7`, `ia-r9` —
  largest weighted gap ≥ 6 points; verify the underlying property (AWC or
  organic matter) with soil tests and field inspection before acting. These
  explanations are explicitly score accounting only.
- **Potential production constraint (1):** `ia-r9` (High) — organic matter
  (component 66/100, gap 8.4 pts) and AWC (component 40/100, gap 12.1 pts)
  coincide with weak crop-relative canopy and persistent low area; exploratory,
  not causal, so test the candidate constraint directly.
- **Data verification (1):** `ia-r2` (High) — 4 usable scenes, peak not
  bracketed; check scene dates and cloud masking and compare with other corn
  fields before treating its 0.52 peak as a production problem.

Field-level action priorities: `ia-r9` High, `ia-r2` High (data verification),
`ia-r10`/`ia-r5`/`ia-r4`/`ia-r7` Medium, and `ia-r1`/`ia-r3`/`ia-r6`/`ia-r8`
Maintain. `ia-r5` is a useful positive-deviation comparison field (strongest
crop-relative canopy) despite low organic matter, so it is a benchmark case
rather than a constraint case.

### Which relationships matter (without ranking variables)

The relationship matrix reports prespecified pairs with explicit sample rules
(≥6 complete pairs for correlations; 4–5 descriptive scatter; <4 descriptive
summary; Corn descriptive only) and sensitivity checks. Key prespecified
findings in this run:

| Signal | Evidence | Reading |
| --- | --- | --- |
| Organic matter vs peak NDVI | r = −0.58 (n=10), Spearman −0.32, LOO −0.69 to −0.17 | Strong negative association in this small cross-field sample, but sign-sensitive and fragile to individual fields; not a basis for ranking drivers. |
| Soil Health Score vs crop-relative peak | r = −0.11 (n=10), LOO −0.19 to +0.08, LOO/fragile | Composite index does not linearly explain crop-relative peak in this sample, consistent with H2 being only partially supported. |
| AWC vs post-peak decline | r = +0.04 (n=9), LOO −0.21 to +0.24 | No directional support for H1. |
| Within-field IQR vs crop-relative peak | r = +0.31 (n=8), LOO −0.59 to +0.43; excluding low confidence `ia-r2` → −0.59 | Sign is not stable; H4 evidence is mixed. |

The dashboard intentionally does **not** name a "most important" driver; the
H3 cards and this table are the interpretation layer.

### Important caveats

- Across-field relationships with n = 10 (or 7 Soybeans, 8 spatial) are
  **screening associations, not causal inference or yield predictions**.
  Crop mix, sparse Sentinel cadence, unmeasured management, and spatial weather
  gradients can confound them.
- Sentinel NDVI is a relative canopy-vigour indicator from discrete scenes,
  not daily measurement. Interpolation in the timeline and seasonal integral is
  limited to intervals between observed scenes; out-of-season observed scenes
  are not extrapolated onto the visible Apr 1–Oct 31 axis.
- Post-peak decline and persistence are suppressed for Low observation
  confidence (`ia-r2`, which has only 4 usable scenes and an unbracketed peak).
- Only 3 distinct seasonal weather profiles exist across 10 fields, so weather
  inference is temporal (H3 intervals) rather than a cross-field correlation.
  Temperature thresholds (30/35 °C) are exposure indicators, not crop- and
  stage-specific heat-stress criteria.
- Weather is NASA POWER grid-cell data near field centroids, not on-farm
  sensors; GDD is air-temperature based and not crop-specific.
- Spatial persistence requires aligned usable scene grids; 2/10 fields
  (`ia-r5`, `ia-r8`) are unavailable. Soil and terrain are aligned at field
  level only, not pixel-by-pixel to NDVI.
- CDL confirms an annual crop label, not management, variety, or yield. The
  rotation outlook is heuristic context and no longer appears as a next-crop
  prediction in the primary scorecard.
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
portal workspace publishes only the Row Crop Intelligence dashboard from
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/`;
the nine legacy farm reports and grower maps were removed from the served site.

## AI usage documentation

A concise summary is in [`AI_USAGE.md`](AI_USAGE.md). In brief, an AI coding
assistant was used for pair-programming code changes, debugging, visual
layout ideas, documentation drafting, and adversarial review prompts. All
analytical methods, numbers, and outputs were generated deterministically from
the runtime data and verified with 43 unit tests, the repository validator,
dry-runs, runtime regeneration, headless-browser interaction checks, and local
portal checks; see [`AI_USAGE.md`](AI_USAGE.md) for details.
