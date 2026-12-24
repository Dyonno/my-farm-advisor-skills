"""Exploratory relationship panel with sample-size guardrails in the browser.

The server renders an initial scatter figure and compact evidence strip.  The
embedded payload contains every X/Y pair (all fields and crop subsets) plus
sensitivity results, so changing crop or variable updates the chart and the
one-sentence interpretation without regenerating the dashboard.
"""

from __future__ import annotations

import html
import json
from typing import Any

import pandas as pd

import relationships


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _fmt(value: Any, digits: int = 2, signed: bool = False) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number != number or number in (float("inf"), float("-inf")):
        return "—"
    if signed:
        sign = "+" if number >= 0 else "−"
        return f"{sign}{abs(number):.{digits}f}"
    return f"{number:.{digits}f}"


def _status_for(stat: dict[str, Any], crop: str = "All crops") -> tuple[str, str]:
    """Return evidence status label and CSS tone."""
    if str(stat.get("method", "descriptive_summary")) != "exploratory_correlation":
        return ("Descriptive only", "descriptive")
    if crop.strip().lower() == "corn":
        return ("Descriptive only", "descriptive")
    loo = stat.get("leave_one_out") or {}
    sens = stat.get("exclude_low_confidence") or {}
    sensitive = bool(
        (loo.get("available") and (not loo.get("sign_stable") or loo.get("notable_shift")))
        or (sens.get("available") and sens.get("sign_changed"))
    )
    return ("Sensitive", "sensitive") if sensitive else ("Stable", "stable")


def _sentence_for(stat: dict[str, Any], crop: str = "All crops") -> str:
    """Return at most one plain-language interpretation sentence."""
    method = str(stat.get("method", "descriptive_summary"))
    if crop.strip().lower() == "corn":
        return "Corn has n=3; descriptive comparison only — no correlation or trend line is reported."
    if method == "exploratory_correlation":
        loo = stat.get("leave_one_out") or {}
        sens = stat.get("exclude_low_confidence") or {}
        excluded = sens.get("excluded_fields") or []
        if sens.get("available") and sens.get("sign_changed"):
            label = ", ".join(str(item) for item in excluded)
            return f"Excluding {label} changes the direction of the apparent relationship."
        if loo.get("available") and not loo.get("sign_stable"):
            return "The relationship changes direction when one influential field is removed."
        if loo.get("available") and loo.get("notable_shift"):
            r = stat.get("pearson_r")
            most_r = loo.get("most_influential_r")
            try:
                weakened = abs(float(most_r)) < abs(float(r))
            except (TypeError, ValueError):
                weakened = True
            field = loo.get("most_influential_field", "one field")
            return (
                f"The apparent relationship {'weakens' if weakened else 'strengthens'} "
                f"considerably when {field} is removed."
            )
        if sens.get("available") and sens.get("sign_changed"):
            return "Excluding the low-confidence field changes the direction of the relationship."
        return "The relationship is directionally stable to leave-one-out and low-confidence checks."
    if method == "descriptive_scatter":
        return f"Only {int(stat.get('n', 0))} complete pairs; descriptive scatter and medians only."
    return "Too few complete pairs for a correlation; descriptive summary only."


def summarize_pair_html(
    pair: dict[str, Any],
    stat: dict[str, Any],
    *,
    crop: str = "All crops",
    field_count: int | None = None,
) -> str:
    """Return the compact evidence strip plus expandable statistical detail."""
    method = str(stat.get("method", "descriptive_summary"))
    note = str(stat.get("method_note", ""))
    n = int(stat.get("n", 0))
    status, tone = _status_for(stat, crop)
    r = stat.get("pearson_r")
    rho = stat.get("spearman_rho")
    loo = stat.get("leave_one_out") or {}
    sens = stat.get("exclude_low_confidence") or {}
    excluded = [str(item) for item in (sens.get("excluded_fields") or [])]

    if method == "exploratory_correlation" and r is not None:
        r_value = _fmt(r, 2, signed=True)
    else:
        r_value = "—"
    if method == "exploratory_correlation" and sens.get("available") and sens.get("r") is not None:
        without_value = _fmt(sens.get("r"), 2, signed=True)
        without_label = f"Without {', '.join(excluded)}" if excluded else "Without low-conf"
        without_detail = (
            f'excluding {", ".join(excluded)} leaves n={sens.get("remaining_n")} '
            f'and r = {_fmt(sens.get("r"), 2, signed=True)}'
            if excluded
            else f'n={sens.get("remaining_n")} and r = {_fmt(sens.get("r"), 2, signed=True)}'
        )
    else:
        without_value = "—"
        without_label = f"Without {', '.join(excluded)}" if excluded else "Without low-conf"
        without_detail = (
            f'excluding {", ".join(excluded)} would leave fewer than '
            f'{relationships.MIN_CORRELATION_N} pairs, so that check is unavailable.'
            if excluded
            else "no low-confidence field in this subset."
        )

    sentence = _sentence_for(stat, crop)

    parts: list[str] = []
    parts.append('<div class="evidence-strip" data-evidence-strip>')
    parts.append(
        '<div class="evidence-tile"><span>Correlation</span>'
        f'<strong>{r_value}</strong></div>'
    )
    parts.append(
        f'<div class="evidence-tile"><span>{_esc(without_label)}</span>'
        f'<strong>{without_value}</strong></div>'
    )
    parts.append(
        f'<div class="evidence-tile"><span>Sample size</span><strong>n = {n}</strong></div>'
    )
    parts.append(
        f'<div class="evidence-tile"><span>Evidence</span>'
        f'<strong class="evidence-status evidence-status--{tone}">{_esc(status)}</strong></div>'
    )
    parts.append("</div>")
    parts.append(f'<p class="evidence-sentence" data-evidence-sentence>{_esc(sentence)}</p>')

    details: list[str] = []
    details.append(
        f'<p class="rel-stat-line"><strong>{_esc(crop)}</strong> · '
        f'<span class="muted">n = {n} complete pair(s)</span></p>'
    )
    details.append(f'<p class="rel-rule">{_esc(note)}</p>')
    if crop.strip().lower() == "corn":
        details.append(
            '<p class="flag flag--warning">Corn has n=3: descriptive comparison only — '
            "no correlation coefficient or trend line is reported.</p>"
        )
    if method == "exploratory_correlation" and r is not None:
        details.append(
            '<div class="rel-metrics">'
            f'<div><span>Pearson r</span><strong>{_fmt(r, 2, signed=True)}</strong></div>'
            f'<div><span>R²</span><strong>{_fmt(stat.get("r_squared"), 2)}</strong></div>'
            f'<div><span>Spearman ρ</span><strong>{_fmt(rho, 2, signed=True)}</strong></div>'
            "</div>"
        )
        if loo.get("available"):
            stability = (
                "direction stable across leave-one-out"
                if loo.get("sign_stable")
                else "direction changes when one field is removed"
            )
            shift = " · notable shift" if loo.get("notable_shift") else ""
            details.append(
                '<p class="rel-note"><strong>Leave-one-out:</strong> '
                f'r {_fmt(loo.get("min_r"), 2, signed=True)} to '
                f'{_fmt(loo.get("max_r"), 2, signed=True)}; most influential field '
                f'{_esc(loo.get("most_influential_field", "—"))} '
                f'(r = {_fmt(loo.get("most_influential_r"), 2, signed=True)}). '
                f"{_esc(stability)}{_esc(shift)}.</p>"
            )
        details.append(
            '<p class="rel-note"><strong>Low-confidence check:</strong> '
            f"{_esc(without_detail)}.</p>"
        )
        details.append(
            '<p class="footnote">Exploratory association only; not causal proof and not ranked '
            "against other explanatory variables by correlation strength.</p>"
        )
    else:
        desc = stat.get("descriptive") or {}
        if desc:
            details.append(
                '<div class="rel-metrics">'
                f'<div><span>{_esc(pair.get("x_short", "X"))} median</span>'
                f'<strong>{_fmt(desc.get("x_median"), 2)}</strong></div>'
                f'<div><span>{_esc(pair.get("y_short", "Y"))} median</span>'
                f'<strong>{_fmt(desc.get("y_median"), 2)}</strong></div>'
                "</div>"
            )
            low_med = desc.get("y_median_low_x_half")
            high_med = desc.get("y_median_high_x_half")
            if low_med is not None and high_med is not None:
                details.append(
                    '<p class="rel-note"><strong>Descriptive split:</strong> median response is '
                    f'{_fmt(low_med, 2)} where X is in the lower half and {_fmt(high_med, 2)} '
                    "where X is in the upper half.</p>"
                )
        if method == "descriptive_scatter":
            details.append(
                '<p class="footnote">Scatter and medians are descriptive only; no correlation, '
                "p-value, or trend line is shown at n=4–5.</p>"
            )
        elif crop.strip().lower() == "corn":
            details.append(
                '<p class="footnote">Descriptive summary only; no crop-specific correlation or '
                "trend line is shown for Corn (n=3).</p>"
            )
        else:
            details.append(
                '<p class="footnote">Too few complete pairs (&lt;4) for a scatter; descriptive '
                "summary only.</p>"
            )
    parts.append(
        '<details class="evidence-details"><summary>Evidence details</summary>'
        + "".join(details)
        + "</details>"
    )
    return "".join(parts)


def build_relationship_panel(
    fields: pd.DataFrame,
    matrix: dict[str, Any],
    figure_html: str,
    *,
    x_key: str | None = None,
    y_key: str | None = None,
) -> str:
    """Return relationship controls, embedded pair data, and initial evidence."""
    x_key = x_key or matrix.get("default_x") or relationships.DEFAULT_X
    y_key = y_key or matrix.get("default_y") or relationships.DEFAULT_Y
    pair = (matrix.get("pairs") or {}).get(f"{x_key}__{y_key}") or {}
    stat = pair or relationships.describe_pair(fields, x_key, y_key, crop=None)
    payload = {
        "pairs": matrix.get("pairs", {}),
        "x_variables": matrix.get("x_variables", []),
        "y_variables": matrix.get("y_variables", []),
        "crops": matrix.get("crops", []),
        "default_x": x_key,
        "default_y": y_key,
        "min_correlation_n": relationships.MIN_CORRELATION_N,
    }
    payload_json = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace(
        "</", "<\\/"
    )
    x_options = "".join(
        f'<option value="{_esc(item["key"])}"'
        + (" selected" if item["key"] == x_key else "")
        + f'>{_esc(item["label"])}</option>'
        for item in matrix.get("x_variables", [])
    )
    y_options = "".join(
        f'<option value="{_esc(item["key"])}"'
        + (" selected" if item["key"] == y_key else "")
        + f'>{_esc(item["label"])}</option>'
        for item in matrix.get("y_variables", [])
    )
    initial_summary = summarize_pair_html(pair, stat, crop="All crops")
    return f"""
<div class="relationship-shell" data-rc-relationship>
  <div class="relationship-controls">
    <label class="control-label" for="relationship-x-select">Explanatory variable
      <select id="relationship-x-select" data-rel-x>{x_options}</select>
    </label>
    <label class="control-label" for="relationship-y-select">Canopy / spatial response
      <select id="relationship-y-select" data-rel-y>{y_options}</select>
    </label>
  </div>
  <div class="rc-relationship-plot" data-rel-plot>{figure_html}</div>
  <aside class="relationship-summary" data-rel-summary aria-live="polite">{initial_summary}</aside>
  <p class="footnote">Correlations require ≥{relationships.MIN_CORRELATION_N} complete pairs; 4–5 pairs show descriptive scatter only; Corn (n=3) is descriptive only. Use the crop selector to filter points and change the sample size.</p>
  <script type="application/json" id="relationship-data" data-rel-data>{payload_json}</script>
  <script>{RELATIONSHIP_JS}</script>
</div>
"""


RELATIONSHIP_JS = r"""
(function () {
  var shell = document.querySelector('[data-rc-relationship]');
  if (!shell || !window.Plotly) { return; }
  var dataEl = shell.querySelector('[data-rel-data]');
  var plotEl = shell.querySelector('[data-rel-plot] .plotly-graph-div') || shell.querySelector('[data-rel-plot]');
  var summaryEl = shell.querySelector('[data-rel-summary]');
  var xSelect = shell.querySelector('[data-rel-x]');
  var ySelect = shell.querySelector('[data-rel-y]');
  if (!dataEl || !plotEl || !summaryEl || !xSelect || !ySelect) { return; }
  var payload;
  try { payload = JSON.parse(dataEl.textContent); } catch (err) { return; }
  if (!payload || !payload.pairs) { return; }

  var colors = {Corn: '#c7831f', Soybeans: '#2f7d52', Unknown: '#94a3b8', Other: '#94a3b8'};
  var config = {responsive: true, displaylogo: false,
    modeBarButtonsToRemove: ['lasso2d', 'select2d', 'autoScale2d']};

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt(value, digits, signed) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '—'; }
    var n = Number(value);
    if (signed) { return (n >= 0 ? '+' : '−') + Math.abs(n).toFixed(digits === undefined ? 2 : digits); }
    return n.toFixed(digits === undefined ? 2 : digits);
  }
  function getCrop() {
    if (window.RC_GET_STATE) {
      var state = window.RC_GET_STATE();
      if (state && state.crop) { return state.crop; }
    }
    return 'All crops';
  }
  function emptyStat(x, y, crop, n) {
    return {x: x, y: y, crop: crop, n: n, method: 'descriptive_summary',
      method_note: 'Not enough complete pairs to compare this variable pair in the selected subset.',
      pearson_r: null, spearman_rho: null, r_squared: null, descriptive: {}};
  }
  function statusFor(stat, crop) {
    if (stat.method !== 'exploratory_correlation' || String(crop).toLowerCase() === 'corn') {
      return ['Descriptive only', 'descriptive'];
    }
    var loo = stat.leave_one_out || {};
    var sens = stat.exclude_low_confidence || {};
    var sensitive = (loo.available && (!loo.sign_stable || loo.notable_shift)) ||
      (sens.available && sens.sign_changed);
    return sensitive ? ['Sensitive', 'sensitive'] : ['Stable', 'stable'];
  }
  function sentenceFor(stat, crop) {
    if (String(crop).toLowerCase() === 'corn') {
      return 'Corn has n=3; descriptive comparison only — no correlation or trend line is reported.';
    }
    if (stat.method === 'exploratory_correlation') {
      var loo = stat.leave_one_out || {};
      var sens = stat.exclude_low_confidence || {};
      var excluded = sens.excluded_fields || [];
      if (sens.available && sens.sign_changed) {
        return 'Excluding ' + excluded.join(', ') + ' changes the direction of the apparent relationship.';
      }
      if (loo.available && !loo.sign_stable) {
        return 'The relationship changes direction when one influential field is removed.';
      }
      if (loo.available && loo.notable_shift) {
        var weakened = Math.abs(Number(loo.most_influential_r)) < Math.abs(Number(stat.pearson_r));
        return 'The apparent relationship ' + (weakened ? 'weakens' : 'strengthens') +
          ' considerably when ' + loo.most_influential_field + ' is removed.';
      }
      if (sens.available && sens.sign_changed) {
        return 'Excluding the low-confidence field changes the direction of the relationship.';
      }
      return 'The relationship is directionally stable to leave-one-out and low-confidence checks.';
    }
    if (stat.method === 'descriptive_scatter') {
      return 'Only ' + Number(stat.n || 0) + ' complete pairs; descriptive scatter and medians only.';
    }
    return 'Too few complete pairs for a correlation; descriptive summary only.';
  }

  function summaryHtml(pair, stat, crop) {
    var n = Number(stat.n || 0);
    var method = stat.method || 'descriptive_summary';
    var r = stat.pearson_r;
    var loo = stat.leave_one_out || {};
    var sens = stat.exclude_low_confidence || {};
    var excluded = sens.excluded_fields || [];
    var status = statusFor(stat, crop);
    var rValue = (method === 'exploratory_correlation' && r !== null && r !== undefined) ? fmt(r, 2, true) : '—';
    var withoutLabel = excluded.length ? ('Without ' + excluded.join(', ')) : 'Without low-conf';
    var withoutValue = '—';
    var withoutDetail = '';
    if (method === 'exploratory_correlation' && sens.available && sens.r !== null && sens.r !== undefined) {
      withoutValue = fmt(sens.r, 2, true);
      withoutDetail = (excluded.length ? 'excluding ' + excluded.join(', ') : 'subset') +
        ' leaves n=' + sens.remaining_n + ' and r = ' + fmt(sens.r, 2, true);
    } else if (excluded.length) {
      withoutDetail = 'excluding ' + excluded.join(', ') + ' would leave fewer than ' +
        payload.min_correlation_n + ' pairs, so that check is unavailable.';
    } else {
      withoutDetail = 'no low-confidence field in this subset.';
    }
    var parts = [];
    parts.push('<div class="evidence-strip" data-evidence-strip>' +
      '<div class="evidence-tile"><span>Correlation</span><strong>' + rValue + '</strong></div>' +
      '<div class="evidence-tile"><span>' + esc(withoutLabel) + '</span><strong>' + withoutValue + '</strong></div>' +
      '<div class="evidence-tile"><span>Sample size</span><strong>n = ' + n + '</strong></div>' +
      '<div class="evidence-tile"><span>Evidence</span><strong class="evidence-status evidence-status--' +
      status[1] + '">' + esc(status[0]) + '</strong></div></div>');
    parts.push('<p class="evidence-sentence" data-evidence-sentence>' +
      esc(sentenceFor(stat, crop)) + '</p>');

    var details = [];
    details.push('<p class="rel-stat-line"><strong>' + esc(crop) + '</strong> · <span class="muted">n = ' +
      n + ' complete pair(s)</span></p>');
    details.push('<p class="rel-rule">' + esc(stat.method_note || '') + '</p>');
    if (String(crop).toLowerCase() === 'corn') {
      details.push('<p class="flag flag--warning">Corn has n=3: descriptive comparison only — ' +
        'no correlation coefficient or trend line is reported.</p>');
    }
    if (method === 'exploratory_correlation' && r !== null && r !== undefined) {
      details.push('<div class="rel-metrics">' +
        '<div><span>Pearson r</span><strong>' + fmt(r, 2, true) + '</strong></div>' +
        '<div><span>R²</span><strong>' + fmt(stat.r_squared, 2) + '</strong></div>' +
        '<div><span>Spearman ρ</span><strong>' + fmt(stat.spearman_rho, 2, true) + '</strong></div>' +
        '</div>');
      if (loo.available) {
        details.push('<p class="rel-note"><strong>Leave-one-out:</strong> r ' +
          fmt(loo.min_r, 2, true) + ' to ' + fmt(loo.max_r, 2, true) +
          '; most influential field ' + esc(loo.most_influential_field || '—') +
          ' (r = ' + fmt(loo.most_influential_r, 2, true) + '). ' +
          (loo.sign_stable ? 'direction stable across leave-one-out' :
            'direction changes when one field is removed') +
          (loo.notable_shift ? ' · notable shift' : '') + '.</p>');
      }
      details.push('<p class="rel-note"><strong>Low-confidence check:</strong> ' +
        esc(withoutDetail) + '.</p>');
      details.push('<p class="footnote">Exploratory association only; not causal proof and not ranked ' +
        'against other explanatory variables by correlation strength.</p>');
    } else {
      var desc = stat.descriptive || {};
      if (desc.x_median !== null && desc.x_median !== undefined) {
        details.push('<div class="rel-metrics">' +
          '<div><span>' + esc(pair.x_short || 'X') + ' median</span><strong>' + fmt(desc.x_median, 2) + '</strong></div>' +
          '<div><span>' + esc(pair.y_short || 'Y') + ' median</span><strong>' + fmt(desc.y_median, 2) + '</strong></div>' +
          '</div>');
        if (desc.y_median_low_x_half !== null && desc.y_median_low_x_half !== undefined) {
          details.push('<p class="rel-note"><strong>Descriptive split:</strong> median response is ' +
            fmt(desc.y_median_low_x_half, 2) + ' where X is in the lower half and ' +
            fmt(desc.y_median_high_x_half, 2) + ' where X is in the upper half.</p>');
        }
      }
      if (method === 'descriptive_scatter') {
        details.push('<p class="footnote">Scatter and medians are descriptive only; no correlation, ' +
          'p-value, or trend line is shown at n=4–5.</p>');
      } else if (String(crop).toLowerCase() === 'corn') {
        details.push('<p class="footnote">Descriptive summary only; no crop-specific correlation or ' +
          'trend line is shown for Corn (n=3).</p>');
      } else {
        details.push('<p class="footnote">Too few complete pairs (&lt;4) for a scatter; descriptive summary only.</p>');
      }
    }
    parts.push('<details class="evidence-details"><summary>Evidence details</summary>' + details.join('') + '</details>');
    return parts.join('');
  }

  function render() {
    var xKey = xSelect.value;
    var yKey = ySelect.value;
    var pairKey = xKey + '__' + yKey;
    var pair = payload.pairs[pairKey];
    var crop = getCrop();
    if (!pair) {
      summaryEl.innerHTML = '<p class="muted">No computed relationship for this pair.</p>';
      return;
    }
    var stat = crop === 'All crops' ? pair : ((pair.by_crop || {})[crop] || emptyStat(xKey, yKey, crop, 0));
    var points = (pair.points || []).filter(function (p) {
      return crop === 'All crops' || String(p.crop) === String(crop);
    });
    var state = window.RC_GET_STATE ? window.RC_GET_STATE() : {field: ''};
    var selected = state && state.field ? state.field : '';

    var traces = [];
    var groups = {};
    points.forEach(function (p) {
      var key = crop === 'All crops' ? String(p.crop) : String(crop);
      if (!groups[key]) { groups[key] = []; }
      groups[key].push(p);
    });
    Object.keys(groups).forEach(function (groupCrop) {
      var group = groups[groupCrop];
      var verify = group.map(function (p) { return p.confidence && String(p.confidence).toLowerCase() === 'low'; });
      traces.push({
        x: group.map(function (p) { return p.x; }),
        y: group.map(function (p) { return p.y; }),
        text: group.map(function (p) { return p.field_slug + (p.confidence ? ' · ' + p.confidence + ' confidence' : ''); }),
        customdata: group.map(function (p) { return [p.field_slug, p.crop, p.confidence, p.peak_ndvi]; }),
        mode: 'markers', type: 'scatter', name: groupCrop,
        marker: {
          size: group.map(function (p) { return selected && p.field_slug === selected ? 16 : 10; }),
          color: verify.map(function (v) { return v ? '#7456b8' : (colors[groupCrop] || colors.Other); }),
          symbol: verify.map(function (v) { return v ? 'diamond' : 'circle'; }),
          opacity: 0.88,
          line: {
            width: group.map(function (p) { return selected && p.field_slug === selected ? 3.2 : 1.2; }),
            color: group.map(function (p) { return selected && p.field_slug === selected ? '#173d2b' : '#ffffff'; })
          }
        },
        hovertemplate: '<b>%{customdata[0]}</b> · %{customdata[1]}<br>' +
          esc(pair.x_label) + ' %{x:.3f}<br>' + esc(pair.y_label) + ' %{y:.3f}<br>' +
          'Observation confidence: %{customdata[2]}<br>Peak NDVI %{customdata[3]:.3f}<extra></extra>'
      });
    });

    var allowTrend = stat.method === 'exploratory_correlation' && stat.pearson_r !== null &&
      stat.pearson_r !== undefined && String(crop).toLowerCase() !== 'corn' && points.length >= 2;
    if (allowTrend) {
      var xs = points.map(function (p) { return Number(p.x); });
      var ys = points.map(function (p) { return Number(p.y); });
      var mx = xs.reduce(function (a, b) { return a + b; }, 0) / xs.length;
      var my = ys.reduce(function (a, b) { return a + b; }, 0) / ys.length;
      var num = 0, den = 0;
      for (var i = 0; i < xs.length; i += 1) {
        num += (xs[i] - mx) * (ys[i] - my);
        den += (xs[i] - mx) * (xs[i] - mx);
      }
      if (den > 0) {
        var slope = num / den;
        var intercept = my - slope * mx;
        var minX = Math.min.apply(null, xs);
        var maxX = Math.max.apply(null, xs);
        traces.push({
          x: [minX, maxX], y: [intercept + slope * minX, intercept + slope * maxX],
          mode: 'lines', type: 'scatter', name: 'OLS trend (exploratory)',
          line: {color: '#314438', width: 1.8, dash: 'dash'},
          hoverinfo: 'skip'
        });
      }
    }

    var shapes = [];
    if (!allowTrend && stat.descriptive && stat.descriptive.x_median !== null &&
        stat.descriptive.x_median !== undefined) {
      shapes.push({type: 'line', xref: 'x', yref: 'paper', x0: stat.descriptive.x_median, x1: stat.descriptive.x_median,
        y0: 0, y1: 1, line: {color: 'rgba(49,68,56,0.35)', width: 1, dash: 'dot'}});
      shapes.push({type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: stat.descriptive.y_median, y1: stat.descriptive.y_median,
        line: {color: 'rgba(49,68,56,0.35)', width: 1, dash: 'dot'}});
    }

    var methodText = String(stat.method || '').replace(/_/g, ' ');
    var annotation = stat.pearson_r !== null && stat.pearson_r !== undefined &&
      stat.method === 'exploratory_correlation' ?
      ('Exploratory n=' + stat.n + ' · Pearson r = ' + fmt(stat.pearson_r, 2, true)) :
      ('Descriptive only · n=' + stat.n + ' · ' + methodText);

    var layout = {
      height: 500, margin: {l: 58, r: 20, t: 42, b: 52},
      paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
      font: {family: "Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif", size: 11, color: '#1f2a24'},
      hoverlabel: {bgcolor: '#ffffff', bordercolor: '#d6dfd8', font: {size: 11, color: '#1f2a24'}},
      showlegend: true,
      legend: {orientation: 'h', x: 0, y: 1.12, xanchor: 'left', yanchor: 'bottom', font: {size: 10, color: '#5d6b61'}},
      shapes: shapes,
      annotations: [{text: annotation, x: 0, y: 1.22, xref: 'paper', yref: 'paper', showarrow: false,
        xanchor: 'left', font: {size: 10.5, color: '#5d6b61'}}],
      xaxis: {title: {text: pair.x_label, font: {size: 11, color: '#5d6b61'}}, gridcolor: 'rgba(31,42,36,0.08)',
        zeroline: false, tickfont: {size: 10, color: '#5d6b61'}},
      yaxis: {title: {text: pair.y_label, font: {size: 11, color: '#5d6b61'}}, gridcolor: 'rgba(31,42,36,0.08)',
        zeroline: false, tickfont: {size: 10, color: '#5d6b61'}}
    };
    window.Plotly.react(plotEl, traces, layout, config);
    summaryEl.innerHTML = summaryHtml(pair, stat, crop);
  }

  window.RCSetRelationshipPair = function (xKey, yKey) {
    if (xKey) { xSelect.value = xKey; }
    if (yKey) { ySelect.value = yKey; }
    render();
  };
  xSelect.addEventListener('change', render);
  ySelect.addEventListener('change', render);
  window.addEventListener('rc-crop-change', render);
  window.addEventListener('rc-field-select', function () { render(); });
  window.RCRefreshRelationship = render;
  render();
})();
"""
