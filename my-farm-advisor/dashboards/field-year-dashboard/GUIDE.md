# Field-Year Dashboard Guide

## What the page is for

A field-year dashboard answers a timing question that separate tables answer
poorly: **did canopy change line up with the weather that was supposed to drive
it?** The shared date axis is the point. A reviewer can drop a vertical line
through green-up, a heat period, a wet spell, and the GDD curve without
mentally converting date formats.

The layout is fixed:

1. NDVI (canopy)
2. Precipitation (water supply)
3. Temperature and extremes (stress)
4. Cumulative GDD (heat accumulation)

The right sidebar carries numbered event captions and data checks so the panels
stay clean and the page still explains itself.

## How the daily table is built

`season.py` finds the frost-free window from daily minimum temperature:

- last spring day at or below the frost threshold before the July split
- first autumn day at or below the threshold on or after the split
- fallback to April 1-September 30 when either boundary is missing or the order
  is invalid

The shared axis spans the earlier of the season start and the first NDVI scene
to the later of the season end and the last NDVI scene. That keeps every scene
and the full season visible. Weather is merged onto that axis; NDVI is merged on
scene dates only.

`aligned_daily.csv` keeps two NDVI columns:

- `ndvi_observed` — present only on scene dates
- `ndvi_display` — linear interpolation, `NaN` outside the observed range

The dashed display line exists to guide the eye. Event detection, peak finding,
and every numeric callout read `ndvi_observed` (through the original scene
frame), never `ndvi_display`.

## Event selection

Events are typed, scored, and deduplicated by `event_id`, then a headline cap
(default 6) keeps the page readable. The priority order is deliberate:

1. largest observed NDVI green-up
2. observed NDVI peak
3. largest observed NDVI senescence drop
4. strongest heat period
5. strongest wet spell or heavy-rain day
6. first frost bookend, in-season freeze, or dry spell

A cross-panel page should name at least one event from each panel when the data
supports it. `events.csv` retains every event, including ones that did not fit
in the headline list, with `selected_for_headline` and `headline_index`.

### NDVI calls

- **Green-up**: the largest positive difference between consecutive observed
  scenes, above `--ndvi-min-change` (default 0.15).
- **Senescence**: the largest negative difference between consecutive observed
  scenes, below the negative threshold.
- **Peak**: the highest observed NDVI scene.

The caption states the gap in days. A 45-day green-up is not a daily rate; it is
a change observed across a 45-day sampling gap, and the page says so.

### Weather calls

- **Heat period**: at least `--heat-min-days` consecutive days with daily
  maximum at or above `--heat-c`.
- **Wet spell**: the strongest trailing `--wet-spell-days` window at or above
  `--wet-spell-mm`.
- **Heavy rain**: a single day at or above `--heavy-rain-mm`.
- **Dry spell**: at least `--dry-spell-days` consecutive days below
  `--dry-day-mm`.
- **Frost bookends**: the last spring frost and first fall frost, drawn as one
  numbered event because the pair frames the season.
- **Frost period / hard freeze**: consecutive in-season days below 0 °C or
  -5 °C, retained as separate events when present.

## Reading the panels

### 01 NDVI

Observed dots are the authoritative series. The dashed line is display-only.
Look for the spring floor, the green-up step, the summer plateau, and the fall
drop. The wildcard is scene cadence: a large change over a long gap is a weaker
inference than the same change over a short gap.

### 02 Precipitation

The left axis is daily total; bars show individual days. The right axis is the
trailing 7-day total, which is the better signal for a wet spell. Downward
triangles mark days at or above the heavy-rain threshold. A tall bar is not the
same as a wet spell; the orange line shows persistence.

### 03 Temperature

The band is daily minimum to maximum, the purple line is the daily mean, and the
reference lines are 0, 30, and 35 °C. Heat periods are shaded. Frost bookends
mark the season boundaries; the season shading begins after the spring frost
and ends at the fall frost.

### 04 Cumulative GDD

The curve resets at the season start. The slope is daily heat accumulation; a
flat stretch is a cool period, and a steep stretch is a warm one. Dots mark the
GDD total reached at the headline NDVI event dates, which makes the
canopy-versus-heat comparison explicit.

## Data checks

`checks.py` reports PASS/WARN/FAIL rows and the page shows the important ones:

- **Shared axis covers season** — the axis must contain the whole season.
- **Weather daily coverage** — present days, missing dates, duplicate dates,
  missing values, and negative precipitation.
- **NDVI scene count** — at least six scenes keeps a seasonal shape plausible.
- **NDVI month coverage** — every month in the season should have at least one
  scene.
- **NDVI cadence** — maximum gap and the number of gaps over the warning
  threshold (default 30 days).
- **NDVI valid pixels** — mean valid-pixel percentage per scene.
- **NDVI cloud cover** — maximum scene cloud cover.
- **CDL crop purity** — dominant crop share of the field's CDL pixels.
- **NDVI crop join** — whether the NDVI crop join agrees with CDL.

A WARN is not a failure. Sparse Sentinel sampling and a long winter gap are
normal; the page records them so a reader knows what the line is and is not.

## Worked example: ia-r3, 2021, soybeans

The committed example uses `ia-r3` in 2021 because it has a clean, high-purity
CDL label and a full seasonal NDVI arc:

- CDL: soybeans (code 5) on 98.62% of the field; the NDVI crop join agrees.
- Weather: 365 daily rows, all present on the 256-day axis.
- NDVI: 9 scenes from March 20 to November 30, full month coverage.
- Season: frost-free April 22-October 23 (185 days).
- GDD: 1,909 °C·day; precipitation: 482 mm over the season.

Headline calls on the page:

1. NDVI green-up +0.59 from June 5 to July 20 across a 45-day scene gap.
2. Peak NDVI 0.89 on August 22.
3. NDVI senescence -0.67 from September 1 to October 26 across a 55-day gap.
4. An 18-day heat period June 3-20, peaking at 38.5 °C, with 4 days at or above
   35 °C.
5. A 60.5 mm wet spell over 3 days ending August 29.
6. Frost bookends April 22 (-0.8 °C) and October 23 (-1.4 °C).

The cadence check warns because the maximum scene gap is 55 days. That is a
property of the archive, not a processing error; the page keeps the warning
visible rather than smoothing it away.

## Reusing the workflow

The modules are importable without the runtime CLI. A caller can:

- resolve inputs with `inputs.resolve_inputs(...)`
- choose or detect a season with `season.fixed_season(...)` or
  `season.detect_frost_free_season(...)`
- add metrics with `weather_metrics.add_daily_metrics(...)`
- detect events with `ndvi_metrics.detect_ndvi_events(...)` and
  `weather_metrics.detect_weather_events(...)`
- render with `plotting.plot_dashboard(...)`

Keep the shared-axis contract: `plot_dashboard` expects the aligned frame from
`season.build_shared_axis` plus the observed scene frame and the season window.
Do not feed interpolated NDVI into event detection.

## Extension points

- Add panels below the GDD panel rather than breaking the shared axis.
- Add new event types in `weather_metrics.py` or `ndvi_metrics.py` and give them
  a priority and score so the headline selector can rank them.
- Add a crop-specific GDD base/cap through the existing `DashboardParams`
  fields; record the values in the manifest.
- Add new checks to `checks.py` and to the sidebar's priority list if they
  materially change how the page should be read.
