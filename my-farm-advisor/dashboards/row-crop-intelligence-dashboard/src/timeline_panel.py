"""Field-linked NDVI / rainfall / temperature timeline payload and browser renderer.

The three panels share a common date axis.  NDVI interpolation is drawn only
between observed scenes (never extrapolated); observed points stay distinct.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

import weather_metrics

TIMELINE_COLORS = {
    "selected": "#1f6f4a",
    "benchmark": "#c47c2b",
    "rain": "#4f8fb3",
    "deficit": "#b4533c",
    "heat": "#c45b3c",
    "dry": "rgba(196,124,43,0.12)",
    "grid": "rgba(31,42,36,0.08)",
}


def _safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp,)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _day_strings(dates: Any) -> list[str]:
    return [pd.Timestamp(item).strftime("%Y-%m-%d") for item in dates]


def _interp_daily(usable: pd.DataFrame, season_dates: pd.DatetimeIndex) -> tuple[list[str], list[float | None]]:
    """Linear interpolation restricted strictly to the observed date window."""
    if usable.empty:
        return [], []
    dates = pd.to_datetime(usable["date"]).dt.normalize().to_numpy(dtype="datetime64[ns]")
    values = pd.to_numeric(usable["mean_ndvi"], errors="coerce").to_numpy(dtype=float)
    order = np.argsort(dates)
    dates, values = dates[order], values[order]
    start, end = dates[0], dates[-1]
    grid = season_dates[(season_dates >= start) & (season_dates <= end)]
    if len(grid) == 0:
        return [], []
    x = (dates - dates[0]) / np.timedelta64(1, "D")
    gx = (grid.to_numpy(dtype="datetime64[ns]") - dates[0]) / np.timedelta64(1, "D")
    values_out = np.interp(gx.astype(float), x.astype(float), values)
    return _day_strings(grid), [float(item) for item in values_out]


def build_timeline_payload(
    fields: pd.DataFrame,
    scenes: pd.DataFrame,
    weather: pd.DataFrame,
    year: int,
    cumulative: pd.DataFrame,
    baseline: dict[str, Any],
    event_metrics: pd.DataFrame,
) -> dict[str, Any]:
    """Build JSON-ready per-field timeline series plus weather/context summaries."""
    season_dates = pd.date_range(
        weather_metrics.season_start(year), weather_metrics.season_end(year), freq="D"
    )
    season_strings = _day_strings(season_dates)
    baseline_cumulative = np.full(len(season_dates), np.nan)
    if cumulative is not None and not cumulative.empty:
        lookup = cumulative.set_index("date")["baseline_mean_cumulative_mm"]
        baseline_cumulative = pd.to_numeric(
            lookup.reindex(season_dates), errors="coerce"
        ).to_numpy(dtype=float)
    event_lookup = (
        event_metrics.set_index("field_slug").to_dict(orient="index")
        if event_metrics is not None and not event_metrics.empty
        else {}
    )
    crop_lookup = fields.set_index("field_slug")["crop_name"].astype(str).to_dict()
    target = (
        scenes.loc[(scenes["year"] == int(year)) & (scenes["usable"].astype(bool))].copy()
        if not scenes.empty
        else pd.DataFrame()
    )

    payload_fields: list[dict[str, Any]] = []
    field_options: list[dict[str, Any]] = []
    for _, field in fields.iterrows():
        slug = str(field["field_slug"])
        crop = str(field.get("crop_name", "Unknown"))
        usable = (
            target.loc[target["field_slug"].astype(str) == slug]
            .sort_values("date")
            .drop_duplicates("date", keep="last")
        )
        observed = [
            {
                "date": pd.Timestamp(row["date"]).strftime("%Y-%m-%d"),
                "ndvi": float(row["mean_ndvi"]),
            }
            for _, row in usable.iterrows()
        ]
        interp_dates, interp_values = _interp_daily(usable, season_dates)

        # Same-crop peers, excluding the selected field, averaged only where each
        # peer has bracketing observations; no extrapolation beyond a peer window.
        peer_fields = [
            other
            for other in fields["field_slug"].astype(str).tolist()
            if other != slug and str(crop_lookup.get(other, "")) == crop
        ]
        peer_series: list[tuple[pd.Series, pd.Series]] = []
        for peer in peer_fields:
            peer_usable = (
                target.loc[target["field_slug"].astype(str) == peer]
                .sort_values("date")
                .drop_duplicates("date", keep="last")
            )
            p_dates, p_vals = _interp_daily(peer_usable, season_dates)
            if not p_dates:
                continue
            peer_series.append(
                (
                    pd.Series(p_vals, index=pd.to_datetime(p_dates)),
                    pd.Series(1, index=pd.to_datetime(p_dates)),
                )
            )
        benchmark_dates: list[str] = []
        benchmark_values: list[float | None] = []
        benchmark_counts: list[int] = []
        if peer_series:
            stacked = pd.concat([item[0] for item in peer_series], axis=1)
            counts = stacked.notna().sum(axis=1)
            means = stacked.mean(axis=1)
            for date, mean_value, count in zip(means.index, means.to_numpy(), counts.to_numpy()):
                if count > 0 and np.isfinite(mean_value):
                    benchmark_dates.append(pd.Timestamp(date).strftime("%Y-%m-%d"))
                    benchmark_values.append(float(mean_value))
                    benchmark_counts.append(int(count))

        daily = weather_metrics._field_season_daily(weather, slug, year)
        precip = pd.to_numeric(daily["precip_mm"], errors="coerce")
        precip_list = [
            None if (not observed_flag or pd.isna(value)) else float(value)
            for value, observed_flag in zip(precip, daily["weather_observed"])
        ]
        # Fill unobserved rain days with zero for plotting only where the year
        # has some weather coverage; missing series stays empty.
        has_weather = bool(daily["weather_observed"].any())
        if has_weather:
            precip_plot = [float(value) if pd.notna(value) else 0.0 for value in precip]
        else:
            precip_plot = [0.0] * len(daily)
        tmax_values = pd.to_numeric(daily["T2M_MAX"], errors="coerce")
        tmax_list = [float(value) if np.isfinite(value) else None for value in tmax_values]
        dry_flags = (precip.fillna(0.0) < 1.0) & daily["weather_observed"]
        dry_spans: list[dict[str, Any]] = []
        run_start: int | None = None
        for idx, flag in enumerate(dry_flags.to_list() + [False]):
            if flag and run_start is None:
                run_start = idx
            elif not flag and run_start is not None:
                length = idx - run_start
                if length >= 7:
                    dry_spans.append(
                        {
                            "start": season_strings[run_start],
                            "end": season_strings[idx - 1],
                            "days": int(length),
                        }
                    )
                run_start = None
        heat_flags = (pd.to_numeric(daily["T2M_MAX"], errors="coerce") >= 35.0) & daily["weather_observed"]
        heat_spans: list[dict[str, Any]] = []
        heat_start: int | None = None
        for idx, flag in enumerate(heat_flags.to_list() + [False]):
            if flag and heat_start is None:
                heat_start = idx
            elif not flag and heat_start is not None:
                heat_spans.append(
                    {
                        "start": season_strings[heat_start],
                        "end": season_strings[idx - 1],
                        "days": int(idx - heat_start),
                    }
                )
                heat_start = None
        cumulative_field = precip.fillna(0.0).cumsum().to_numpy(dtype=float)
        deficit = cumulative_field - baseline_cumulative
        deficit_list = [
            float(value) if np.isfinite(value) else None for value in deficit
        ]
        event = event_lookup.get(slug, {})
        field_event = {
            key: _safe(value)
            for key, value in event.items()
            if key != "field_slug"
        }
        peak_date = pd.to_datetime(field.get("peak_ndvi_date"), errors="coerce")
        field_meta = {
            "slug": slug,
            "crop": crop,
            "confidence": str(field.get("observation_confidence", "n/a")),
            "peak_ndvi": _safe(field.get("peak_ndvi")),
            "peak_ndvi_date": peak_date.strftime("%Y-%m-%d") if pd.notna(peak_date) else None,
            "crop_peak_ndvi_dev": _safe(field.get("crop_peak_ndvi_dev")),
            "post_peak_decline_per_30d": _safe(field.get("post_peak_decline_per_30d")),
            "canopy_persistence_days": _safe(field.get("canopy_persistence_days")),
            "within_field_iqr_ndvi": _safe(field.get("within_field_iqr_ndvi")),
            "persistent_low_pct": _safe(field.get("persistent_low_pct")),
        }
        payload_fields.append(
            {
                **field_meta,
                "observed": observed,
                "interp_dates": interp_dates,
                "interp_ndvi": interp_values,
                "benchmark_dates": benchmark_dates,
                "benchmark_ndvi": benchmark_values,
                "benchmark_peer_count": benchmark_counts,
                "peer_field_count": len(peer_fields),
                "season_dates": season_strings,
                "precip_mm": precip_plot,
                "precip_raw": precip_list,
                "tmax_c": tmax_list,
                "dry_spans": dry_spans,
                "heat_spans": heat_spans,
                "cumulative_deficit_mm": deficit_list,
                "weather_coverage_pct": _safe(field.get("weather_event_coverage_pct")),
                "event": field_event,
                "has_weather": has_weather,
            }
        )
        field_options.append(
            {
                "slug": slug,
                "crop": crop,
                "label": f"{slug} · {crop}",
                "confidence": field_meta["confidence"],
            }
        )

    # Default field: strongest crop-relative canopy, preferring fields with an
    # aligned spatial surface so the linked spatial explorer starts populated.
    default_field = None
    if not fields.empty:
        ranked = fields.copy()
        ranked["_dev"] = pd.to_numeric(
            ranked.get("crop_peak_ndvi_dev"), errors="coerce"
        ).fillna(-999)
        if "spatial_available" in ranked.columns:
            spatial_ok = ranked["spatial_available"].fillna(False).astype(bool)
            if bool(spatial_ok.any()):
                ranked = ranked.loc[spatial_ok].copy()
        default_field = str(ranked.sort_values("_dev", ascending=False).iloc[0]["field_slug"])
    reference = baseline.get("reference_excluding_target", {}) if isinstance(baseline, dict) else {}
    return {
        "year": int(year),
        "fields": payload_fields,
        "field_options": field_options,
        "default_field": default_field,
        "season_start": weather_metrics.season_start(year).strftime("%Y-%m-%d"),
        "season_end": weather_metrics.season_end(year).strftime("%Y-%m-%d"),
        "reference": {
            "baseline_years": baseline.get("baseline_years", []),
            "precip_mm_mean": _safe(baseline.get("precip_mm_mean")),
            "gdd_mean": _safe(baseline.get("gdd_mean")),
            "extreme_heat_days_mean": _safe(baseline.get("extreme_heat_days_mean")),
            "excl_target": {key: _safe(value) for key, value in reference.items()},
        },
    }


TIMELINE_HTML = """
<div class="timeline-shell" data-rc-timeline>
  <div class="timeline-controls">
    <label class="timeline-toggle"><input type="checkbox" data-timeline-deficit> Show cumulative rainfall deficit</label>
    <span class="timeline-hint">Shared Apr 1–Oct 31 axis · observed points vs interpolation · hover synchronised · dry and ≥35 °C periods shaded</span>
  </div>
  <div id="stress-timeline" class="rc-timeline-plot" data-timeline-plot></div>
  <p class="footnote" data-timeline-caption>Three panels share one Apr 1–Oct 31 date axis; filled points are observed scenes, dotted segments interpolate between observations only with no extrapolation, and the dashed line is the same-crop peer mean.</p>
</div>
"""


TIMELINE_JS = r"""
(function () {
  var payloadEl = document.getElementById('timeline-data');
  var plotEl = document.getElementById('stress-timeline');
  if (!payloadEl || !plotEl || !window.Plotly) { return; }
  var payload;
  try { payload = JSON.parse(payloadEl.textContent); } catch (err) { return; }
  if (!payload || !payload.fields || !payload.fields.length) { return; }
  var bySlug = {};
  payload.fields.forEach(function (field) { bySlug[field.slug] = field; });

  var colors = {
    selected: '#1f6f4a', benchmark: '#c47c2b', rain: '#4f8fb3',
    deficit: '#b4533c', heat: '#c45b3c', dry: 'rgba(196,124,43,0.12)',
    grid: 'rgba(31,42,36,0.08)', ink: '#1f2a24', muted: '#5d6b61'
  };
  var config = {responsive: true, displaylogo: false,
    modeBarButtonsToRemove: ['lasso2d', 'select2d', 'autoScale2d']};

  function baseAxis(domain, anchor, title) {
    return {
      domain: domain, anchor: anchor, showgrid: false, zeroline: false,
      showline: true, linecolor: 'rgba(31,42,36,0.16)',
      tickfont: {size: 10, color: colors.muted}, title: title ? {text: title, font: {size: 11, color: colors.muted}} : undefined
    };
  }

  function render(slug, showDeficit) {
    var field = bySlug[slug] || payload.fields[0];
    if (!field) { return; }
    var observed = field.observed || [];
    var peak = field.peak_ndvi;
    var peakDate = field.peak_ndvi_date;

    var traces = [];
    traces.push({
      x: field.interp_dates || [], y: field.interp_ndvi || [],
      xaxis: 'x', yaxis: 'y', mode: 'lines', name: 'Interpolated between scenes',
      line: {color: colors.selected, width: 2.1, dash: 'dot'},
      hovertemplate: 'Interpolated (not observed) · %{x|%b %d}<br>NDVI %{y:.3f}<extra></extra>'
    });
    traces.push({
      x: observed.map(function (item) { return item.date; }),
      y: observed.map(function (item) { return item.ndvi; }),
      xaxis: 'x', yaxis: 'y', mode: 'markers', name: 'Observed Sentinel scenes',
      marker: {size: 8, color: colors.selected, line: {width: 1.4, color: '#ffffff'}},
      hovertemplate: '<b>' + field.slug + '</b> observed scene · %{x|%b %d}<br>NDVI %{y:.3f}<extra></extra>'
    });
    traces.push({
      x: field.benchmark_dates || [], y: field.benchmark_ndvi || [],
      customdata: field.benchmark_peer_count || [],
      xaxis: 'x', yaxis: 'y', mode: 'lines', name: field.crop + ' peer benchmark',
      line: {color: colors.benchmark, width: 2.2, dash: 'dash'},
      hovertemplate: field.crop + ' peer mean · %{x|%b %d}<br>NDVI %{y:.3f} · %{customdata} peer field(s)<extra></extra>'
    });
    if (peakDate && peak !== null && peak !== undefined) {
      traces.push({
        x: [peakDate], y: [peak], xaxis: 'x', yaxis: 'y', mode: 'markers+text',
        name: 'Selected field peak', text: ['Peak ' + Number(peak).toFixed(2)],
        textposition: 'top center', textfont: {size: 10, color: colors.ink},
        marker: {symbol: 'star', size: 14, color: '#173d2b', line: {width: 1, color: '#ffffff'}},
        hovertemplate: 'Observed peak · %{x|%b %d}<br>NDVI %{y:.3f}<extra></extra>'
      });
    }

    var rainVisible = !showDeficit;
    traces.push({
      x: field.season_dates, y: field.precip_mm, xaxis: 'x2', yaxis: 'y2',
      type: 'bar', name: 'Daily rainfall', visible: rainVisible,
      marker: {color: colors.rain, line: {width: 0}},
      hovertemplate: 'Rainfall · %{x|%b %d}<br>%{y:.1f} mm<extra></extra>'
    });
    traces.push({
      x: field.season_dates, y: field.cumulative_deficit_mm, xaxis: 'x2', yaxis: 'y2',
      mode: 'lines', name: 'Cumulative rainfall deficit',
      line: {color: colors.deficit, width: 2.2}, visible: showDeficit,
      hovertemplate: 'Cumulative deficit · %{x|%b %d}<br>%{y:+.0f} mm vs reference mean<extra></extra>'
    });

    var tmax = field.tmax_c || [];
    traces.push({
      x: field.season_dates, y: tmax, xaxis: 'x3', yaxis: 'y3', mode: 'lines',
      name: 'Daily maximum temperature', line: {color: colors.heat, width: 1.6},
      hovertemplate: 'Max temp · %{x|%b %d}<br>%{y:.1f} °C<extra></extra>'
    });
    var extremeX = [], extremeY = [];
    (field.season_dates || []).forEach(function (date, idx) {
      if (tmax[idx] !== null && tmax[idx] !== undefined && tmax[idx] >= 35) {
        extremeX.push(date); extremeY.push(tmax[idx]);
      }
    });
    traces.push({
      x: extremeX, y: extremeY, xaxis: 'x3', yaxis: 'y3', mode: 'markers',
      name: '≥35 °C exposure', marker: {size: 5, color: '#8f2f1d', symbol: 'diamond'},
      hovertemplate: '≥35 °C exposure · %{x|%b %d}<br>%{y:.1f} °C<extra></extra>'
    });

    var shapes = [];
    (field.heat_spans || []).forEach(function (span) {
      shapes.push({
        type: 'rect', xref: 'x3', yref: 'paper',
        x0: span.start, x1: span.end, y0: 0.075, y1: 0.985,
        fillcolor: 'rgba(196,91,60,0.055)', line: {width: 0}, layer: 'below'
      });
    });
    (field.dry_spans || []).forEach(function (span) {
      shapes.push({
        type: 'rect', xref: 'x2', yref: 'y2 domain',
        x0: span.start, x1: span.end, y0: 0, y1: 1,
        fillcolor: colors.dry, line: {width: 0}, layer: 'below'
      });
    });
    shapes.push({type: 'line', xref: 'x3 domain', yref: 'y3', x0: 0, x1: 1, y0: 30, y1: 30,
      line: {color: '#d99a2b', width: 1, dash: 'dot'}});
    shapes.push({type: 'line', xref: 'x3 domain', yref: 'y3', x0: 0, x1: 1, y0: 35, y1: 35,
      line: {color: '#a43825', width: 1, dash: 'dash'}});

    var annotations = [
      {x: 0, y: 1.02, xref: 'x domain', yref: 'y domain', text: 'NDVI canopy development · ' + field.slug + ' (' + field.crop + ')', showarrow: false, xanchor: 'left', font: {size: 11, color: colors.ink}},
      {x: 0, y: 1.02, xref: 'x2 domain', yref: 'y2 domain', text: showDeficit ? 'Cumulative rainfall deficit vs reference mean' : 'Daily rainfall · shaded ≥7-day dry spells', showarrow: false, xanchor: 'left', font: {size: 11, color: colors.ink}},
      {x: 0, y: 1.02, xref: 'x3 domain', yref: 'y3 domain', text: 'Maximum temperature · 30 / 35 °C thresholds · ≥35 °C shaded', showarrow: false, xanchor: 'left', font: {size: 11, color: colors.ink}},
      {x: 1, y: 30, xref: 'x3 domain', yref: 'y3', text: '30 °C', showarrow: false, xanchor: 'right', yanchor: 'bottom', font: {size: 9.5, color: '#9a6b1d'}},
      {x: 1, y: 35, xref: 'x3 domain', yref: 'y3', text: '35 °C', showarrow: false, xanchor: 'right', yanchor: 'bottom', font: {size: 9.5, color: '#a43825'}}
    ];

    var layout = {
      height: 720, margin: {l: 58, r: 26, t: 22, b: 64},
      paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
      hovermode: 'x unified', hoverlabel: {bgcolor: '#ffffff', bordercolor: '#d6dfd8', font: {size: 11, color: colors.ink}},
      font: {family: "Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif", size: 11, color: colors.ink},
      showlegend: true, legend: {orientation: 'h', x: 0, y: -0.12, font: {size: 9.5, color: colors.muted}},
      shapes: shapes, annotations: annotations, dragmode: 'zoom',
      xaxis: Object.assign(baseAxis([0, 1], 'y'), {matches: 'x3', showticklabels: false}),
      yaxis: Object.assign(baseAxis([0.70, 0.99], 'x', 'NDVI'), {gridcolor: colors.grid, range: [0, Math.max(0.85, (peak || 0.7) * 1.14)]}),
      xaxis2: Object.assign(baseAxis([0, 1], 'y2'), {matches: 'x3', showticklabels: false}),
      yaxis2: Object.assign(baseAxis([0.40, 0.62], 'x2', showDeficit ? 'Deficit (mm)' : 'Rain (mm)'), {gridcolor: colors.grid}),
      xaxis3: Object.assign(baseAxis([0, 1], 'y3', 'Date'), {tickformat: '%b %d', range: [payload.season_start, payload.season_end]}),
      yaxis3: Object.assign(baseAxis([0.10, 0.32], 'x3', 'Tmax (°C)'), {gridcolor: colors.grid})
    };
    window.Plotly.react(plotEl, traces, layout, config);
  }

  window.RCRenderTimeline = function (slug) {
    var checkbox = document.querySelector('[data-timeline-deficit]');
    render(slug, !!(checkbox && checkbox.checked));
  };
  var select = document.querySelector('[data-timeline-field]');
  if (select) {
    select.innerHTML = payload.field_options.map(function (item) {
      return '<option value="' + item.slug + '">' + item.label + ' · ' + item.confidence + ' confidence</option>';
    }).join('');
  }
  var checkbox = document.querySelector('[data-timeline-deficit]');
  if (checkbox) {
    checkbox.addEventListener('change', function () {
      var current = (window.RC_GET_STATE && window.RC_GET_STATE().field) || payload.default_field;
      render(current, checkbox.checked);
    });
  }
  render(payload.default_field || payload.fields[0].slug, false);
})();
"""
