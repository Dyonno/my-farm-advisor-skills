# Next-farm runbook

Use this sequence to reproduce the Greater Burrandong workflow on a new property without editing
scripts. All paths below are placeholders (`RUN=/path/to/run/<farm>`, `OUT=$RUN/out`).

## 1. Boundaries first

1. Pull active boundaries through the private Deere agent socket:
   `deere-agent boundaries > $RUN/active_boundaries.json` (and `deere-agent fields`).
2. Establish the farm-to-field mapping. Join active fields on `field_id` to the farm labels already
   used for the property; do not assume every active field in the organization belongs to the
   named farms. Compute nearest-farm distance, overlap and touch status for every unmatched active
   field and save an `excluded_active_fields_audit_*.csv` (see `deere-active-boundaries.md`).
   Keep excluded fields only when they are clearly separate (>20 km and no overlap/touch); ask the
   user about any near/adjacent unmatched field.
3. Build a clean single-layer `boundaries.gpkg` with `field, farm, field_id, export_date, area_ha`
   plus boundary provenance columns, layer name `active_field_boundaries`. Verify
   `pyogrio.list_layers()` shows one layer. Back up the prior GPKG first.

## 2. Harvest yield history

1. For every paddock (especially newly added boundaries), query Operations Centre operations:
   `operations(field, season=YYYY)`; look for `operationType == "harvest"`.
2. Export available harvest operations with
   `deere-agent export --field NAME --season YYYY --type harvest --output-dir ...`, unzip the
   `doc/` shapefiles into `$RUN/yield/extracted/<season>/<farm>/`, and update
   `catalog.csv` / `manifest.csv`. If no harvest operation exists, record the gap.
3. Check field IDs against the boundary `field_id`; never join on names where duplicates exist.

## 3. Run the model

Use the canonical generic settings, adjusting only property-specific inputs:

```bash
python src/soil_sampling_sites.py select \
  --boundaries boundaries.gpkg --out "$OUT" \
  --country AU --farm "Farm name" --min-area-ha 5 \
  --start 2022-05-01 --end 2026-10-31 \
  --yield-dir yield/extracted \
  --barest-replace-fields "FieldA,FieldB" --barest-mask-fields "FieldC" \
  --weights '{"soil":0}' \
  --total-sites 59 --farm-zones 6 --zone-allocation equal \
  --site-buffer-m 20 --prefer-yield-paddocks
```

- Start with the elbow (`--farm-zones` omitted) or inspect `zone_stability` first; prefer the lower
  stable K when reproducibility improves materially, and keep K fixed during weight comparisons.
- Use `--reuse-features` only when boundaries/masks have not changed; a boundary or headland change
  requires a full rebuild.
- `--total-sites`: one paddock anchor per paddock plus the zone-site budget (3 per stratum for
  the six-stratum design). Update it when the paddock count changes.
- Barest replacement/masking fields are property-specific; commit only fields with known
  non-soil/canopy contamination after inspection.
- `--prefer-yield-paddocks` is a placement preference; check every stratum still reaches its target
  and inspect `placement_preference` and per-stratum yield coverage.

## 4. Audits and explanation outputs

```bash
# optional K stability audit (writes zone_stability_summary.csv/json beside the run)
python scripts/audit_k_stability.py --run-dir "$OUT" --boundaries boundaries.gpkg
python scripts/audit_slga_uncertainty.py --run-dir "$OUT" --boundaries boundaries.gpkg

# zone profiles + figures + self-contained HTML guide
python scripts/zone_report.py --run-dir "$OUT" --out-dir "$RUN/zone_explanation" \
  --boundaries boundaries.gpkg
python scripts/make_zone_page.py --run-dir "$OUT" --out-dir "$RUN/zone_explanation" \
  --boundaries boundaries.gpkg --farm "Farm name"
```

`zone_report.py` derives K, zone/site counts, model features and weights from
`provenance.json`; `make_zone_page.py` builds the page from `zone_profiles.csv` and the run.
If `zone_stability_summary.json` or `slga_uncertainty_summary.json` exist beside the run, the page
uses them; otherwise those sections are blank. The SLGA prediction-interval audit procedure is in
`slga-prediction-intervals.md`; the design review gate is in `design-review-gate.md`.

## 5. Verify before calling it finished

- `selftest` and `./scripts/validate.sh` pass.
- Boundaries: correct farms/fields, one GPKG layer, current export date, prior backup saved.
- Sites: expected total = paddock count + zone budget; every paddock has an anchor; min boundary
  clearance = `headland_m + site_buffer_m`; per-stratum counts reach target; site spacing meets
  `--site-separation-m`.
- Yield: every included field with harvest data contributes; newly added boundaries were checked
  for Operations Centre harvest; `yield_farm` coverage and `remaining_missing_cells` look sane.
- Zone guide: matches current K, feature list, weights and site totals; old zone thumbnails removed.
- Report: the design objective, strata-not-management-zones caveat, SLGA status, yield coverage
  and field-pilot next step are stated.
