# Sampling-design review gate

Use before calling a selection a sampling plan for zone means or a soil map, and whenever the
user asks to review the design with the `precision-agriculture` skill (Bryce, *PA in Practice
III*, GRDC 2024 — page numbers are printed pages). Load that skill first; this file is the
sampling-specific checklist.

## 1. State the objective before anything else

The book distinguishes three designs that demand different evidence (guide §5; pp. 55–61):

| Objective | What it needs |
|---|---|
| **Covariate-span screen** — spread candidate sites over the layer distributions | One or a few sites per stratum. Default `--design zones` is this: 90 sites across 30 farm-wide absolute zones (2–5 per zone), no paddock anchors; 7 small paddocks get none. `--design hybrid` adds one anchor per paddock; legacy `--design per_paddock` uses one site per paddock stratum (`k = n_sites`). |
| **Zone mean estimate** — "what is the average pH/clay/OC in this zone" | 2–5 contiguous zones per paddock, **repeat samples within each zone**, allocated by zone area. Bramley's 150 ha example used 15 samples = 5 in each of 3 zones (p. 57); a 10-sample paddock gives ~4 samples to a zone occupying 40% of the area (p. 57). |
| **Continuous property map** — interpolation/kriging | 150 ha needs ≥100–150 samples, preferably more (p. 57); ~100 is the minimum for a usable variogram (p. 56). The current 1 site per ~22 ha is ~15–20× sparser; never interpolate these sites into a map. |

Benchmarks: Filippi's commercial dryland farms sampled 1 per 80–100 ha (p. 61).

## 2. What one-site-per-stratum / one-site-per-zone can and cannot claim

- Cannot: zone mean ± uncertainty, within- vs between-zone spread test, or a property map.
- Default `--design zones` places 2–5 sites in each of 30 farm-wide zones (11 zones have only
  two). That is the replicate structure needed to start estimating within-zone spread, but it
  is not a finished zone-mean design: zones are feature-space strata that need not be
  contiguous, sites are centroid-near rather than random, 7 small paddocks have no site, and the
  property means await lab data. To make zone means: set K and n explicitly (B ≈ K×n; n≥3,
  preferably 5; e.g. 18 zones × 5 at 90 sites), sample randomly/spread within each zone, and
  write the depth/lab protocol.
- `--design hybrid` adds one anchor per paddock that sits in whatever zone it falls in; it is
  not a zone replicate. Legacy per-paddock strata: call them **candidate strata**, not
  management zones; no "zone" or "map" language in the report while `n_sites == k` and k-means
  labels are not spatially contiguous by construction.
- Legacy soil tests are not automatic zone validation. Join them to the current interior mask and
  zone raster first: old sites often sit near fence lines or outside the 40 m-eroded interior and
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
  chosen design is farm-wide absolute zones with no paddock anchors (`--design zones`):
  per-paddock counts are an outcome and can be zero; `--design hybrid` is the anchor variant.

## 4b. Choosing farm-wide zone count statistically

Farm-wide zones are the default (`--design zones`). The user wants them data-driven (a fence must
not change a zone) and expects K to be variability-driven, not a side-effect of the site budget.
`--farm-zones` defaults to `round(total/3)` purely so a 90-site budget yields ~3 sites per zone;
that is a **budget convenience, not a statistical choice**.

Before claiming variability-led zones, run k-means on the same 40 m block-mean feature matrix for
k = 2..~30 and report: inertia/variance explained, silhouette, Calinski-Harabasz, Davies-Bouldin,
minimum/maximum cluster size; add the gap statistic and bootstrap stability (ARI/Jaccard) for
candidate k. On Burrandong's 12 absolute features (8,751 blocks) silhouette **peaked at k = 2
(0.265)** and fell to 0.15-0.17 by k = 8-30; Calinski-Harabasz fell monotonically 2,551 -> 739;
variance explained rose smoothly (k=2 0.23, 5 0.42, 8 0.52, 15 0.62, 30 0.71) with no elbow. The
lesson is general: continuous covariates give gradients, not discrete classes, so k-means
statistics will not hand you 30. Choose K by the largest k that is (a) stable under resampling,
(b) leaves within-zone SD of the decision properties below a stated target (measure it, or use a
proven covariate proxy), and (c) leaves n >= 3 sites per zone within the budget (K <= total/n).
Report K, the metrics and the chosen criterion as a project choice; do not call a budget-derived
K variability-driven.

## 4c. Bringing yield into farm-wide zone definition

Current `yield` (from `--yield-dir`) is a per paddock-year-crop z averaged across seasons: mean
~0 inside every paddock, so it captures within-paddock pattern only and **cannot rank paddocks**.
It also covers a subset of paddocks (21/40 at Burrandong; 5 single-season). Do not treat it as a
farm-wide yield level and do not zero-fill the missing paddocks.

Plan that uses yield without inventing it:

1. **Farm-comparable yield feature.** Per crop-season, express each 10 m cell relative to the
   farm crop-season median/IQR (or as a ratio to the farm crop median), then average seasons per
   cell. This retains between- and within-paddock differences and remains crop/season comparable.
   Keep a coverage mask, season count and annual maps; keep the within-paddock index separately
   for site scoring. Check whether yield adds information beyond NDVI (Burrandong point-level
   Spearman: NDVI median 0.27, p90 0.31, p10 -0.04, CV -0.02 - useful but modest).
2. **Missing paddocks - no zero-fill.** Preferred: masked k-means where each block's distance uses
   only the features it has, group weights renormalised per block (same principle as
   `paddock_design`), centroids updated from observed values. Alternative: model imputation
   (random forest / kNN trained on yield paddocks) only if held-out-paddock validation is
   acceptable and results are stable. Conservative: cluster the complete layers first and use
   yield as validation/refinement - test zone yield means (ANOVA/eta^2) on the 21 paddocks before
   letting yield split zones.
3. Re-run the k diagnostics with yield in the feature set, keep annual maps and check rank
   reversals across seasons (pp. 47-49) and single-season paddocks. Report the missing-data
   choice and sensitivity (with vs without yield).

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

- **Elevation/DEM** is now standard: absolute harvest `Elevation` with Copernicus GLO-30 fill
  (40/40 paddocks here), validated r = 0.9997. It screens landform/water redistribution, but a
  regional DEM resolves paddock-scale relief, not the 3–5 cm depressions of the gilgai case
  (pp. 76–77).
- **EM/gamma** if the grower has it: combined proximal + remote gives the best predictions,
  though remote alone can lead on some properties (pp. 60–65, Table 5.3). Add the layer to a
  variant run (`--reuse-features` only works if the feature already exists; adding a feature
  needs a fresh feature build) and report whether the strata/counts change before adopting it.

## 7. Review deliverable

Write `precision_agriculture_review.md` beside the run outputs with: verdict; a check table
(guidance → what we did → Met/Partly/Gap); a **labelled new-calculations** table (density, sites
per stratum, variance explained, single-site paddocks, season counts); priority changes; and
what would change the advice. Cite printed pages, label new calculations, distinguish measured
from plausible, and do not imply sampling density or thresholds are universal. The cheapest test
that changes the verdict: 2–3 samples inside two or three candidate strata — if within-stratum
spread swamps the between-stratum difference, the strata are tuning noise, not structure.
