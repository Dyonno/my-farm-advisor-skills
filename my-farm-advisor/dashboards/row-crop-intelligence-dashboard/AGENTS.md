# Local Instructions

## Purpose

`dashboards/row-crop-intelligence-dashboard/` owns the reusable grower-level
Row Crop Intelligence dashboard: one interactive Plotly HTML page covering all
fields on a farm for one analysis year, with a multi-year weather baseline,
soil health scoring, crop history, and generated decision support.

## Safe edit scope

Stay inside `dashboards/row-crop-intelligence-dashboard/` except for the runtime
entrypoint `data-pipeline/src/scripts/run_row_crop_dashboard.py`, the
`dashboards/INDEX.md` routing link, and the umbrella `INDEX.md`/`SKILL.md`
routing entries. Do not change sibling workflows or root policy from a dashboard
task unless explicitly requested.

## Contract

- Resolve all inputs from `DATA_PIPELINE_DATA_ROOT`; never hard-code a checkout
  or a `/tmp` data path.
- Keep the dashboard grower/farm/year-scoped: analyze every discovered field on
  the selected farm and never mix in other growers' data.
- Keep `src/row_crop_dashboard.py` as orchestration. Put path resolution and
  loading in `inputs.py`, score logic in `soil_metrics.py`, NDVI and weather
  metrics in their modules, narrative/priority text in `narrative.py`, and
  figure builders in `plotting.py`.
- Keep Soil Health Score formulas, weights, and thresholds centralized in
  `soil_metrics.py`; the HTML, manifest, and docs must reflect the same values.
- Exclude low-valid NDVI scenes from metrics and plots, and record the exclusion
  count in the manifest and narrative.
- Generate the HTML as one self-contained Plotly file (inline Plotly.js) plus
  supporting CSVs and a `manifest.json` with input hashes, methods, coverage,
  summaries, warnings, limitations, and output hashes.
- Write runtime artifacts under
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`.
  Keep generated outputs and raw data out of Git.
- Keep the narrative generated from computed frames so numbers and claims stay
  in sync with the tables.
- Avoid hard-coded data claims in narrative copy; derive crop counts, field
  counts, rankings, and anomalies from the inputs.

## Read nearby docs first

Read `README.md` and `GUIDE.md`. For routing context, read `../INDEX.md` and
`../../INDEX.md`.

## Local validation

Run the repository validator from the repo root:

```bash
./scripts/validate.sh
```

Then run the unit tests and a dry-run/smoke render from `examples/README.md`,
confirm the HTML, CSV tables, and manifest are written under the runtime root,
and inspect the HTML for missing values (`nan`/`None`), blank chart containers,
and chart labels that match the supporting tables. Refresh the runtime source
with `data-pipeline/scripts/install.sh ... --force-refresh --no-install-deps`
after editing the checkout entrypoint.
