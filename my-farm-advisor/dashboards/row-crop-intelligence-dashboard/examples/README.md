# Row Crop Intelligence Dashboard Examples

## Smoke run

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

# Optional single-farm restriction.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --farm ia-demo-farm --year 2023
```

A healthy Iowa 2023 run prints:

```text
  grower/year: ia-demo-grower / 2023
  farms: 1 (ia-demo-farm)
  fields: 10 · acres: 6,409
  coverage: 10/10 fields with full layers; NDVI 80 usable 2023 scenes
  avg peak NDVI: 0.638 (top: ia-r5 0.689)
  avg Soil Health Score: 79.3 / 100
  target weather: precip 509 mm, GDD 1,956
  warnings: 1
    - 1 low-valid 2023 Sentinel scene(s) excluded (<10% valid pixels).
```

## Output tree

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023/
├── ia-demo-grower_2023_row_crop_intelligence_dashboard.html
├── field_metrics_2023.csv
├── soil_health_components.csv
├── weather_field_yearly_2021_2025.csv
├── weather_farm_yearly_2021_2025.csv
├── precip_cumulative_2023_vs_baseline.csv
├── ndvi_scenes_2021_2025.csv
├── crop_history_2019_2023.csv
└── manifest.json
```

The HTML has Plotly.js inlined and is roughly 5 MB; charts, tables, field
overlays, and tooltips work offline, while the optional Esri World Imagery
basemap tiles need network access to display.

## Checking a run

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" - <<'PY'
import json
import os
from pathlib import Path

root = Path(os.environ["DATA_PIPELINE_DATA_ROOT"]) / (
    "data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023"
)
manifest = json.loads((root / "manifest.json").read_text())
print(manifest["summaries"])
print("farms:", manifest["inputs"]["farms"])
print("warnings:", manifest["warnings"])
print("outputs:", {name: rec["bytes"] for name, rec in manifest["outputs"].items() if rec})
print("score components:", manifest["methods"]["soil_health_score"]["components"])
PY
```

## Unit tests

The tests use synthetic frames and do not need the runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests
```

They cover Soil Health Score normalization, renormalization for missing
components, GDD/precipitation/heat thresholds, fixed-season weather and baseline
anomalies, cumulative precipitation bands, NDVI target-year summaries, action
tiers, narrative generation, and Plotly figure builders.

## Visual and data check

Open the HTML and confirm:

- the header chips and KPI cards match `manifest.json` summaries
- all ten field polygons render and the map layer buttons switch metrics
- the NDVI dropdown focuses a single field and still shows the farm average
- the NDVI ranking and scorecard use the same peak NDVI values
- the weather table highlights 2023 and matches `weather_farm_yearly_2021_2025.csv`
- the stacked soil bars sum to the totals in `soil_health_components.csv`
- the narrative opens with **What mattered most in 2023** and has no
  `nan`/`None` strings; crop counts match the table
- the footer states sources and limitations

## Runtime smoke without the installer

If the runtime source has already been refreshed, the runtime copy is the
authoritative entrypoint:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src/scripts/run_row_crop_dashboard.py" \
  --grower ia-demo-grower --year 2023 --dry-run
```

Run `data-pipeline/scripts/install.sh ... --force-refresh --no-install-deps`
after editing the checkout CLI, or set `MY_FARM_ADVISOR_SKILL_ROOT` to the
checkout root when only the skill modules changed.
