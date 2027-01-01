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

## Profile each zone

For each zone over its interior pixels:

- area (pixels x 100 m2), paddock shares (count pixels by `field_idx`; list top 2-3 with %)
- median of every zone-defining feature (NDVI median/p10/p90/CV, barest blue, clay, sand, SOC, pH,
  CEC, elev_abs, slope, yield_farm where finite) and mean relative yield + yield coverage where finite
- anomaly = (zone median - farm median) / farm IQR using the same features and interior mask
  (robust z; report the definition, not "standard deviation")
- character phrase: the three largest |anomaly| >= 0.25, prefixed high/low (e.g. "low organic
  carbon; low slope; low elevation")
- site IDs from `sites.csv` grouped by `zone_id`; paddock names from `field`

Save these as `zone_profiles.csv` beside the run.

## Figures that make it legible

1. **Anomaly heatmap** (K rows x features): diverging palette, cell values annotated to 1 decimal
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
4. Full table: zone, area, sites, character, elevation, pH, SOC, clay, NDVI median, yield, paddocks
5. Zone cards: title, mini-map, character, key medians, site IDs, main paddocks
6. How site placement works: zone sites are area-proportional (min 1), positions are near-zone-centroid
   plus heterogeneity penalty and >= site-separation spacing; in the hybrid design each paddock's
   anchor sits in its dominant zone and counts toward that zone's total. These are not random
   replicates if zone means are the goal; say so.
7. Caveats and links (sites.csv, map_zones.png, zones.tif, report.md, zone_profiles.csv)

Keep the generator as two scripts beside the page (profiles/figures; HTML assembly) so a rerun
regenerates the guide when sites or zones change. When K or site counts per zone change, rerun
it rather than editing numbers by hand — read K, site totals, variance explained and zone
features from `provenance.json` so the page cannot drift from the run.
