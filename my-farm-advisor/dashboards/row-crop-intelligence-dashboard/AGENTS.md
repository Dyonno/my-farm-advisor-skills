# Local Instructions

## Purpose

`dashboards/row-crop-intelligence-dashboard/` owns the reusable grower-level
Row Crop Intelligence dashboard: one interactive Plotly HTML page covering all
fields across every discovered farm under a grower for one analysis year, with
a multi-year weather baseline, soil health scoring, crop history, explicit
H1–H4 hypothesis tests, sensitivity checks, a field-linked timeline and spatial
explorer, and generated investigation priorities.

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
  `DashboardInputs`), score logic in `soil_metrics.py`, NDVI/canopy and
  observation-confidence metrics in `ndvi_metrics.py`, spatial persistence in
  `spatial_metrics.py`, weather metrics in `weather_metrics.py`, sample rules,
  sensitivity checks, and hypothesis verdicts in `relationships.py`,
  narrative/priorities/recommendations in `narrative.py`, figure builders in
  `plotting.py`, browser panels in `timeline_panel.py`,
  `relationship_panel.py`, `spatial_panel.py`, and `map_panel.py`, and the
  full-bleed SVG field map in `map_panel.py`.
- Keep Soil Health Score formulas, weights, and thresholds centralized in
  `soil_metrics.py`; call the largest weighted gap the **largest soil score
  limitation** (score accounting), and use **potential production constraint**
  only where canopy/weather/spatial evidence also aligns.
- Enforce sample-size guardrails in `relationships.py` and the browser:
  correlations need `>= 6` complete pairs with leave-one-out and
  low-confidence-exclusion sensitivity; 4–5 pairs are descriptive only; Corn
  (n=3) is descriptive only with no correlation or trend line. Do not rank
  explanatory variables by correlation strength.
- Suppress post-peak decline and persistence for Low observation-confidence
  fields at source (`post_peak_metric_status = suppressed_low_confidence`) and
  exclude them from production-investigation triggers.
- Generate the HTML as one interactive Plotly file (inline Plotly.js; field
  overlays, charts, timeline, relationship and spatial explorers work offline,
  while optional Esri World Imagery basemap tiles load at view time) plus
  supporting CSVs and a `manifest.json` with per-farm input hashes, methods,
  coverage, summaries (including hypotheses, recommendation counts, sensitivity
  findings, observation-confidence counts, weather profiles), warnings,
  limitations, output hashes, and command line.
- Write runtime artifacts under
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`.
  Keep generated outputs and raw data out of Git.
- Keep the narrative generated from computed frames so numbers and claims stay
  in sync with the tables, including the four-question executive brief,
  hypothesis verdicts/caveats, and the association-not-causation caveat.
- Avoid hard-coded data claims in narrative copy; derive crop counts, field
  counts, rankings, anomalies, and confidence counts from the inputs. Keep the
  two-reference weather comparison (full baseline and baseline excluding the
  target year) and the fixed Apr 1–Oct 31 timeline axis.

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
