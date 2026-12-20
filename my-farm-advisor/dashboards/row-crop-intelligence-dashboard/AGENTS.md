# Local Instructions

## Purpose

`dashboards/row-crop-intelligence-dashboard/` owns the reusable grower-level
Row Crop Intelligence dashboard: one interactive Plotly HTML page covering all
fields across every discovered farm under a grower for one analysis year, with a
multi-year weather baseline, soil health scoring, crop history, variable
importance synthesis, and generated decision support.

## Safe edit scope

Stay inside `dashboards/row-crop-intelligence-dashboard/` except for the runtime
entrypoint `data-pipeline/src/scripts/run_row_crop_dashboard.py`, the
`dashboards/INDEX.md` routing link, and the umbrella `INDEX.md`/`SKILL.md`
routing entries. Do not change sibling workflows or root policy from a dashboard
task unless explicitly requested.

## Contract

- Resolve all inputs from `DATA_PIPELINE_DATA_ROOT`; never hard-code a checkout
  or a `/tmp` data path.
- Keep the dashboard grower/year-scoped: discover every farm under the grower,
  analyze all of their fields together, and never mix in other growers' data.
  `--farm` is an optional single-farm restriction; when multiple farms are
  analyzed, prefix field slugs with the farm slug so joins and outputs stay
  unique.
- Keep `src/row_crop_dashboard.py` as orchestration. Put path resolution and
  loading in `inputs.py` (`resolve_grower_inputs` aggregates per-farm
  `DashboardInputs`), score logic in `soil_metrics.py`, NDVI and weather
  metrics in their modules, narrative/priority/variable-importance text in
  `narrative.py`, figure builders in `plotting.py`, and the full-bleed SVG field
  map in `map_panel.py`.
- Keep Soil Health Score formulas, weights, and thresholds centralized in
  `soil_metrics.py`; the HTML, manifest, and docs must reflect the same values.
- Exclude low-valid NDVI scenes from metrics and plots, and record the exclusion
  count in the manifest and narrative.
- Generate the HTML as one interactive Plotly file (inline Plotly.js; field
  overlays and charts work offline, while optional Esri World Imagery basemap
  tiles load at view time) plus supporting CSVs and a `manifest.json` with
  per-farm input hashes, methods, coverage, summaries (including variable
  importance), warnings, limitations, and output hashes.
- Write runtime artifacts under
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`.
  Keep generated outputs and raw data out of Git.
- Keep the narrative generated from computed frames so numbers and claims stay
  in sync with the tables, including the "What mattered most" variable
  importance synthesis and its association-not-causation caveat.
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
