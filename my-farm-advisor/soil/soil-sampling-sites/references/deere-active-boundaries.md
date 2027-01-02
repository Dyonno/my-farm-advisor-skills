# Refreshing model boundaries from John Deere Operations Centre

Use when the user asks to pull current active field boundaries from Operations Centre and apply them to the soil-sampling model.

## Workflow

1. Read the live active boundaries through the private Deere agent socket (`/var/lib/deere-sockets/boundaries.sock`, normally via the `deere-api-client` workspace). The socket service is credential-free for the workspace; do not ask for or type Deere credentials. `deere-agent fields` returns the active field list; `deere-agent boundaries` returns the active-boundary FeatureCollection with `field_id`, `field_name`, `name`, `area`, `modifiedTime`, `organization_id`.
2. Do **not** assume every active field in the organization belongs to the named farms. Join the active fields to the farm labels in the existing model boundary GPKG (or the user's farm mapping) on `field_id`, and inspect the unmatched fields spatially before including them. A single Deere organization can contain a separate property tens of km away; exclude those and record them in an `excluded_active_fields_*.csv` list. Preserve the existing `farm` labels and field names; all matched IDs are what the model should use.
3. Compare the refreshed boundaries with the previous model file before replacing it:
   - all existing field IDs should still be present and active;
   - check names, `area_ha`, and geometry overlap (intersection-over-union) rather than area alone;
   - even identical areas can mean changed vertices that alter 40 m block membership, masks and k-means labels.
4. Back up the old GPKG first (e.g. `boundaries_pre_deere_<run>.gpkg`). Build the refreshed file with fields `field`, `farm`, `field_id`, `export_date`, `area_ha`, plus `boundary_name`, `boundary_modified`, `boundary_id`; reproject to the model CRS (EPSG:7850 in the Burrandong workflow).
5. **Write a clean single-layer GPKG.** Existing `boundaries.gpkg` may contain multiple layers (for example an old `active_field_boundaries` plus a later `boundaries` layer). `gpd.read_file` reads the first layer by default, so simply writing another layer leaves the old layer in place and silently defeats the refresh. Remove/recreate the GPKG or write the same layer name, then verify `pyogrio.list_layers(path)` shows one layer and `gpd.read_file(path)` returns the refreshed rows. Use layer name `active_field_boundaries` for this model.
6. Rerun the full model, not `--reuse-features`: the boundary mask defines the interior and gates `elev_abs`/`slope_pct`/`yield_farm`, so cached features built on the old mask are stale even when the grid shape is unchanged. Keep the canonical model settings (for Greater Burrandong: K=6, `--weights '{"soil":0}'`, `--total-sites 58`, `--zone-allocation equal`, `--site-buffer-m 20`, `--prefer-yield-paddocks`, barest replace/mask fields, yield directory, seasonal window).
7. Verify the refreshed run before promoting it: 58 sites = 40 anchors + 18 equal zone sites, all 40 paddocks, all zone sites on yield-bearing paddocks if preferred, minimum boundary clearance = headland + site buffer, per-stratum zone-site counts, and grid shape. Compare zone ARI and site displacement against the prior run; boundary vertex changes can move strata even when field areas are unchanged. Update `zone_explanation` and the model boundary provenance/report, and keep the prior run in an `out_pre_*` backup.

## Pitfalls

- `gpd.read_file` on a multi-layer GeoPackage uses the first layer; always check `pyogrio.list_layers` after a boundary refresh.
- Never include all organization fields just because they are active: farm availability can differ spatially from the named farms. Join by `field_id`, inspect nearest-farm distance, and keep an excluded list for the user to confirm.
- Do not skip the full feature rebuild after a boundary geometry change; `--reuse-features` can silently drop terrain/yield coverage or retain old mask values.
- A refreshed boundary with the same total area is not necessarily the same geometry: report IoU and warn that zone labels/site locations may move.
