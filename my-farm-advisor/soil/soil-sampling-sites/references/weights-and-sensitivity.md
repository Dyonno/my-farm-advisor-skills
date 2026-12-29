# Weights: priors, levels, sensitivity

Feature-group weights are **judgement priors**, not fitted parameters, elicited scores, or
validated against soil-test outcomes. Say that plainly when asked how they were chosen.

## Defaults and why

| Group | Weight | Rationale |
|---|---|---|
| NDVI | 0.35 | Only multi-season, 10 m, ~100-date evidence layer; productivity level and stability. |
| Soil | 0.25 | The soil template (clay, sand, SOC, pH, CEC), but SLGA/SoilGrids is modelled at coarse resolution and static. |
| Barest earth | 0.20 | Static 2017-2020 composite with coverage gaps; a useful but supporting soil-colour layer. |
| Yield | 0.20 | Measured at 10 m when present but partial coverage (21/40 paddocks, 72% area), relative index only, 5 paddocks single-season. |

Within groups: NDVI (median 0.30, p10 0.30, p90 0.25, CV 0.15); barest (blue 0.65, BSI 0.35);
soil equal 0.20 across clay/sand/soc/ph/cec; yield 1.0.

## Report both levels of weight

Group level: **NDVI 0.35 > soil 0.25 > barest 0.20 = yield 0.20**.
Feature level (group weight split across its features): NDVI median 0.105, p10 0.105, p90 0.088,
CV 0.052; barest blue 0.130, BSI 0.070; each soil property 0.050; **yield 0.200**.

So the single `yield` feature is the heaviest individual feature while NDVI is the heaviest group.
Saying "yield is weighted above NDVI" is wrong; saying "yield is weighted above any single NDVI
metric" is right. Always show `provenance.json -> design.effective_weights` to caveat this.

Known limitation: clay and sand are correlated, so texture carries 2/5 of the soil group weight;
a PCA or decorrelation would change the effective balance, but has not been adopted.

## Sensitivity check (do this before presenting weights)

Rerun the selection with alternative weights into separate output directories, reusing features:

```bash
mkdir -p out_var/out_equal && cp out/features.npz out/features_meta.json out_var/out_equal/
python src/soil_sampling_sites.py select --boundaries boundaries.gpkg --out out_var/out_equal \
  --country AU --min-area-ha 5 --reuse-features \
  --weights '{"ndvi":0.25,"barest":0.25,"soil":0.25,"yield":0.25}'
```

Run at least (a) equal group weights and (b) one shifted weighting (e.g. yield 0.35, NDVI 0.25,
barest 0.15, soil 0.25). Compare against baseline: total sites, paddocks whose `n_sites`
changed, per-paddock nearest-site movement, share of baseline sites with a variant site within
100 m. On Greater Burrandong both variants gave 90 vs 91 sites, one count change (Gravel Pit
4->3), median move 0 m, and 87% / 81% of baseline sites within 100 m — i.e. the allocation is
robust to plausible reweighting; one marginal paddock flips. Report that range instead of
defending one weighting.

If the user wants weights to be evidence-based rather than assumed, the options are: fit them
against soil-test/lab results once available, run a structured elicitation with the agronomist,
or adopt equal group weights as a no-prior default (the sensitivity result above says little
changes).

See also: per-paddock reweighting when yield is absent (`paddock_design`) in
[deere-harvest-archive.md](deere-harvest-archive.md).
