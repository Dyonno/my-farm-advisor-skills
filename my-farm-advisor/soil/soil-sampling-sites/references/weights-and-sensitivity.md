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
  --country AU --min-area-ha 5 --reuse-features --farm-zones 8 \
  --weights '{"ndvi":0.20,"barest":0.20,"soil":0.20,"yield":0.20,"terrain":0.20}'
```

Pass every group you intend to change: `--weights` merges into the defaults, so an omitted group
keeps its default weight (a four-group "equal" test leaves terrain at 0.15). **Hold K fixed
with `--farm-zones`** when comparing weights: the inertia elbow is computed on the weighted
distance, so weights can move the knee. On Greater Burrandong the default/equal/NDVI/soil/terrain
runs all picked K=8 but yield-heavy (yield 0.40) auto-picked K=9; comparing that with an 8-zone
baseline would confound K with weights, so rerun yield-heavy with `--farm-zones 8`.

Compare against baseline: K, `selection.k_diagnostics`, total sites, paddocks whose `n_sites`
changed, nearest-site movement, **share of variant sites whose nearest baseline site is within
100 m** (nearest-neighbour, not one-to-one), and **Adjusted Rand Index (ARI)** between the two
zone rasters sampled over interior pixels (1 = identical partition up to label renaming, 0 =
chance; 20k pixels is stable). ARI measures zone-map agreement, not site agreement, and falls
naturally when K changes.

On Greater Burrandong at K=8 (day-to-day, 36 m headland, 13 features):

| variant | yield η² | mean layer VE | min layer VE | ARI | sites ≤100 m |
|---|---:|---:|---:|---:|---:|
| baseline (.30/.17/.21/.17/.15) | 0.254 | 0.376 | 0.156 | 1.00 | 100% |
| equal (.20 each) | 0.270 | 0.364 | 0.149 | 0.74 | 83% |
| NDVI-heavy | 0.197 | 0.377 | 0.145 | 0.71 | 76% |
| soil-heavy | 0.223 | 0.399 | 0.134 | 0.47 | 63% |
| terrain-heavy | 0.280 | 0.357 | 0.080 | 0.43 | 58% |
| yield-heavy (yield 0.40, K=8) | 0.400 | 0.327 | 0.109 | 0.50 | 67% |

`yield η²` is the between-zone share of the within-paddock `yield` index (not `yield_farm`,
which is a zone feature and therefore circular); `mean/min layer VE` are pixel variance explained
across the non-yield layers. No weighting is objectively "better": equal is nearly the baseline;
yield-heavy raises yield separation but lowers layer VE. Decide the criterion (inventory balance
vs yield-focused management) before tuning; without an external soil-test target, optimisation
mostly overfits the covariates. Re-run the check on the current stack rather than quoting these
numbers, and report the range instead of defending one weighting.

## After excluding a group (renormalisation and partial-coverage caution)

Removing a group changes every other group’s effective share. With SLGA soil set to 0 and the
original priors kept, the Greater Burrandong K=6 no-soil weights renormalise to NDVI 0.38 /
barest 0.22 / yield 0.22 / terrain 0.19 — NDVI is materially higher than its 0.30 input share.
Revisit the weighting after any group exclusion; do not inherit the old weights unchanged. At
fixed K=6 and soil=0, a small sweep gave: equal (0.25 each of NDVI/barest/yield/terrain) zone
ARI 0.806 vs current and 70/90 sites within 100 m; NDVI-heavy (0.45 NDVI) ARI 0.556 and 56/90
within 100 m; yield-heavy (0.40 yield) ARI 0.609 and 51/90 within 100 m. ARI is only a
similarity diagnostic, not a quality score.

Do not respond to NDVI tree/pasture contamination by moving weight wholesale to yield. Yield
is partial-coverage and its finite share varies sharply by stratum: at K=6 no-soil the current
zones range from 2% to 99% `yield_farm` coverage (one “high-yield” stratum was supported by
only 2%); a yield-heavier test (NDVI .25 / barest .20 / yield .30 / terrain .25) left one
stratum at 4% coverage while moving zones (ARI 0.762, 65/90 within 100 m). Report per-stratum
yield coverage with any yield character, avoid a high-yield label when support is negligible,
and prefer equal/terrain/barest weight over a large yield increase. NDVI is the most
tree-sensitive layer (any green canopy, including in-paddock trees and plantations; SCL masks
cloud, not trees; the 36 m headland removes many fence lines but not internal trees); lowering
NDVI moderately is reasonable, especially the tree-sensitive p90/CV metrics, but validate with
the field pilot rather than treating ARI as an objective.

## Do not split the farm by yield availability

A yield/no-yield paddock split looks like it solves missingness but confounds the strata with
harvest-record availability. At Greater Burrandong the 21 yield paddocks vs 19 no-yield paddocks
have mean area 67.6 vs 28.9 ha, interior 38.4 vs 16.8 ha, NDVI 0.35 vs 0.44, elevation 321 vs
302 m and slope 4.7% vs 6.0% — the split mainly separates large, lower-NDVI, higher, flatter
paddocks from smaller, greener, lower, steeper ones. Two separate K=6 models also cannot be
compared across groups and leave ~3 paddocks per stratum in the no-yield group. Keep one
farm-wide model (masked yield or no-soil/no-yield strata) and overlay `yield_farm` only inside
observed paddocks, reporting per-stratum coverage; run a split only as a labelled diagnostic.

## Group ablation — zero one group at a time

Weight sweeps move the centre of the mix; group ablation shows which evidence the partition
actually depends on. Run `--weights '{"<group>":0}' --reuse-features --farm-zones 8` into a
variant directory and compare zone ARI and site movement against the full-stack baseline. At
Burrandong (K fixed 8): removing NDVI gave zone ARI 0.263 (43/90 sites within 100 m), SLGA soil
0.525 (49/90), yield 0.551 (51/90), barest blue 0.612 (39/90), terrain 0.712 (50/90). No group is
neutral; NDVI has the largest influence, followed by soil and yield. These are sensitivity
diagnostics, not an agronomic ranking — report them beside weight sweeps, and fix K when
comparing groups because the elbow can move with the feature set.

If the user wants weights to be evidence-based rather than assumed, the options are: fit them
against soil-test/lab results once available, run a structured elicitation with the agronomist,
or adopt equal group weights as a no-prior default.

See also: per-paddock reweighting when yield is absent (`paddock_design`) in
[deere-harvest-archive.md](deere-harvest-archive.md).
