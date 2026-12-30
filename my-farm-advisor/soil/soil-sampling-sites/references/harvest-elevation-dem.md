# Harvest-GPS elevation as a DEM

The John Deere harvest shapefiles carry an `Elevation` column (metres; all 78 files in the
Burrandong archive, no nulls/zeros except isolated glitches). `fetch_dem_from_yield()` turns it
into two 10 m terrain features. The only external DEM used is the Copernicus GLO-30 fill for
paddocks without harvest elevation (see below); nothing is fetched when harvest files cover
every paddock.

## Recipe

1. Group files by `FieldId` = boundary `field_id` (never by paddock name — the boundary file has
   duplicate names: two Triangle, two Ram, two Lost).
2. Per file: aggregate valid `Elevation` points to 10 m cell medians (inside that paddock only).
3. Mosaic: median across files per cell. Overlapping-season differences are <1 m; cross-season
   cell SD is ~0.4 m. A single file may cover a different paddock with the same name and sit
   20 m higher — that is a name collision, not an offset to correct.
4. Coverage check: elevation must be finite on ≥ `min_coverage` (0.8) of the paddock interior.
   Interior gaps ≤ `fill_m` (50 m) are nearest-filled. A paddock with too few points (Balgarup:
   15 points) is skipped and keeps the other groups.
5. Smooth with a Gaussian of sigma `smooth_sigma_m` (10 m, one cell).
6. Features: `elev_abs` = smoothed **absolute** elevation (m); `slope_pct` = 100 × gradient
   magnitude of the smoothed surface.

## Validation (Burrandong archive, Dec 2026)

- raw 10 m cell medians vs Copernicus GLO-30 (bilinear to the grid): r = 0.9997 over 66,089
  interior cells; mean offset (yield − CopDEM) +5.4 m, SD 0.48 m.
- Cross-season cell SD: median of paddock medians 0.39 m (worst paddock 0.64 m).
- Per-paddock correlation with CopDEM median r = 0.93; lowest in flat paddocks (e.g. r = 0.42
  where relief is only a few metres) — expected when signal is small relative to noise.
- Coverage: 21 of 22 paddocks with harvest files used, median coverage 99.8% (min 88.6%).

## Copernicus fill for paddocks without harvest elevation

Terrain is absolute and farm-wide. Paddocks with no (or <80%) harvest elevation are filled from
Copernicus GLO-30 (`cop-dem-glo-30` on Planetary Computer; all intersecting tiles are mosaicked —
the farm straddles S34/S35). The CopDEM surface is offset-matched to the harvest datum by
`median(harvest − CopDEM)` over overlapping interior cells (+5.44 m on this archive). Result
here: 21 harvest + 19 CopDEM = 40/40 paddocks. `--no-dem-fill` keeps harvest-only terrain;
`--no-yield-dem` disables terrain. `provenance.json` -> `terrain.copernicus_fill`.

## Limits

- Resolves paddock-scale relief (~20–30 m after smoothing), not centimetre gilgai depressions
  (PA in Practice III p. 77 needs RTK/levelling for those).
- `slope_pct` is a 10 m gradient of a smoothed surface; treat as a relative indicator, not a
  design slope.
- With CopDEM fill terrain is complete; without it only harvest paddocks have terrain.
- `--no-yield-dem` disables terrain; `--no-dem-fill` disables only the CopDEM fill.
- Terrain is absolute farm-wide by default (not paddock-centred); a relative version can be
  derived per paddock if within-paddock position is wanted.
