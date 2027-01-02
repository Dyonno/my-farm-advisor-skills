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

Burrandong audit result (computed on the K=8 strata; rerun the audit after any K or feature
change because the zone-mean ranges move): zone-mean range / median half-width was clay 0.05,
pH 0.10, sand 0.11, CEC 0.30, SOC 0.40. The modelled differences among strata are small relative
to SLGA's own 5th-95th bands. Do not use SLGA differences alone to justify zone-specific soil
management; treat SLGA as a coarse prior and validate with the field pilot. When the ratio is
well below 1, the practical action is to **exclude SLGA from the primary strata** and carry it
as a post-hoc/pilot covariate; the current Greater Burrandong canonical run is K=6 with
`--weights '{"soil":0}'` (no-soil vs K=6 with-soil zone ARI 0.41).

## Reusable outputs

- `slga_uncertainty_summary.json` (per-feature median half-width, median relative width, zone
  mean range and ratio).
- `slga_uncertainty_by_zone.csv` (zone, feature, mean value, mean half-width, median relative
  half-width).
- Keep the fetch/clip script in the run workspace so the audit is reproducible; a standalone
  script is preferable to bloating the main feature builder until uncertainty is actually used
  in clustering.

## Pixel-level uncertainty: why, how, and when not to

- **Why:** equal voting gives a 10 m pixel of a ~90 m modelled prediction the same influence as
  precise NDVI, yield or terrain. A prediction interval is **model uncertainty, not sampling
  error**, and it is spatially correlated at ~90 m; adjacent 10 m pixels are not independent
  observations. Weighting every 10 m pixel separately creates false precision. If weights are
  used, aggregate to the 40 m analysis block or native ~90 m support first.
- **Reliability weighting (if soil is retained):** depth-weight the 05 and 95 components to
  0-10 cm, compute `h = (p95 - p05) / 2`, then a per-block/per-feature reliability such as
  `r = 1 / (1 + (h / (0.5 * farm_IQR))^2)` clipped to [0.05, 1]. Replace the global feature
  weight in masked distance with `r_bf * w_f` and renormalise by observed weights; this needs a
  per-row/per-feature weight matrix, not the current single weight vector.
- **Threshold masking (simpler):** set `obs = False` for a block/feature whose relative
  half-width is high, or whose between-stratum range is smaller than its half-width. Reuses the
  existing missing mask; with SLGA it often removes most soil influence and approaches the
  no-soil run, which may be the honest outcome.
- **Monte Carlo propagation (stability audit):** sample soil values inside each 5-95 interval,
  ideally one perturbation per native ~90 m cell to preserve spatial correlation, rerun the
  clustering 100-200 times, and report per-block/zone label entropy and ARI against the point
  estimate. Do not add the uncertainty itself as a clustering feature: that creates zones
  defined by "high uncertainty" regions, which is not agronomically meaningful.
- **Decision rule:** if zone-mean differences are only a small fraction of the median interval
  half-width (as in the audit above), remove SLGA from the primary strata rather than tuning
  pixel weights. Treat reliability weighting as an optional sensitivity, not the default; always
  compare with the no-soil solution and the field pilot.
