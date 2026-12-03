# Field-Year Dashboard Examples

## Smoke run

From the repository root, with the runtime configured:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root

# Show the resolved inputs, season, checks, and headline events.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021 --dry-run

# Render the default per-field-year runtime artifact.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021

# Write the committed Assignment 3 example.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021 \
  --output reports/assignment-3-field-dashboard/ia-r3_2021_dashboard.png
```

A healthy `ia-r3` / 2021 run prints:

```text
  crop: Soybeans (CDL 5), 98.62%; join: Soybeans (agree)
  season: frost 2021-04-22 to 2021-10-23 (185 days)
  axis: 2021-03-20 to 2021-11-30 (256 daily rows)
  NDVI: 9 scenes; max gap 55 days
  weather: 256/256 axis days; 185 season days
  checks: 8 PASS, 1 WARN, 0 FAIL
```

The only WARN is the expected sparse NDVI cadence (55-day maximum gap).

## Output tree

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/field-year-dashboard/ia-r3/2021/
├── ia-r3_2021_dashboard.png
├── aligned_daily.csv
├── events.csv
├── data_checks.csv
└── manifest.json
```

Expected headline events:

1. NDVI green-up +0.59, June 5 to July 20 (45-day gap)
2. Peak NDVI 0.89 on August 22
3. NDVI senescence -0.67, September 1 to October 26 (55-day gap)
4. 18-day heat period June 3-20, maximum 38.5 °C
5. 60.5 mm wet spell over 3 days ending August 29
6. Frost bookends April 22 and October 23

Season totals for the same window: 1,909 GDD and 482 mm precipitation.

## Checking a run

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" - <<'PY'
import json
import os
from pathlib import Path

root = Path(os.environ["DATA_PIPELINE_DATA_ROOT"]) / (
    "data-pipeline/dashboards/field-year-dashboard/ia-r3/2021"
)
manifest = json.loads((root / "manifest.json").read_text())
print(manifest["season"])
print(manifest["summaries"]["season_totals"])
print(manifest["summaries"]["checks"])
for event in manifest["summaries"]["headline_events"]:
    print(event["index"], event["panel"], event["caption"])
print("png bytes:", manifest["outputs"]["dashboard"]["bytes"])
PY
```

The PNG must stay under 1 MB. If it does not, the renderer retries at lower DPI
before returning; pass `--max-bytes` to change the cap or `--dpi` to set the
starting resolution.

## Unit tests

The tests use synthetic frames and do not need the runtime data:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
  discover -s my-farm-advisor/dashboards/field-year-dashboard/tests
```

They cover frost-window detection, the observed-versus-display NDVI split, GDD
clipping and season reset, heat/wet-spell/frost event detection, observed NDVI
change events, and the check summary.

## Visual check

Open the PNG and confirm:

- the four panel titles are complete and not clipped
- panel markers 1-6 match the sidebar captions
- the temperature heat callout sits inside the axes
- the precipitation legend does not cover the wet-spell marker
- the frost-free band starts and ends at the dates in the subtitle
- no panel is blank and the shared month labels line up vertically

## Runtime smoke without the installer

If the runtime source has already been refreshed, the runtime copy is the
authoritative entrypoint:

```bash
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src/scripts/run_field_dashboard.py" \
  --field ia-r3 --year 2021 --dry-run
```

Run `data-pipeline/scripts/install.sh --non-interactive --force-refresh` after
editing the checkout CLI, or set `MY_FARM_ADVISOR_SKILL_ROOT` to the checkout
root when only the skill modules changed.
