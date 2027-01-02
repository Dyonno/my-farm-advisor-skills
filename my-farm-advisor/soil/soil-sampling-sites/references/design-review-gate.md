# Sampling-design review gate

Use before calling a selection a sampling plan for zone means or a soil map, and whenever the
user asks to review the design with the `precision-agriculture` skill (Bryce, *PA in Practice
III*, GRDC 2024 — page numbers are printed pages). Load that skill first; this file is the
sampling-specific checklist.

## 1. State the objective before anything else

The book distinguishes three designs that demand different evidence (guide §5; pp. 55–61):

| Objective | What it needs |
|---|---|
| **Covariate-span screen** — spread candidate sites over the layer distributions | One or a few sites per stratum. Default `--design hybrid`: current canonical 59 sites = one anchor per in-scope paddock (41 anchors, dominant zone) + 18 zone sites across 6 farm-wide absolute strata (K=6 no-soil; 3 zone sites per stratum; 6–13 total sites per stratum including anchors); all 41 paddocks covered. `--design zones` drops the anchors and some small paddocks get none; the legacy `--design per_paddock` uses one site per paddock stratum (`k = n_sites`). |
| **Zone mean estimate** — "what is the average pH/clay/OC in this zone" | 2–5 contiguous zones per paddock, **repeat samples within each zone**, allocated by zone area. Bramley's 150 ha example used 15 samples = 5 in each of 3 zones (p. 57); a 10-sample paddock gives ~4 samples to a zone occupying 40% of the area (p. 57). |
| **Continuous property map** — interpolation/kriging | 150 ha needs ≥100–150 samples, preferably more (p. 57); ~100 is the minimum for a usable variogram (p. 56). The current 1 site per ~22 ha is ~15–20× sparser; never interpolate these sites into a map. |

Benchmarks: Filippi's commercial dryland farms sampled 1 per 80–100 ha (p. 61). Treat published density as context, not a universal cost/precision rule: core count per composite, depth, analyte package, lab price, travel/access cost, management-unit size, and estimator all change the trade-off.

## 1a. Cost versus efficacy and variable-rate readiness

When comparing a proposed total (for example the current 59 sites versus a smaller first round), calculate density over both gross farm area and the actual eligible interior, but do not use density alone to claim adequacy. First distinguish:

- **Model/strata validation:** a targeted pilot can test whether measured analytes differ between selected strata; use at least 3 independent composite locations per selected stratum as a modest screening floor, preferably more where within-stratum variability is expected. This does not establish farm-wide unbiased means.
- **Paddock coverage:** an anchor per in-scope paddock guarantees a result in each in-scope paddock but is purposive and does not count as a probability-based replicate for a stratum mean. Keep this budget separate from stratum-validation sites unless an explicit joint estimator is defined.
- **Variable-rate fertilizer/liming:** the current covariate strata and a small validation pilot do not by themselves support rates. Specify target analytes, lab methods, depths, recommendation equations, treatment/application units, machinery resolution, nutrient/lime economics, and how prescriptions will be validated. Topsoil pH alone is not a lime requirement; include the locally appropriate lime-requirement test and relevant subsoil sampling where acidity depth is a concern. Fertilizer prescriptions need the relevant nutrient package and agronomic interpretation, not only the model features.
- **Cost comparison:** quote actual composite lab packages and travel/logistics, then compare staged designs (e.g., pilot first, expand only if between-stratum contrasts exceed within-stratum spread) against one full campaign. State what decision each added sample could change. The current 41 anchors + 3 zone sites in each of 6 classes (=59 total) is itself only a candidate staging scenario, not a validated sufficient sample size; it is still purposive unless locations have a probability-based design and is not enough to promise variable-rate readiness.

Do not state that 90 is cost-effective or excessive without the grower's budget, lab pricing, target property/precision, and intended management-unit resolution. Recommend an adaptive pilot when those inputs are unknown: sample contrasted strata, examine within/between spread and lab uncertainty, then decide whether to expand, merge/split strata, or abandon model-driven zones.

## 2. What one-site-per-stratum / one-site-per-zone can and cannot claim

- Cannot: zone mean ± uncertainty, within- vs between-zone spread test, or a property map.
- Default `--design hybrid` places 1 purposive anchor per paddock in its dominant farm-wide class
  (largest area share, nearest that class's centroid) and allocates only the extra sites by class
  area; final totals including anchors are not necessarily area-proportional. Anchors are
  assigned `zone_id`, but that does not make them probability-based class replicates. The classes
  are feature-space strata that may be highly fragmented; centroid-near sites do not support
  design-based class means/SEs. `--design zones` drops anchors and may leave paddocks without a
  site. To formalise class means, decide whether anchors are separate paddock-coverage samples or
  members of the class estimator; allocate all estimator samples consistently with area and the
  intended estimand; use random/spatially balanced locations with known inclusion probabilities,
  adequate replicates, and a fixed depth/lab protocol. `--site-placement spatial_balanced`
  (seeded Halton/BAS-style order within zone) or `random` is probability-style, but hard spacing
  makes the recorded `approx_inclusion_prob` approximate; do not call it design-based without
  exact or Monte-Carlo inclusion probabilities.
- `--design hybrid` anchors are assigned to their zone for mapping but reported separately from
  the area-allocated class sample (`zone_rows`: `zone_sites` vs `anchor_sites`), so do not add
  them into class totals when estimating class means. They are paddock-representative locations
  in the dominant zone, not random zone replicates. Legacy per-paddock strata: call them **candidate strata**, not
  management zones; no "zone" or "map" language in the report while `n_sites == k` and k-means
  labels are not spatially contiguous by construction.
- Legacy soil tests are not automatic zone validation. Join them to the current interior mask and
  zone raster first: old sites often sit near fence lines or outside the eroded interior (headland width, default 36 m) and
  sample as -1. Report how many points fall in zones and per-zone counts; with too few, use them
  to validate layers (0-10 cm TOC vs SLGA SOC r = 0.62, n = 15 on Burrandong) rather than zone
  means.
- Run the spread diagnostic the book asks for on legacy runs: `variance_explained` in
  `paddock_summary.csv` / `k_selection_by_paddock.csv` is the between-stratum share of the
  weighted feature variance; within-stratum share is `1 - variance_explained`. Report the median
  and the count of paddocks below ~0.40; expect within-stratum spread to exceed between-stratum
  spread in many paddocks. `variance_explained` is 0 for single-site paddocks (`k = 1`).
- Label the made-up choices as project choices, not sourced thresholds: dispersion target,
  30 ha/site area floor, 4-zone cap, 40 m block means, weight vector, total-site budget and
  farm-zone count.

## 3. Depth and sample support must be written down

- Specify sampling depth, core count/composite, plot size and lab method in the report (the
  layer table on p. 19 asks for sampling support, test method and representativeness). The
  tool's soil covariates are 0–10 cm depth-weighted **models**, not a soil survey.
- Standard is 0–10 cm; add 10–20 cm at a subset. Surface-only sampling can hide a subsurface
  difference: Green04 and Green12 both measured pH 4.9 in the top 10 cm but 4.8 vs 5.2 at
  10–20 cm (pp. 66–71).
- Soil-colour / barest-earth layering should be used in conjunction with soil tests, not as a
  substitute (p. 22).

## 4. Absolute vs relative, and who sets the count

- Default covariates are **absolute farm-wide** (NDVI, barest earth, soil, elevation, slope).
  Between-paddock variation usually exceeds within-paddock (Burrandong pH 0.33 vs 0.10, SOC 1.04
  vs 0.51, elevation 60 vs 25 m), so per-paddock centring discards the largest signal. Only
  yield is relative by necessity; relative terrain is optional, not the default.
- Per-paddock clustering is translation-invariant: moving a feature from absolute to relative
  leaves the per-paddock strata unchanged. The site count is set by the allocation rule, so
  challenge the rule (fixed farm budget vs per-paddock k + area floor), not the centring.
- Do not let the total lab budget emerge from `sum(k)`: state a total, then allocate. The
  default is hybrid: `--min-per-paddock` anchors per in-scope paddock (dominant zone) plus farm-wide absolute strata at the current K=6 no-soil model; `--design zones` drops the anchors and lets per-paddock counts fall to zero.

## 4b. Choosing farm-wide zone count statistically

Farm-wide zones are the default, in the hybrid design (anchors + zone sites). The user wants them
data-driven (a fence must not change a zone) and expects K to be variability-driven, not a
side-effect of the site budget. Implemented: `--farm-zones` defaults to a max-distance-to-chord inertia heuristic over masked
k-means fits on 40 m block means; `--farm-zones K` overrides. This is a project heuristic, not a
statistical finding of natural classes. The search maximum is capped by `min(24, total_sites//3)`
(subject to a lower bound), so changing the budget can change both the searched K range and the
selected K. `selection.k_diagnostics` reports a custom masked inertia/variance metric; do not call
it conventional K-means variance explained without defining its denominator. Compare candidates
with standard metrics on a clearly defined common feature/missingness support, bootstrap stability,
cluster sizes, spatial fragmentation, and class-specific minimum sample support. Verify the chord
calculation and sensitivity to the search endpoints.

Before claiming variability-led zones, run k-means on the same 40 m block-mean feature matrix for
k = 2..~30 and report: inertia/variance explained, silhouette, Calinski-Harabasz, Davies-Bouldin,
minimum/maximum cluster size; add the gap statistic and bootstrap stability (ARI/Jaccard) for
candidate k. On Burrandong's 12 absolute features (8,751 blocks) silhouette **peaked at k = 2
(0.265)** and fell to 0.15-0.17 by k = 8-30; Calinski-Harabasz fell monotonically 2,551 -> 739;
variance explained rose smoothly (k=2 0.23, 5 0.42, 8 0.52, 15 0.62, 30 0.71) with no elbow. The
lesson is general: continuous covariates give gradients, not discrete classes, so k-means
statistics will not hand you 30. The elbow is a stated criterion, not proof of discrete classes.
Choose the **lowest** stable k that is (a) stable under resampling, (b) still resolves the
decision properties to the stated within-zone SD target, and (c) leaves n >= 3 sites per zone
within the budget (K <= total/n). When a lower K is materially more reproducible, prefer it
(user preference is for the lower K); report K, the diagnostics and the chosen criterion as a
project choice.

Run an explicit stability audit before defending K. On the same masked block-mean matrix, fit
K with multiple seeds and compare labels by Adjusted Rand Index; then resample 80% of blocks
(with replacement or without), refit, predict all blocks from the centres, and compare with the
baseline partition. Burrandong K=8 seed-stability median ARI was 0.919 (minimum 0.573) and
80% bootstrap median ARI 0.877 (p10 0.598); K=6 was far more reproducible (seed median 0.998)
than K=7 (0.538) or K=8. The user preferred the lower K; the current canonical run is **K=6 with
SLGA soil excluded**, not the auto-elbow K=8. A moderate ARI means the elbow K is explanatory,
not a unique natural number of strata; prefer the lower stable K, consensus clustering, or label
uncertainty when stability matters more than within-farm resolution. Report cluster block counts
too, not only ARI.

## 4c. Bringing yield into farm-wide zone definition

The tool now implements the following. `--yield-dir` writes two features: `yield` is the per
paddock-year-crop z averaged across seasons (mean ~0 inside every paddock, within-paddock
pattern only — used for site scoring, never zone definition); `yield_farm` is the farm
crop-season standardised feature used in zones. It covers a subset of paddocks (21/40 at
Burrandong, ~72% of interior; 5 single-season). Never zero-fill missing paddocks.

Design rationale and sensitivity checklist:

1. **Farm-comparable yield feature.** Per crop-season, express each 10 m cell relative to the
   farm crop-season median/IQR (or as a ratio to the farm crop median), then average seasons per
   cell. This retains between- and within-paddock differences and remains crop/season comparable.
   Keep a coverage mask, season count and annual maps; keep the within-paddock index separately
   for site scoring. Check whether yield adds information beyond NDVI (Burrandong point-level
   Spearman: NDVI median 0.27, p90 0.31, p10 -0.04, CV -0.02 - useful but modest).
2. **Missing yield - do not assume masking works because the clustering supports a mask.** Trace `yield_farm` from raw point support through permitted nearest fill, feature `.npz`/GeoTIFF, 40 m blocks, and final observation mask. Residual interior cells beyond the fill radius must stay NaN: `_fill_yield_gaps()` sets them missing and records `remaining_missing_cells` per paddock; inspect the raster/stats and test one gap inside and one beyond the radius. Historically a zero-fill path could assign the residual cells finite zero before clustering, so treat any new fill path as untrusted until that test passes. Afterward compare yield-included and yield-free zones, and inspect class-specific yield coverage/crop-season composition. Model imputation is an alternative only with held-out-paddock validation.
3. Re-run the k diagnostics with yield in the feature set, keep annual maps and check rank
   reversals across seasons (pp. 47-49) and single-season paddocks. Report the missing-data
   choice and sensitivity (with vs without yield). On Burrandong the masked k-means with
   yield_farm confirmed K=8; because the headland is 36 m, verify `selection.zone_features`
   includes `elev_abs` and `slope_pct` (terrain can silently drop when reusing stale features).

## 5. Yield and imagery limits to disclose

- Keep **annual** relative yield maps beside the multi-year mean (p. 45); check for rank
  reversals between seasons (pp. 47–49) rather than letting a mean cancel a high-low year.
- Flag paddocks with <3 seasons; a one-season index is noisy.
- Machine checks the book expects before trusting yield (pp. 40–42): header width, moisture,
  calibration, coverage/missing swaths, crop-name sync. Our loader only cleans
  `0 < VRYIELDMAS <= 15` and normalises per paddock-year-crop — say provenance is not audited
  if those checks weren't done.
- NDVI is a stage-mixed seasonal composite; canopy saturation, exposed soil, weeds and
  senescence confound it (pp. 20–28). Keep it a covariate, not a measured soil property.

## 6. Layers worth adding (test, don't assume)

- **Coarse model support and no-soil sensitivity.** SLGA estimates are native ~90 m models;
  resampling them to the 10 m grid does not make them 10 m evidence. Removing the soil group
  (`--weights '{"soil":0}'`) changed the Burrandong partition materially: at K=8 the zone ARI
  was 0.525 vs with-soil; at K=6 (current canonical) ARI 0.41 vs with-soil, 49/90 sites within
  100 m, median move 72.5 m. Current Greater Burrandong decision: exclude SLGA from the primary
  strata and use the K=6 no-soil model. Report whether strata depend on modelled soil layers and
  carry prediction intervals when available. A zero-weight group must be omitted from both the
  zone feature list and `paddock_design`; otherwise the run raises `KeyError` on a feature absent
  from `z_arrays`.
- **SLGA 5th-95th intervals usually swamp stratum differences.** Fetch the `_05_`/`_95_`
  components from the same DAP collections, depth-weight to 0-10 cm, and compare
  `range(zone means)` with the median `(p95-p05)/2`. At Burrandong the ratio was clay 0.05,
  pH 0.10, sand 0.11, CEC 0.30, SOC 0.40: zone differences are much smaller than SLGA
  prediction uncertainty. Treat SLGA as a broad prior, not evidence of soil-zone contrast;
  retrieval details and outputs are in [slga-prediction-intervals.md](slga-prediction-intervals.md).
- **Elevation/DEM** is now standard: absolute harvest `Elevation` with Copernicus GLO-30 fill
  (40/40 paddocks here), validated r = 0.9997. It screens landform/water redistribution, but a
  regional DEM resolves paddock-scale relief, not the 3–5 cm depressions of the gilgai case
  (pp. 76–77).
- **EM/gamma** if the grower has it: combined proximal + remote gives the best predictions,
  though remote alone can lead on some properties (pp. 60–65, Table 5.3). Add the layer to a
  variant run (`--reuse-features` only works if the feature already exists; adding a feature
  needs a fresh feature build). After any change to `--headland-m`/erosion geometry also build
  fresh: cached features are gated on coverage of the old interior mask, so a reuse run can drop
  terrain or yield silently. Report whether the strata/counts change before adopting it.

## 7. Review deliverable

Write `precision_agriculture_review.md` beside the run outputs with: verdict; scope/objective;
severity-ranked findings; guidance → implementation → evidence → verdict table; labelled new
calculations; and fix/keep/retest recommendations. Review sources at their native support and
uncertainty; trace missing data through the actual raster and selection code; reconcile total
samples, anchors and area allocation; quantify contiguity and site/plot zone overlap; separate
measured facts from hypotheses. If a concern is suspected from code, calculate its current-run
impact before calling it a material output defect. Cite printed PA in Practice III pages and
external references, label project choices, and state retrieval limitations. Keep the executive
verdict concise and the audit trail in the report. The cheapest test
that changes the verdict: 2–3 samples inside two or three candidate strata — if within-stratum
spread swamps the between-stratum difference, the strata are tuning noise, not structure.

Pilot protocol: select three contrasting strata (high/low yield plus a high-SOC/CEC stratum),
place at least three independent composite samples per stratum with the same interior/spacing
rules, take 8-12 cores within 20 m radius composited for 0-10 cm (plus 10-20 cm where acidity,
salinity or clay-depth matters), and use the same lab methods/depths as any historical tests.
Compare within- vs between-stratum spread and measured values against SLGA intervals; do not
use the small historical site set as the only pilot.
