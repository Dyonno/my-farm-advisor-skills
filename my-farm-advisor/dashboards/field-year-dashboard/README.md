# Field-Year Dashboard

One field-year, one page, one shared date axis. This subskill aligns Sentinel-2
NDVI scenes, daily NASA POWER weather, and USDA CDL crop composition into a
four-panel PNG that a grower, agronomist, or reviewer can read without opening
the source tables.

It is deliberately separate from `eda/field-eda/`. The EDA subskill compares
fields and growers with many tables and figures; this workflow takes **one
field-year** and makes the cross-panel timing legible.

## Layout

```text
dashboards/field-year-dashboard/
├── src/
│   ├── inputs.py                # resolve and load manifest-scoped NDVI, weather, CDL
│   ├── season.py                # frost-free season window and shared daily axis
│   ├── weather_metrics.py       # GDD, precipitation, heat/frost/dry/spell detection
│   ├── ndvi_metrics.py          # observed green-up, peak, senescence, cadence checks
│   ├── checks.py                # shared-axis, weather, NDVI, and crop-quality checks
│   ├── plotting.py              # four aligned panels plus the event/check sidebar
│   ├── field_year_dashboard.py  # orchestration, audit tables, manifest
│   └── __init__.py
├── examples/README.md           # smoke command and expected output tree
├── GUIDE.md                     # methods, event rules, and reading notes
└── AGENTS.md                    # local scope
```

The runtime entrypoint is
`data-pipeline/src/scripts/run_field_dashboard.py`.

## Panel contract

All four panels share the same daily axis and the same frost-free season shading.

| Panel | Content | Units | Why it is here |
| --- | --- | --- | --- |
| 01 NDVI | Observed Sentinel-2 field-mean NDVI, plus a dashed linear interpolation for display only | unitless | Shows canopy green-up, peak, and senescence |
| 02 Precipitation | Daily totals as bars and a 7-day accumulation line; heavy-rain markers | mm (daily) and mm (7-day) | Shows water supply and wet/dry spells |
| 03 Temperature | Daily mean, daily min-max band, and 0/30/35 °C reference lines; heat and frost annotations | °C | Shows heat stress and frost bookends |
| 04 Cumulative GDD | Season-reset cumulative growing degree days, with NDVI event dates marked | °C·day | Connects canopy change to heat accumulation |

A right sidebar numbers the headline events and repeats their captions, then
lists the data checks and a short reading guide. Panel markers and sidebar
numbers match.

## Inputs

The default run reads the canonical runtime tree:

- Sentinel manifest:
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/<grower>/farms/<farm>/fields/<field>/satellite/sentinel/manifest.json`
- NDVI rasters: the manifest's `ndvi_tif` paths for the selected year, falling
  back to the year folder's `sentinel_<YYYYMMDD>_ndvi.tif`
- Daily weather:
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/<grower>/farms/<farm>/fields/<field>/weather/daily_weather.csv`
- CDL composition:
  `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/<grower>/farms/<farm>/derived/tables/<farm>_<year>_cdl.csv`
- Optional NDVI/crop join:
  `.../fields/<field>/derived/tables/ndvi_year_crop_join.csv`

The CDL table is filtered to the field and year, and pixel shares are recomputed
from `pixel_count` rather than trusting a rounded percentage column. The
dominant crop must clear `--min-crop-purity` (default 50%); a disagreement with
the NDVI crop join is reported as a warning, not silently overwritten.

## Weather metrics

- **GDD**: `clip((T2M_MAX + T2M_MIN) / 2 - base, 0, cap - base)`, base 10 °C,
  cap 30 °C by default. The cumulative curve resets at the season start.
- **Precipitation**: `PRECTOTCORR` clipped at zero; daily totals (mm), a
  trailing 7-day sum, and a season cumulative total.
- **Heat**: consecutive days with `T2M_MAX >= 30 °C` (minimum 3 days); days at
  or above 35 °C are counted as extreme.
- **Frost and freeze**: `T2M_MIN <= 0 °C` for frost, `<= -5 °C` for a hard
  freeze. The season starts after the last spring frost and ends at the first
  fall frost, using July as the split month.
- **Wet and dry spells**: the strongest 3-day precipitation window at or above
  50 mm; dry spells of at least 14 days below 1 mm/day. Single days at or above
  25 mm are marked as heavy rain.
- **Season totals**: GDD, precipitation, heat days, frost days, dry days, mean
  temperature, and the maximum 7-day precipitation, all computed on the selected
  season window.

## Outputs

Default runtime artifacts:

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/dashboards/field-year-dashboard/<field>/<year>/
├── <field>_<year>_dashboard.png
├── aligned_daily.csv      # one row per axis day; observed and display NDVI are separate
├── events.csv             # every detected event, including non-headline events
├── data_checks.csv        # PASS/WARN/FAIL rows with the detail shown on the page
└── manifest.json          # inputs, scene hashes, thresholds, totals, limitations
```

The committed Assignment 3 example is
[`reports/assignment-3-field-dashboard/ia-r3_2021_dashboard.png`](../../../reports/assignment-3-field-dashboard/ia-r3_2021_dashboard.png).

## Rerun

From the repository root, with the runtime configured:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/runtime/root

# Show the resolved inputs and headline events without writing.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021 --dry-run

# Render the default runtime artifact.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021

# Write the committed example path directly.
"${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" \
  my-farm-advisor/data-pipeline/src/scripts/run_field_dashboard.py \
  --field ia-r3 --year 2021 \
  --output reports/assignment-3-field-dashboard/ia-r3_2021_dashboard.png
```

Thresholds, season mode, GDD base/cap, chart density, DPI, and the maximum PNG
size are all CLI flags; run `--help` for the full list.

## Known limitations

- Sentinel NDVI is a sparse scene series, not a daily measurement. The dashed
  line is interpolation for display only; every event and statistic uses
  observed scenes.
- Weather is a NASA POWER grid cell at the field centroid, not an on-field
  sensor. It does not capture tile drainage, irrigation, or field-scale
  microclimate.
- GDD is air-temperature based and not crop-specific. It is a heat-accumulation
  index, not a calibrated soybean or corn model.
- CDL is a annual classified crop layer. A high pixel share confirms the label,
  not management, variety, planting date, or yield.
- The field-level CDL tables in the demo runtime stop at 2023; later years need
  a refreshed CDL product before they can be compared.
- Event thresholds are intentionally conservative defaults. Different crops or
  regions should tune `--heat-c`, `--heavy-rain-mm`, and related flags and keep
  the chosen values with the output manifest.
