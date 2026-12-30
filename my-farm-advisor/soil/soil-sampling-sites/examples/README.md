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

The run above (farm-wide zone design, 90-site budget, absolute layers, harvest DEM + CopDEM fill,
NDVI 2022-2026) returned **90 sites across 33 paddocks** (7 small paddocks received none;
per-paddock counts: 10 paddocks ×1, 9 ×2, 7 ×3, 1 ×4, 2 ×5, 2 ×6, 1 ×7, 1 ×8), all inside
paddock interiors, ≥51 m from the boundary and ≥252 m apart. The 30 farm-wide absolute zones each
hold 2-5 sites (2:11 zones, 3:10, 4:7, 5:2); zones are k-means of 40 m block means on NDVI,
barest, soil, absolute elevation and slope (yield excluded), and explain ~71% of weighted
covariate variance. Terrain is complete: 21 paddocks from harvest Elevation, 19 CopDEM fill
(offset +5.44 m; r = 0.9997, 0.48 m SD). Weights: NDVI 0.30 / barest 0.17 / soil 0.21 / yield
0.17 / terrain 0.15. `--design hybrid` keeps a paddock anchor, `--design per_paddock` the earlier
k-per-paddock design (91 sites with absolute terrain).
