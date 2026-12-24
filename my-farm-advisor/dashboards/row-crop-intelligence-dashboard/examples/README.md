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
  coverage: 8/10 fields with full layers; NDVI 80 usable 2023 scenes
  avg peak NDVI: 0.638 (top: ia-r5 0.689)
  avg Soil Health Score: 79.3 / 100
  target weather: precip 509 mm, GDD 1,956
  warnings: 4
    - Spatial NDVI persistence unavailable for ia-r5: usable scenes do not share an aligned grid.
    - Spatial NDVI persistence unavailable for ia-r8: usable scenes do not share an aligned grid.
    - 2 field(s) are missing one or more data layers.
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
├── spatial_scene_metrics_2023.csv
├── weather_event_metrics_2023.csv
├── weather_scene_intervals_2023.csv
├── relationship_sensitivity_2023.csv
├── hypotheses_2023.csv
└── manifest.json
```

The HTML has Plotly.js inlined and is roughly 5.9 MB; charts, tables, field
overlays, timeline, relationship explorer, and spatial explorer work offline,
while the optional Esri World Imagery basemap tiles need network access to
display.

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
print("hypotheses:", [(h["id"], h["verdict"], h["confidence"]) for h in manifest["summaries"]["hypotheses"]])
print("rec counts:", manifest["summaries"]["recommendation_counts"])
print("score components:", manifest["methods"]["soil_health_score"]["components"])
PY
```

## Unit tests

The tests use synthetic frames and do not need the runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests \
  -p 'test_*.py'
```

They cover Soil Health Score normalization and renormalization, GDD/
precipitation/heat thresholds, fixed-season weather and baseline anomalies
(including reference excluding target year), cumulative precipitation bands,
NDVI target-year summaries, observation confidence and low-confidence
suppression, crop-relative metrics, spatial persistence/chronic vs
stress-induced area, relationship sample-size guardrails and H1–H4 verdicts,
timeline payloads and shared-axis markup, panel markup, multi-farm aggregation,
and HTML rendering.

## Visual and data check

Open the HTML and confirm:

- the header chips, KPI cards, and four-question executive brief match computed
  values; H1–H4 cards show verdicts and confidence
- all ten field polygons render and the map layer buttons switch metrics
  (including crop-relative NDVI deviation, AWC, organic matter, within-field
  IQR, persistent low area, Soil Health Score, slope, acreage)
- the crop selector filters table rows, map fields, relationship traces, and
  recommendation counts; Corn shows a descriptive-only warning with no
  correlation or trend line
- the timeline defaults to a spatial-available field, shows observed markers
  distinct from interpolated segments, shares Apr 1–Oct 31 across its three
  axes, and the cumulative deficit toggle retitles the axis `Deficit (mm)`
- selecting a field from the timeline, canopy table, scorecard, or map updates
  the linked labels, timeline, and spatial explorer
- the spatial explorer renders SVG cells with chronic cells highlighted, or an
  explicit unavailable message for `ia-r5` / `ia-r8`
- the canopy metrics table flags `ia-r2` as Low observation confidence with
  `suppressed` decline/persistence and no `nan`/`None` strings
- the weather table highlights 2023 and matches `weather_farm_yearly_2021_2025.csv`
- the soil table shows the largest score limitation, and only `ia-r9` appears
  as a potential production constraint
- the relationship explorer respects sample rules and sensitivity outputs match
  `relationship_sensitivity_2023.csv`
- the five section headings and expandable methodology details are present; no
  escaped confidence-badge HTML is visible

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
