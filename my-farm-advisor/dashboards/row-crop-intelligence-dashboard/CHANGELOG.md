# Changelog

## 2026-12-24 — Presentation simplification and materiality priorities

Simplified the investigation into a three-view dashboard while retaining the
existing analytical calculations, exports and manifest. Added materiality
rules so near-median peaks are not framed as production problems.

### Presentation changes

- Replaced the five-section scrolling report with three tabs:
  - **Farm overview** — four compact reference indicators (rainfall, extreme-heat
    days, average peak canopy, imagery confidence), investigation-priority map
    as the default layer, crop-relative diverging comparison, and a short
    priority table (Verify / Priority / Concern / Positive).
  - **Field investigation** — field selector and four metrics, paired
    within-field canopy/persistent-low SVG maps with linked cell hover, full-width
    three-panel seasonal timeline (NDVI / rainfall or deficit / temperature) with
    dry and ≥35 °C shading, soil characteristics comparison chart with pH and
    slope target bands, and one short recommended action with expandable evidence.
  - **Relationship analysis** — interactive scatter, compact evidence strip
    (correlation, without low-confidence, sample size, evidence status), one
    sentence interpretation, and an interactive H1–H4 matrix. H1/H2/H4 configure
    the scatter; H3 opens the field timeline and its interval evidence.
- Moved formulas, thresholds, sample rules, sources, IDs and timestamp into a
  one-click **Methodology** dialog; moved full canopy metrics, field evidence
  register, soil inputs, weather baseline, detailed recommendation categories
  and supporting charts into a **Detailed data** dialog.
- Removed the written four-question executive answers, long investigation
  question and large hypothesis cards from the default view.
- Added restrained colour semantics (green positive, amber concern, red
  priority, blue water, purple verification, grey monitor/unavailable), text
  labels alongside colour, accessible tabs with hash state, map field labels,
  low-confidence clipped hatched bar, and dialog/Plotly resize handling.

### Analytical refinement

- Added materiality priority rules in `narrative.py`:
  - Verify: low observation confidence or `<5` usable scenes.
  - Priority: persistent low area ≥15%, crop-relative peak ≤−0.05, or ≥3
    moderate signals.
  - Concern: a moderate signal (peak ≤−0.025, IQR ≥ crop median +0.05, decline
    ≥ crop median +0.02 NDVI/30 d, persistent low ≥ max(8%, Q75)).
  - Positive: peak ≥+0.025 with adequate confidence.
  - Monitor: no material trigger; soil-score limitations alone stay out of
    overview alerts.
- Near-median peaks are no longer standalone production concerns: `ia-r10`
  (peak −0.004) is now a Concern driven by IQR 0.22 and decline 0.30 NDVI/30 d;
  `ia-r9` (peak −0.012) is Priority driven by 29.9% persistent low-canopy area;
  `ia-r2` is Verify; `ia-r5` is Positive benchmark.
- Recorded thresholds, near-median guard and strict/loose sensitivity results in
  `manifest.json` under `summaries.materiality_validation`, plus
  `investigation_priority_counts` and `overview_priority_fields`.
- Added new priority/evidence columns to `field_metrics_<year>.csv`; existing
  metric columns, hypotheses, relationships and all 13 manifest outputs retained.

### Verification

- Unit tests: **45 pass** (added materiality/near-median and sensitivity test).
- Runtime regenerated: 10 fields, 6,409 acres, HTML ~5.9 MB, 12 CSVs + manifest.
- Headless Chromium: no JS errors; verified tabs, four indicators, priority
  table and clicks, map priority layer and labels, paired spatial maps and
  unavailable field, full-width timeline and deficit toggle, soil chart, field
  selection, crop filter, relationship evidence/sentence, hypothesis matrix
  navigation, both dialogs and map click. Overview fits 1440×1000 with minimal
  scroll (~43 px).
- Fixed duplicate relationship plot ID/layout overflow and dialog target mapping
  during browser verification.

## 2026-12-23 — Agricultural investigation rework

Reworked the grower-level Row Crop Intelligence dashboard into an explicit
hypothesis-testing investigation while keeping the reusable skill, pipeline,
Soil Health Score, Plotly/SVG infrastructure, runtime layout, hosted portal,
and grower/farm scope intact.

### Analytical changes

- Added crop selector (**All crops / Soybeans / Corn**), crop-relative peak and
  season-mean metrics, and within-crop ranks; replaced whole-farm peak ranking
  as the primary canopy comparison.
- Added canopy metrics: peak date, seasonal integral (interpolated only between
  observed scenes), post-peak decline/30 d, canopy persistence (with censoring
  flag), within-field IQR, chronic persistent low area, and stress-induced low
  area.
- Added observation-confidence scoring (High/Medium/Low) and source-level
  suppression of post-peak decline and persistence for low-confidence fields
  (`post_peak_metric_status = suppressed_low_confidence`).
- Added aligned-grid spatial persistence analysis (8/10 fields in the demo;
  `ia-r5` and `ia-r8` lack a shared grid) with within-field spatial explorer
  and soil/terrain context.
- Added exploratory relationship matrix with explicit sample rules (≥6
  complete pairs for Pearson/Spearman + leave-one-out + low-confidence
  exclusion; 4–5 descriptive scatter; <4 summaries; Corn n=3 descriptive only)
  and no variable-importance ranking.
- Added explicit H1–H4 hypothesis verdicts with confidence, evidence, caveats,
  and sensitivity checks:
  - H1 AWC vs post-peak/persistence: Unsupported / Low.
  - H2 Soil Health Score vs crop-relative canopy: Partially supported / Low–moderate.
  - H3 heat/rainfall deficits vs post-peak decline: Partially supported / Low,
    with stage/timing caveat (stressed intervals start at median NDVI 0.60 on
    Aug 22 vs 0.10 on Oct 21 for unstressed; all intervals starting above 0.25
    NDVI were stressed).
  - H4 crop-relative performance vs spatial variability: Partially supported / Low.
- Added weather baseline reference excluding the target year, weather profiles
  table, event metrics, and post-peak scene-weather intervals.
- Replaced priority tiers with evidence-based investigation categories:
  Production investigation (2), Soil score limitation (5), Potential production
  constraint (1), Data verification (1). Terminology now distinguishes
  "largest soil score limitation" (score accounting) from "potential production
  constraint" (requires canopy/weather/spatial alignment).

### Page changes

- Rebuilt page as five sections: **01 Farm overview**, **02 Crop performance
  and variability**, **03 Environmental influences**, **04 Soil constraints and
  relationships**, **05 Management priorities**, plus expandable **Methodology,
  sample rules & data notes**.
- Added a four-question executive brief (What happened? / What might explain
  it? / How confident are we? / What should be investigated next?) and explicit
  hypothesis cards.
- Added field-linked three-panel NDVI/rainfall/temperature timeline with shared
  Apr 1–Oct 31 date axis, observed points distinct from linear interpolation
  between scenes, same-crop peer benchmark with peer count, selected-field
  peak, optional cumulative rainfall deficit showing `Deficit (mm)`, and
  no extrapolation.
- Added field-linked spatial pattern explorer (inline SVG 28×28 cells, chronic
  cells highlighted), relationship explorer with guardrails, sensitivity
  findings table, and weather-profile view.
- Fixed escaped `<span>` confidence-label HTML; removed next-crop prediction
  from the primary scorecard (rotation retained as context only); fixed
  timeline shared-axis range via base `xaxis3` `range`.

### Outputs and verification

- Runtime now records 13 manifest outputs — the HTML plus 12 CSVs — and
  writes `manifest.json` alongside them (adds
  `spatial_scene_metrics_2023.csv`, `weather_event_metrics_2023.csv`,
  `weather_scene_intervals_2023.csv`, `relationship_sensitivity_2023.csv`,
  `hypotheses_2023.csv`) + `manifest.json`.
- Tests rewritten/expanded: **43 tests pass**.
- Headless Chromium checks: no JS errors; crop selector, timeline, deficit
  toggle, spatial explorer, field selection from timeline/table/map, map layers,
  relationship guardrails, summary, hypotheses, and suppressed `ia-r2` metrics
  all verified.
- Runtime manifest confirms hypotheses and recommendation/confidence counts;
  HTML has no escaped confidence spans, `>nan<`, or `>None<`.

## 2026-12-20 — Working dashboard baseline

First browser-verified baseline of the grower-level Row Crop Intelligence
dashboard. Future layout, content, and hosting tweaks should be made as
separate commits on top of this baseline so this known-working version can be
diffed and restored.

### Dashboard scope

- Grower/farm/year: `ia-demo-grower` / `ia-demo-farm` / `2023`.
- Climate baseline: `2021–2025` fixed growing season (Apr 1–Oct 31).
- All 10 fields included; 6,409 acres across Kossuth County, Iowa.

### Included views and behavior

- KPI band and three generated story cards (canopy, weather/water, soil).
- Full-bleed interactive field map with an SVG field-boundary overlay over
  Esri World Imagery tiles, selectable metric buttons, legend, hover tooltips,
  drag-to-pan, wheel zoom, +/- controls, and reset/fit control. The field
  overlay still renders if Esri tiles are unavailable.
- Plotly NDVI seasonal curves with field-focus dropdown, peak-NDVI ranking,
  NDVI vs Soil Health Score scatter, 2019–2023 crop-history heatmap,
  precipitation/GDD weather trends, cumulative precipitation vs baseline band,
  and stacked soil component chart.
- All-field scorecard table, narrative interpretation, priority actions, data
  coverage tables, CSV exports, and strict-JSON `manifest.json`.

### Verification at baseline

- Dashboard unit tests: 19 passed.
- Repository validation: 44 pass / 0 warn / 0 fail.
- Map JavaScript syntax check passed.
- Headless Chromium verification on the regenerated dashboard:
  - 10 field polygons rendered.
  - 5 layer buttons present and layer switching updates fills and legend.
  - Zoom control updates geometry.
  - Esri World Imagery tiles loaded.
  - No JavaScript errors captured.
- Generated runtime artifact:
  `data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023/ia-demo-grower_2023_row_crop_intelligence_dashboard.html`
  (runtime outputs remain untracked in Git).
