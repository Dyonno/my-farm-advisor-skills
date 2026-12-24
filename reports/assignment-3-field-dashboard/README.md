# Assignment 3 field-year dashboard

This folder holds the committed example image for the reusable
`field-year-dashboard` subskill.

- **Dashboard:**
  [`ia-r3_2021_dashboard.png`](ia-r3_2021_dashboard.png) — one page, under 1 MB,
  four panels on a shared daily axis.
- **Skill:**
  [`my-farm-advisor/dashboards/field-year-dashboard/`](../../my-farm-advisor/dashboards/field-year-dashboard/)

## Source run

- Field-year: `ia-r3` / 2021
- Crop: soybeans (CDL code 5) on 98.62% of the field; NDVI crop join agrees
- NDVI: 9 Sentinel-2 scenes, March 20 to November 30
- Weather: 365 daily rows, all 256 axis days present
- Season: frost-free April 22 to October 23 (185 days)
- Season totals: 1,909 GDD and 482 mm precipitation
- Checks: 8 PASS, 1 WARN (sparse NDVI cadence), 0 FAIL

Headline events: NDVI green-up +0.59 from June 5 to July 20; peak 0.89 on
August 22; senescence -0.67 from September 1 to October 26; an 18-day heat
period June 3-20 peaking at 38.5 °C; a 60.5 mm wet spell ending August 29; and
frost bookends April 22 and October 23.

## Rebuild

From the repository root, with the runtime configured:

```bash
DATA_PIPELINE_DATA_ROOT=/path/to/my-farm-advisor-runtime \
  /path/to/my-farm-advisor-runtime/data-pipeline/.venv/bin/python \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021 \
  --output reports/assignment-3-field-dashboard/ia-r3_2021_dashboard.png
```

The runtime run also writes `aligned_daily.csv`, `events.csv`,
`data_checks.csv`, and `manifest.json` under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/field-year-dashboard/ia-r3/2021/`.
Those audit files stay out of Git; this folder keeps only the committed image
and these notes.

## Validation

```bash
./scripts/validate.sh
```
