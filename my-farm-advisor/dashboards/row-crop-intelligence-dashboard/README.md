# Row Crop Intelligence Dashboard

A reusable grower-level dashboard that puts every field across all farms under a
grower into a single interactive Plotly page. It combines 2023 Sentinel-2 canopy
performance, a 2021–2025 growing-season weather baseline, 2019–2023 USDA CDL
crop history, and a transparent Soil Health Score built from SSURGO soil
properties and DEM terrain derivatives.

The workflow renders one interactive HTML file (Plotly.js is inlined; field
boundaries, charts, tables, and tooltips work offline, while optional Esri World
Imagery basemap tiles load at view time) plus supporting CSV tables and a
`manifest.json`. It is designed to answer, for one grower and analysis year:

- Which fields led or lagged on canopy vigour, and how does weather explain it?
- Which variables appear most important across the grower's fields?
- How did the analysis year compare with the five-year climate baseline?
- Where are the soil and terrain constraints across the grower's fields?
- Which fields deserve scouting or soil-building attention first?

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
│   ├── ndvi_metrics.py            # Sentinel scene NDVI statistics and target-year summaries
│   ├── weather_metrics.py         # fixed-season GDD/precip/heat metrics and baseline anomalies
│   ├── narrative.py               # deterministic interpretation, priority tiers, decision text
│   ├── plotting.py                # Plotly NDVI, crop, weather, and soil figures
│   ├── map_panel.py               # full-bleed SVG field map over Esri World Imagery tiles
│   ├── row_crop_dashboard.py      # orchestration, HTML assembly, CSVs, manifest
│   └── __init__.py
├── tests/test_row_crop_dashboard.py
├── examples/README.md             # smoke commands and expected output tree
├── GUIDE.md                       # methods, score formulas, reading notes
├── CHANGELOG.md                   # baseline verification record and change history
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

The generated page contains one interactive map and several exploratory views:

1. Header with grower/farm/year chips, climate baseline, field count, and
   generation timestamp, plus a six-card KPI band (fields, average peak NDVI,
   season precipitation, GDD, average Soil Health Score, data coverage).
2. Three auto-generated story cards: canopy performance, weather and water, and
   soil sustainability.
3. **Geospatial map** (full-bleed SVG field boundaries over Esri World Imagery
   basemap tiles) with selectable layers: Peak NDVI, Soil Health Score, season
   precipitation, median slope, and acreage. Hover shows crop, CDL purity, acres,
   NDVI, soil score, precipitation, and slope. Drag to pan; scroll or use the
   controls to zoom and reset the view.
4. **Canopy & crop views**: 2023 NDVI seasonal curves with a field-focus
   dropdown and farm average; peak-NDVI ranking colored by crop; NDVI vs Soil
   Health Score bubble scatter (bubble area = acres); 2019–2023 CDL crop-history
   heatmap.
5. **Weather & climate views**: seasonal precipitation bars and GDD line for
   2021–2025 with baseline means; cumulative 2023 precipitation against the
   2021–2025 min–max baseline band and mean; 5-year baseline table.
6. **Soil health view**: stacked weighted-component bar chart of the Soil Health
   Score, a formula panel showing every component and normalization, and a raw
   input + component score table with limiting factors.
7. **Decision support**: all-field scorecard with acres, crop/purity, canopy
   metrics, scene counts, precipitation, GDD, soil score, rotation outlook,
   priority tier, and recommended action.
8. **Narrative & methodology**: a lead **“What mattered most”** variable-importance
   synthesis (strongest across-field peak-NDVI correlations, most frequent soil
   limiter, weather backdrop), interpretation, priority scouting list, data
   coverage, methods, and limitations generated from the same computed frames.

## Methods summary

- **NDVI**: scene-level mean of valid masked pixels from each Sentinel-2 NDVI
  raster in the field's manifest. Scenes with fewer than `--ndvi-min-valid-pct`
  valid pixels (default 10%) are excluded from metrics and plots and recorded in
  the manifest. Peak NDVI is the maximum usable scene mean in the target year;
  season mean uses Apr–Oct usable scenes.
- **Weather**: fixed Apr 1–Oct 31 season for every year. GDD is
  `clip((T2M_MAX + T2M_MIN) / 2 - 10, 0, 20)` summed daily; precipitation is
  `PRECTOTCORR` clipped at zero. Heat day `T2M_MAX >= 30 °C`, extreme heat
  `>= 35 °C`, heavy rain `>= 25 mm/day`. Anomalies compare each year with the
  2021–2025 farm-mean baseline.
- **Soil Health Score**: 0–100 weighted index across organic matter (25%), pH
  (15%), available water capacity (20%), CEC (15%), drainage class (10%),
  erosion risk (7.5%), and median slope (7.5%). Missing components are omitted
  and remaining weights renormalized; the limiting component is the largest
  weighted gap. Full formulas are shown in `soil_metrics.py`, the dashboard, and
  the manifest.
- **Crop**: dominant CDL crop by pixel count per field-year, with purity
  recomputed from pixel counts. Rotation outlook comes from the runtime rotation
  table when present and is labeled heuristic.
- **Priority actions**: relative 2023 NDVI rank and soil rank combine with low
  AWC, low organic matter, and steep/erosion-prone slope flags to assign
  `High`, `Medium`, or `Maintain` tiers with deterministic action text.
- **Variable importance**: the narrative and `manifest.json` summarize
  absolute Pearson correlations between 2023 peak NDVI and available field
  drivers, the most frequent limiting soil component, and target-year weather
  anomalies. These are screening associations, not causal inference or yield
  predictions.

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
└── manifest.json
```

Raw and generated runtime datasets stay out of Git. `field_metrics_<year>.csv`
includes a `farm_slug` column. `manifest.json` records every farm's input file
paths and SHA-256 hashes, methods, coverage, summaries (including variable
importance), warnings, limitations, output hashes, and the command line.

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

The unit tests use synthetic frames and do not need runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests
```

## Known limitations

- Sentinel NDVI is a sparse scene series, not a daily measurement; some fields
  have fewer usable 2023 scenes than others, so peak timing and curve shape carry
  extra uncertainty.
- Low-valid scenes are excluded rather than gap-filled, which can remove a
  cloudy scene from a field's season.
- Weather is from NASA POWER grid cells near field centroids, not on-farm
  sensors, and does not capture tile drainage or field microclimate.
- GDD is air-temperature based and not crop-specific.
- CDL confirms an annual crop label, not management, variety, or yield; the
  demo runtime's field-level CDL tables stop at 2023 and rotation outlooks are
  heuristic.
- The Soil Health Score is a comparative screening index; it does not replace
  lab tests or a conservation plan.
- Terrain derivatives are screening proxies. When the optional DEM conditioning
  backend is unavailable, slope statistics use the unconditioned DEM; the
  status is recorded in the manifest and narrative.
- The map uses Esri World Imagery basemap tiles loaded at view time, so the
  HTML is not fully offline-only: field polygons, layers, legend, and tooltips
  still work without the tiles, but the basemap needs network access to display.
- Correlations in the variable-importance synthesis are across-field
  associations; sparse Sentinel cadence, crop mix, and unmeasured management can
  confound them.
