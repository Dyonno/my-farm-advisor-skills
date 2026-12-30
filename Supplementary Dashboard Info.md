# Supplementary Dashboard Info — Row Crop Intelligence Data Dashboard

## Project overview

This project delivers a grower-level **Row Crop Intelligence Data Dashboard**
built with Python and Plotly. It consolidates field boundaries, Sentinel-2
NDVI and within-field canopy structure, NASA POWER growing-season weather,
USDA CDL crop history, SSURGO soil properties, and DEM terrain summaries into
one presentation-ready page for an Iowa grower.

- **Grower:** `ia-demo-grower` (Iowa)
- **Farms analyzed:** every farm discovered under the grower; the demo runtime
  currently has one farm, `ia-demo-farm`
- **Fields analyzed:** all 10 fields (6,409.2 acres) in Kossuth County, Iowa
- **Analysis year:** 2023
- **Weather baseline:** 2021–2025, fixed April 1–October 31 growing season; the
  overview uses the full five-year reference and the reference excluding 2023
  is retained in detailed data, evidence and methodology
- **Reusable skill:** [`my-farm-advisor/dashboards/row-crop-intelligence-dashboard/`](my-farm-advisor/dashboards/row-crop-intelligence-dashboard/README.md)
- **Hosted dashboard:** <https://dashboard.renfrewgrazing.com> (Cloudflare
  Access, email + one-time PIN gated; authorised instructor emails are on the
  Access allow policy—enter an authorised email at sign-in to receive a PIN;
  the landing page links only to the Row Crop Intelligence dashboard, and the
  nine legacy dashboards were removed)
- **Generated runtime artifact:**
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/ia-demo-grower/2023/ia-demo-grower_2023_row_crop_intelligence_dashboard.html`

The dashboard answers the agricultural investigation question:

> **How did soil water/nutrient constraints, crop differences, and the hot/dry
> 2023 season relate to canopy development — and what should be investigated
> first?**

The presentation is deliberately simplified into **three views with
progressive disclosure**:

| View | Question | Focus |
| --- | --- | --- |
| **Farm overview** | Where should I look? | Four reference indicators, priority map, crop-relative comparison, short priority table |
| **Field investigation** | What’s happening here? | Paired spatial maps, integrated weather timeline, soil comparison, one recommended action |
| **Relationship analysis** | What might explain it? | Interactive scatter with compact evidence strip and hypothesis matrix |

A **Methodology** dialog and a **Detailed data** dialog expose formulas,
thresholds, sample rules, sources, full tables, detailed recommendation
categories and supporting charts on demand. The redesign retains the full
analytical layer while reducing initially visible explanatory text and
removing the previous five-section report-style scroll.

The analytical story remains **integrated field intelligence for investigation
and prioritisation**: compare canopy performance within crop, layer in weather
and soil context, state confidence, separate score accounting from production
claims, and turn the result into field-specific next checks. It is not a
yield-prediction model and it does not rank explanatory variables by
correlation strength.

## Dataset description

All inputs are resolved from `DATA_PIPELINE_DATA_ROOT`; no raw datasets or
generated HTML are committed to Git. For `ia-demo-grower` / `2023`:

| Layer | Source / runtime files | Coverage and notes |
| --- | --- | --- |
| Field boundaries and inventory | Farm `boundary/field_boundaries.geojson`; `manifests/field-inventory.csv` | 10/10 fields; boundary `field_id` and inventory slug map to canonical `field_slug`. Multi-farm growers get `<farm>/<field>` slugs. |
| Canopy / NDVI | Sentinel-2 NDVI rasters listed in each field's `satellite/sentinel/manifest.json` | 81 target-year scenes across 10 fields; 80 usable, 1 low-valid scene excluded (<10% valid pixels). Per-field usable scenes range from 4 (`ia-r2`) to 9. Scene-level mean of valid masked pixels; observed locations only, no extrapolation. |
| Spatial NDVI structure | Same Sentinel NDVI rasters, read per pixel only when usable scenes share an aligned grid | 8/10 fields have aligned spatial persistence (`ia-r5`, `ia-r8` do not share a common grid). Per-scene P10/median/P90, IQR, share below crop-relative benchmark, developed/above-peak flags, persistent-low and stress-induced-low metrics. Displayed as paired 28×28 inline SVG maps. |
| Weather / climate | NASA POWER daily weather tables (`derived/tables/*weather*.csv`) | 2021–2025 daily data; fixed 214-day April 1–October 31 season. Metrics: precipitation, GDD (base 10 °C, cap 30 °C), mean temperature, days ≥30 °C, extreme-heat days ≥35 °C, heavy-rain days ≥25 mm, dry spells ≥7 days with <1 mm. 10/10 fields. Only **3 distinct seasonal weather profiles** exist across ten fields, so cross-field weather inference is suppressed and weather is assessed temporally. |
| Soil | SSURGO summary table (`derived/tables/*ssurgo_summary.csv`) | 10/10 fields: organic matter, pH, AWC (`total_aws_inches`), CEC, clay/sand %, dominant soil, drainage class, erosion risk. |
| Terrain | DEM summary table (`derived/tables/*dem_summary.csv`) | 10/10 fields: elevation range and median/p95 slope. Runtime DEM conditioning status is `skipped_backend_unavailable` for all 10 fields, so terrain derivatives are unconditioned-DEM proxies. |
| Crop history | USDA CDL full-composition tables and rotation table | 2019–2023 annual crop labels and dominant-crop purity; field-level CDL tables stop at 2023. 2023 mix: 7 Soybeans, 3 Corn; purity 96.8–99.6%. Rotation outlook is context only; next-crop prediction is not in the main views. |

### Soil Health Score

The score is a transparent 0–100 weighted index documented in the Methodology
dialog and `manifest.json`:

| Component | Weight | Raw input | Normalization |
| --- | ---: | --- | --- |
| Organic matter | 25% | `avg_om_pct` | clip((OM% − 1) / 5, 0, 1) × 100 (1% = 0; 6%+ = 100) |
| Available water capacity | 20% | `total_aws_inches` | clip((AWC − 2) / 8, 0, 1) × 100 (2 in = 0; 10+ in = 100) |
| pH | 15% | `avg_ph` | 100 between pH 6.0 and 7.0; linear decline to 0 at 4.5 or 8.5 |
| Cation exchange capacity | 15% | `avg_cec` | clip((CEC − 5) / 25, 0, 1) × 100 (5 = 0; 30+ = 100) |
| Drainage class | 10% | `drainage_class` | Well 95; moderately well 85; somewhat poorly 70; poorly 55; excessively 70; unknown 60 |
| Erosion risk | 7.5% | `erosion_risk` | Slight/none 100; moderate 70; severe 35; unknown 60 |
| Slope (median) | 7.5% | `slope_percent_p50` | clip(100 − max(0, slope% − 1) × 15, 0, 100) |

Missing components are omitted and remaining weights renormalised;
`soil_health_coverage_pct` records available weight. The component with the
largest weighted gap (`weight × (100 − component_score)`) is labelled the
**largest soil score limitation** (score accounting). A **potential production
constraint** is only asserted where canopy, weather or spatial evidence also
aligns. The index is a heuristic screening tool, not a substitute for soil lab
tests or conservation planning.

## Dashboard explanation

The dashboard is one interactive HTML file (Plotly.js is inlined; charts,
tables, map overlays, and tooltips work offline, while optional Esri World
Imagery tiles need network access at view time).

### Page structure

1. **Header** — farm name and year, field/acre context, global crop selector
   (`All crops / Soybeans / Corn`), and one-click **Methodology** and **Detailed
   data** buttons. Internal IDs and timestamps live in the Methodology dialog;
   the long investigation question and written executive answers were removed
   from the main view.
2. **Farm overview** —
   - **Four compact indicators** with reference charts: seasonal rainfall
     (509 mm, ↓17% vs 617 mm reference), extreme-heat days ≥35 °C (11.9,
     ↑108% vs 5.7 reference), average peak canopy (0.64, 0.52–0.69 range), and
     imagery confidence (9/10 medium or high).
   - **Map (65%) + crop-relative diverging bar chart (35%)**: the map defaults
     to the categorical **Investigation priority** layer with field labels; the
     bar chart compares peak NDVI with the same-crop median. Low-confidence
     `ia-r2` is a purple hatched clipped bar with its exact value so it does not
     stretch the scale.
   - **Investigation priorities table**: `ia-r2` Verify (Only 4 usable scenes →
     Verify canopy observations), `ia-r9` Priority (29.9% persistent
     low-canopy area → Inspect affected zones and compare soil moisture with
     stronger areas), `ia-r10` Concern (High canopy variability, IQR 0.22 →
     Check establishment uniformity and compare canopy variability across the
     field), `ia-r5` Positive (Highest relative peak NDVI → Review successful
     practices). Clicking a map field, bar or row opens the field.
3. **Field investigation** — field selector, confidence badge and four metrics
   (peak NDVI, crop median, persistent low area, Soil Health Score); paired
   spatial maps (within-field canopy NDVI + persistent low-canopy areas) on the
   same extent with synchronized cell hover; full-width three-panel seasonal
   timeline (NDVI vs crop peers, rainfall/cumulative deficit, maximum
   temperature, shared Apr 1–Oct 31 axis, observed vs interpolation, dry/heat
   shading, no extrapolation); soil comparison chart (AWC, organic matter, pH
   target band 6.0–7.0, CEC, drainage, slope with farm median markers); one
   recommended action (≤20 words) with expandable “Why?” evidence.
4. **Relationship analysis** — interactive scatter with explanatory/response
   selectors, crop filter and sample guardrails; compact evidence strip
   (correlation, without low-confidence field, sample size, evidence status)
   plus one-sentence interpretation and expandable details; interactive
   hypothesis matrix for H1–H4. Selecting H1/H2/H4 configures the scatter;
   selecting H3 switches to the Field investigation timeline and reveals its
   interval evidence and stage caveat.
5. **Methodology dialog** — formulas, materiality thresholds, sample-size
   rules, spatial persistence method, timeline notes, sources, grower/farm
   identifiers, timestamp, coverage, runtime warnings and limitations.
6. **Detailed data dialog** — full canopy metrics table, field evidence
   register, soil inputs and component scores, weather baseline table and
   profiles, four detailed recommendation categories, and nine supporting
   analysis charts.

### Interactive behavior

- **Tabs**: three accessible tabs (`role=tablist/tab/tabpanel`, arrow-key
  support) with URL hash state (`#overview`, `#investigation/<field>`,
  `#relationship`). Plots refresh when a tab becomes visible.
- **Crop selector**: filters map fields, crop-relative bars, priority table,
  field selector options, relationship traces and detailed tables. Corn (n=3)
  shows a descriptive-only warning and no trend line.
- **Field links**: map click, map label click, crop-relative bar click,
  priority row click or field selector all update field metrics, soil chart,
  timeline, spatial maps and recommended action.
- **Timeline**: observed points are distinct from dotted interpolation;
  same-crop peer benchmark carries peer count; deficit toggle hides rainfall
  bars, shows cumulative deficit and retitles the axis `Deficit (mm)`; dry and
  ≥35 °C spans are shaded across panels.
- **Relationship/hypothesis**: changing variables or crop updates the scatter,
  evidence strip and sentence; H1/H2/H4 configure the pair; H3 opens the
  timeline evidence.

### Outputs

Written under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/<grower>/<year>/`:

- `ia-demo-grower_2023_row_crop_intelligence_dashboard.html` (~5.9 MB)
- `field_metrics_2023.csv`, `soil_health_components.csv`
- `weather_field_yearly_2021_2025.csv`, `weather_farm_yearly_2021_2025.csv`,
  `precip_cumulative_2023_vs_baseline.csv`
- `ndvi_scenes_2021_2025.csv`, `crop_history_2019_2023.csv`
- `spatial_scene_metrics_2023.csv`
- `weather_event_metrics_2023.csv`, `weather_scene_intervals_2023.csv`
- `relationship_sensitivity_2023.csv`, `hypotheses_2023.csv`
- `manifest.json` with per-farm input paths and SHA-256 hashes, methods,
  coverage, summaries (including hypotheses, recommendation counts,
  investigation-priority counts, overview priorities, materiality validation,
  key sensitivity findings, observation-confidence counts, weather profiles),
  warnings, limitations, output hashes and command line

That is 12 supporting CSVs plus the HTML dashboard and `manifest.json`
(14 files); `manifest.json` records 13 output artifacts (HTML + 12 CSVs).

## Analytical interpretation

### What happened (2023, 10 fields)

- **Overview indicators**: seasonal rainfall averaged **509 mm**, ↓17% vs the
  full 2021–2025 reference of 616.6 mm (and −21% vs the excluding-2023 reference
  of 643.5 mm). Extreme-heat days ≥35 °C averaged **11.9** vs 5.7 reference
  (4.2 excluding 2023). Average peak NDVI is **0.64** (range 0.52–0.69).
  Imagery confidence is Medium or high on **9/10** fields; `ia-r2` is Low.
- **Crop-relative canopy**: 7 Soybeans, 3 Corn. Top fields are **ia-r5**
  (Soybeans, 0.689) and **ia-r1** (Soybeans, 0.669); lowest are **ia-r2**
  (Corn, 0.517; Low confidence) and **ia-r9** (Soybeans, 0.632). Relative to
  same-crop medians, `ia-r5` leads (+0.045) and `ia-r1` is +0.025; `ia-r9` is
  only −0.012 and `ia-r10` only −0.004 — near-median peak differences are not
  treated as production problems without a material spatial or decline signal.
- **Spatial canopy structure**: aligned spatial persistence is available on
  **8/10 fields** (`ia-r5`, `ia-r8` unavailable). `ia-r9` has **29.9%
  persistent low-canopy area** (45.1% stress-induced; IQR 0.247), a clear
  persistent spatial problem. `ia-r10` has IQR 0.222 and faster post-peak
  decline 0.30 NDVI/30 d but only 2 developed aligned scenes, so persistent low
  area is unavailable/low confidence. `ia-r1` has low chronic persistence (1.3%)
  but 19.0% stress-induced low area.
- **Soil health**: average Soil Health Score **79.3/100**; `ia-r3` leads at
  88.5, `ia-r9` is lowest at 66.2. All fields are poorly drained with moderate
  erosion risk. AWC is the largest score limitation on 6/10 fields, drainage on
  3, organic matter on 1 (`ia-r5`). These are score-accounting limitations.
- **Observation confidence**: High 7, Medium 2, Low 1 (`ia-r2`: 4 usable
  scenes, peak not bracketed; post-peak decline and persistence suppressed).

### Materiality-based priorities

Instead of automatically flagging fields below the median, priorities use
documented materiality rules:

| Category | Rule | 2023 fields |
| --- | --- | --- |
| **Verify** | Low observation confidence or `<5` usable scenes | `ia-r2` (4 usable scenes) |
| **Priority** | Persistent low-canopy area `≥15%`, crop-relative peak `≤−0.05`, or `≥3` moderate signals | `ia-r9` (29.9% persistent low area) |
| **Concern** | At least one moderate signal: peak `≤−0.025`, IQR `≥ crop median + 0.05`, decline `≥ crop median + 0.02 NDVI/30 d`, or persistent low `≥ max(8%, Q75)` | `ia-r10` (IQR 0.22 + decline 0.30) |
| **Positive benchmark** | Crop-relative peak `≥+0.025` with adequate confidence | `ia-r5` (+0.045); `ia-r1` (+0.025) also positive in chart |
| **Monitor** | No material override; soil-score limitations stay in field detail/data | `ia-r3`, `ia-r4`, `ia-r6`, `ia-r7`, `ia-r8` |

Validation recorded in `manifest.json`: near-median peak fields (`ia-r3`,
`ia-r4`, `ia-r6`, `ia-r7`, `ia-r8`, `ia-r9`, `ia-r10`) produced no peak-only
flags; `ia-r9` is flagged by persistent spatial area and `ia-r10` by IQR and
decline. Under stricter thresholds only `ia-r1` changes (positive → monitor);
under looser thresholds `ia-r8` and `ia-r10` change. Soil-score limitations
alone never become overview alerts.

### Hypothesis outcomes

| ID | Verdict | Confidence | Evidence summary |
| --- | --- | --- | --- |
| H1 | **Unsupported** | Low | AWC vs post-peak decline r=+0.04 (n=9) and vs persistence r=−0.05 (n=9); leave-one-out ranges straddle zero; no meaningful directional signal. |
| H2 | **Partially supported** | Low–moderate | Soil Health Score vs crop-relative season mean r=+0.23 (n=10; Soybeans r=+0.29, n=7), but vs crop-relative peak r=−0.11 (n=10) and sensitive to individual fields. |
| H3 | **Partially supported** | Low | Post-peak stressed intervals decline faster (median −0.233/30 d, n=22) than unstressed (−0.004/30 d, n=10), but stressed intervals start at median NDVI 0.60 (Aug 22) vs 0.10 (Oct 21) for unstressed, and every interval starting above 0.25 NDVI was stressed — no early unstressed control, confounded with senescence. |
| H4 | **Partially supported** | Low | Within-field IQR vs crop-relative peak r=+0.31 (n=8), LOO −0.59 to +0.43; excluding low-confidence `ia-r2` flips to −0.59; Soybeans alone r=−0.60 (n=6). |

### What should be investigated first

- **Verify `ia-r2`** (purple): 4 usable scenes, peak not bracketed; check scene
  dates and cloud masking and compare with other corn fields before treating its
  0.52 peak as a production problem.
- **Priority `ia-r9`** (red): 29.9% persistent low-canopy area; inspect affected
  zones and compare soil moisture/condition with adjacent stronger areas. Its
  largest soil score limitations (organic matter and AWC) also make it the only
  potential production constraint, still exploratory.
- **Concern `ia-r10`** (amber): high within-field canopy variability (IQR 0.22)
  and faster post-peak decline; check establishment uniformity and compare
  variability across the field.
- **Positive benchmark `ia-r5`** (green): highest relative peak NDVI; review
  successful practices while retaining organic-matter soil-building context.
- **Soil score limitations for `ia-r2`, `ia-r4`, `ia-r5`, `ia-r7`, `ia-r9`**
  remain in the field evidence register and Detailed data for soil-test follow-up;
  they are score accounting, not demonstrated production constraints.

### Relationship example

In Relationship analysis, Organic matter vs Peak NDVI shows correlation −0.58,
excluding low-confidence `ia-r2` −0.17, sample size n=10, evidence **Sensitive**;
the one-sentence interpretation is “The apparent relationship weakens
considerably when ia-r2 is removed.” Full leave-one-out/Spearman checks are in
expandable evidence details. Explanatory variables are not ranked.

### Which relationships matter (without ranking variables)

Key prespecified pairs in this run:

| Signal | Evidence | Reading |
| --- | --- | --- |
| Organic matter vs peak NDVI | r=−0.58 (n=10), Spearman −0.32, LOO −0.69 to −0.17, without `ia-r2` −0.17 | Strong negative association but sensitive to one field; not a basis for ranking drivers. |
| Soil Health Score vs crop-relative peak | r=−0.11 (n=10), LOO −0.19 to +0.08, without `ia-r2` −0.10 | Composite index does not linearly explain crop-relative peak; consistent with H2 being partially supported. |
| AWC vs post-peak decline | r=+0.04 (n=9), LOO −0.21 to +0.24 | No directional support for H1. |
| Within-field IQR vs crop-relative peak | r=+0.31 (n=8), LOO −0.59 to +0.43; without `ia-r2` −0.59 | Sign unstable; H4 evidence mixed. |

### Which variables appear most important?

This dataset does **not** identify a single robustly dominant explanatory
variable, and the dashboard deliberately avoids ranking variables by
correlation strength. Read as a decision-support question, the evidence falls
into three tiers:

1. **Most decision-relevant — within-field condition and its confidence.**
   Persistent low-canopy area (`ia-r9`, 29.9%), within-field canopy IQR
   (`ia-r10`, 0.222), post-peak decline (`ia-r10`, 0.30 NDVI/30 d) and imagery
   confidence are the variables that most directly locate a field problem and
   determine whether it is material. They are outcome/condition indicators, not
   causal drivers, but they set the precedence order: Verify `ia-r2`, then
   investigate `ia-r9` and `ia-r10`.
2. **Important context, not a cross-field driver — weather.** The hot, dry 2023
   season (509 mm rainfall, −17%; 11.9 extreme-heat days, +108%) and the H3
   interval evidence (stressed intervals decline −0.233/30 d vs −0.004) make
   weather a plausible stress amplifier. It cannot be ranked as an explanatory
   variable here because only three distinct seasonal weather profiles exist
   across the ten fields, and H3 is confounded with senescence (Low confidence).
3. **Suggested soil/terrain candidates are weak or fragile.** Organic matter vs
   peak NDVI is strong only with `ia-r2` included (r=−0.58, n=10) and weakens to
   −0.17 without it. Soil Health Score has a weak negative association with
   crop-relative peak (r=−0.11) and only a weak positive association with
   season mean (r=+0.23). AWC has no supported directional signal for H1
   (r=+0.04 for decline, n=9). Within-field IQR vs crop-relative peak changes
   sign when `ia-r2` is excluded (+0.31 to −0.59). These variables should guide
   follow-up measurements, not be treated as established drivers.

In short: **if “most important” means what should direct attention first, the
spatial canopy-pattern metrics and observation confidence qualify; if it means
which soil or weather variable explains production, this run does not
establish one.** Field verification of `ia-r9` and `ia-r10`, plus checking the
`ia-r2` scene record before interpreting its canopy, is the defensible next
step.

### Important caveats

- Across-field relationships with n=10 (or 7 Soybeans, 8 spatial) are
  **screening associations, not causal inference or yield predictions**. Crop
  mix, sparse Sentinel cadence, unmeasured management and weather gradients can
  confound them.
- Sentinel NDVI is a sparse scene series, not daily measurement. Interpolation
  in the timeline and seasonal integral is limited to intervals between
  observed scenes; out-of-season observed scenes are not extrapolated onto the
  visible Apr 1–Oct 31 axis.
- Post-peak decline and persistence are suppressed for Low observation
  confidence (`ia-r2`).
- Only 3 distinct seasonal weather profiles exist across 10 fields, so weather
  inference is temporal (H3 intervals) rather than a cross-field correlation.
  Temperature thresholds (30/35 °C) are exposure indicators, not crop- and
  stage-specific heat-stress criteria.
- Weather is NASA POWER grid-cell data near field centroids, not on-farm
  sensors; GDD is air-temperature based and not crop-specific.
- Spatial persistence requires aligned usable scene grids; 2/10 fields are
  unavailable. Soil and terrain are aligned at field level only, not
  pixel-by-pixel to NDVI, so spatial explorer layers are canopy and persistent
  low only.
- CDL confirms an annual crop label, not management, variety or yield. Rotation
  outlook is heuristic context only and no longer appears as a next-crop
  prediction in the primary scorecard.
- DEM conditioning backend was unavailable, so terrain slope is an
  unconditioned-DEM proxy.
- Materiality thresholds are transparent screening rules, not statistically
  calibrated yield-impact cut-offs; threshold sensitivity is recorded in the
  manifest.
- The Soil Health Score is a heuristic comparative index; field-specific lab
  testing, drainage assessment and conservation planning should guide final
  decisions.

## Reproducibility and hosting

Run instructions, runtime prerequisites, ingest/backfill commands, tests, and
example output are in the
[skill README](my-farm-advisor/dashboards/row-crop-intelligence-dashboard/README.md)
and the
[umbrella README](my-farm-advisor/README.md). In short:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root

# Render all farms discovered under the grower (optional --farm restricts one farm)
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_row_crop_dashboard.py \
  --grower ia-demo-grower --year 2023
```

The hosted site at <https://dashboard.renfrewgrazing.com> is a private,
Cloudflare Access (email + one-time PIN) gated static portal. Authorised
instructor emails are on the Access allow policy; at the sign-in page, enter an
authorised email and use the one-time PIN sent by Cloudflare. Personal email
addresses are not recorded in this public repository. If Access is unavailable,
the generated self-contained HTML file listed under “Generated runtime
artifact” is the functional offline fallback. Live hosting with authorised
instructor access was verified after publishing the final build.

`build_portal.py` in the portal workspace publishes only the Row Crop
Intelligence dashboard from
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/row-crop-intelligence/`;
the nine legacy farm reports and grower maps were removed from the served site.

## AI usage documentation

The full record is in [`AI_USAGE.md`](AI_USAGE.md). **Tools:** an AI coding
assistant (OpenCode) was used interactively as a pair-programming, review and
documentation aid; it was not used as an unreviewed source of analytical
logic. Formulas, materiality rules and hypothesis verdicts remain explicit in
readable Python modules and are documented in the skill README/GUIDE, the
dashboard Methodology dialog and `manifest.json`.

**Where AI assisted:** code scaffolding and refactoring; debugging; test
generation; implementation of crop-relative canopy metrics, observation
confidence, spatial persistence, relationship guardrails and H1–H4 verdicts;
the materiality priority rules and threshold-sensitivity validation; the
three-view layout, dialogs and interaction/accessibility fixes; and drafting
of repository documentation. AI review prompts were also used to challenge
presentation and interpretation choices—for example, sparse-scene false
conclusions, H3 senescence confounding, three-profile weather limits, Corn
n=3 limits and near-median peaks flagged as problems.

**How outputs were verified:** all analytical results are computed
deterministically from the runtime data at generation time and written to the
HTML, 12 CSVs and `manifest.json`. Verification comprised 45 unit tests; the
repository validator (44 pass, 0 warn, 0 fail); a clean runtime regeneration
for `ia-demo-grower` / 2023 (10 fields, 6,409.2 acres, 80 usable scenes of 81);
manifest checks of priority counts, hypothesis verdicts and materiality
sensitivity; static HTML content checks; and headless Chromium tests of tabs,
map/priority click-through, spatial maps and unavailable state, timeline and
deficit toggle, soil chart, crop filtering, relationship evidence, H1–H4
interactions, both dialogs and hash deep links. The portal build was checked
against the runtime dashboard HTML with matching SHA-256, legacy URLs were
confirmed to return 404, and live hosting with authorised instructor access was
verified. **Limits:** AI can produce plausible but incorrect code or prose. The
author remains responsible for reviewing methods, checking interpretations
against agronomic sense and validating field decisions; the dashboard states
confidence, treats soil-score gaps as score accounting and avoids causal
claims.
