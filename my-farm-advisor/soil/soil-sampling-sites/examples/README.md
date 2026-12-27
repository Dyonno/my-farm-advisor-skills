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
  --start 2021-05-01 --end 2025-10-31 \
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

The run above (dispersion rule, 30 ha/site floor, multi-year yield) returned **91 sites across
40 paddocks** (1-5 per paddock; 12 paddocks ×1, 14 ×2, 8 ×3, 3 ×4, 3 ×5). Every site was inside
its paddock, ≥42 m from the boundary, and ≥180 m from its nearest same-paddock site. Yield was
used in 21 of 40 paddocks (Balgarup excluded — its only harvest file is all zeros); the remaining
paddocks re-normalised NDVI/barest/soil weights. Compared with the no-yield run (also 91 sites),
counts changed in four paddocks (9 Mile 1→2, Middle 1→2, Balgarup 4→3, Lost Trees 2→1) and site
positions in yield paddocks moved by a median 181 m. With the legacy silhouette rule the same
data gave 132 sites, with the count inverted against paddock size and variability; see GUIDE.md
for the evidence.

To add a yield layer:

```bash
python src/soil_sampling_sites.py select ... \
  --yield-file yield_monitor_points.gpkg --yield-column yield_t_ha
```

To reuse the cached feature stack after changing only weights or the site count:

```bash
python src/soil_sampling_sites.py select ... --reuse-features \
  --weights '{"ndvi":0.3,"barest":0.15,"soil":0.25,"yield":0.3}' --max-sites 5
```

To force a fixed count per paddock (still area-capped):

```bash
python src/soil_sampling_sites.py select ... --reuse-features --n-sites 2
```

## Offline check

```bash
python src/soil_sampling_sites.py selftest
# selftest OK: k=3, sites=3, shares=[...]
```
