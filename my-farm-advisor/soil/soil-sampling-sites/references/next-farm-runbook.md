# Next-farm runbook

Use this sequence to reproduce the Greater Burrandong workflow on a new property without editing
scripts. All paths below are placeholders (`RUN=/path/to/run/<farm>`, `OUT=$RUN/out`).

## 0. Decisions to make first

Record these before running; see SKILL.md "Required decisions for a new property":
objective/estimand; farm-to-field scope from `deere-agent fields --farm NAME` plus excluded-field audit; headland and site buffer; total sites / anchors / equal-vs-area allocation; K and stability evidence; weights and whether SLGA soil is excluded (run `audit_slga_uncertainty.py`); property-specific barest replace/mask fields; yield archive/seasons, `prefer-yield-paddocks` and missing-yield handling; site placement/separation and lab depth/composite protocol. Do not copy Burrandong's K=6/no-soil/59-site choices without checking them on the new property. The canonical Burrandong total is 59 = 41 in-scope paddock anchors + 18 zone sites (3 per stratum); pass `--min-zone-sites 3` only when that per-stratum minimum is mandatory (the equal allocation already produces 3 each). `--total-sites` is a hard upper limit and infeasible budgets fail before placement.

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

## Porting this skill to another skills repo

When adding this skill to another skills checkout (for example `agent-skills`):

1. Copy the whole skill directory into that repo's skills directory (for `agent-skills`, `.agents/skills/soil-sampling-sites/`), excluding `__pycache__`. Keep `src/`, `scripts/`, `references/`, `SKILL.md`, `GUIDE.md` and `AGENTS.md` together.
2. Bundle any files the skill links to outside its own directory (for example `soil-routing.md`, the australia-soil and soilgrids provider guides, and `field-boundary-sources.md`) into the skill's own `references/` and rewrite the relative links. Do not leave links pointing at sibling skill directories that are absent from the destination repo.
3. Bundle the **executable provider modules** the model imports, not just their guides: copy `australia-soil/src/australia_soil.py` to `providers/australia-soil/src/` and `soilgrids-global/src/soilgrids_global.py` to `providers/soilgrids-global/src/` inside the skill. `_soil_module_path()` must check the sibling repo path first and then `here.parents[1] / "providers" / subdir / "src"`; otherwise the destination skill passes link checks but default soil fetching raises `ImportError` in a fresh checkout. Verify both provider modules resolve and import from the copied tree.
4. Do not create bare sibling directories under a skills directory such as `.agents/skills/` for supporting material: repo skill-discovery tests treat every directory there as a skill and require every such directory to have a registered `SKILL.md`. Put support files inside the skill's `references/` and `providers/` instead.
5. Register the skill in the destination repo's index files (for `agent-skills`: `AGENTS.md` and `README.md`) with the exact relative path to `SKILL.md`.
6. Run the destination repo's skill/link validator (`python tests/test_skills.py` in `agent-skills`, using an environment with PyYAML), and run the copied skill's `selftest` plus an explicit import check for both bundled provider modules. Fix any broken local links or missing provider modules before committing.
7. Keep the destination copy in sync with later skill edits by copying the skill directory again after changes; do not maintain two independently edited copies.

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
