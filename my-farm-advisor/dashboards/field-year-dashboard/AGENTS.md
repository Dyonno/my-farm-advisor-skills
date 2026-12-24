# Local Instructions

## Purpose

`dashboards/field-year-dashboard/` owns the reusable one-field-year dashboard
workflow: Sentinel NDVI, daily NASA POWER weather, and CDL crop composition on
one shared daily axis.

## Safe edit scope

Stay inside `dashboards/field-year-dashboard/` except for the runtime entrypoint
`data-pipeline/src/scripts/run_field_dashboard.py`, the `dashboards/INDEX.md`
routing link, and the umbrella `INDEX.md`/`SKILL.md` routing entries. Do not
change the EDA subskill, sibling workflows, or root policy from a dashboard task
unless explicitly requested.

## Contract

- Read inputs from the configured runtime root; never hard-code a checkout or a
  `/tmp` data path.
- Keep one shared daily date axis across all four panels. Do not add a fifth
  panel with its own x-axis.
- Observed NDVI drives events and statistics. Interpolated NDVI is display-only
  and must stay labeled as such.
- Keep `src/field_year_dashboard.py` as orchestration. Put loading, metrics,
  checks, and plotting in the sibling modules so they stay reusable and testable.
- Preserve the panel order: 01 NDVI, 02 Precipitation, 03 Temperature, 04
  Cumulative GDD.
- Write runtime artifacts under
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/field-year-dashboard/<field>/<year>/`.
  Keep generated outputs out of Git except the one committed Assignment 3 PNG.
- Record thresholds, input hashes, season mode, and limitations in
  `manifest.json`. A chart without its assumptions is not reusable.

## Read nearby docs first

Read `README.md` and `GUIDE.md`. For routing context, read `../INDEX.md` and
`../../INDEX.md`.

## Local validation

Run the repository validator from the repo root:

```bash
./scripts/validate.sh
```

Then run the smoke command in `examples/README.md`, confirm the PNG is under
1 MB, and inspect the image for clipped titles, overlapping callouts, and blank
panels. Generated runtime outputs stay under the runtime root and out of Git.
