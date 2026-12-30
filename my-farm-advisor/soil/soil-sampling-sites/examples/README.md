# Examples — soil-sampling-sites

Generated outputs are runtime artifacts and are **not** committed (see `../../../AGENTS.md`).
Run into a directory outside the repo.

## Western Australia wheatbelt farm (Greater Burrandong)

```bash
python src/soil_sampling_sites.py select \
  --boundaries /path/to/paddocks.gpkg \
  --out /path/to/outputs/burrandong \
  --country AU --farm "Greater Burrandong" \
  --min-area-ha 5 \
  --start 2022-05-01 --end 2026-10-31 \
  --yield-dir /path/to/harvest_archive/
```

Expected artifacts in the output directory:

- `sites.geojson`, `sites.csv`, `site_plots.geojson`
- `paddock_summary.csv` (one row per paddock: n_sites, variance explained, silhouette, boundary clearance)
- `k_selection_by_paddock.csv`
- `map_sites.png`
- `features/*.tif` (NDVI metrics, `barest_blue`, `bare_bsi`, `clay`, `sand`, `soc`, `ph`, `cec`)
- `report.md`, `provenance.json`
- `cache/` (NDVI scene arrays, blue band, barest-earth tile index, SLGA clips) — reusable on rerun

The run above (farm-wide zone design, 90-site budget, 36 m headland, absolute layers, harvest DEM
+ CopDEM fill, NDVI 2022-2026, farm-relative yield in masked k-means) returned **90 sites across
31 paddocks** (9 paddocks received none) in **8 farm-wide zones** (K chosen by inertia elbow over
k=2..24; 52% weighted covariate variance explained; zone sizes 30-146 ha; 4-17 sites per zone),
all inside paddock interiors, ≥61 m from the boundary and ≥250 m apart. Zone features: NDVI
median/p10/p90/CV, barest blue, clay, sand, SOC, pH, CEC, elevation, slope, yield_farm (yield_farm
covers 21/40 paddocks and 70% of interior; blocks without it use the other features with weights
re-normalised). Weights: NDVI 0.30 / barest 0.17 / soil 0.21 / yield_farm 0.17 / terrain 0.15.
`--design hybrid` adds paddock anchors; `--design per_paddock` is the earlier k-per-paddock design.
