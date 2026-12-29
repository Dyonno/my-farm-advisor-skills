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

The run above (dispersion rule, 30 ha/site floor, multi-year yield, harvest-DEM terrain,
NDVI 2022-2026) returned **89 sites across 40 paddocks** (1-5 per paddock; 13 paddocks ×1,
13 ×2, 9 ×3, 2 ×4, 3 ×5), all inside their paddock, ≥40 m from the boundary and ≥186 m apart.
Yield and terrain came from the 21/40 paddocks that carry harvest files (terrain coverage median
99.8%; cross-season cell SD 0.39 m; agreement with Copernicus GLO-30 r = 0.9997, offset +5.4 m).
Adding terrain to the 91-site yield run took it to 89 sites (Gravel Pit 4→3, Middle 2→1; median
site move 0 m, p90 283 m). On the terrain stack, adding yield takes 90 → 89 sites (Gravel Pit
4→3; yield-paddock median move 146 m vs 0 m elsewhere; sites straddling the paddock yield median
17/21 vs 15/21). With the legacy silhouette rule the same data gave 132 sites, with the count
inverted against paddock size and variability; see GUIDE.md for the evidence.
