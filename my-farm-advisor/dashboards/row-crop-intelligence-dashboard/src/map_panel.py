"""Self-contained Esri-basemap field map panel for the Row Crop Intelligence dashboard.

The map is a lightweight SVG overlay on top of Esri World Imagery raster tiles.
It fills its card edge-to-edge, works without external JavaScript libraries,
and keeps the field boundaries, metric layers, legend, and tooltips usable even
if the basemap tiles are unavailable.
"""

from __future__ import annotations

import html
import json
import math
from typing import Any

import pandas as pd

ESRI_TILE_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
)
ESRI_ATTRIBUTION = (
    "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, "
    "and the GIS User Community"
)

PRIORITY_CATEGORIES: list[dict[str, Any]] = [
    {"key": "verify", "label": "Verify data", "color": "#7456b8"},
    {"key": "priority", "label": "Priority", "color": "#b23a2c"},
    {"key": "concern", "label": "Concern", "color": "#c7831f"},
    {"key": "positive", "label": "Positive", "color": "#2f7d52"},
    {"key": "monitor", "label": "Monitor", "color": "#aeb7aa"},
]

LAYER_SPECS: list[dict[str, Any]] = [
    {
        "label": "Investigation priority",
        "column": "investigation_priority",
        "colorbar": "Investigation priority",
        "kind": "category",
        "categories": PRIORITY_CATEGORIES,
        "fmt": "s",
    },
    {
        "label": "Crop-relative canopy",
        "column": "crop_peak_ndvi_dev",
        "colorbar": "NDVI vs crop median",
        "colorscale": [[0.0, "#b6533c"], [0.5, "#eef1e8"], [1.0, "#2f7d52"]],
        "zmin": None,
        "zmax": None,
        "symmetric": True,
        "fmt": ".2f",
    },
    {
        "label": "Available water capacity",
        "column": "total_aws_inches",
        "colorbar": "AWC (in)",
        "colorscale": [[0.0, "#f5ead4"], [0.5, "#7bb2cc"], [1.0, "#175b82"]],
        "zmin": None,
        "zmax": None,
        "fmt": ".1f",
    },
    {
        "label": "Organic matter",
        "column": "avg_om_pct",
        "colorbar": "Organic matter (%)",
        "colorscale": [[0.0, "#f1eadc"], [0.5, "#93b06f"], [1.0, "#315a2e"]],
        "zmin": None,
        "zmax": None,
        "fmt": ".1f",
    },
    {
        "label": "Within-field variability",
        "column": "within_field_iqr_ndvi",
        "colorbar": "Within-field IQR",
        "colorscale": [[0.0, "#eaf2ec"], [0.5, "#e0a24d"], [1.0, "#943d2f"]],
        "zmin": None,
        "zmax": None,
        "fmt": ".2f",
    },
    {
        "label": "Persistent low-canopy area",
        "column": "persistent_low_pct",
        "colorbar": "Persistent low area (%)",
        "colorscale": [[0.0, "#e8f1e7"], [0.5, "#d89b45"], [1.0, "#a23b2c"]],
        "zmin": 0.0,
        "zmax": 100.0,
        "fmt": ".0f",
    },
    {
        "label": "Soil Health Score",
        "column": "soil_health_score",
        "colorbar": "Score 0–100",
        "colorscale": [[0.0, "#e6efe8"], [0.5, "#78a890"], [1.0, "#0f5f55"]],
        "zmin": 0.0,
        "zmax": 100.0,
        "fmt": ".1f",
    },
    {
        "label": "Median slope",
        "column": "slope_percent_p50",
        "colorbar": "Median slope (%)",
        "colorscale": [[0.0, "#e9f0e8"], [0.5, "#d7b66e"], [1.0, "#8f5a35"]],
        "zmin": None,
        "zmax": None,
        "fmt": ".2f",
    },
]

def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _safe_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _walk_coordinates(coords: Any, lons: list[float], lats: list[float]) -> None:
    if not isinstance(coords, (list, tuple)) or not coords:
        return
    if isinstance(coords[0], (int, float)):
        if len(coords) >= 2:
            lons.append(float(coords[0]))
            lats.append(float(coords[1]))
        return
    for item in coords:
        _walk_coordinates(item, lons, lats)


def _bounds_from_geometries(geometries: list[dict[str, Any]]) -> list[float]:
    lons: list[float] = []
    lats: list[float] = []
    for geometry in geometries:
        _walk_coordinates(geometry.get("coordinates", []), lons, lats)
    if not lons or not lats:
        return [-94.5, 42.9, -93.9, 43.5]
    west, east = min(lons), max(lons)
    south, north = min(lats), max(lats)
    if east - west < 1e-4:
        west -= 0.005
        east += 0.005
    if north - south < 1e-4:
        south -= 0.005
        north += 0.005
    return [west, south, east, north]


def _format_value(value: Any, fmt: str) -> str:
    number = _safe_number(value)
    if number is None:
        return "—"
    text = format(number, fmt)
    if fmt.endswith("0f"):
        try:
            return f"{int(round(float(text))):,}"
        except (TypeError, ValueError):
            return text
    return text


def build_payload(
    fields: pd.DataFrame,
    boundaries: dict[str, Any],
    year: int,
) -> dict[str, Any]:
    """Build the JSON data consumed by the browser map script."""
    geometry_by_id: dict[str, dict[str, Any]] = {}
    for feature in boundaries.get("features", []):
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict):
            continue
        feature_id = str(props.get("field_id", ""))
        farm_slug = str(props.get("farm_slug", "") or "")
        if feature_id:
            geometry_by_id[feature_id] = geometry
            if farm_slug:
                geometry_by_id[f"{farm_slug}:{feature_id}"] = geometry

    payload_fields: list[dict[str, Any]] = []
    for _, row in fields.iterrows():
        slug = str(row.get("field_slug", "") or row.get("boundary_id", ""))
        boundary_id = str(
            row.get("boundary_id", "") or row.get("field_id", "") or slug
        )
        farm_slug = str(row.get("farm_slug", "") or "")
        candidates = []
        if farm_slug:
            candidates.append(f"{farm_slug}:{boundary_id}")
        candidates.extend([boundary_id, slug])
        geometry = next(
            (geometry_by_id[key] for key in candidates if key in geometry_by_id),
            None,
        )
        if geometry is None:
            continue
        confidence = str(row.get("observation_confidence", "n/a") or "n/a")
        confidence_score = _safe_number(row.get("observation_confidence_score"))
        if confidence_score is None:
            confidence_score = {"High": 90.0, "Medium": 65.0, "Low": 35.0}.get(confidence, 50.0)
        priority = str(row.get("action_priority", "Maintain") or "Maintain")
        priority_score = {"High": 85.0, "Medium": 55.0, "Maintain": 20.0}.get(priority, 30.0)
        if str(row.get("potential_production_constraints", "") or "").strip():
            priority_score += 8.0
        if bool(row.get("data_verification_flag", False)):
            priority_score += 4.0
        priority_score = min(100.0, priority_score)
        priority_key = str(row.get("investigation_priority", "monitor") or "monitor")
        payload_fields.append(
            {
                "id": boundary_id,
                "slug": slug,
                "farm_slug": farm_slug,
                "crop": str(row.get("crop_name", "Unknown") or "Unknown"),
                "area_acres": _safe_number(row.get("area_acres")),
                "crop_purity_pct": _safe_number(row.get("crop_purity_pct")),
                "peak_ndvi": _safe_number(row.get("peak_ndvi")),
                "crop_peak_ndvi_dev": _safe_number(row.get("crop_peak_ndvi_dev")),
                "crop_peak_rank": _safe_number(row.get("crop_peak_rank")),
                "crop_performance_label": str(row.get("crop_performance_label", "") or ""),
                "soil_health_score": _safe_number(row.get("soil_health_score")),
                "season_precip_mm": _safe_number(row.get("season_precip_mm")),
                "total_aws_inches": _safe_number(row.get("total_aws_inches")),
                "avg_om_pct": _safe_number(row.get("avg_om_pct")),
                "within_field_iqr_ndvi": _safe_number(row.get("within_field_iqr_ndvi")),
                "persistent_low_pct": _safe_number(row.get("persistent_low_pct")),
                "stress_induced_low_pct": _safe_number(row.get("stress_induced_low_pct")),
                "slope_percent_p50": _safe_number(row.get("slope_percent_p50")),
                "observation_confidence": confidence,
                "observation_confidence_score": confidence_score,
                "post_peak_decline_per_30d": _safe_number(row.get("post_peak_decline_per_30d")),
                "canopy_persistence_days": _safe_number(row.get("canopy_persistence_days")),
                "largest_score_limitation": str(row.get("largest_score_limitation", "") or ""),
                "action_priority": priority,
                "investigation_priority_score": priority_score,
                "investigation_priority": priority_key,
                "investigation_priority_label": str(
                    row.get("investigation_priority_label", "Monitor") or "Monitor"
                ),
                "priority_signal": str(row.get("priority_signal", "") or ""),
                "priority_action_short": str(row.get("priority_action_short", "") or ""),
                "geometry": geometry,
            }
        )

    layers: list[dict[str, Any]] = []
    for spec in LAYER_SPECS:
        if spec.get("kind") == "category":
            layers.append(
                {
                    "label": spec["label"],
                    "colorbar": spec["colorbar"],
                    "column": spec["column"],
                    "kind": "category",
                    "categories": spec.get("categories", []),
                    "min": 0,
                    "max": 1,
                    "fmt": "s",
                }
            )
            continue
        column = spec["column"]
        valid_values = [
            float(field[column])
            for field in payload_fields
            if field.get(column) is not None
        ]
        zmin = spec["zmin"]
        zmax = spec["zmax"]
        if spec.get("symmetric"):
            max_abs = max((abs(value) for value in valid_values), default=0.05)
            max_abs = max(max_abs, 0.05)
            zmin = -max_abs
            zmax = max_abs
        if zmin is None:
            zmin = min(valid_values) if valid_values else 0.0
        if zmax is None:
            zmax = max(valid_values) if valid_values else 1.0
        if zmin == zmax:
            zmax = zmin + 1.0
        layers.append(
            {
                "label": spec["label"],
                "colorbar": spec["colorbar"],
                "column": column,
                "colorscale": spec["colorscale"],
                "min": float(zmin),
                "max": float(zmax),
                "fmt": spec["fmt"],
            }
        )

    bounds = _bounds_from_geometries(
        [field["geometry"] for field in payload_fields]
    )
    return {
        "year": int(year),
        "layers": layers,
        "fields": payload_fields,
        "bounds": bounds,
        "basemap": {
            "name": "Esri World Imagery",
            "tiles": ESRI_TILE_URL,
            "attribution": ESRI_ATTRIBUTION,
            "minZoom": 3,
            "maxZoom": 19,
        },
    }


def _legend_body_html(layer: dict[str, Any]) -> str:
    if layer.get("kind") == "category":
        items = "".join(
            f'<span class="rc-map__legend-cat"><i style="background:{_escape(item["color"])}"></i>'
            f'{_escape(item["label"])}</span>'
            for item in layer.get("categories", [])
        )
        return f'<div class="rc-map__legend-cats">{items}</div>'
    stops = layer["colorscale"]
    gradient = ", ".join(
        f"{stop[1]} {round(float(stop[0]) * 100)}%" for stop in stops
    )
    ticks = [
        layer["max"],
        (layer["min"] + layer["max"]) / 2.0,
        layer["min"],
    ]
    values_html = "".join(
        f'<span class="rc-map__legend-tick">{_escape(_format_value(value, layer["fmt"]))}</span>'
        for value in ticks
    )
    return (
        '<div class="rc-map__legend-scale">'
        f'<span class="rc-map__legend-bar" style="background: linear-gradient(to top, {gradient});"></span>'
        f'<span class="rc-map__legend-values">{values_html}</span>'
        "</div>"
    )


def build_map_panel(
    fields: pd.DataFrame,
    boundaries: dict[str, Any],
    year: int,
) -> str:
    """Return the full map markup, embedded data, and inline browser script."""
    payload = build_payload(fields, boundaries, year)
    payload_json = json.dumps(
        payload, separators=(",", ":"), allow_nan=False
    ).replace("</", "<\\/")

    buttons = []
    for index, layer in enumerate(payload["layers"]):
        active = index == 0
        buttons.append(
            f'<button type="button" class="rc-map__layer-button'
            f'{" is-active" if active else ""}" data-layer="{index}" '
            f'aria-pressed="{"true" if active else "false"}">'
            f'{_escape(layer["label"])}</button>'
        )
    legend_title = _escape(payload["layers"][0]["colorbar"])
    legend_body = _legend_body_html(payload["layers"][0])
    legend_class = "rc-map__legend rc-map__legend--categories" if payload["layers"][0].get("kind") == "category" else "rc-map__legend"

    return f"""<div class="rc-map" id="field-map" data-rc-map>
  <div class="rc-map__viewport" data-rc-viewport tabindex="0" role="application" aria-label="Interactive {int(year)} field-boundary map on an Esri World Imagery basemap">
    <div class="rc-map__tiles" data-rc-tiles aria-hidden="true"></div>
    <svg class="rc-map__fields" data-rc-fields xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Field boundary metric overlay"></svg>
    <div class="rc-map__layers" data-rc-layers role="group" aria-label="Metric layer">{"".join(buttons)}</div>
    <div class="rc-map__zoom" data-rc-zoom role="group" aria-label="Map zoom controls">
      <button type="button" data-zoom="in" aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" data-zoom="out" aria-label="Zoom out" title="Zoom out">−</button>
      <button type="button" data-zoom="reset" aria-label="Reset to field extent" title="Fit fields">⌂</button>
    </div>
    <div class="{legend_class}" data-rc-legend>
      <div class="rc-map__legend-title" data-rc-legend-title>{legend_title}</div>
      <div data-rc-legend-body>{legend_body}</div>
    </div>
    <div class="rc-map__attribution" data-rc-attribution>{_escape(payload["basemap"]["attribution"])}</div>
    <div class="rc-map__tooltip" data-rc-tooltip hidden></div>
  </div>
  <script type="application/json" id="field-map-data" data-rc-map-data>{payload_json}</script>
  <script>{MAP_JS}</script>
</div>"""


MAP_CSS = """
.chart-card--map { padding: 0; overflow: hidden; }
.chart-card--map .chart-card__head { padding: 16px 20px 10px; }
.chart-card--map .chart-card__body { position: relative; }
.rc-map { position: relative; width: 100%; height: 600px; background: #d7ddcf; overflow: hidden; }
.rc-map__viewport {
  position: absolute; inset: 0; overflow: hidden; cursor: grab;
  touch-action: none; user-select: none; -webkit-user-select: none;
  background: linear-gradient(135deg, #dbe2d2 0%, #c9d3c0 100%);
  outline: none;
}
.rc-map__viewport:focus-visible { box-shadow: inset 0 0 0 3px rgba(36, 92, 63, 0.55); }
.rc-map__viewport.is-dragging { cursor: grabbing; }
.rc-map__tiles { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
.rc-map__tile {
  position: absolute; top: 0; left: 0; max-width: none; opacity: 0;
  transition: opacity 0.25s ease; pointer-events: none; user-select: none;
}
.rc-map__tile.is-loaded { opacity: 1; }
.rc-map__fields { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; }
.rc-map__fields .rc-field { pointer-events: visiblePainted; cursor: pointer; transition: fill 0.18s ease; }
.rc-map__fields .rc-field:hover { filter: drop-shadow(0 0 5px rgba(255, 255, 255, 0.9)) brightness(1.08); }
.rc-map__fields .rc-map__field-label { font-size: 10px; font-weight: 700; fill: #1f2a24; paint-order: stroke; stroke: rgba(255, 255, 255, 0.92); stroke-width: 2.6px; stroke-linejoin: round; pointer-events: auto; cursor: pointer; user-select: none; }
.rc-map__layers {
  position: absolute; top: 12px; left: 12px; z-index: 3;
  display: flex; flex-wrap: wrap; gap: 6px; max-width: calc(100% - 130px);
  padding: 6px; border-radius: 10px; background: rgba(255, 255, 255, 0.9);
  border: 1px solid rgba(214, 223, 216, 0.95);
  box-shadow: 0 4px 14px rgba(23, 61, 43, 0.14); backdrop-filter: blur(4px);
}
.rc-map__layer-button {
  appearance: none; border: 1px solid #d6dfd8; background: rgba(255, 255, 255, 0.94);
  color: var(--ink); font: inherit; font-size: 11px; line-height: 1.2;
  padding: 7px 10px; border-radius: 7px; cursor: pointer; white-space: nowrap;
  transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.rc-map__layer-button:hover { border-color: #9eb4a3; background: #f3f8f2; }
.rc-map__layer-button.is-active { background: var(--green-700); border-color: var(--green-700); color: #fff; font-weight: 700; }
.rc-map__layer-button:focus-visible { outline: 2px solid var(--green-500); outline-offset: 2px; }
.rc-map__zoom {
  position: absolute; bottom: 14px; left: 14px; z-index: 3; display: flex; gap: 5px;
  padding: 5px; border-radius: 10px; background: rgba(255, 255, 255, 0.9);
  border: 1px solid rgba(214, 223, 216, 0.95); box-shadow: 0 4px 14px rgba(23, 61, 43, 0.14);
  backdrop-filter: blur(4px);
}
.rc-map__zoom button {
  appearance: none; width: 30px; height: 30px; border-radius: 7px; border: 1px solid #d6dfd8;
  background: #fff; color: var(--ink); font: inherit; font-size: 16px; font-weight: 700;
  line-height: 1; cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
}
.rc-map__zoom button:hover { background: #f3f8f2; border-color: #9eb4a3; }
.rc-map__zoom button:focus-visible { outline: 2px solid var(--green-500); outline-offset: 2px; }
.rc-map__legend {
  position: absolute; top: 62px; right: 12px; z-index: 3; width: 92px;
  padding: 8px 9px 9px; border-radius: 10px; background: rgba(255, 255, 255, 0.92);
  border: 1px solid rgba(214, 223, 216, 0.95); box-shadow: 0 4px 14px rgba(23, 61, 43, 0.14);
  backdrop-filter: blur(4px);
}
.rc-map__legend--categories { width: 132px; }
.rc-map__legend-title { font-size: 10px; font-weight: 800; color: var(--green-900); margin-bottom: 6px; line-height: 1.25; }
.rc-map__legend-scale { display: flex; align-items: stretch; gap: 7px; }
.rc-map__legend-bar { display: block; width: 12px; height: 132px; border-radius: 3px; border: 1px solid rgba(31, 42, 36, 0.15); flex: 0 0 auto; }
.rc-map__legend-values { display: flex; flex-direction: column; justify-content: space-between; font-size: 10px; color: var(--muted); font-variant-numeric: tabular-nums; line-height: 1; padding: 1px 0; }
.rc-map__legend-cats { display: grid; gap: 5px; }
.rc-map__legend-cat { display: flex; align-items: center; gap: 6px; font-size: 10px; color: var(--ink); line-height: 1.15; }
.rc-map__legend-cat i { width: 10px; height: 10px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
.rc-map__attribution {
  position: absolute; right: 8px; bottom: 7px; z-index: 3; max-width: 55%;
  padding: 3px 6px; border-radius: 4px; background: rgba(18, 30, 23, 0.62);
  color: rgba(255, 255, 255, 0.92); font-size: 9.5px; line-height: 1.3; text-align: right;
}
.rc-map__tooltip {
  position: absolute; z-index: 5; pointer-events: none; max-width: 250px;
  padding: 8px 10px; border-radius: 8px; background: rgba(23, 38, 29, 0.94);
  color: #fff; font-size: 11.5px; line-height: 1.45;
  box-shadow: 0 8px 22px rgba(10, 22, 14, 0.28);
}
.rc-map__tooltip[hidden] { display: none; }
@media (max-width: 760px) {
  .rc-map { height: 460px; }
  .rc-map__layers { max-width: calc(100% - 24px); right: 12px; }
  .rc-map__legend { top: 104px; width: 86px; padding: 7px 8px; }
  .rc-map__legend-bar { height: 110px; }
  .rc-map__attribution { max-width: 70%; font-size: 8.5px; }
}
"""


MAP_JS = r"""
(function () {
  var root = document.getElementById('field-map');
  if (!root || root.dataset.rcMapReady === '1') { return; }
  root.dataset.rcMapReady = '1';

  var dataEl = root.querySelector('[data-rc-map-data]');
  if (!dataEl) { return; }
  var payload;
  try { payload = JSON.parse(dataEl.textContent); } catch (err) { return; }
  if (!payload || !payload.layers || !payload.layers.length || !payload.fields || !payload.fields.length) { return; }

  var viewport = root.querySelector('[data-rc-viewport]');
  var tilesEl = root.querySelector('[data-rc-tiles]');
  var svg = root.querySelector('[data-rc-fields]');
  var layersEl = root.querySelector('[data-rc-layers]');
  var legendTitle = root.querySelector('[data-rc-legend-title]');
  var legendEl = root.querySelector('[data-rc-legend]');
  var legendBody = root.querySelector('[data-rc-legend-body]');
  var attribution = root.querySelector('[data-rc-attribution]');
  var tooltip = root.querySelector('[data-rc-tooltip]');
  if (!viewport || !tilesEl || !svg || !layersEl || !tooltip) { return; }

  var TILE_SIZE = 256;
  var SVG_NS = 'http://www.w3.org/2000/svg';
  var bounds = payload.bounds || [-94.5, 42.9, -93.9, 43.5];
  var minZoom = payload.basemap && typeof payload.basemap.minZoom === 'number' ? payload.basemap.minZoom : 3;
  var maxZoom = payload.basemap && typeof payload.basemap.maxZoom === 'number' ? payload.basemap.maxZoom : 19;
  var state = { cx: 0, cy: 0, zoom: 13, active: 0, userMoved: false };
  var width = 0;
  var height = 0;
  var drag = null;
  var rafId = 0;

  if (attribution && payload.basemap && payload.basemap.attribution) {
    attribution.textContent = payload.basemap.attribution;
  }

  function project(lon, lat) {
    var clamped = Math.max(-85.0511, Math.min(85.0511, Number(lat) || 0));
    var sin = Math.sin(clamped * Math.PI / 180);
    return [
      (Number(lon) + 180) / 360 * TILE_SIZE,
      (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * TILE_SIZE
    ];
  }

  function parseColor(hex) {
    var value = String(hex || '#999999').replace('#', '');
    if (value.length === 3) {
      value = value.split('').map(function (ch) { return ch + ch; }).join('');
    }
    var number = parseInt(value, 16);
    if (!isFinite(number)) { return [153, 153, 153]; }
    return [(number >> 16) & 255, (number >> 8) & 255, number & 255];
  }

  function categoryColor(value, layer) {
    var key = String(value || 'monitor');
    var categories = layer.categories || [];
    for (var i = 0; i < categories.length; i += 1) {
      if (String(categories[i].key) === key) { return categories[i].color; }
    }
    return '#aeb7aa';
  }

  function colorFor(value, layer) {
    if (layer && layer.kind === 'category') { return categoryColor(value, layer); }
    if (value === null || value === undefined || !isFinite(Number(value))) { return '#aeb7aa'; }
    var stops = layer.colorscale || [[0, '#eef2ea'], [1, '#1f5f2e']];
    var t = layer.max === layer.min ? 0.5 : (Number(value) - layer.min) / (layer.max - layer.min);
    t = Math.max(0, Math.min(1, t));
    var a = stops[0];
    var b = stops[stops.length - 1];
    for (var i = 0; i < stops.length - 1; i += 1) {
      if (t >= stops[i][0] && t <= stops[i + 1][0]) {
        a = stops[i];
        b = stops[i + 1];
        break;
      }
    }
    var span = (b[0] - a[0]) || 1;
    var f = (t - a[0]) / span;
    var ca = parseColor(a[1]);
    var cb = parseColor(b[1]);
    var r = Math.round(ca[0] + (cb[0] - ca[0]) * f);
    var g = Math.round(ca[1] + (cb[1] - ca[1]) * f);
    var bl = Math.round(ca[2] + (cb[2] - ca[2]) * f);
    return 'rgb(' + r + ', ' + g + ', ' + bl + ')';
  }

  function formatValue(value, fmt) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '—'; }
    var spec = fmt || '.1f';
    var digits = parseInt(spec.split('.')[1] || '0', 10);
    if (isNaN(digits)) { digits = 0; }
    var number = Number(value);
    var fixed = number.toFixed(digits);
    if (digits === 0) { return Math.round(Number(fixed)).toLocaleString('en-US'); }
    return Number(fixed).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fitBounds() {
    if (!width || !height) { return; }
    var topLeft = project(bounds[0], bounds[3]);
    var bottomRight = project(bounds[2], bounds[1]);
    var pad = Math.max(34, Math.min(72, width * 0.065));
    var availW = Math.max(width - pad * 2, 80);
    var availH = Math.max(height - pad * 2, 80);
    var worldW = Math.max(bottomRight[0] - topLeft[0], 1e-6);
    var worldH = Math.max(bottomRight[1] - topLeft[1], 1e-6);
    var zoom = Math.min(Math.log2(availW / worldW), Math.log2(availH / worldH));
    state.zoom = Math.max(minZoom, Math.min(maxZoom, zoom));
    state.cx = (topLeft[0] + bottomRight[0]) / 2;
    state.cy = (topLeft[1] + bottomRight[1]) / 2;
  }

  function screenPoint(lon, lat, scale) {
    var world = project(lon, lat);
    return [
      (world[0] - state.cx) * scale + width / 2,
      (world[1] - state.cy) * scale + height / 2
    ];
  }

  function ringPath(ring, scale) {
    var parts = [];
    for (var i = 0; i < ring.length; i += 1) {
      var coord = ring[i];
      if (!coord || coord.length < 2) { continue; }
      var pt = screenPoint(coord[0], coord[1], scale);
      parts.push((i === 0 ? 'M' : 'L') + pt[0].toFixed(2) + ',' + pt[1].toFixed(2));
    }
    return parts.length ? parts.join(' ') + ' Z' : '';
  }

  function geometryPath(geometry, scale) {
    if (!geometry || !geometry.coordinates) { return ''; }
    if (geometry.type === 'Polygon') {
      return geometry.coordinates.map(function (ring) { return ringPath(ring, scale); }).join(' ');
    }
    if (geometry.type === 'MultiPolygon') {
      return geometry.coordinates.map(function (polygon) {
        return polygon.map(function (ring) { return ringPath(ring, scale); }).join(' ');
      }).join(' ');
    }
    return '';
  }

  function geometryCentroid(geometry) {
    if (!geometry || !geometry.coordinates) { return null; }
    var lons = [], lats = [];
    function walk(coords) {
      if (!Array.isArray(coords)) { return; }
      if (coords.length >= 2 && typeof coords[0] === 'number' && typeof coords[1] === 'number') {
        lons.push(Number(coords[0])); lats.push(Number(coords[1])); return;
      }
      coords.forEach(walk);
    }
    walk(geometry.coordinates);
    if (!lons.length) { return null; }
    return [lons.reduce(function (a, b) { return a + b; }, 0) / lons.length,
      lats.reduce(function (a, b) { return a + b; }, 0) / lats.length];
  }

  function formatSigned(value, digits) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '—'; }
    var number = Number(value);
    return (number >= 0 ? '+' : '−') + Math.abs(number).toFixed(digits === undefined ? 2 : digits);
  }

  function selectPath(slug) {
    state.selected = slug || '';
    pathRecords.forEach(function (record) {
      var selected = String(record.field.slug) === String(state.selected);
      record.path.setAttribute('stroke', selected ? '#ffe08a' : '#ffffff');
      record.path.setAttribute('stroke-width', selected ? '4.2' : '1.8');
      if (selected) { record.path.parentNode.appendChild(record.path); }
      if (record.label) {
        record.label.setAttribute('fill', selected ? '#173d2b' : '#1f2a24');
        record.label.setAttribute('font-weight', selected ? '800' : '700');
      }
    });
    if (labelGroup && labelGroup.parentNode === svg) { svg.appendChild(labelGroup); }
  }

  function applyCropFilter(crop) {
    state.crop = crop || 'All crops';
    pathRecords.forEach(function (record) {
      var visible = state.crop === 'All crops' || String(record.field.crop) === String(state.crop);
      record.path.style.display = visible ? '' : 'none';
      record.path.style.pointerEvents = visible ? 'visiblePainted' : 'none';
      if (record.label) {
        record.label.style.display = visible ? '' : 'none';
        record.label.style.pointerEvents = visible ? 'auto' : 'none';
      }
    });
  }

  var pathRecords = [];
  var labelGroup = document.createElementNS(SVG_NS, 'g');
  labelGroup.setAttribute('class', 'rc-map__labels');
  payload.fields.forEach(function (field) {
    var path = document.createElementNS(SVG_NS, 'path');
    path.setAttribute('class', 'rc-field');
    path.setAttribute('fill-rule', 'evenodd');
    path.setAttribute('vector-effect', 'non-scaling-stroke');
    path.setAttribute('stroke', '#ffffff');
    path.setAttribute('stroke-width', '1.8');
    path.setAttribute('stroke-linejoin', 'round');
    path.setAttribute('data-field-id', field.id);
    path.setAttribute('data-field-slug', field.slug);
    path.addEventListener('pointerenter', function (event) { showTooltip(event, field); });
    path.addEventListener('pointermove', function (event) {
      if (!drag) { positionTooltip(event); }
    });
    path.addEventListener('pointerleave', hideTooltip);
    path.addEventListener('click', function (event) {
      if (drag) { return; }
      event.stopPropagation();
      selectPath(field.slug);
      window.dispatchEvent(new CustomEvent('rc-field-select', {
        detail: { slug: field.slug, source: 'map' }
      }));
    });
    svg.appendChild(path);
    var centroid = geometryCentroid(field.geometry);
    var label = null;
    if (centroid) {
      label = document.createElementNS(SVG_NS, 'text');
      label.setAttribute('class', 'rc-map__field-label');
      label.setAttribute('data-field-label', field.slug);
      label.setAttribute('x', '0');
      label.setAttribute('y', '0');
      label.textContent = field.slug;
      label.addEventListener('click', function (event) {
        event.stopPropagation();
        selectPath(field.slug);
        window.dispatchEvent(new CustomEvent('rc-field-select', {
          detail: { slug: field.slug, source: 'map' }
        }));
      });
      labelGroup.appendChild(label);
    }
    pathRecords.push({ field: field, path: path, label: label, centroid: centroid });
  });
  svg.appendChild(labelGroup);

  window.addEventListener('rc-field-select', function (event) {
    var slug = event && event.detail ? event.detail.slug : '';
    if (slug) { selectPath(slug); }
  });
  window.addEventListener('rc-crop-change', function (event) {
    applyCropFilter(event && event.detail ? event.detail.crop : 'All crops');
  });

  function showTooltip(event, field) {
    if (drag) { return; }
    var confidence = field.observation_confidence || 'n/a';
    var persistent = (field.persistent_low_pct === null || field.persistent_low_pct === undefined)
      ? 'n/a' : formatValue(field.persistent_low_pct, '.0f') + '%';
    tooltip.innerHTML =
      '<strong>' + escapeHtml(field.slug) + '</strong> · ' + escapeHtml(field.crop) + '<br>' +
      'Investigation: ' + escapeHtml(field.investigation_priority_label || 'Monitor') +
      (field.priority_signal ? ' — ' + escapeHtml(field.priority_signal) : '') + '<br>' +
      formatValue(field.area_acres, '.0f') + ' acres · ' +
      formatValue(field.peak_ndvi, '.2f') + ' peak NDVI (' +
      formatSigned(field.crop_peak_ndvi_dev, 2) + ' vs crop median)<br>' +
      'Observation confidence: ' + escapeHtml(confidence) +
      ' · Soil Health Score ' + formatValue(field.soil_health_score, '.1f') + '/100' +
      (field.priority_action_short ? '<br><em>' + escapeHtml(field.priority_action_short) + '</em>' : '');
    positionTooltip(event);
  }

  function positionTooltip(event) {
    if (!tooltip.innerHTML) { return; }
    tooltip.hidden = false;
    var rect = viewport.getBoundingClientRect();
    var localX = event.clientX - rect.left;
    var localY = event.clientY - rect.top;
    var tw = tooltip.offsetWidth;
    var th = tooltip.offsetHeight;
    var x = localX + 14;
    var y = localY + 14;
    if (x + tw > width - 8) { x = localX - tw - 14; }
    if (y + th > height - 8) { y = localY - th - 14; }
    tooltip.style.left = Math.max(8, x) + 'px';
    tooltip.style.top = Math.max(8, y) + 'px';
  }

  function hideTooltip() {
    tooltip.hidden = true;
  }

  var tileCache = new Map();

  function renderTiles(scale) {
    if (!payload.basemap || !payload.basemap.tiles) { return; }
    var tileZoom = Math.max(minZoom, Math.min(maxZoom, Math.round(state.zoom)));
    var tileWorld = TILE_SIZE / Math.pow(2, tileZoom);
    var screenSize = tileWorld * scale;
    var halfW = width / 2 / scale;
    var halfH = height / 2 / scale;
    var minTileX = Math.floor((state.cx - halfW) / tileWorld);
    var maxTileX = Math.floor((state.cx + halfW) / tileWorld);
    var minTileY = Math.floor((state.cy - halfH) / tileWorld);
    var maxTileY = Math.floor((state.cy + halfH) / tileWorld);
    var limit = Math.pow(2, tileZoom);
    var needed = new Set();
    for (var ty = minTileY; ty <= maxTileY; ty += 1) {
      if (ty < 0 || ty >= limit) { continue; }
      for (var tx = minTileX; tx <= maxTileX; tx += 1) {
        var wrappedX = ((tx % limit) + limit) % limit;
        var key = tileZoom + '/' + wrappedX + '/' + ty;
        needed.add(key);
        var img = tileCache.get(key);
        if (!img) {
          img = document.createElement('img');
          img.className = 'rc-map__tile';
          img.alt = '';
          img.draggable = false;
          img.decoding = 'async';
          img.src = String(payload.basemap.tiles)
            .replace('{z}', String(tileZoom))
            .replace('{y}', String(ty))
            .replace('{x}', String(wrappedX));
          img.addEventListener('load', function () { this.classList.add('is-loaded'); });
          tilesEl.appendChild(img);
          tileCache.set(key, img);
        }
        var left = (tx * tileWorld - state.cx) * scale + width / 2;
        var top = (ty * tileWorld - state.cy) * scale + height / 2;
        img.style.left = left.toFixed(1) + 'px';
        img.style.top = top.toFixed(1) + 'px';
        img.style.width = (screenSize + 0.8).toFixed(1) + 'px';
        img.style.height = (screenSize + 0.8).toFixed(1) + 'px';
        img.style.display = '';
      }
    }
    tileCache.forEach(function (img, key) {
      if (!needed.has(key)) {
        img.style.display = 'none';
        if (tileCache.size > 96) {
          tilesEl.removeChild(img);
          tileCache.delete(key);
        }
      }
    });
  }

  function updateLegend(layer) {
    if (legendTitle) { legendTitle.textContent = layer.colorbar; }
    if (legendEl) {
      legendEl.classList.toggle('rc-map__legend--categories', layer.kind === 'category');
    }
    if (!legendBody) { return; }
    if (layer.kind === 'category') {
      var categories = layer.categories || [];
      legendBody.innerHTML = '<div class="rc-map__legend-cats">' + categories.map(function (item) {
        return '<span class="rc-map__legend-cat"><i style="background:' + escapeHtml(item.color) + '"></i>' +
          escapeHtml(item.label) + '</span>';
      }).join('') + '</div>';
      return;
    }
    var stops = layer.colorscale || [];
    var css = 'linear-gradient(to top, ' + stops.map(function (stop) {
      return stop[1] + ' ' + Math.round(Number(stop[0]) * 100) + '%';
    }).join(', ') + ')';
    var ticks = [layer.max, (layer.min + layer.max) / 2, layer.min];
    legendBody.innerHTML = '<div class="rc-map__legend-scale">' +
      '<span class="rc-map__legend-bar" style="background:' + css + ';"></span>' +
      '<span class="rc-map__legend-values">' + ticks.map(function (value) {
        return '<span class="rc-map__legend-tick">' + escapeHtml(formatValue(value, layer.fmt)) + '</span>';
      }).join('') + '</span></div>';
  }

  function draw() {
    rafId = 0;
    if (!width || !height) { return; }
    var scale = Math.pow(2, state.zoom);
    renderTiles(scale);
    var layer = payload.layers[state.active] || payload.layers[0];
    pathRecords.forEach(function (record) {
      record.path.setAttribute('d', geometryPath(record.field.geometry, scale));
      record.path.setAttribute('fill', colorFor(record.field[layer.column], layer));
      if (record.label && record.centroid) {
        var point = screenPoint(record.centroid[0], record.centroid[1], scale);
        record.label.setAttribute('x', point[0].toFixed(1));
        record.label.setAttribute('y', (point[1] - 4).toFixed(1));
        record.label.setAttribute('text-anchor', 'middle');
      }
    });
    updateLegend(layer);
  }

  function scheduleDraw() {
    if (rafId) { return; }
    rafId = window.requestAnimationFrame(draw);
  }

  function setActiveLayer(index) {
    if (index < 0 || index >= payload.layers.length) { return; }
    state.active = index;
    layersEl.querySelectorAll('[data-layer]').forEach(function (button, buttonIndex) {
      var active = buttonIndex === index || Number(button.getAttribute('data-layer')) === index;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    draw();
  }

  layersEl.addEventListener('click', function (event) {
    var button = event.target.closest('[data-layer]');
    if (!button) { return; }
    setActiveLayer(Number(button.getAttribute('data-layer')));
  });

  function zoomBy(delta, anchorX, anchorY) {
    var nextZoom = Math.max(minZoom, Math.min(maxZoom, state.zoom + delta));
    if (nextZoom === state.zoom) { return; }
    var oldScale = Math.pow(2, state.zoom);
    var px = typeof anchorX === 'number' ? anchorX - width / 2 : 0;
    var py = typeof anchorY === 'number' ? anchorY - height / 2 : 0;
    var worldX = state.cx + px / oldScale;
    var worldY = state.cy + py / oldScale;
    state.zoom = nextZoom;
    var newScale = Math.pow(2, nextZoom);
    state.cx = worldX - px / newScale;
    state.cy = worldY - py / newScale;
    state.userMoved = true;
    draw();
  }

  var zoomEl = root.querySelector('[data-rc-zoom]');
  if (zoomEl) {
    zoomEl.addEventListener('click', function (event) {
      var button = event.target.closest('[data-zoom]');
      if (!button) { return; }
      var action = button.getAttribute('data-zoom');
      if (action === 'in') { zoomBy(0.75); }
      else if (action === 'out') { zoomBy(-0.75); }
      else if (action === 'reset') {
        state.userMoved = false;
        fitBounds();
        draw();
      }
    });
  }

  viewport.addEventListener('pointerdown', function (event) {
    if (event.button !== 0 || event.target.closest('button') || event.target.closest('.rc-map__legend')) { return; }
    drag = { x: event.clientX, y: event.clientY, cx: state.cx, cy: state.cy };
    try { viewport.setPointerCapture(event.pointerId); } catch (err) { /* noop */ }
    viewport.classList.add('is-dragging');
    hideTooltip();
  });

  viewport.addEventListener('pointermove', function (event) {
    if (!drag) { return; }
    var scale = Math.pow(2, state.zoom);
    state.cx = drag.cx - (event.clientX - drag.x) / scale;
    state.cy = drag.cy - (event.clientY - drag.y) / scale;
    state.userMoved = true;
    scheduleDraw();
  });

  function endDrag(event) {
    if (!drag) { return; }
    drag = null;
    viewport.classList.remove('is-dragging');
    if (event && event.pointerId !== undefined) {
      try { viewport.releasePointerCapture(event.pointerId); } catch (err) { /* noop */ }
    }
  }
  viewport.addEventListener('pointerup', endDrag);
  viewport.addEventListener('pointercancel', endDrag);

  viewport.addEventListener('wheel', function (event) {
    if (event.target.closest('.rc-map__legend') || event.target.closest('.rc-map__layers')) { return; }
    event.preventDefault();
    var rect = viewport.getBoundingClientRect();
    var delta = Math.max(-1, Math.min(1, -event.deltaY * 21 / 1800));
    zoomBy(delta, event.clientX - rect.left, event.clientY - rect.top);
  }, { passive: false });

  viewport.addEventListener('keydown', function (event) {
    if (event.key === '+' || event.key === '=') { event.preventDefault(); zoomBy(0.75); }
    else if (event.key === '-' || event.key === '_') { event.preventDefault(); zoomBy(-0.75); }
    else if (event.key === '0') {
      event.preventDefault();
      state.userMoved = false;
      fitBounds();
      draw();
    } else if (event.key.indexOf('Arrow') === 0) {
      event.preventDefault();
      var scale = Math.pow(2, state.zoom);
      var step = 60 / scale;
      if (event.key === 'ArrowLeft') { state.cx -= step; }
      if (event.key === 'ArrowRight') { state.cx += step; }
      if (event.key === 'ArrowUp') { state.cy -= step; }
      if (event.key === 'ArrowDown') { state.cy += step; }
      state.userMoved = true;
      scheduleDraw();
    }
  });

  function resize() {
    var nextWidth = viewport.clientWidth || 0;
    var nextHeight = viewport.clientHeight || 0;
    if (!nextWidth || !nextHeight) { return; }
    width = nextWidth;
    height = nextHeight;
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    if (!state.userMoved) { fitBounds(); }
    draw();
  }

  if (window.ResizeObserver) {
    new ResizeObserver(function () { resize(); }).observe(viewport);
  }
  window.addEventListener('resize', resize);
  resize();
  window.requestAnimationFrame(resize);
})();
"""
