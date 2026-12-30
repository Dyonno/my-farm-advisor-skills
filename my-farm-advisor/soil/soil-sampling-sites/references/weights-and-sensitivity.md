# Weights: priors, levels, sensitivity

Feature-group weights are **judgement priors**, not fitted parameters, elicited scores, or
validated against soil-test outcomes. Say that plainly when asked how they were chosen.

## Defaults and why

| Group | Weight | Rationale |
|---|---|---|
| NDVI | 0.30 | Only multi-season, 10 m, ~100-date evidence layer; productivity level and stability. |
| Soil | 0.21 | The soil template (clay, sand, SOC, pH, CEC), but SLGA/SoilGrids is modelled at coarse resolution and static. |
| Barest earth | 0.17 | Static 2017-2020 composite with coverage gaps; a useful but supporting soil-colour layer. |
| Yield | 0.17 | Measured at 10 m when present but partial coverage (21/40 paddocks, 72% area), relative index only, 5 paddocks single-season. |
| Terrain | 0.15 | Harvest-GPS elevation (absolute) + slope, complete via Copernicus fill; paddock-scale relief, not cm depressions. |

Within groups: NDVI (median 0.30, p10 0.30, p90 0.25, CV 0.15); barest (blue 0.65, BSI 0.35);
soil equal 0.20 across clay/sand/soc/ph/cec; yield 1.0; terrain (`elev_abs` 0.65, `slope_pct` 0.35).

## Report both levels of weight

Group level, full stack: **NDVI 0.30 > soil 0.21 > barest 0.17 = yield 0.17 > terrain 0.15**.
Feature level (group weight split across its features): NDVI median 0.090, p10 0.090, p90 0.075,
CV 0.045; barest blue 0.111, BSI 0.060; each soil property 0.042; **yield 0.170**; `elev_abs`
0.098, slope 0.053. Read `provenance.json -> design.effective_weights` to confirm, because a
run whose stack lacks a group re-normalises the rest.

So the single `yield` feature is the heaviest individual feature while NDVI is the heaviest group.
Saying "yield is weighted above NDVI" is wrong; saying "yield is weighted above any single NDVI
metric" is right. When a group is absent (`paddock_design`), weights re-normalise per paddock:
with yield missing but terrain present NDVI 0.361 / barest 0.205 / soil 0.253 / terrain 0.181;
with neither 0.441 / 0.25 / 0.309.

Known limitation: clay and sand are correlated, so texture carries 2/5 of the soil group weight;
a PCA or decorrelation would change the effective balance, but has not been adopted.

## Feature redundancy — test before dropping or simplifying a metric

When asked whether a feature earns its place (e.g. "NDVI p10 is probably just a soil-colour
proxy"), test three things on the interior pixels rather than accepting the intuition:

1. **Correlation with the supposed proxy** (Spearman). NDVI p10 at Burrandong: ρ(barest blue)
   = -0.24, ρ(BSI) = -0.05, ρ(clay/sand/SOC) ≤ 0.03 — not a soil-colour proxy. It is primarily a
   low-canopy signal: ρ(elevation) = -0.45, ρ(NDVI median) = 0.64.
2. **Collinearity with the other metrics in its group.** ρ(p10, ndvi_cv) = -0.86: they are
   near-duplicates (CV = SD/mean rises automatically when the mean is low). OLS of p10 on all
   other features gives R² = 0.70 (30% unique variance); on median alone R² = 0.47.
3. **Drop-test.** Remove the feature from `FEATURE_GROUPS` in a copy of the module (or zero its
   internal weight), rerun `--reuse-features` into a variant directory, and compare counts and
   site movement. Dropping p10 at Burrandong kept 90 sites but changed the count in 14 paddocks
   and left 59% of baseline sites within 100 m (median move 38 m, p90 311 m) — material because
   its effective weight (0.090) is not trivial even though it duplicates CV.

Decision rule: drop the duplicate member of a correlated pair, not the interpretable metric.
Prefer the absolute indicator (p10 = persistent low-canopy tail) over the derived ratio (CV) and
re-weight the group (e.g. median 0.40 / p10 0.35 / p90 0.25); if CV is kept, drop p10 instead.
p90 is nearly independent of p10 (ρ = 0.06) and stays a distinct peak-biomass signal. Record the
change and rerun the sensitivity check.

## Sensitivity check (do this before presenting weights)

Rerun the selection with alternative weights into separate output directories, reusing features:

```bash
mkdir -p out_var/out_equal && cp out/features.npz out/features_meta.json out_var/out_equal/
python src/soil_sampling_sites.py select --boundaries boundaries.gpkg --out out_var/out_equal \
  --country AU --min-area-ha 5 --reuse-features \
  --weights '{"ndvi":0.25,"barest":0.25,"soil":0.25,"yield":0.25,"terrain":0.25}'
```

Pass every group you intend to change: `--weights` merges into the defaults, so an omitted group
keeps its default weight (a four-group "equal" test leaves terrain at 0.15). Run at least
(a) equal group weights and (b) one shifted weighting. Compare against baseline: total sites,
paddocks whose `n_sites` changed, per-paddock nearest-site movement, share of baseline sites with
a variant site within 100 m. On Greater Burrandong the earlier yield-only stack gave 90 vs 91
sites, one count change (Gravel Pit 4->3), median move 0 m, 87% / 81% of baseline sites within
100 m — allocation was robust to plausible reweighting. Re-run the check on the current stack
rather than quoting those numbers, and report the range instead of defending one weighting.

If the user wants weights to be evidence-based rather than assumed, the options are: fit them
against soil-test/lab results once available, run a structured elicitation with the agronomist,
or adopt equal group weights as a no-prior default.

See also: per-paddock reweighting when yield is absent (`paddock_design`) in
[deere-harvest-archive.md](deere-harvest-archive.md).
