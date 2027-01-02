# Zone explanation guide (what each zone represents, and why sites are there)

Use when the user asks to conceptualise the farm-wide zones or justify site placement. The run
already writes `map_zones.png` and `features/zones.tif`; this adds the per-zone profiles and a
self-contained HTML guide.

## Data traps

- `features/zones.tif` stores zone indices **0..K-1** and `-1` outside the eroded interior. `sites.csv`
  `zone_id` is **1..K**. Subtract/add 1 consistently; check with
  `zones.tif at site == zone_id - 1` (all sites should match).
- The zone raster only covers the eroded paddock interior (headland width, default 36 m). Old soil-test points near paddock
  edges/headlands sample as `-1` (or 0 after +1) and cannot validate zones until zone labels are
extended; report how many points actually fall inside.
- Zone IDs are arbitrary k-means label order, not a quality ranking. Do not imply Z1 is "best".
- **Generator drift is the main failure mode.** Old generators hardcoded `rasterize_eroded(..., 40)`
  (while the current headland is 36 m), a soil-inclusive `CORE` feature list, `30 farm-wide`
  cards, and an old fixed weight sentence. When K, the feature set, the headland mask or the
  weight vector changes, update the profile/plot script to use the current headland width and
  `provenance.json` -> `selection.zone_features`; derive K, `zone_sites`/`anchor_sites`, weights
  and site totals from the run instead of hardcoding. Keep the old generator under a clearly
  named backup (e.g. `make_page_v1_k8_soil.py`) so a later run does not regenerate the stale page.

## Profile each zone

For each zone over its interior pixels:

- area (pixels x 100 m2), paddock shares (count pixels by `field_idx`; list top 2-3 with %)
- median of each **model** feature in `provenance.json` -> `selection.zone_features` (for a no-soil run this excludes clay, sand, SOC, pH and CEC) plus mean relative yield and yield coverage where finite; keep SLGA layers as labelled context columns only if you want to display them, never in the anomaly or character phrase
- anomaly = (zone median - farm median) / farm IQR using only the model features and the current interior mask (read the current headland width; the default is 36 m, do not hardcode 40 m)
  (robust z; report the definition, not "standard deviation")
- character phrase: the three largest |anomaly| >= 0.25, prefixed high/low (e.g. "low organic
  carbon; low slope; low elevation")
- site IDs from `sites.csv` grouped by `zone_id`; paddock names from `field`

Save these as `zone_profiles.csv` beside the run.

## Figures that make it legible

1. **Anomaly heatmap** (K rows x features): diverging palette with the user’s convention
   **red = low, blue = high** (`cmap="RdYlBu"`, not `RdYlBu_r`; update the page sentence to say
   negative/red = lower, positive/blue = higher), cell values annotated to 1 decimal
   (`normalise -0.0 to 0.0`), colourbar labelled with the robust-z formula, widen the scale to
   cover extremes or note clipping (values can reach +/-3).
2. **Overview** `map_zones.png` (already produced): zones + sites + sites-per-zone bars.
3. **Per-zone thumbnails**: zones are feature classes, so a full-farm highlight can be almost
   invisible. Crop each thumbnail to the zone's own bounding box (+ ~20 cells padding), paint the
   farm interior light grey, draw the zone mask **dilated ~3 px** in its categorical colour (with
   a dark halo), add boundaries and its sites as white circles, title `Z# - n sites - area ha`.

## HTML deliverable

One self-contained `index.html` (embed every PNG as a base64 data URI; relative `images/` paths
fail when opened standalone). Sections that work for a grower:

1. What a zone is / is not (feature stratum, not fence-bounded or contiguous; absolute features plus
   farm-relative `yield_farm`; blocks without yield clustered by masked k-means with weights
   re-normalised; K chosen by inertia elbow and weights/block size identified as project choices)
2. Overview map
3. Heatmap + how to read robust z
4. Full table: zone, area, **zone sites**, **anchors**, character, model feature medians; if SLGA values are shown, label them context-only and keep them out of the character
5. Zone cards: title, mini-map, character, model medians, optional SLGA context, site IDs, main paddocks
6. How site placement works: zone sites are allocated by area or equally, with an optional mandatory `--min-zone-sites` floor (default 0); positions are near-zone-centroid plus heterogeneity penalty and bounded site-separation spacing (`separation_used_m`, `constraints_relaxed`). Anchors are paddock-coverage sites reported separately (`zone_sites` vs `anchor_sites`) and do not count toward an area-proportional zone sample. Say the points are not random replicates if zone means are the goal. Include the K-selection reason (e.g. K=6 chosen over K=8 for seed stability) and, when soil is excluded, a section with the prediction-interval-vs-stratum-range table explaining that SLGA is ~90 m modelled context, not a zone driver.
7. Caveats and links (sites.csv, map_zones.png, zones.tif, report.md, zone_profiles.csv)

Prefer the packaged generic generators rather than copying workspace scripts beside each page:

```bash
python scripts/zone_report.py --run-dir "$OUT" --out-dir "$RUN/zone_explanation" --boundaries boundaries.gpkg
python scripts/make_zone_page.py --run-dir "$OUT" --out-dir "$RUN/zone_explanation" \
  --boundaries boundaries.gpkg --farm "Farm name"
```

Both scripts derive K, site totals, `zone_sites`/`anchor_sites`, model features, weights,
headland and site buffer from `provenance.json`; `make_zone_page.py` also picks up
`zone_stability_summary.json` and `slga_uncertainty_summary.json` when present. Pass
`--boundaries` so gross area is calculated; the generic page must not require a Burrandong path.
When K, site counts, headland or the model feature set change, rerun both scripts rather than
editing numbers by hand. After rebuilding, check the generated page for the new K, model feature
list, weight line and absence of old hardcoded K/feature text; delete stale `images/zone_Z07..`
thumbnails when K drops, otherwise old figures remain on disk and can be referenced by mistake.
If a previous page used a different model (e.g. K=8 with soil), keep it clearly named as an old
generator and do not leave it as the active `make_page.py`.
