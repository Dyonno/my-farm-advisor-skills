# Changelog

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
