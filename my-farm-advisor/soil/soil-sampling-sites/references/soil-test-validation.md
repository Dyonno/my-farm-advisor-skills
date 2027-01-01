# Existing soil tests: aligning sites and validating SLGA

Use when the user supplies farm soil-test CSVs and asks whether proposed sites can be aligned
with them, or whether the SLGA soil layers match measured values.

## First inspect the CSVs, not the filenames

- Count non-null columns and rows per depth before analysing. Lab exports often carry many analyte
  columns that are blank: at Greater Burrandong the 2023 Burrandong file (15 sites x 3 depths) had
  only `TOC (acid wash) (oven-dried)`, moisture and gravel populated; pH, Col P and exchangeable
  columns were empty. The 2025 Development file had 10 rows, 6 site labels, and only 7 rows / 5
  sites with `pH CaCl2`, `O C (%)` and `Col P (mg/kg)`.
- **Deduplicate by latitude/longitude, not by `SiteName`.** `Site 16` (Burrandong 2023) and
  `Development OC` are the same coordinates, so 21 labels are 20 unique locations. Keep a
  `duplicate_coord` flag in the output and exclude the duplicate from statistics.
- `Paddock` in the lab file may be a generic farm name (`Burrandong`), not a paddock. Assign
  paddock by point-in-polygon against the boundaries after projecting to the farm CRS; report
  points that fall outside a paddock rather than forcing them to the nearest one.
- Use the topsoil row per site (`DepthFrom == 0`; Burrandong 0-10, Development 0-10 or 0-15) and
  keep the depth in the output.

## Suitability rule for aligning a proposed site with an existing test point

A test point can replace a proposed site only if ALL hold:

1. It is inside a paddock and at least `--headland-m` (default 36 m) from the boundary. Old
   farm tests are frequently in headlands: at Burrandong 14/21 labels were <36 m (many 1-21 m),
   1 was outside its paddock, and only 6 were interior.
2. It lies in the same farm-wide zone as the site it replaces. For a paddock **anchor** that
   means it must be in the paddock's dominant zone (e.g. Development is 59.5% zone 8). Check the
   zone of each point with `zones.tif` (raster value is 0-based: `zone_id = raster + 1`; `-1` is
   outside the eroded interior).
3. Moving the site there keeps the minimum spacing to all other 89 sites (default 250 m).
   Compute the distance to every other site, not just the nearest one: a point 210 m from
   proposed S21 may still be only 221 m from the next site.

If any fails, use the test point as **validation only** and do not warp the design: old points
are edge-biased, many are in former tree-trial areas, and moving sites into minor zones would
break the area-proportional zone allocation. Report the counts (interior/headland/outside,
interior-and-dominant-zone candidates, clean swaps) and name the candidates rather than silently
snapping.

At Greater Burrandong only 2 of 21 labels passed the zone test: Burrandong `Site 5` (8 Mile,
zone 3, 37.7 m from fence, 530 m from the nearest proposed site) and Development `Trees 3`
(zone 8, 46.7 m, 210 m from S21 and 221 m from the next site - a spacing conflict). Neither was
a clean swap, so the 90-site design was left unchanged and the points were documented as
validation. Other interior Development points were in zones 5-7, not the paddock's dominant
zone 8.

## Validating SLGA against measured topsoil

Sample the SLGA rasters (`out/features/ph.tif`, `soc.tif`, `clay.tif`, `sand.tif`, `cec.tif`)
at each test point after reprojecting points to the raster CRS (`rasterio.transform.rowcol`),
then compare measured vs raster for the analytes that actually exist (topsoil 0-10/0-15 vs
SLGA 0-30 layers):

```python
r, c = rasterio.transform.rowcol(ds.transform, x, y)
value = ds.read(1)[r, c]
```

Report n, means, bias (measured - SLGA), MAE, RMSE and Pearson r; keep datasets separate and
combined. At Greater Burrandong (20 unique locations):

| comparison | n | measured mean | SLGA mean | bias | MAE | RMSE | r |
|---|---:|---:|---:|---:|---:|---:|---:|
| pH CaCl2 (Development) | 5 | 4.88 | 5.15 | -0.27 | 0.27 | 0.29 | -0.01 |
| O C % (Development) | 5 | 3.04 | 2.51 | +0.53 | 0.91 | 1.05 | -0.04 |
| TOC % (Burrandong) | 15 | 3.29 | 2.47 | +0.81 | 0.95 | 1.22 | 0.62 |
| TOC/OC combined | 20 | 3.23 | 2.48 | +0.74 | 0.94 | 1.18 | 0.53 |

Interpretation: SLGA SOC is directionally useful in the Burrandong set (r=0.62) but biased low
relative to 0-10 cm TOC, consistent with a 0-30 cm layer and different analytical method; the
5 Development points show no rank correlation. SLGA pH is ~0.27 higher than measured CaCl2 pH and
shows no rank correlation in a narrow 4.93-5.41 range. Neither dataset has numeric clay, sand or
CEC, and there is no SLGA P layer, so those cannot be validated from these files. The points are
mostly headlands and include tree-trial sites; n is far too small to reweight the soil group
from these results - record them as a caveat, not a reason to change weights.

Save the outputs next to the run: `soil_tests_alignment.csv` (one row per test point with boundary
distance, interior flag, zone, dominant zone, nearest site and suitability), `soil_tests_vs_slga.csv`
(measured and sampled SLGA values), and overlay/scatter PNGs. Avoid reporting a single
"suitability" count without splitting headland, outside and wrong-zone cases.
