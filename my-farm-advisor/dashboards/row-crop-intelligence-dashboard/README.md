# Row Crop Intelligence Dashboard

A reusable grower-level dashboard that turns every field across all farms
under a grower into one interactive agricultural investigation. It combines
2023 Sentinel-2 canopy performance, a 2021–2025 growing-season weather
baseline, 2019–2023 USDA CDL crop history, within-field Sentinel NDVI spatial
structure, and a transparent Soil Health Score built from SSURGO soil
properties and DEM terrain derivatives.

The dashboard is organised around one central question:

> **How did soil water/nutrient constraints, crop differences, and the hot/dry
> 2023 season relate to canopy development — and what should be investigated
> first?**

It tests four explicit hypotheses and reports each as **Supported**,
**Partially supported**, **Unsupported**, or **Insufficient evidence**:

| ID | Hypothesis | How it is tested |
| --- | --- | --- |
| H1 | Greater available water capacity sustained canopy vigour longer | AWC vs post-peak decline and canopy persistence, within crop |
| H2 | Higher Soil Health Scores translated into stronger canopies | Soil Health Score vs crop-relative peak and season mean |
| H3 | Heat and rainfall deficits accelerated canopy decline | Post-peak scene intervals grouped by dry/≥35 °C exposure |
| H4 | Better-performing fields showed less within-field variability | Crop-relative peak vs within-field IQR and persistent low area |

The workflow renders one interactive HTML file (Plotly.js is inlined; field
boundaries, charts, tables, and tooltips work offline, while optional Esri
World Imagery basemap tiles load at view time) plus supporting CSV tables and
a `manifest.json`.

Project write-up, dataset description, analytical interpretation, and
limitations: [`Supplementary Dashboard Info.md`](../../../Supplementary%20Dashboard%20Info.md).
AI usage and verification record: [`AI_USAGE.md`](../../../AI_USAGE.md).
Hosted dashboard: <https://dashboard.renfrewgrazing.com> (private, Cloudflare
Access email + PIN gated).

## Layout

```text
dashboards/row-crop-intelligence-dashboard/
├── src/
│   ├── inputs.py                  # resolve runtime paths; load boundaries, soil, terrain, weather, CDL
│   ├── soil_metrics.py            # 0–100 weighted Soil Health Score and component normalization
│   ├── ndvi_metrics.py            # Sentinel scene NDVI, canopy metrics, observation confidence, crop-relative metrics
│   ├── spatial_metrics.py         # aligned-grid within-field NDVI distributions and persistence surfaces
│   ├── weather_metrics.py         # fixed-season GDD/precip/heat metrics, baselines, event intervals
│   ├── relationships.py           # sample-size guardrails, sensitivity checks, H1–H4 verdicts
│   ├── narrative.py               # executive summary, field actions, recommendations, narrative
│   ├── plotting.py                # Plotly NDVI, crop, weather, soil, and spatial figures
│   ├── timeline_panel.py          # field-linked 3-panel NDVI / rainfall / temperature timeline
│   ├── relationship_panel.py      # guardrailed exploratory relationship explorer
│   ├── spatial_panel.py           # field-linked within-field spatial pattern explorer
│   ├── map_panel.py               # full-bleed SVG field map over Esri World Imagery tiles
│   ├── row_crop_dashboard.py      # orchestration, HTML assembly, CSVs, manifest
│   └── __init__.py
├── tests/test_row_crop_dashboard.py
├── examples/README.md             # smoke commands and expected output tree
├── GUIDE.md                       # methods, score formulas, reading notes
├── CHANGELOG.md                   # verification record and change history
├── AGENTS.md                      # local scope and contract
└── README.md
```

The runtime entrypoint is
`data-pipeline/src/scripts/run_row_crop_dashboard.py`.

## Inputs

By default the run discovers every farm under `growers/<grower>/farms/` and
analyzes all of their fields together. Pass `--farm <slug>` to restrict a run to
one farm. When a grower has more than one farm, field slugs are prefixed with
the farm slug (`<farm>/<field>`) so joins, charts, and output tables stay
unique; single-farm growers keep their original field slugs.

All tables come from the canonical runtime tree:

| Layer | Runtime path (under `.../growers/<grower>/farms/<farm>/`) |
| --- | --- |
| Field boundaries | `boundary/field_boundaries.geojson` |
| Field inventory | `manifests/field-inventory.csv` |
| Soil summary | `derived/tables/<farm>_ssurgo_summary.csv` |
| Terrain summary | `derived/tables/<farm>_dem_summary.csv` (prefers per-field `dem_terrain_summary.csv`) |
| Daily weather | `derived/tables/<farm>_weather_<start>_<end>.csv` |
| CDL composition | `derived/tables/<farm>_cdl_<year>_full_composition.csv` |
| Crop rotation outlook | `derived/tables/<farm>_crop_rotation.csv` |
| Sentinel NDVI | `fields/<field>/satellite/sentinel/manifest.json` and each scene's `ndvi_tif` |

Field slugs come from the inventory and fall back to the `fields/` directory.
The farm-level tables are translated to a canonical grower-wide `field_slug`
key, and any missing soil or terrain rows are filled from the per-field tables
when available.

## Runtime prerequisites

The dashboard is a read-only consumer of the runtime tree; it does not download
data itself. Before the first run, use the data-pipeline installer and ingest
scripts to create the runtime root and populate the grower/farm inputs:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root
bash my-farm-advisor/data-pipeline/scripts/install.sh --data-root "${DATA_PIPELINE_DATA_ROOT}" --persist none --non-interactive

# Optionally refresh runtime source after editing checkout scripts/skills
bash my-farm-advisor/data-pipeline/scripts/install.sh --data-root "${DATA_PIPELINE_DATA_ROOT}" --persist none --non-interactive --force-refresh --no-install-deps
```

Relevant ingest commands (run from `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src` with the runtime venv) include
`scripts/run_farm_pipeline.py` for a full farm rebuild, or the focused ingest scripts under `scripts/ingest/`:
`download_fields.py` / `download_csb_fields.py` (boundaries), `download_satellite_imagery.py` (Sentinel NDVI),
`download_soil.py` (SSURGO), `download_dem_terrain.py` (terrain), `download_weather.py` (NASA POWER), and
`download_cdl.py` (crop history). Plotly is listed in `data-pipeline/requirements.txt` (`plotly>=5.18`) and is installed
into the runtime venv by the installer; verify with `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python -c "import plotly"`.

Use `--dry-run` to check that the runtime root, all discovered farms, boundaries, and layers resolve before writing files:
it reports field counts, coverage, and warnings without producing outputs.

## Dashboard contract

The generated page is a five-section investigation, opened by an executive
brief and closed by expandable methodology notes.

1. **Header, KPI band and executive summary** — grower/farm/year chips and
   KPI cards, then a four-question brief answering **What happened?**, **What
   might explain it?**, **How confident are we?**, and **What should be
   investigated next?** Four explicit hypothesis cards (H1–H4) show verdict,
   confidence, evidence, caveats, and the sample rule applied.
2. **01 / Farm overview** — field-boundary map with selectable metric layers
   (crop-relative NDVI deviation, available water capacity, organic matter,
   within-field variability, persistent low-canopy area, Soil Health Score,
   slope, acreage), an interpretation panel, and a crop-relative field
   portfolio scorecard with an **All crops / Soybeans / Corn** crop selector.
3. **02 / Crop performance and variability** — NDVI seasonal curves,
   crop-relative peak deviation, 2019–2023 CDL crop history, within-field
   P10/median/P90 variability, chronic vs stress-induced low-canopy area,
   a canopy-metrics table with observation confidence and suppression flags,
   and a field-linked spatial pattern explorer.
4. **03 / Environmental influences** — a field-linked three-panel timeline
   (NDVI / rainfall / daily maximum temperature on a shared date axis),
   the H3 weather-timing verdict, seasonal precipitation and GDD by year,
   cumulative 2023 precipitation against the baseline, and the 5-year weather
   baseline table.
5. **04 / Soil constraints and relationships** — largest soil score limitation
   by field (explicitly **not** a production constraint), score-limitation vs
   production-constraint panel, weighted Soil Health Score components, formula
   panel, an exploratory relationship explorer with sample-size guardrails,
   pre-specified sensitivity findings, and the raw soil-input table.
6. **05 / Management priorities** — recommendations split into **Production
   investigation**, **Soil score limitation**, **Potential production
   constraint**, and **Data verification**, plus the field-level action
   sequence and "Recommended investigation by field" table.
7. **Methodology, sample rules & data notes** — an expandable `<details>`
   panel with fixed season, weather thresholds, canopy metrics, observation
   confidence, sample-size guardrails, spatial persistence method, Soil Health
   Score formula, coverage snapshot, runtime warnings, and limitations.

The crop selector filters crop rows, map fields, relationship-plot traces, and
recommendation counts. Selecting **Corn** displays a descriptive-only warning:
Corn has n=3, so it gets descriptive comparison only and no correlation
coefficient, trend line, or statistical verdict.

## Methods summary

- **Fixed growing season:** every year uses April 1–October 31 (214 days).
- **Weather:** precipitation is `PRECTOTCORR` clipped at zero; GDD is
  `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)` summed daily; heat day
  `T2M_MAX >= 30 °C`, extreme heat `>= 35 °C`, heavy rain `>= 25 mm/day`; dry
  spells are `>= 7` consecutive days with `< 1 mm`. The 2021–2025 baseline is
  farm-mean across fields; the target year is compared with both the full
  reference and the reference **excluding** the target year. Weather is
  assessed across time, not across fields, because the demo runtime has only
  three distinct seasonal weather profiles; cross-field weather inference is
  suppressed.
- **NDVI canopy metrics:** scene-level mean of valid masked pixels from each
  usable Sentinel scene (`valid_pct >= --ndvi-min-valid-pct`, default 10%).
  Peak NDVI and date are the maximum usable scene; seasonal integral is
  interpolated **between** observed scenes only (never extrapolated);
  post-peak decline is per 30 days from observed peak to last post-peak scene;
  canopy persistence counts days at `>= 80%` of peak (censored when still above
  threshold at the last usable scene).
- **Crop-relative metrics:** each field is compared with the median of fields
  growing the same dominant CDL crop. Crop-relative peak and season-mean
  deviations replace whole-farm ranking as the primary canopy comparison.
- **Observation confidence:** High / Medium / Low combines usable scene count,
  valid-pixel coverage, observed window span, peak bracketing, and low-valid
  exclusion. Low-confidence fields have `post_peak_decline_per_30d`,
  `canopy_persistence_days`, and spatial persistence-derived metrics
  suppressed at source (`post_peak_metric_status = suppressed_low_confidence`,
  values NaN) and are flagged in the canopy table and scorecard.
- **Spatial persistence:** per usable scene, within-field median, P10/P90,
  IQR, and share of area below 80% of the crop benchmark are computed only
  when scenes share an aligned raster grid. Persistent low area is below
  benchmark in `>= 60%` of canopy-developed observations (`>= 3` scenes);
  stress-induced low area appears after peak but not before. Fields without
  aligned scenes are marked unavailable.
- **Soil Health Score:** 0–100 weighted index across organic matter (25%),
  pH (15%), available water capacity (20%), CEC (15%), drainage class (10%),
  erosion risk (7.5%), and median slope (7.5%). Missing components are omitted
  and remaining weights renormalized. The largest weighted gap is called the
  **largest soil score limitation**; it is only a **potential production
  constraint** when canopy/spatial evidence also aligns.
- **Relationships and sample rules:** correlations (Pearson + Spearman with
  leave-one-out and low-confidence-exclusion sensitivity) require `>= 6`
  complete pairs. Four to five pairs show descriptive scatter and medians
  only; fewer than four are descriptive summaries only. Corn (n=3) is
  descriptive only with no crop-specific correlations or trend lines.
  Explanatory variables are **not ranked by correlation strength**.
- **H3 guardrail:** H3 uses only `phase == "post_peak"` intervals. The current
  runtime reports **Partially supported / Low** because stressed intervals
  start at median NDVI 0.60 (Aug 22) vs 0.10 (Oct 21) for unstressed intervals
  and every interval starting above 0.25 NDVI was stressed; faster decline
  cannot be cleanly separated from normal senescence. Temperature thresholds
  are exposure indicators, not crop-specific heat-stress criteria.
- **Priority and recommendation logic:** production investigation triggers use
  crop-relative decline (`>= same-crop median + 0.02 NDVI/30 d`) together with
  a weak crop-relative peak (`<= -0.025`) or high persistent low area
  (`>= max(8%, Q75)`), and exclude low-confidence fields. Soil-score
  limitation recommendations are triggered by a `>= 6` weighted-point gap and
  are labelled score accounting only. Potential production constraints require
  low component scores alongside weak canopy/spatial evidence.
- **Rotation outlook:** retained as context only in the scorecard and
  outputs; next-crop prediction was removed from the primary scorecard.

## Outputs

Default runtime artifacts:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/
├── <grower>_<year>_row_crop_intelligence_dashboard.html
├── field_metrics_<year>.csv
├── soil_health_components.csv
├── weather_field_yearly_<start>_<end>.csv
├── weather_farm_yearly_<start>_<end>.csv
├── precip_cumulative_<year>_vs_baseline.csv
├── ndvi_scenes_<start>_<end>.csv
├── crop_history_2019_<year>.csv
├── spatial_scene_metrics_<year>.csv
├── weather_event_metrics_<year>.csv
├── weather_scene_intervals_<year>.csv
├── relationship_sensitivity_<year>.csv
├── hypotheses_<year>.csv
└── manifest.json
```

Raw and generated runtime datasets stay out of Git. `field_metrics_<year>.csv`
includes `farm_slug`, crop-relative metrics and ranks, spatial metrics,
observation confidence, suppression flags, and recommendation triggers.
`manifest.json` records every farm's input file paths and SHA-256 hashes,
methods, coverage, summaries (including hypotheses, recommendation counts,
sensitivity findings, observation-confidence counts, and weather profiles),
warnings, limitations, output hashes, and the command line.

## Rerun

From the repository root, with the runtime configured and Plotly installed in
the runtime virtualenv:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root

# Show every discovered farm, resolved inputs, and summary metrics without writing.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --year 2023 --dry-run

# Render the grower-level runtime artifact (all farms under the grower).
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --year 2023

# Optional: restrict one run to a single farm.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --farm ia-demo-farm --year 2023
```

Options include `--baseline-start`, `--baseline-end`, `--ndvi-min-valid-pct`,
`--farm` (optional single-farm restriction), `--output`, and `--artifacts-dir`;
run `--help` for the full list.

After editing the checkout entrypoint, refresh the runtime copy with:

```bash
bash my-farm-advisor/data-pipeline/scripts/install.sh \
  --data-root "${DATA_PIPELINE_DATA_ROOT}" \
  --persist none --non-interactive --force-refresh --no-install-deps
```

## Tests

The 43 unit tests use synthetic frames and do not need runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests \
  -p 'test_*.py'
```

They cover Soil Health Score normalization and renormalization, GDD/precip/heat
thresholds, fixed-season baselines and reference-excluding-target metrics,
NDVI target-year summaries, observation confidence and low-confidence
suppression, crop-relative metrics, spatial persistence and chronic vs
stress-induced area, relationship sample-size guardrails and H1–H4 verdicts,
timeline payloads and shared-axis markup, panel markup, multi-farm
aggregation, and HTML rendering.

## Known limitations

- Sentinel NDVI is a sparse scene series, not a daily measurement; some fields
  have fewer usable 2023 scenes than others, so peak timing and curve shape
  carry extra uncertainty (`ia-r2` is Low observation confidence and its
  post-peak decline and persistence are suppressed).
- Low-valid scenes are excluded rather than gap-filled, which can remove a
  cloudy scene from a field's season.
- Weather is from NASA POWER grid cells near field centroids, not on-farm
  sensors, and does not capture tile drainage or field microclimate. Only three
  distinct seasonal weather profiles exist in the demo runtime, so
  cross-field weather inference is suppressed and weather is assessed
  temporally.
- GDD and heat thresholds are air-temperature based and not crop-specific.
- CDL confirms an annual crop label, not management, variety, or yield; the
  demo runtime's field-level CDL tables stop at 2023 and rotation outlooks are
  heuristic context only.
- The Soil Health Score is a comparative screening index; its largest weighted
  gap is a score limitation, not a demonstrated production constraint or a
  substitute for soil tests or conservation planning.
- Spatial persistence requires usable scenes on a shared raster grid
  (`8/10` fields in the demo runtime; `ia-r5` and `ia-r8` are unavailable).
  Soil and terrain are aligned at field level only, not pixel-by-pixel to NDVI.
- Terrain derivatives are screening proxies. When the optional DEM conditioning
  backend is unavailable, slope statistics use the unconditioned DEM; the
  status is recorded in the manifest and narrative.
- The map uses Esri World Imagery basemap tiles loaded at view time, so the
  HTML is not fully offline-only: field polygons, layers, legend, and tooltips
  still work without the tiles, but the basemap needs network access to display.
- Exploratory relationships are screening associations with small samples;
  sparse Sentinel cadence, crop mix, and unmeasured management can confound
  them. No causal or yield claims are made.
