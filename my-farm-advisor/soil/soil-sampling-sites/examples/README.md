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

The run above (dispersion rule, 30 ha/site floor, multi-year yield, NDVI 2022-2026) returned
**91 sites across 40 paddocks** (1-5 per paddock; 12 paddocks ×1, 14 ×2, 8 ×3, 3 ×4, 3 ×5).
Every site was inside its paddock, ≥40 m from the boundary, and ≥139 m from its nearest
same-paddock site. Yield was used in 21 of 40 paddocks (Balgarup excluded — its only harvest
file is all zeros); the remaining paddocks re-normalised NDVI/barest/soil weights. The matched
no-yield baseline (same features, `--reuse-features --skip-yield`) gave 94 sites: adding yield
changed the count in five paddocks (Middle 1→2, Sunnymia South 4→3, Wadara 3→2, Balgarup 4→3,
Gravel Pit 5→4), moved sites by a median 103 m in yield paddocks (max 694 m, Nissen Hut) versus
0 m elsewhere, and raised the share of yield paddocks whose sites straddle both sides of the
yield median from 15/21 to 19/21. With the legacy silhouette rule the same data gave 132 sites,
with the count inverted against paddock size and variability; see GUIDE.md for the evidence.
