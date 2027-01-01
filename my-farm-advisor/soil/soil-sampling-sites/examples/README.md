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

The run above (hybrid farm-wide design, 90-site budget, 36 m headland-only interior, absolute
layers, harvest DEM + CopDEM fill, NDVI 2022-2026, farm-relative yield in masked k-means; barest
replaced by recent S2 blue in Middle Trees/Development and set missing in Lost Trees) returned
**90 sites across all 40 paddocks**: 40 anchors (one per paddock, in its dominant farm-wide zone
nearest that zone's centroid) + 50 zone sites across **8 farm-wide zones** (K by inertia elbow
over k=2..24; 52% weighted covariate variance explained; 5-17 sites per zone including anchors).
Per-paddock counts: 23 paddocks ×1, 5 ×2, 4 ×3, 1 ×4, 2 ×5, 4 ×6, 1 ×7; all sites inside
paddocks, ≥46 m from the boundary, ≥250 m apart. Zone features: NDVI median/p10/p90/CV, barest
blue (missing in Lost Trees, masked), clay, sand, SOC, pH, CEC, elevation, slope, yield_farm
(21/40 paddocks, 72% of interior; missing handled by masked k-means, no imputation). Weights:
NDVI 0.30 / barest 0.17 / soil 0.21 / yield_farm 0.17 / terrain 0.15. `--design zones` and
`--design per_paddock` retain the no-anchor and legacy options.
