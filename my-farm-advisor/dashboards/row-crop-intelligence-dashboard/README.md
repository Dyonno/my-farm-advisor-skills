# Row Crop Intelligence Dashboard

A reusable grower-level dashboard that turns every field across all farms
under a grower into one interactive agricultural investigation. It combines
2023 Sentinel-2 canopy performance, a 2021–2025 growing-season weather
baseline, 2019–2023 USDA CDL crop history, within-field Sentinel NDVI spatial
structure, and a transparent Soil Health Score built from SSURGO soil
properties and DEM terrain derivatives.

The presentation is designed as a **three-view dashboard with progressive
disclosure**: a farmer can read the overview in about 30 seconds, an agronomist
can investigate one field in a few minutes, and an analyst can interrogate the
relationships and methodology on demand.

| View | Question | Dominant visual |
| --- | --- | --- |
| **Farm overview** | Where should I look? | Investigation-priority field map + crop-relative canopy comparison |
| **Field investigation** | What’s happening here? | Paired spatial maps + field-linked NDVI/rainfall/temperature timeline |
| **Relationship analysis** | What might explain it? | Interactive scatter plot |

A **Methodology** dialog carries formulas, thresholds, sample rules, data
sources, dataset/grower identifiers and generation details. A **Detailed data**
dialog carries the full canopy metrics, field evidence register, soil inputs,
weather baseline, detailed recommendation categories and supporting charts.

The workflow renders one interactive HTML file (Plotly.js is inlined; field
boundaries, charts, tables, and tooltips work offline, while optional Esri
World Imagery basemap tiles load at view time) plus 12 supporting CSV tables
and a `manifest.json`.

Project write-up, dataset description, analytical interpretation, and
limitations: [`Supplementary Dashboard Info.md`](../../../Supplementary%20Dashboard%20Info.md).
AI usage and verification record: [`AI_USAGE.md`](../../../AI_USAGE.md).
Hosted dashboard: <https://dashboard.renfrewgrazing.com> (private, Cloudflare
Access, email + one-time PIN gated; authorised instructor emails are on the
Access allow policy—enter an authorised email at sign-in to receive a PIN).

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
│   ├── narrative.py               # materiality priorities, field actions, recommendations, narrative
│   ├── plotting.py                # supporting Plotly NDVI, crop, weather, soil, and spatial figures
│   ├── timeline_panel.py          # field-linked 3-panel NDVI / rainfall / temperature timeline
│   ├── relationship_panel.py      # guardrailed exploratory relationship explorer + evidence strip
│   ├── spatial_panel.py           # paired within-field canopy and persistent-low SVG maps
│   ├── map_panel.py               # investigation-priority field map over Esri World Imagery
│   ├── row_crop_dashboard.py      # orchestration, three-tab HTML/CSS/JS, dialogs, CSVs, manifest
│   └── __init__.py
├── tests/test_row_crop_dashboard.py
├── examples/README.md             # smoke commands and expected output tree
├── GUIDE.md                       # methods, materiality rules, score formulas, reading notes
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
key, and missing soil or terrain rows are filled from the per-field tables when
available.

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

### Header and crop selector

The header shows the farm name, year, field/acre context, a global **All crops
/ Soybeans / Corn** crop selector, and one-click **Methodology** and
**Detailed data** buttons. Internal grower/farm IDs, generation timestamp and
the long investigation question are moved out of the main view.

The crop selector filters the map, crop-relative comparison, priority table,
field selector options, relationship plot, and detailed tables. Corn (n=3) is
described but never receives a correlation coefficient or trend line.

### Farm overview

- **Four compact indicators** with small reference charts:
  - Seasonal rainfall vs the five-year reference (e.g. `509 mm`, `↓ 17% below reference`, reference `617 mm`);
  - Extreme-heat days ≥35 °C vs reference (`11.9 days`, `↑ 108% above reference`, reference `5.7 days`);
  - Average peak canopy (`0.64 NDVI`, `0.52–0.69 range · 10 fields`);
  - Imagery confidence (`9/10 medium or high`, `1 field needs verification`).
- **Map + crop-relative comparison** (~65/35): the map defaults to the
  categorical **Investigation priority** layer (Verify / Priority / Concern /
  Positive / Monitor) with field labels; the diverging bar chart compares each
  field with its same-crop median. Low-confidence `ia-r2` is shown as a purple
  hatched, clipped bar with its exact value so it does not dominate the scale.
- **Investigation priorities**: a short table with one row per actionable field
  and a primary signal plus next action (≤20 words). Clicking a map field,
  comparison bar or priority row opens the Field investigation tab with that
  field selected.
- One visible weather reference only: the full 2021–2025 baseline. The
  reference excluding 2023 is retained in detailed data and methodology.

### Field investigation

- Field selector, crop/priority status, observation-confidence badge and four
  primary metrics: peak NDVI, crop median, persistent low-canopy area and Soil
  Health Score.
- **Paired spatial maps** on the same extent: within-field median NDVI and
  persistent low-canopy areas, with linked cell hover, field context, and a
  clear unavailable state for fields without a common raster grid (`ia-r5`,
  `ia-r8` in the demo). Aligned layers are limited to the canopy surface and
  persistent-low mask; soil/terrain remain field-level context.
- **Seasonal timeline**: three full-width panels sharing one Apr 1–Oct 31 date
  axis — NDVI vs same-crop peers, daily rainfall (or optional cumulative
  deficit), and daily maximum temperature with 30/35 °C reference lines.
  Observed points are distinct from linear interpolation between observed
  scenes only; dry spells and ≥35 °C periods are shaded; no extrapolation.
- **Soil characteristics chart**: selected field vs farm median for AWC,
  organic matter, pH (6.0–7.0 target band), CEC, drainage and slope, with a
  target band where appropriate and one-click access to the score method.
- **Recommended action**: one short field-specific sentence (≤20 words) with an
  expandable "Why?" evidence line.

### Relationship analysis

- One interactive scatter plot with explanatory and response selectors and the
  inherited crop filter. Trend lines, Pearson/Spearman, leave-one-out and
  low-confidence exclusion checks are shown only where sample rules allow.
- Compact **evidence strip**: correlation, result excluding the low-confidence
  field(s), sample size and evidence status (Stable / Sensitive / Descriptive
  only), plus one explanatory sentence and expandable evidence details.
- **Hypothesis matrix** of four plain-language questions with verdicts.
  Selecting H1, H2 or H4 configures the relevant chart pair and evidence;
  selecting H3 switches to the Field investigation timeline and reveals its
  interval evidence and stage/timing caveat.

### Dialogs

- **Methodology**: formulas, materiality thresholds, sample rules, spatial
  persistence method, timeline notes, data sources, grower/farm identifiers,
  generation timestamp, coverage snapshot, runtime warnings and limitations.
- **Detailed data**: full canopy metrics table, field evidence register, soil
  inputs and component scores, weather baseline table and profiles, detailed
  recommendation categories, and supporting analysis charts (NDVI curves,
  scatter, crop history, spatial variability/persistence, weather trends,
  cumulative precipitation, soil limitation and components).

## Methods summary

- **Fixed growing season:** every year uses April 1–October 31 (214 days).
- **Weather:** precipitation is `PRECTOTCORR` clipped at zero; GDD is
  `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)` summed daily; heat day
  `T2M_MAX >= 30 °C`, extreme heat `>= 35 °C`, heavy rain `>= 25 mm/day`; dry
  spells are `>= 7` consecutive days with `< 1 mm`. The 2021–2025 baseline is
  farm-mean across fields; the reference excluding the target year is retained
  in detailed data/evidence. Weather is assessed across time, not across fields,
  because the demo runtime has only three distinct seasonal weather profiles;
  cross-field weather inference is suppressed.
- **NDVI canopy metrics:** scene-level mean of valid masked pixels from each
  usable Sentinel scene (`valid_pct >= --ndvi-min-valid-pct`, default 10%).
  Peak NDVI and date are the maximum usable scene; seasonal integral is
  interpolated **between** observed scenes only (never extrapolated); post-peak
  decline is per 30 days from observed peak to last post-peak scene; canopy
  persistence counts days at `>= 80%` of peak (censored when still above
  threshold at the last usable scene).
- **Crop-relative metrics:** each field is compared with the median of fields
  growing the same dominant CDL crop. Crop-relative peak and season-mean
  deviations replace whole-farm ranking as the primary canopy comparison.
- **Observation confidence:** High / Medium / Low combines usable scene count,
  valid-pixel coverage, observed window span, peak bracketing, and low-valid
  exclusion. Low-confidence fields have `post_peak_decline_per_30d`,
  `canopy_persistence_days` and spatial persistence-dependent fields suppressed
  at source (`post_peak_metric_status = suppressed_low_confidence`, values NaN)
  and are verified before performance interpretation.
- **Materiality priorities:** near-median differences are not treated as
  production problems. Rules are centralized in `narrative.py`:
  - **Verify** (purple): Low observation confidence or `<5` usable scenes.
  - **Priority** (red): persistent low-canopy area `>=15%`, or crop-relative
    peak `<=-0.05` NDVI, or `>=3` moderate signals.
  - **Concern** (amber): at least one moderate signal — crop-relative peak
    `<=-0.025`, within-field IQR `>= same-crop median + 0.05`, post-peak
    decline `>= same-crop median + 0.02 NDVI/30 d`, or persistent low area
    `>= max(8%, Q75)`.
  - **Positive benchmark** (green): crop-relative peak `>=+0.025` with adequate
    confidence.
  - **Monitor** (grey): no material trigger. Soil-score limitations alone stay
    in field detail/data rather than becoming overview alerts.
  - The thresholds, near-median guard and stricter/looser sensitivity counts
    are recorded in `manifest.json` under `summaries.materiality_validation`.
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
- **Rotation outlook:** retained as context only in outputs and detailed tables;
  next-crop prediction is removed from the primary scorecard and main views.

## Outputs

Default runtime artifacts (unchanged output set, with added materiality columns
in `field_metrics_<year>.csv` and materiality summaries in `manifest.json`):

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

Raw and generated runtime datasets stay out of Git. `manifest.json` records
every farm's input file paths and SHA-256 hashes, methods, coverage, summaries
(including hypotheses, recommendation counts, investigation priority counts,
overview priorities, key sensitivity findings, materiality validation and
observation-confidence counts), warnings, limitations, output hashes, and the
command line.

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

The 45 unit tests use synthetic frames and do not need runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests \
  -p 'test_*.py'
```

They cover Soil Health Score normalization and renormalization, GDD/precip/heat
thresholds, fixed-season baselines and reference-excluding-target metrics,
NDVI target-year summaries, observation confidence and low-confidence
suppression, crop-relative metrics, materiality priority rules and sensitivity
documentation, spatial persistence and chronic vs stress-induced area,
relationship sample-size guardrails and H1–H4 verdicts, timeline payloads and
shared-axis markup, panel markup, multi-farm aggregation, and three-tab HTML
rendering.

## Known limitations

- Sentinel NDVI is a sparse scene series, not a daily measurement; some fields
  have fewer usable 2023 scenes than others, so peak timing and curve shape
  carry extra uncertainty (`ia-r2` is Low observation confidence and its
  post-peak decline and persistence are suppressed).
- Low-valid scenes are excluded rather than gap-filled, which can remove a
  cloudy scene from a field's season.
- Weather is from NASA POWER grid cells near field centroids, not on-farm
  sensors, and does not capture tile drainage or field microclimate. Only three
  distinct seasonal weather profiles exist in the demo runtime, so cross-field
  weather inference is suppressed and weather is assessed temporally.
- GDD and heat thresholds are air-temperature based and not crop-specific.
- CDL confirms an annual crop label, not management, variety, or yield; the
  demo runtime's field-level CDL tables stop at 2023 and rotation outlooks are
  heuristic context only.
- The Soil Health Score is a comparative screening index; its largest weighted
  gap is a score limitation, not a demonstrated production constraint or a
  substitute for soil tests or conservation planning. Materiality thresholds
  are transparent screening rules, not statistically calibrated yield-impact
  cut-offs.
- Spatial persistence requires usable scenes on a shared raster grid
  (`8/10` fields in the demo runtime; `ia-r5` and `ia-r8` are unavailable).
  Soil and terrain are aligned at field level only, not pixel-by-pixel to NDVI,
  so the paired spatial explorer offers canopy and persistent-low layers only.
- Terrain derivatives are screening proxies. When the optional DEM conditioning
  backend is unavailable, slope statistics use the unconditioned DEM; the
  status is recorded in the manifest and narrative.
- The map uses Esri World Imagery basemap tiles loaded at view time, so the
  HTML is not fully offline-only: field polygons, labels, layers, legend, and
  tooltips still work without the tiles, but the basemap needs network access
  to display.
- Exploratory relationships are screening associations with small samples;
  sparse Sentinel cadence, crop mix, and unmeasured management can confound
  them. No causal or yield claims are made.
