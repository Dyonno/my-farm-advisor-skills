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

The run above (hybrid farm-wide design, 90-site budget, absolute layers, harvest DEM + CopDEM fill,
NDVI 2022-2026) returned **90 sites across 40 paddocks** (1-6 per paddock: 15 paddocks ×1, 13 ×2,
5 ×3, 3 ×4, 2 ×5, 2 ×6), all inside their paddock, ≥40 m from the boundary, ≥250 m apart. Design:
40 anchor sites (one per paddock) + 50 extra sites across 30 farm-wide absolute zones (10 zones
×1, 20 zones ×2). Terrain is absolute and complete: 21 paddocks from harvest Elevation, 19 filled
from Copernicus GLO-30 (offset-matched +5.44 m; harvest DEM validated r = 0.9997, 0.48 m SD).
Weights: NDVI 0.30 / barest 0.17 / soil 0.21 / yield 0.17 / terrain 0.15 (elev_abs 0.65, slope
0.35), re-normalised per paddock when a group is absent. `--design per_paddock` keeps the earlier
behaviour (91 sites before terrain, 89 with relative terrain). With the legacy silhouette rule the
same data gave 132 sites, with the count inverted against paddock size and variability; see
GUIDE.md for the evidence.
