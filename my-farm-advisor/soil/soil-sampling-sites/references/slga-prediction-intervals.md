# SLGA prediction intervals: fetch and interpret

Use when deciding whether SLGA-modelled soil covariates separate strata by more than their own
uncertainty, or when improving soil reliability weights. SLGA/ASF products include modelled
estimate (`EV`), lower (`05`) and upper (`95`) confidence components at each depth.

## Fetch the 5th/95th components

- CSIRO DAP collection ids used: `CLAY` 63379, `SAND` 63366, `CARBON` (SOC) 58215,
  `PHCALCIUMCHLORIDE` 62186, `CEC` 63381. The current `australia_soil.clip_field()` helper only
  resolves the `EV` entry; resolve the component files yourself.
- `GET https://data.csiro.au/dap/ws/v2/collections/{id}/data` returns a JSON `file` list. Match
  the depth code in the filename (`_000_005_` for 0-5 cm, `_005_015_` for 5-15 cm) and the
  component (`_05_`, `_95_`). pHc filenames may have no folder prefix; match depth in the
  filename, not `filename.split('/')[0]`.
- The DAP data endpoint redirects to S3. For `/vsicurl/` use the resolved URL from
  `requests.get(url, stream=True).url`, not the original DAP URL; set the usual GDAL env
  (`GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR`, timeout/retry, `GDAL_HTTP_UNSAFESSL=YES`) and clip
  through `WarpedVRT`/`from_bounds` as in the existing helper.
- Some components are integer (`uint16`) with scale/offset. Read masked as float `float32`
  before `.filled(np.nan)`, then apply `src.scales[0]` and `src.offsets[0]`; otherwise
  `filled(np.nan)` raises `TypeError` on integer data or values are 10x too large.
- Depth-weight 0-5 and 5-15 cm equally (5 cm each) to approximate 0-10 cm. Keep a cache and a
  small JSON provenance record per layer.

## Interpret before using

For each attribute and current stratum:

1. Compute the zone mean of the EV layer inside the interior mask.
2. Compute `unc = (p95 - p05) / 2` per pixel and its median (and relative width `unc / |EV|`).
3. Compare `range(zone means)` with the median half-width. If the ratio is well below 1, the
   apparent between-stratum soil difference is not distinguishable from model uncertainty.

Burrandong audit result (same 8 strata, 0-10 cm): zone-mean range / median half-width was clay
0.05, pH 0.10, sand 0.11, CEC 0.30, SOC 0.40. The modelled differences among strata are small
relative to SLGA's own 5th-95th bands. Do not use SLGA differences alone to justify
zone-specific soil management; treat SLGA as a coarse prior and validate with the field pilot.

## Reusable outputs

- `slga_uncertainty_summary.json` (per-feature median half-width, median relative width, zone
  mean range and ratio).
- `slga_uncertainty_by_zone.csv` (zone, feature, mean value, mean half-width, median relative
  half-width).
- Keep the fetch/clip script in the run workspace so the audit is reproducible; a standalone
  script is preferable to bloating the main feature builder until uncertainty is actually used
  in clustering.

## Scope note

Auditing intervals is not the same as incorporating them into the distance metric. Pixel-level
reliability weighting or masking remains a separate design decision and should be compared
against the no-soil sensitivity (zone ARI and site movement).
