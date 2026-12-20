# AI Usage Documentation

This file explains how AI tools were used to build the Row Crop Intelligence
Data Dashboard and the reusable skill behind it. The short version: AI was used
as a pair-programming, review, and documentation assistant, while every
analytical output was checked against deterministic runtime computations and
tests.

## Tools used

- **AI coding assistant (OpenCode):** used interactively for code scaffolding,
  refactoring, debugging, test generation, documentation drafting, and
  adversarial review of the dashboard implementation.
- **GitHub Copilot-style completions were not relied on** as an unreviewed
  source of analytical logic; the analytical formulas live in readable Python
  modules (`soil_metrics.py`, `weather_metrics.py`, `ndvi_metrics.py`,
  `narrative.py`) and are documented in the README, GUIDE, and `manifest.json`.

## Where AI assisted

1. **Skill and pipeline structure** — helped lay out the reusable grower-level
   dashboard skill under `my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`
   and the runtime CLI entrypoint
   `my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py`,
   following the existing repository conventions and validator rules.
2. **Data integration and multi-farm aggregation** — helped design
   `resolve_grower_inputs` so that a run discovers every farm under a grower by
   default, keeps single-farm slugs unchanged, and prefixes `<farm>/<field>`
   slugs when a grower has multiple farms so joins and output tables stay
   unique. `--farm` remains an optional single-farm restriction.
3. **Visualization and layout** — helped implement the Plotly and full-bleed
   SVG field map: inline Plotly.js HTML, KPI band, story cards, seven Plotly
   views, map layer buttons, tooltips, pan/zoom/reset, and responsive CSS.
   Plotly/D3 was selected over heavier frameworks as required by the brief.
4. **Analytical narrative** — helped write the deterministic narrative module,
   including the **What mattered most** variable-importance synthesis based on
   across-field Pearson correlations with 2023 peak NDVI, limiting-component
   counts, and weather anomalies, with explicit "screening association, not
   causation or yield" caveats.
5. **Debugging** — used to trace runtime bootstrap/source-copy issues, slug
   join mismatches, raster path resolution, and missing-value/`nan` rendering
   edge cases. Fixes were verified by rerunning the pipeline and inspecting the
   regenerated HTML, CSVs, and manifest.
6. **Documentation** — assisted drafting the skill README/GUIDE/AGENTS/examples
   docs, the umbrella README routing, this file, and
   [`Supplementary Dashboard Info.md`](Supplementary%20Dashboard%20Info.md).
7. **Adversarial review** — used to critique the first baseline and identify
   real gaps (single-farm scope vs grower-level requirement, missing explicit
   variable-importance discussion, runtime prerequisites not documented,
   "self-contained" wording that ignored online Esri basemap tiles, portal
   still exposing old dashboards). Each point was addressed in code/docs and
   rechecked.

## How outputs were verified

The project requirement is that the author understands and verifies all
outputs. Verification steps actually run:

- **Unit tests:** `PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py'`
  in the dashboard skill — **21 tests pass**, covering weather metrics, soil
  score normalization and limiting components, NDVI filtering, narrative and
  variable-importance output, multi-farm aggregation, single-farm selection,
  and HTML rendering.
- **Repository validator:** `./scripts/validate.sh` — **44 pass, 0 warn,
  0 fail**, including markdown link, skill metadata, and forbidden-asset checks.
- **Runtime regeneration:** refreshed the runtime source with the installer
  and reran `run_row_crop_dashboard.py --grower ia-demo-grower --year 2023`
  against the real runtime tree; confirmed the HTML, seven CSVs, and manifest
  were written under `dashboards/row-crop-intelligence/ia-demo-grower/2023/`.
- **Dry-run and content checks:** verified `--dry-run` prints farms, fields,
  coverage, NDVI summary, soil score, weather, warnings, and output path
  without writing; confirmed no `nan`/`None` strings in visible dashboard
  content and that narrative numbers match the CSV tables and manifest.
- **Browser smoke check:** rendered the final HTML in headless Chromium;
  confirmed seven Plotly chart containers, 29 traces, 10 mapped field
  overlays, the variable-importance narrative section, and no uncaught
  JavaScript errors. (Chromium in the sandbox lacked system fonts, so visual
  text glyphs were not available, but the DOM, SVG geometry, and JS execution
  were verified.)
- **Hosting check:** rebuilt the Cloudflare Access-gated static portal so it
  publishes only the Row Crop Intelligence dashboard; verified locally that
  the new HTML is served (SHA-256 matches the runtime artifact), that the
  nine legacy report/map URLs return 404, and that
  <https://dashboard.renfrewgrazing.com> redirects unauthenticated requests to
  Cloudflare Access as expected.

## Human responsibility and limits

AI can produce plausible but wrong code or prose. The dashboard's numbers are
not written by AI: they are computed from the runtime datasets at generation
time, stored in CSVs and `manifest.json`, and rendered into the HTML. The
author remains responsible for reviewing the methods, checking interpretations
against agronomic sense, and validating any management decision in the field.
The AI-generated narrative intentionally avoids causal claims and flags the
limitations of sparse Sentinel cadence, cross-field correlations with n = 10,
crop-mix confounding, grid-cell weather, heuristic rotation outlook, and
unconditioned-DEM slope proxies.
