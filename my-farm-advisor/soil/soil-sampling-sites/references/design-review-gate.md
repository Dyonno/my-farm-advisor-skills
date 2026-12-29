# Sampling-design review gate

Use before calling a selection a sampling plan for zone means or a soil map, and whenever the
user asks to review the design with the `precision-agriculture` skill (Bryce, *PA in Practice
III*, GRDC 2024 — page numbers are printed pages). Load that skill first; this file is the
sampling-specific checklist.

## 1. State the objective before anything else

The book distinguishes three designs that demand different evidence (guide §5; pp. 55–61):

| Objective | What it needs |
|---|---|
| **Covariate-span screen** — spread candidate sites over the layer distributions | One or a few sites per stratum. The default hybrid design is this: one anchor per paddock + one or two sites per farm-wide absolute zone. Legacy `--design per_paddock` uses one site per paddock stratum (`k = n_sites`). |
| **Zone mean estimate** — "what is the average pH/clay/OC in this zone" | 2–5 contiguous zones per paddock, **repeat samples within each zone**, allocated by zone area. Bramley's 150 ha example used 15 samples = 5 in each of 3 zones (p. 57); a 10-sample paddock gives ~4 samples to a zone occupying 40% of the area (p. 57). |
| **Continuous property map** — interpolation/kriging | 150 ha needs ≥100–150 samples, preferably more (p. 57); ~100 is the minimum for a usable variogram (p. 56). The current 1 site per ~22 ha is ~15–20× sparser; never interpolate these sites into a map. |

Benchmarks: Filippi's commercial dryland farms sampled 1 per 80–100 ha (p. 61).

## 2. What one-site-per-stratum / one-site-per-zone can and cannot claim

- Cannot: zone mean ± uncertainty, within- vs between-zone spread test, or a property map.
- Hybrid extras are one site per farm-wide zone (plus paddock anchors that sit in whatever zone
they fall in); they give farm-wide coverage, not replicate estimates for a zone. Say so.
- Legacy per-paddock strata: call them **candidate strata**, not management zones; no "zone" or
  "map" language in the report while `n_sites == k` and k-means labels are not spatially
  contiguous by construction. In hybrid reports, call the zones **farm-wide absolute zones** and
  record `zone_id` (0 = anchor).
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
- Do not let the total lab budget emerge from `sum(k)`: state a total, then allocate. One anchor
  per paddock plus farm-wide absolute zones is the chosen hybrid; per-paddock counts are an
  outcome.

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
