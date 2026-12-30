# AI Usage Documentation

This file explains how AI tools were used to build the Row Crop Intelligence
Data Dashboard and the reusable skill behind it. In short: AI was used as a
pair-programming, review, and documentation assistant, while every analytical
output was checked against deterministic runtime computations, tests, and
browser interaction checks.

## Tools used

- **AI coding assistant (OpenCode):** used interactively for code scaffolding,
  refactoring, debugging, test generation, documentation drafting, and
  adversarial review of the dashboard implementation and its analytical and
  presentation rework.
- **GitHub Copilot-style completions were not relied on** as an unreviewed
  source of analytical logic; formulas and decision rules live in readable
  Python modules (`soil_metrics.py`, `weather_metrics.py`, `ndvi_metrics.py`,
  `spatial_metrics.py`, `relationships.py`, `narrative.py`) and are documented
  in the README, GUIDE, dashboard Methodology dialog and `manifest.json`.

## Where AI assisted

1. **Skill and pipeline structure** — helped lay out the reusable grower-level
   dashboard skill under `my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`
   and the runtime CLI entrypoint
   `my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py`.
2. **Analytical rework (retained)** — helped implement crop-relative canopy
   metrics, observation-confidence scoring with low-confidence suppression,
   aligned-grid spatial persistence, relationship sample-size guardrails,
   H1–H4 verdicts with sensitivity checks, Soil Health Score limitations, and
   weather reference comparisons.
3. **Materiality priority refinement** — helped replace automatic below-median
   product flags with documented materiality rules (Verify / Priority / Concern
   / Positive benchmark / Monitor), short field actions (≤20 words), a
   near-median guard, and a threshold-sensitivity validation recorded in the
   manifest. Soil-score limitations alone stay out of overview alerts.
4. **Presentation redesign** — helped simplify the five-section report into
   three views with progressive disclosure: **Farm overview** (four reference
   indicators, priority map, crop-relative diverging comparison, short priority
   table), **Field investigation** (four field metrics, paired spatial maps,
   shared-axis weather timeline, soil comparison chart, one recommended action),
   and **Relationship analysis** (scatter + compact evidence strip + hypothesis
   matrix). Methodology, full tables, detailed recommendation categories and
   supporting charts moved behind one-click dialogs.
5. **Visualization and interaction** — helped implement the categorical priority
   map layer with labels, clipped low-confidence comparison bar, paired SVG
   spatial maps with linked cell hover, full-width three-panel timeline with
   dry/heat shading and deficit toggle, pH/slope target bands in the soil chart,
   accessible tabs with hash state, and dialog/Plotly resize behavior.
6. **Debugging** — used to trace runtime slug/raster issues, missing-value
   rendering, escaped confidence markup, low-confidence suppression, shared
   timeline axis range, duplicate relationship plot IDs/overlap, and
   dialog-open mapping. Fixes were verified by rerunning tests, runtime
   regeneration and headless Chromium screenshots/interactions.
7. **Documentation** — assisted drafting the skill README/GUIDE/examples,
   umbrella README routing, `Supplementary Dashboard Info.md`, this file and
   the changelog. All numbers were checked against the regenerated runtime
   manifest and CSV outputs.
8. **Adversarial review** — used to critique the baseline and both rework
   iterations for real gaps: single-farm scope, sparse scenes driving false
   conclusions, H3 confounding with senescence, cross-field weather inference
   with only three profiles, Corn n=3 correlation limits, escaped markup,
   timeline extrapolation/range drift, overly dense report-style presentation,
   and near-median peaks being flagged as production concerns. Each point was
   addressed in code/docs and rechecked.

## How outputs were verified

- **Unit tests:** `PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py'`
  in the dashboard skill — **45 tests pass**, covering weather metrics and
  reference-excluding-target anomalies, soil score normalization and
  renormalization, NDVI filtering, crop-relative metrics, observation
  confidence and low-confidence suppression, materiality rules and
  sensitivity/near-median guard, spatial persistence and chronic vs
  stress-induced area, relationship sample-size guardrails and H1–H4 verdicts,
  timeline payload/shared-axis markup, panel markup, multi-farm aggregation,
  three-tab HTML rendering and real confidence-badge markup.
- **Repository validator:** `./scripts/validate.sh` from the repo root —
  passes with 0 fail, including markdown relative-link, skill metadata,
  forbidden-path and forbidden-asset checks.
- **Runtime regeneration:** refreshed the runtime source with the installer and
  reran `run_row_crop_dashboard.py --grower ia-demo-grower --year 2023` against
  the real runtime tree; confirmed the HTML, **12 CSVs** and `manifest.json`
  were written under
  `dashboards/row-crop-intelligence/ia-demo-grower/2023/`. The run reported
  10 fields / 6,409 acres, 80 usable 2023 scenes of 81, average peak NDVI
  0.638, average Soil Health Score 79.3, target weather 509 mm / 1,956 GDD,
  spatial persistence on 8/10 fields, 3 weather profiles and `ia-r2` low
  observation confidence.
- **Manifest checks:** priorities are `verify: 1` (`ia-r2`), `priority: 1`
  (`ia-r9`), `concern: 1` (`ia-r10`), `positive: 2` (`ia-r5`, `ia-r1`),
  `monitor: 5`; overview priority rows are `ia-r2` Verify, `ia-r9` Priority,
  `ia-r10` Concern and `ia-r5` Positive. Materiality validation reports no
  near-median peak-only flags, with strict/loose sensitivity change sets
  (`ia-r1`; `ia-r8`, `ia-r10`). Hypotheses remain H1 Unsupported/Low, H2
  Partially supported/Low–moderate, H3 Partially supported/Low, H4 Partially
  supported/Low; recommendation counts remain Production investigation 2, Soil
  score limitation 5, Potential production constraint 1, Data verification 1.
- **Static content checks:** runtime HTML has no escaped confidence spans, no
  visible `nan`/`None`, three tabs, four overview indicators, four priority
  rows, paired spatial surfaces, hypothesis matrix, soil chart, methodology and
  detailed-data dialogs, and parseable JSON payloads for state, map, timeline,
  spatial and relationship data. Old five-section/executive-explanation
  headings are absent.
- **Headless Chromium interaction and screenshot checks:** verified no
  uncaught JS errors; overview fits a 1440×1000 desktop viewport with minimal
  scroll (~43 px); indicators show expected values; map defaults to
  Investigation priority with category legend and 10 labelled fields;
  low-confidence bar clipped/hatched; clicking a priority row opens Field
  investigation with `ia-r9`; spatial maps render 784 cells each with linked
  chronic cells; timeline renders full-width NDVI/rainfall/temperature panels
  sharing Apr 1–Oct 31 with observed/interpolated distinction, 14 shapes
  (dry/heat shading + thresholds), and working deficit toggle; selecting `ia-r5`
  shows paired unavailable spatial state; `ia-r2` shows Verify metrics/action;
  crop filtering works for Soybeans and Corn (descriptive-only); relationship
  evidence strip shows Organic matter vs Peak NDVI −0.58 / without `ia-r2`
  −0.17 / n=10 / Sensitive and “weakens considerably when ia-r2 is removed”;
  H1/H2/H4 configure scatter pair and evidence, H3 opens timeline evidence;
  Methodology and Detailed data dialogs open/close with formulas, identifiers,
  tables and 9 supporting charts; map click opens `ia-r7` in Field
  investigation.
- **Hosting check:** rebuilt the Cloudflare Access-gated static portal so it
  publishes only the Row Crop Intelligence dashboard; verified locally that
  the new HTML is served with matching SHA-256 and legacy URLs return 404.
  Authorised instructor emails were added to the Access allow policy, and the
  author verified live hosting and access after publishing the final build.

## Human responsibility and limits

AI can produce plausible but wrong code or prose. The dashboard's numbers are
computed from the runtime datasets at generation time, stored in CSVs and
`manifest.json`, and rendered into the HTML. The author remains responsible for
reviewing methods, checking interpretations against agronomic sense and
validating any management decision in the field. The narrative avoids causal
claims, states hypothesis verdicts with confidence, labels soil-score gaps as
score accounting, uses materiality thresholds rather than below-median alerts,
and flags sparse Sentinel cadence, small cross-field samples, crop/phenology
confounding, three-profile weather limits, heuristic rotation outlooks,
unconditioned-DEM slope proxies and the lack of pixel-aligned soil/terrain
rasters.
