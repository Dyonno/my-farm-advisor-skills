"""Field-linked spatial pattern explorer for the selected field.

Displays the downsampled within-field NDVI surface alongside chronic
(persistent) low-canopy area and stress-induced low-canopy area, plus available
field-level soil and terrain context.  Returns a clear unavailable state when a
field's usable scenes do not share a common raster grid.
"""

from __future__ import annotations

import html
import json
from typing import Any

import numpy as np
import pandas as pd


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _field_spatial_meta(fields: pd.DataFrame, surfaces: dict[str, dict[str, Any]]) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for _, row in fields.iterrows():
        slug = str(row["field_slug"])
        surface = surfaces.get(slug) or {}
        available = bool(row.get("spatial_available", False)) and bool(surface.get("surface"))
        record[slug] = {
            "slug": slug,
            "crop": str(row.get("crop_name", "Unknown") or "Unknown"),
            "area_acres": _num(row.get("area_acres")),
            "confidence": str(row.get("observation_confidence", "n/a") or "n/a"),
            "spatial_available": available,
            "spatial_persistence_confidence": str(
                row.get("spatial_persistence_confidence", "Unavailable") or "Unavailable"
            ),
            "spatial_confidence_reason": str(row.get("spatial_confidence_reason", "") or ""),
            "spatial_median": _num(row.get("spatial_peak_window_median_ndvi")),
            "p10": _num(row.get("spatial_p10_ndvi")),
            "p90": _num(row.get("spatial_p90_ndvi")),
            "iqr": _num(row.get("within_field_iqr_ndvi")),
            "pct_below_benchmark": _num(row.get("pct_below_crop_benchmark")),
            "persistent_low_pct": _num(row.get("persistent_low_pct")),
            "stress_induced_low_pct": _num(row.get("stress_induced_low_pct")),
            "pre_peak_low_pct": _num(row.get("pre_peak_low_pct")),
            "post_peak_low_pct": _num(row.get("post_peak_low_pct")),
            "spatial_developed_scene_count": int(row.get("spatial_developed_scene_count", 0) or 0),
            "dominant_soil": str(row.get("dominant_soil", "—") or "—"),
            "drainage_class": str(row.get("drainage_class", "—") or "—"),
            "total_aws_inches": _num(row.get("total_aws_inches")),
            "avg_om_pct": _num(row.get("avg_om_pct")),
            "slope_percent_p50": _num(row.get("slope_percent_p50")),
            "surface": surface.get("surface"),
            "persistent_low_surface": surface.get("persistent_low_surface"),
            "benchmark_ndvi": _num(surface.get("benchmark_ndvi")),
            "qualifying_observations": int(surface.get("qualifying_observations", 0) or 0),
        }
    return record


def _meta_html(meta: dict[str, Any]) -> str:
    if not meta:
        return "<p class=\"muted\">No spatial metadata available.</p>"
    if not meta.get("spatial_available"):
        return (
            f'<p class="flag flag--warning">Spatial persistence unavailable for '
            f'{_esc(meta.get("slug"))}: {_esc(meta.get("spatial_confidence_reason") or "usable scenes do not share a common raster grid")}.</p>'
            f'<p class="muted">Field-level context remains: {_esc(meta.get("dominant_soil"))} · '
            f'AWC {_num_text(meta.get("total_aws_inches"), 1)} in · '
            f'OM {_num_text(meta.get("avg_om_pct"), 1)}% · '
            f'slope {_num_text(meta.get("slope_percent_p50"), 2)}%.</p>'
        )
    return f"""
<div class="spatial-meta-grid">
  <div><span>Field</span><strong>{_esc(meta.get("slug"))} · {_esc(meta.get("crop"))}</strong></div>
  <div><span>P10 / median / P90</span><strong>{_num_text(meta.get("p10"), 2)} / {_num_text(meta.get("spatial_median"), 2)} / {_num_text(meta.get("p90"), 2)}</strong></div>
  <div><span>Within-field IQR</span><strong>{_num_text(meta.get("iqr"), 2)}</strong></div>
  <div><span>Area below crop-relative benchmark</span><strong>{_num_text(meta.get("pct_below_benchmark"), 1)}%</strong></div>
  <div><span>Chronic / persistent low area</span><strong>{_num_text(meta.get("persistent_low_pct"), 1)}%</strong></div>
  <div><span>Stress-induced low area (after peak)</span><strong>{_num_text(meta.get("stress_induced_low_pct"), 1)}%</strong></div>
  <div><span>Persistence confidence</span><strong>{_esc(meta.get("spatial_persistence_confidence"))} · {meta.get("qualifying_observations", 0)} developed scene(s)</strong></div>
  <div><span>Observation confidence</span><strong>{_esc(meta.get("confidence"))}</strong></div>
  <div><span>Soil context</span><strong>{_esc(meta.get("dominant_soil"))} · {_esc(meta.get("drainage_class"))}</strong></div>
  <div><span>Terrain / fertility</span><strong>AWC {_num_text(meta.get("total_aws_inches"), 1)} in · OM {_num_text(meta.get("avg_om_pct"), 1)}% · slope {_num_text(meta.get("slope_percent_p50"), 2)}%</strong></div>
</div>
<p class="footnote">{_esc(meta.get("spatial_confidence_reason") or "")}. High-resolution soil/terrain rasters are not yet aligned pixel-by-pixel to the NDVI grid; field-level soil and terrain attributes are shown as context only.</p>
"""


def _num_text(value: Any, digits: int = 1) -> str:
    number = _num(value)
    return f"{number:,.{digits}f}" if number is not None else "—"


def build_spatial_panel(
    fields: pd.DataFrame,
    surfaces: dict[str, dict[str, Any]],
    default_field: str | None = None,
) -> str:
    """Return spatial explorer markup with embedded downsampled surfaces."""
    records = _field_spatial_meta(fields, surfaces)
    if not records:
        return '<p class="muted">No field spatial records available.</p>'
    default_slug = default_field if default_field in records else next(iter(records))
    payload = {
        "default_field": default_slug,
        "fields": records,
    }
    payload_json = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace(
        "</", "<\\/"
    )
    meta = records[default_slug]
    return f"""
<div class="spatial-shell" data-rc-spatial>
  <div class="spatial-layout">
    <div class="spatial-surface-card">
      <div class="spatial-surface-head">
        <strong>Within-field canopy pattern</strong>
        <span class="muted" data-spatial-caption>Median canopy surface with persistent low-canopy cells highlighted</span>
      </div>
      <div class="spatial-surface" data-spatial-surface aria-live="polite"></div>
      <div class="spatial-legend">
        <span class="spatial-legend__ramp"></span>
        <span>Lower NDVI</span><span>Higher NDVI</span>
        <span class="spatial-legend__chronic"></span><span>Persistent low cell</span>
      </div>
    </div>
    <div class="spatial-meta" data-spatial-meta>{_meta_html(meta)}</div>
  </div>
  <script type="application/json" id="spatial-surfaces-data" data-spatial-data>{payload_json}</script>
  <script>{SPATIAL_JS}</script>
</div>
"""


SPATIAL_JS = r"""
(function () {
  var shell = document.querySelector('[data-rc-spatial]');
  if (!shell) { return; }
  var dataEl = shell.querySelector('[data-spatial-data]');
  var surfaceEl = shell.querySelector('[data-spatial-surface]');
  var metaEl = shell.querySelector('[data-spatial-meta]');
  var captionEl = shell.querySelector('[data-spatial-caption]');
  if (!dataEl || !surfaceEl || !metaEl) { return; }
  var payload;
  try { payload = JSON.parse(dataEl.textContent); } catch (err) { return; }
  if (!payload || !payload.fields) { return; }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt(value, digits) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '—'; }
    return Number(value).toFixed(digits === undefined ? 1 : digits);
  }
  function text(value, digits) {
    var raw = fmt(value, digits);
    if (raw === '—') { return raw; }
    var number = Number(value);
    return number.toLocaleString('en-US', {minimumFractionDigits: digits, maximumFractionDigits: digits});
  }
  function mix(a, b, t) {
    return [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t),
      Math.round(a[2] + (b[2] - a[2]) * t)];
  }
  function cellColor(value, min, max) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '#e7ece5'; }
    var t = max > min ? (Number(value) - min) / (max - min) : 0.5;
    t = Math.max(0, Math.min(1, t));
    var low = [233, 243, 230];
    var high = [38, 99, 57];
    var rgb = mix(low, high, t);
    return 'rgb(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ')';
  }
  function metaHtml(meta) {
    if (!meta) { return '<p class="muted">No spatial metadata available.</p>'; }
    if (!meta.spatial_available) {
      return '<p class="flag flag--warning">Spatial persistence unavailable for ' + esc(meta.slug) + ': ' +
        esc(meta.spatial_confidence_reason || 'usable scenes do not share a common raster grid') + '.</p>' +
        '<p class="muted">Field-level context remains: ' + esc(meta.dominant_soil) + ' · AWC ' +
        text(meta.total_aws_inches, 1) + ' in · OM ' + text(meta.avg_om_pct, 1) + '% · slope ' +
        text(meta.slope_percent_p50, 2) + '%.</p>';
    }
    return '<div class="spatial-meta-grid">' +
      '<div><span>Field</span><strong>' + esc(meta.slug) + ' · ' + esc(meta.crop) + '</strong></div>' +
      '<div><span>P10 / median / P90</span><strong>' + text(meta.p10, 2) + ' / ' + text(meta.spatial_median, 2) + ' / ' + text(meta.p90, 2) + '</strong></div>' +
      '<div><span>Within-field IQR</span><strong>' + text(meta.iqr, 2) + '</strong></div>' +
      '<div><span>Area below crop-relative benchmark</span><strong>' + text(meta.pct_below_benchmark, 1) + '%</strong></div>' +
      '<div><span>Chronic / persistent low area</span><strong>' + text(meta.persistent_low_pct, 1) + '%</strong></div>' +
      '<div><span>Stress-induced low area (after peak)</span><strong>' + text(meta.stress_induced_low_pct, 1) + '%</strong></div>' +
      '<div><span>Persistence confidence</span><strong>' + esc(meta.spatial_persistence_confidence) + ' · ' +
      (meta.qualifying_observations || 0) + ' developed scene(s)</strong></div>' +
      '<div><span>Observation confidence</span><strong>' + esc(meta.confidence) + '</strong></div>' +
      '<div><span>Soil context</span><strong>' + esc(meta.dominant_soil) + ' · ' + esc(meta.drainage_class) + '</strong></div>' +
      '<div><span>Terrain / fertility</span><strong>AWC ' + text(meta.total_aws_inches, 1) + ' in · OM ' +
      text(meta.avg_om_pct, 1) + '% · slope ' + text(meta.slope_percent_p50, 2) + '%</strong></div>' +
      '</div><p class="footnote">' + esc(meta.spatial_confidence_reason || '') +
      '. High-resolution soil/terrain rasters are not yet aligned pixel-by-pixel to the NDVI grid; ' +
      'field-level soil and terrain attributes are shown as context only.</p>';
  }

  function draw(slug) {
    var meta = payload.fields[slug];
    if (!meta) { return; }
    metaEl.innerHTML = metaHtml(meta);
    if (!meta.spatial_available || !meta.surface || !meta.surface.length) {
      surfaceEl.innerHTML = '<div class="spatial-empty">No aligned spatial surface for this field.</div>';
      if (captionEl) { captionEl.textContent = 'Spatial surface unavailable'; }
      return;
    }
    var rows = meta.surface.length;
    var cols = meta.surface[0].length;
    var min = null, max = null;
    meta.surface.forEach(function (row) {
      row.forEach(function (value) {
        if (value !== null && value !== undefined && isFinite(Number(value))) {
          if (min === null || value < min) { min = Number(value); }
          if (max === null || value > max) { max = Number(value); }
        }
      });
    });
    if (min === null) { min = 0; max = 1; }
    var persistent = meta.persistent_low_surface || [];
    var parts = [];
    for (var r = 0; r < rows; r += 1) {
      for (var c = 0; c < cols; c += 1) {
        var value = meta.surface[r][c];
        var low = persistent[r] && persistent[r][c] !== null && persistent[r][c] !== undefined &&
          Number(persistent[r][c]) >= 0.5;
        parts.push('<rect x="' + c + '" y="' + r + '" width="1.02" height="1.02" fill="' +
          cellColor(value, min, max) + '"' + (low ? ' class="chronic-cell"' : '') + '>' +
          '<title>' + (low ? 'Persistent low-canopy cell · ' : 'Median canopy · ') +
          (value === null || value === undefined ? 'no data' : 'NDVI ' + fmt(value, 3)) + '</title></rect>');
      }
    }
    surfaceEl.innerHTML = '<svg viewBox="0 0 ' + cols + ' ' + rows + '" role="img" aria-label="Within-field canopy surface for ' +
      esc(slug) + '">' + parts.join('') + '</svg>';
    if (captionEl) {
      captionEl.textContent = esc(meta.slug) + ' · ' + esc(meta.confidence) + ' observation confidence · ' +
        meta.qualifying_observations + ' developed scene(s) · persistent low ' + text(meta.persistent_low_pct, 1) + '%';
    }
  }

  window.RCSetSpatialField = draw;
  window.addEventListener('rc-field-select', function (event) {
    var slug = event && event.detail ? event.detail.slug : '';
    if (slug && payload.fields[slug]) { draw(slug); }
  });
  var initial = (window.RC_GET_STATE && window.RC_GET_STATE().field) || payload.default_field;
  draw(initial);
})();
"""
