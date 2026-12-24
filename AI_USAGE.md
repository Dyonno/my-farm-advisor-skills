# AI Usage Documentation

This file explains how AI tools were used to build the Row Crop Intelligence
Data Dashboard and the reusable skill behind it. In short: AI was used as a
pair-programming, review, and documentation assistant, while every analytical
output was checked against deterministic runtime computations, tests, and
browser interaction checks.

## Tools used

- **AI coding assistant (OpenCode):** used interactively for code scaffolding,
  refactoring, debugging, test generation, documentation drafting, and
  adversarial review of the dashboard implementation and its analytical
  rework.
- **GitHub Copilot-style completions were not relied on** as an unreviewed
  source of analytical logic; formulas and decision rules live in readable
  Python modules (`soil_metrics.py`, `weather_metrics.py`, `ndvi_metrics.py`,
  `spatial_metrics.py`, `relationships.py`, `narrative.py`) and are documented
  in the README, GUIDE, and `manifest.json`.

## Where AI assisted

1. **Skill and pipeline structure** — helped lay out the reusable grower-level
   dashboard skill under `my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`
   and the runtime CLI entrypoint
   `my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py`,
   following existing repository conventions and validator rules.
2. **Analytical rework** — helped implement the hypothesis-testing
   investigation: crop-relative canopy metrics and within-crop ranks,
   observation-confidence scoring with low-confidence suppression, aligned-grid
   spatial persistence and chronic vs stress-induced low area, relationship
   sample-size guardrails, H1–H4 verdicts with sensitivity checks, and the
   four-category recommendation framework (Production investigation, Soil
   score limitation, Potential production constraint, Data verification).
3. **Visualization and layout** — helped build the five-section investigation
   with executive brief, hypothesis cards, field-linked three-panel timeline
   (observed vs interpolated NDVI, rainfall, temperature, shared date axis,
   optional cumulative deficit), relationship explorer, SVG spatial explorer,
   full-bleed SVG field map, crop selector, table interactions, and responsive
   CSS. Plotly/D3 alternatives were evaluated against the brief's requirement
   for a self-contained interactive HTML page.
4. **Analytical narrative** — helped write deterministic interpretation:
   the four-question executive summary, evidence-linked hypothesis cards,
   field-specific recommendations with triggers and next checks, and explicit
   terminology that "largest soil score limitation" is score accounting while
   "potential production constraint" requires supporting canopy/weather/spatial
   evidence. Removed variable-importance ranking and next-crop prediction from
   the primary scorecard.
5. **Debugging** — used to trace runtime bootstrap/source-copy issues, slug
   join mismatches, raster path resolution, missing-value/`nan` rendering,
   escaped confidence-badge markup, shared timeline axis ranges, low-confidence
   suppression at source, and browser-panel state synchronization.
6. **Documentation** — assisted drafting the skill README/GUIDE/examples,
   umbrella README routing, `Supplementary Dashboard Info.md`, this file, and
   the changelog. All numbers in docs were checked against the regenerated
   runtime manifest and CSV outputs.
7. **Adversarial review** — used to critique the baseline and rework for real
   gaps: single-farm scope vs grower-level requirement, H3 confounding with
   senescence, sparse scenes and low-confidence fields driving production
   triggers, cross-field weather inference with only three profiles, Corn
   correlations with n=3, escaped `<span>` confidence labels, timeline
   extrapolation/range drift, and portal exposure of legacy dashboards. Each
   point was addressed in code/docs and rechecked.

## How outputs were verified

The project requirement is that the author understands and verifies all
outputs. Verification steps actually run:

- **Unit tests:** `PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py'`
  in the dashboard skill — **43 tests pass**, covering weather metrics and
  reference-excluding-target anomalies, soil score normalization and
  renormalization, NDVI filtering, crop-relative metrics, observation
  confidence and low-confidence suppression, spatial persistence and
  chronic vs stress-induced area, relationship sample-size guardrails and
  H1–H4 verdicts, timeline payload and shared-axis markup, panel markup,
  multi-farm aggregation, and HTML rendering.
- **Repository validator:** `./scripts/validate.sh` from the repo root —
  passes with 0 fail, including markdown relative-link, skill metadata,
  forbidden-path, and forbidden-asset checks.
- **Runtime regeneration:** refreshed the runtime source with the installer
  and reran `run_row_crop_dashboard.py --grower ia-demo-grower --year 2023`
  against the real runtime tree; confirmed the HTML, **12 CSVs**, and
  `manifest.json` were written under
  `dashboards/row-crop-intelligence/ia-demo-grower/2023/`. The run reported
  10 fields / 6,409 acres, 80 usable 2023 scenes of 81, average peak NDVI
  0.638, average Soil Health Score 79.3, target weather 509 mm / 1,956 GDD,
  spatial persistence on 8/10 fields, 3 weather profiles, and `ia-r2` low
  observation confidence.
- **Static content checks:** verified the runtime HTML has no escaped
  confidence spans, real `badge--conf-*` spans, no visible `nan`/`None`,
  five section headings, 8 map layer buttons, no legacy `CARTO/OpenStreetMap`
  references, and parseable JSON payloads for timeline, spatial, relationship,
  map, and dashboard state. `manifest.json` hypotheses are H1 Unsupported/Low,
  H2 Partially supported/Low–moderate, H3 Partially supported/Low, H4
  Partially supported/Low; recommendation counts are Production investigation 2,
  Soil score limitation 5, Potential production constraint 1, Data
  verification 1; observation confidence counts are High 7, Medium 2, Low 1.
- **Headless Chromium interaction check:** verified no uncaught JavaScript
  errors; crop selector All crops/Soybeans/Corn filtering (table rows, map
  fields, relationship traces and descriptive-only Corn notice); timeline
  renders interpolated + observed + crop benchmark + selected peak + rainfall
  + cumulative deficit + daily max temperature + ≥35 °C exposure traces, shared
  date range `['2023-04-01','2023-10-31']`, working deficit toggle; spatial
  explorer renders 784 SVG cells with chronic cells highlighted and an
  explicit unavailable state for unaligned fields; field selection via
  timeline select, canopy table row, and map click updates linked labels and
  panels; map layer switch updates active layer and legend; relationship
  variable change updates summary/sensitivity and rejects Corn trend lines;
  summary cards, hypothesis verdicts, and suppressed `ia-r2` metrics render.
- **Hosting check:** rebuilt the Cloudflare Access-gated static portal so it
  publishes only the Row Crop Intelligence dashboard; verified locally that
  the new HTML is served with matching SHA-256 and that the nine legacy
  report/map URLs return 404.

## Human responsibility and limits

AI can produce plausible but wrong code or prose. The dashboard's numbers are
not written by AI: they are computed from the runtime datasets at generation
time, stored in CSVs and `manifest.json`, and rendered into the HTML. The
author remains responsible for reviewing the methods, checking interpretations
against agronomic sense, and validating any management decision in the field.
The narrative intentionally avoids causal claims, states hypothesis verdicts
with confidence, labels the largest soil score limitation as score accounting
rather than a production constraint, and flags sparse Sentinel cadence,
cross-field samples of 10 (7 Soybeans, 3 Corn, 8 spatial), crop-mix and
phenology confounding, three-profile weather limits, heuristic rotation
outlooks, and unconditioned-DEM slope proxies.
