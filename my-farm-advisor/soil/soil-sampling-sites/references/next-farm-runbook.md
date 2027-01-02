# Next-farm runbook

Use this sequence to reproduce the Greater Burrandong workflow on a new property without editing
scripts. All paths below are placeholders (`RUN=/path/to/run/<farm>`, `OUT=$RUN/out`).

## 0. Decisions to make first

Record these before running; see SKILL.md "Required decisions for a new property":
objective/estimand; farm-to-field scope from `deere-agent fields --farm NAME` plus excluded-field audit; headland and site buffer; total sites / anchors / equal-vs-area allocation; K and stability evidence; weights and whether SLGA soil is excluded (run `audit_slga_uncertainty.py`); property-specific barest replace/mask fields; yield archive/seasons, `prefer-yield-paddocks` and missing-yield handling; site placement/separation and lab depth/composite protocol. Do not copy Burrandong's K=6/no-soil/59-site choices without checking them on the new property.

## 1. Boundaries first

1. Use direct farm-name queries through the updated Deere client/agent:
   `deere-agent farms > $RUN/farms.json` lists farm IDs/names represented by visible fields;
   `deere-agent fields --farm "Farm name" > $RUN/farm-fields.json` filters by farm name
   (`--farm-id FARM_ID` for an ID; desktop `deere` has the same commands). Then pull
   `deere-agent boundaries > $RUN/active_boundaries.json` and keep only boundaries whose
   `field_id` is in the farm field list. Fields include embedded `farms` memberships plus
   `farm_id`/`farm_name` when exactly one membership is known. Use field IDs for operations and
   exports, never names where duplicates exist. Farm discovery uses Fields API `embed=farms`;
   the standalone Farms API may return 403. If the deployed agent service lacks farm metadata,
   fall back to the desktop client or join active fields on `field_id` to the old farm-labelled
   GPKG and audit spatially.
2. Establish and audit the farm-to-field mapping. Confirm the farm-filtered field IDs, then
   compute nearest-farm distance, overlap and touch status for every unmatched active field and
   save an `excluded_active_fields_audit_*.csv` (see `deere-active-boundaries.md`). Keep excluded
   fields only when they are clearly separate (>20 km and no overlap/touch); ask the user about
   any near/adjacent unmatched field. The farm-filtered listing should already include newly
   added farm fields; use the old GPKG only as a cross-check/fallback.
3. Build a clean single-layer `boundaries.gpkg` with `field, farm, field_id, export_date, area_ha`
   plus boundary provenance columns, layer name `active_field_boundaries`. Verify
   `pyogrio.list_layers()` shows one layer. Back up the prior GPKG first.

## 2. Harvest yield history

1. For every paddock (especially newly added boundaries), query Operations Centre operations:
   `deere-agent operations --field FIELD_ID --season YYYY` (or `deere operations ...`); look for
   `operationType == "harvest"`. Use field IDs from the farm-filtered field listing.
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
