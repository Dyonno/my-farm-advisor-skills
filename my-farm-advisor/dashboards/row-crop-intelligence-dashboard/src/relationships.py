"""Exploratory relationships, sensitivity checks, and hypothesis verdicts.

The module enforces sample-size guardrails explicitly:

* >= 6 complete pairs: Pearson/Spearman plus leave-one-out and low-confidence checks
* 4-5 complete pairs: descriptive scatter and medians only
* < 4 complete pairs: descriptive summaries only
* Corn (n=3): descriptive comparisons only, never a crop-specific correlation

No variable-importance ranking is produced.  Each hypothesis receives a
transparent verdict: Supported, Partially supported, Unsupported, or
Insufficient evidence.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

MIN_CORRELATION_N = 6
MIN_LOO_N = 7
MEANINGFUL_R = 0.20

X_VARIABLES: list[tuple[str, str, str]] = [
    ("soil_health_score", "Soil Health Score (0–100)", "Soil Health Score"),
    ("total_aws_inches", "Available water capacity (in)", "AWC"),
    ("avg_om_pct", "Organic matter (%)", "Organic matter"),
    ("avg_ph", "Soil pH", "Soil pH"),
    ("avg_cec", "Cation exchange capacity", "CEC"),
    ("drainage_score", "Drainage component score (0–100)", "Drainage score"),
    ("slope_percent_p50", "Median slope (%)", "Median slope"),
    ("within_field_iqr_ndvi", "Within-field NDVI IQR", "Within-field NDVI IQR"),
    ("persistent_low_pct", "Persistent low-canopy area (%)", "Persistent low area"),
    ("stress_induced_low_pct", "Stress-induced low-canopy area (%)", "Stress-induced low area"),
]

Y_VARIABLES: list[tuple[str, str, str]] = [
    ("crop_peak_ndvi_dev", "Crop-relative peak NDVI deviation", "Crop-relative peak NDVI"),
    ("crop_season_mean_ndvi_dev", "Crop-relative season-mean deviation", "Crop-relative season mean"),
    ("peak_ndvi", "Peak NDVI (2023 scene mean)", "Peak NDVI"),
    ("season_mean_ndvi", "Season mean NDVI", "Season mean NDVI"),
    ("post_peak_decline_per_30d", "Post-peak NDVI decline per 30 days", "Post-peak decline / 30 d"),
    ("canopy_persistence_days", "Canopy persistence (days ≥80% of peak)", "Canopy persistence (days)"),
    ("within_field_iqr_ndvi", "Within-field NDVI IQR", "Within-field NDVI IQR"),
    ("persistent_low_pct", "Persistent low-canopy area (%)", "Persistent low area (%)"),
]

DEFAULT_X = "soil_health_score"
DEFAULT_Y = "crop_peak_ndvi_dev"


def _corr(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 2 or np.std(x) == 0 or np.std(y) == 0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def _rank(values: np.ndarray) -> np.ndarray:
    return pd.Series(values).rank(method="average").to_numpy(dtype=float)


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    return _corr(_rank(x), _rank(y))


def _method_for(n: int, crop: str | None) -> tuple[str, str]:
    if crop and str(crop).strip().lower() == "corn":
        return (
            "descriptive_only",
            "Corn has n=3; descriptive comparison only — no correlation or trend line.",
        )
    if n >= MIN_CORRELATION_N:
        return (
            "exploratory_correlation",
            f"{n} complete pairs; exploratory correlation with sensitivity checks.",
        )
    if n >= 4:
        return (
            "descriptive_scatter",
            f"{n} complete pairs; descriptive scatter/medians only (correlation requires ≥{MIN_CORRELATION_N}).",
        )
    return (
        "descriptive_summary",
        f"{n} complete pairs; descriptive summary only (correlation requires ≥{MIN_CORRELATION_N}).",
    )


def _empty_stat(x_key: str, y_key: str, crop: str | None, n: int) -> dict[str, Any]:
    method, note = _method_for(n, crop)
    return {
        "x": x_key,
        "y": y_key,
        "crop": crop or "All crops",
        "n": int(n),
        "method": method,
        "method_note": note,
        "pearson_r": None,
        "spearman_rho": None,
        "r_squared": None,
        "sufficient_for_correlation": bool(method == "exploratory_correlation"),
        "leave_one_out": {},
        "exclude_low_confidence": {},
        "descriptive": {},
    }


def describe_pair(
    frame: pd.DataFrame,
    x_key: str,
    y_key: str,
    *,
    crop: str | None = None,
    include_points: bool = False,
) -> dict[str, Any]:
    """Compute one pair's evidence under the sample-size guardrails."""
    if frame.empty or x_key not in frame.columns or y_key not in frame.columns:
        return _empty_stat(x_key, y_key, crop, 0)
    work = frame.copy()
    if crop and str(crop) != "All crops":
        work = work.loc[work["crop_name"].astype(str) == str(crop)].copy()
    work["_x"] = pd.to_numeric(work[x_key], errors="coerce")
    work["_y"] = pd.to_numeric(work[y_key], errors="coerce")
    work = work.loc[np.isfinite(work["_x"]) & np.isfinite(work["_y"])].copy()
    n = len(work)
    result = _empty_stat(x_key, y_key, crop, n)

    if n:
        x = work["_x"].to_numpy(dtype=float)
        y = work["_y"].to_numpy(dtype=float)
        result["descriptive"] = {
            "x_median": float(np.median(x)),
            "y_median": float(np.median(y)),
            "x_min": float(np.min(x)),
            "x_max": float(np.max(x)),
            "y_min": float(np.min(y)),
            "y_max": float(np.max(y)),
        }
        low_med = work.loc[work["_x"] <= np.median(x)]
        high_med = work.loc[work["_x"] > np.median(x)]
        result["descriptive"]["y_median_low_x_half"] = (
            float(low_med["_y"].median()) if len(low_med) else None
        )
        result["descriptive"]["y_median_high_x_half"] = (
            float(high_med["_y"].median()) if len(high_med) else None
        )

    if n >= MIN_CORRELATION_N and not (crop and str(crop).lower() == "corn"):
        r = _corr(x, y)
        rho = _spearman(x, y)
        result["pearson_r"] = round(float(r), 4) if np.isfinite(r) else None
        result["spearman_rho"] = round(float(rho), 4) if np.isfinite(rho) else None
        result["r_squared"] = round(float(r * r), 4) if np.isfinite(r) else None

        if n >= MIN_LOO_N:
            loo: list[dict[str, Any]] = []
            for idx in range(n):
                mask = np.ones(n, dtype=bool)
                mask[idx] = False
                value = _corr(x[mask], y[mask])
                if np.isfinite(value):
                    loo.append(
                        {
                            "excluded_field": str(work.iloc[idx]["field_slug"]),
                            "r": float(value),
                        }
                    )
            if loo:
                values = [item["r"] for item in loo]
                most = max(loo, key=lambda item: abs(item["r"] - float(r)))
                result["leave_one_out"] = {
                    "available": True,
                    "min_r": round(float(min(values)), 4),
                    "max_r": round(float(max(values)), 4),
                    "span": round(float(max(values) - min(values)), 4),
                    "most_influential_field": most["excluded_field"],
                    "most_influential_r": round(float(most["r"]), 4),
                    "sign_stable": bool(
                        all(value > 0 for value in values)
                        or all(value < 0 for value in values)
                    ),
                    "notable_shift": bool(abs(most["r"] - float(r)) >= 0.20),
                }
        if "observation_confidence" in work.columns:
            low = work["observation_confidence"].astype(str).str.lower() == "low"
            kept = work.loc[~low]
            excluded = work.loc[low, "field_slug"].astype(str).tolist()
            info: dict[str, Any] = {
                "available": False,
                "excluded_fields": excluded,
                "remaining_n": int(len(kept)),
            }
            if len(kept) >= MIN_CORRELATION_N:
                kept_r = _corr(
                    kept["_x"].to_numpy(dtype=float),
                    kept["_y"].to_numpy(dtype=float),
                )
                info.update(
                    {
                        "available": True,
                        "r": round(float(kept_r), 4) if np.isfinite(kept_r) else None,
                        "sign_changed": bool(
                            np.isfinite(kept_r)
                            and np.isfinite(r)
                            and np.sign(kept_r) != np.sign(r)
                        ),
                    }
                )
            result["exclude_low_confidence"] = info

    if include_points:
        points: list[dict[str, Any]] = []
        for _, p in work.iterrows():
            points.append(
                {
                    "field_slug": str(p.get("field_slug", "")),
                    "crop": str(p.get("crop_name", "Unknown")),
                    "x": float(p["_x"]),
                    "y": float(p["_y"]),
                    "confidence": str(p.get("observation_confidence", "n/a")),
                    "peak_ndvi": float(p["peak_ndvi"])
                    if pd.notna(p.get("peak_ndvi"))
                    else None,
                }
            )
        result["points"] = points
    return result


def _pair_key(x_key: str, y_key: str) -> str:
    return f"{x_key}__{y_key}"


def build_relationship_matrix(fields: pd.DataFrame) -> dict[str, Any]:
    """Compute every selectable X/Y pair plus crop-specific guardrails."""
    if fields.empty:
        return {"pairs": {}, "x_variables": [], "y_variables": [], "default_x": DEFAULT_X, "default_y": DEFAULT_Y}
    frames = fields.copy()
    crop_values = [
        str(crop)
        for crop in frames["crop_name"].fillna("Unknown").astype(str).unique()
        if str(crop) not in {"Unknown", "nan", ""}
    ]
    # Stable agronomic ordering: Corn and Soybeans first when present.
    crop_values = sorted(
        crop_values, key=lambda crop: (0 if crop == "Soybeans" else 1 if crop == "Corn" else 2, crop)
    )
    pairs: dict[str, Any] = {}
    for x_key, x_label, x_short in X_VARIABLES:
        if x_key not in frames.columns:
            continue
        for y_key, y_label, y_short in Y_VARIABLES:
            if y_key not in frames.columns:
                continue
            stat = describe_pair(frames, x_key, y_key, crop=None, include_points=True)
            by_crop: dict[str, Any] = {}
            for crop in crop_values:
                by_crop[crop] = describe_pair(
                    frames, x_key, y_key, crop=crop, include_points=False
                )
            stat["x_label"] = x_label
            stat["y_label"] = y_label
            stat["x_short"] = x_short
            stat["y_short"] = y_short
            stat["by_crop"] = by_crop
            pairs[_pair_key(x_key, y_key)] = stat
    return {
        "pairs": pairs,
        "x_variables": [
            {"key": key, "label": label, "short": short}
            for key, label, short in X_VARIABLES
            if key in frames.columns
        ],
        "y_variables": [
            {"key": key, "label": label, "short": short}
            for key, label, short in Y_VARIABLES
            if key in frames.columns
        ],
        "crops": crop_values,
        "default_x": DEFAULT_X if DEFAULT_X in frames.columns else (X_VARIABLES[0][0] if X_VARIABLES else ""),
        "default_y": DEFAULT_Y if DEFAULT_Y in frames.columns else (Y_VARIABLES[0][0] if Y_VARIABLES else ""),
        "min_correlation_n": MIN_CORRELATION_N,
        "corn_rule": "Corn has n=3; crop-specific correlation and trend lines are suppressed.",
    }


def _signal(
    stat: dict[str, Any] | None,
    expected_sign: int,
    label: str,
    *,
    crop: str = "All fields",
) -> dict[str, Any] | None:
    if not stat or stat.get("pearson_r") is None:
        return None
    r = float(stat["pearson_r"])
    outcome = "neutral"
    if abs(r) >= MEANINGFUL_R:
        outcome = "support" if np.sign(r) == expected_sign else "oppose"
    loo = stat.get("leave_one_out") or {}
    sensitivity = stat.get("exclude_low_confidence") or {}
    sensitive = False
    if loo.get("available") and loo.get("sign_stable") is False:
        sensitive = True
    if sensitivity.get("available") and sensitivity.get("sign_changed"):
        sensitive = True
    return {
        "label": label,
        "crop": crop,
        "stat": stat,
        "r": r,
        "n": int(stat.get("n", 0)),
        "expected_sign": int(expected_sign),
        "outcome": outcome,
        "sensitive": bool(sensitive),
    }


def _signal_text(signal: dict[str, Any]) -> str:
    stat = signal["stat"]
    parts = [
        f"{signal['label']} ({signal['crop']}): r = {signal['r']:+.2f}, n = {signal['n']}"
    ]
    loo = stat.get("leave_one_out") or {}
    if loo.get("available"):
        parts.append(
            f"leave-one-out r {loo['min_r']:+.2f} to {loo['max_r']:+.2f} "
            f"(most influential: {loo['most_influential_field']}, r = {loo['most_influential_r']:+.2f})"
        )
    sensitivity = stat.get("exclude_low_confidence") or {}
    if sensitivity.get("available"):
        parts.append(
            f"excluding low-confidence field(s) r = {sensitivity.get('r'):+.2f}"
        )
        if sensitivity.get("sign_changed"):
            parts.append("sign flips — sensitive")
    elif sensitivity and sensitivity.get("excluded_fields"):
        parts.append("low-confidence exclusion leaves <6 pairs — sensitivity test unavailable")
    if signal["sensitive"]:
        parts.append("direction sensitive to one field")
    return "; ".join(parts)


def _directional_verdict(
    signals: list[dict[str, Any]],
    *,
    hypothesis_id: str,
    title: str,
    question: str,
    sample_note: str,
    caveats: list[str],
    support_needed: int = 2,
) -> dict[str, Any]:
    valid = [signal for signal in signals if signal is not None]
    supports = [signal for signal in valid if signal["outcome"] == "support"]
    opposes = [signal for signal in valid if signal["outcome"] == "oppose"]
    neutral = [signal for signal in valid if signal["outcome"] == "neutral"]
    robust_supports = [signal for signal in supports if not signal["sensitive"]]

    if not valid:
        verdict = "Insufficient evidence"
        confidence = "Insufficient"
        summary = "No relationship met the minimum sample-size rule for this hypothesis."
    elif supports and not opposes:
        if len(supports) >= support_needed and len(robust_supports) >= 1:
            verdict = "Supported"
            confidence = "Moderate" if len(robust_supports) >= 2 else "Moderate–low"
            summary = "Directional relationships agree and survive at least one sensitivity check."
        else:
            verdict = "Partially supported"
            confidence = "Low–moderate"
            summary = "Directional evidence exists but is limited or sensitive to individual fields."
    elif opposes and not supports:
        verdict = "Unsupported"
        confidence = "Moderate" if len(valid) >= support_needed else "Low"
        summary = "Available evidence points in the opposite direction to the hypothesis."
    elif supports and opposes:
        verdict = "Partially supported" if len(supports) >= len(opposes) else "Unsupported"
        confidence = "Low"
        summary = "Evidence is mixed across metrics or crop subsets."
    else:
        verdict = "Unsupported"
        confidence = "Low"
        summary = "Adequate pairs exist, but no meaningful directional relationship was detected."

    evidence = [_signal_text(signal) for signal in valid]
    if neutral:
        evidence.append(
            "Weak/no directional signal (|r| < 0.20): "
            + ", ".join(signal["label"] for signal in neutral)
        )
    return {
        "id": hypothesis_id,
        "title": title,
        "question": question,
        "verdict": verdict,
        "confidence": confidence,
        "summary": summary,
        "sample_note": sample_note,
        "evidence": evidence,
        "caveats": caveats,
        "signals": [
            {
                "label": signal["label"],
                "crop": signal["crop"],
                "r": round(signal["r"], 3),
                "n": signal["n"],
                "outcome": signal["outcome"],
                "sensitive": signal["sensitive"],
            }
            for signal in valid
        ],
        "support_count": len(supports),
        "oppose_count": len(opposes),
    }


def _h1(
    pairs: dict[str, Any],
) -> dict[str, Any]:
    signals: list[dict[str, Any]] = []
    for stat_x, expected, key_y, label in (
        ("total_aws_inches", -1, "post_peak_decline_per_30d", "AWC vs post-peak decline"),
        ("total_aws_inches", 1, "canopy_persistence_days", "AWC vs canopy persistence"),
    ):
        overall = pairs.get(_pair_key(stat_x, key_y))
        signals.append(_signal(overall, expected, label))
        soy = (overall or {}).get("by_crop", {}).get("Soybeans")
        signals.append(_signal(soy, expected, label + " (Soybeans only)", crop="Soybeans"))
    return _directional_verdict(
        signals,
        hypothesis_id="H1",
        title="Greater available water capacity sustained canopy vigour longer",
        question="Did fields with greater AWC show smaller post-peak NDVI declines and longer canopy persistence?",
        sample_note="All fields n=10 exploratory; Soybeans n=7 exploratory; Corn n=3 descriptive only and excluded from crop correlations.",
        caveats=[
            "Post-peak indices depend on sparse scene timing after peak.",
            "Only three distinct seasonal weather profiles exist across fields, limiting independent moisture-stress contrasts.",
        ],
        support_needed=2,
    )


def _h2(pairs: dict[str, Any]) -> dict[str, Any]:
    signals: list[dict[str, Any]] = []
    for key_y, label in (
        ("crop_peak_ndvi_dev", "Soil Health Score vs crop-relative peak NDVI"),
        ("crop_season_mean_ndvi_dev", "Soil Health Score vs crop-relative season mean"),
    ):
        overall = pairs.get(_pair_key("soil_health_score", key_y))
        signals.append(_signal(overall, 1, label))
        soy = (overall or {}).get("by_crop", {}).get("Soybeans")
        signals.append(_signal(soy, 1, label + " (Soybeans only)", crop="Soybeans"))
    return _directional_verdict(
        signals,
        hypothesis_id="H2",
        title="Higher Soil Health Scores translated into stronger canopies",
        question="Did fields with higher composite Soil Health Scores perform better relative to same-crop peers?",
        sample_note="All fields n=10 exploratory; Soybeans n=7 exploratory; Corn n=3 descriptive only and excluded from crop correlations.",
        caveats=[
            "The Soil Health Score is a heuristic index, not a yield or fertility measurement.",
            "Crop-relative performance removes crop-mix effects but sparse scenes can still shift a field's observed peak.",
        ],
        support_needed=2,
    )


def _h3(
    intervals: pd.DataFrame,
    fields: pd.DataFrame,
    weather_context: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate temporal alignment between stress intervals and subsequent decline."""
    caveats = [
        "Post-peak canopy change is compared only between consecutive usable satellite scenes.",
        "A field's weather profile applies to all its intervals; only three distinct seasonal profiles exist across the ten fields.",
        "Temperature thresholds (30/35 °C) are exposure indicators, not crop- and stage-specific heat-stress criteria.",
    ]
    if intervals is None or intervals.empty or "ndvi_change_per_30d" not in intervals.columns:
        return {
            "id": "H3",
            "title": "Heat and rainfall deficits accelerated canopy decline",
            "question": "Did post-peak NDVI decline faster in scene intervals that followed dry periods or ≥35 °C heat exposure?",
            "verdict": "Insufficient evidence",
            "confidence": "Insufficient",
            "summary": "No usable post-peak satellite-weather intervals were available.",
            "sample_note": "Temporal interval assessment; cross-field weather correlations are not used because only three distinct weather profiles exist.",
            "evidence": [],
            "caveats": caveats,
            "signals": [],
        }

    work = intervals.copy()
    work["_rate"] = pd.to_numeric(work["ndvi_change_per_30d"], errors="coerce")
    if "phase" in work.columns:
        work = work.loc[work["phase"].astype(str) == "post_peak"].copy()
    work = work.loc[np.isfinite(work["_rate"])].copy()
    if "field_slug" in work.columns and "observation_confidence" in fields.columns:
        conf_map = fields.set_index("field_slug")["observation_confidence"].to_dict()
        work["_confidence"] = work["field_slug"].map(conf_map).fillna("Unknown")
    else:
        work["_confidence"] = "Unknown"

    def group_effect(frame: pd.DataFrame, flag: str) -> dict[str, Any]:
        f = frame.loc[frame[flag].astype(bool)] if flag in frame.columns else frame.iloc[0:0]
        u = frame.loc[~frame[flag].astype(bool)] if flag in frame.columns else frame
        if len(f) < 2 or len(u) < 2:
            return {"available": False, "n_stressed": len(f), "n_unstressed": len(u)}
        med_f = float(f["_rate"].median())
        med_u = float(u["_rate"].median())
        return {
            "available": True,
            "n_stressed": int(len(f)),
            "n_unstressed": int(len(u)),
            "median_change_stressed": med_f,
            "median_change_unstressed": med_u,
            "decline_acceleration": float(med_u - med_f),
        }

    overall = group_effect(work, "stressed")
    dry = group_effect(work, "dry_stress")
    heat = group_effect(work, "heat_stress")
    high_conf = work.loc[work["_confidence"].astype(str).str.lower() != "low"].copy()
    sensitivity = group_effect(high_conf, "stressed")
    n_post = int(len(work))
    n_fields = int(work["field_slug"].nunique()) if "field_slug" in work.columns else 0

    valid = bool(overall.get("available")) and n_post >= MIN_CORRELATION_N

    # Stage/timing check: early post-peak intervals tend to start at much higher
    # NDVI and may have no unstressed counterpart, confounding weather exposure
    # with normal senescence.
    phenology_confounded = False
    phenology_note = ""
    if overall.get("available") and "start_ndvi" in work.columns and "interval_start" in work.columns:
        stressed_frame = work.loc[work["stressed"].astype(bool)]
        unstressed_frame = work.loc[~work["stressed"].astype(bool)]
        if len(stressed_frame) >= 2 and len(unstressed_frame) >= 2:
            start_med_s = float(pd.to_numeric(stressed_frame["start_ndvi"], errors="coerce").median())
            start_med_u = float(pd.to_numeric(unstressed_frame["start_ndvi"], errors="coerce").median())
            date_s = pd.to_datetime(stressed_frame["interval_start"], errors="coerce").median()
            date_u = pd.to_datetime(unstressed_frame["interval_start"], errors="coerce").median()
            if pd.notna(date_s) and pd.notna(date_u):
                day_gap = abs((date_s - date_u).days)
                if abs(start_med_s - start_med_u) >= 0.25 or day_gap >= 30:
                    phenology_confounded = True
                    high_start = work.loc[
                        pd.to_numeric(work["start_ndvi"], errors="coerce") > 0.25
                    ]
                    all_high_stressed = (
                        not high_start.empty and bool(high_start["stressed"].astype(bool).all())
                    )
                    phenology_note = (
                        f"Stage/timing check: stressed intervals start at median NDVI {start_med_s:.2f} "
                        f"(median start {date_s:%b %d}) vs {start_med_u:.2f} "
                        f"({date_u:%b %d}) for unstressed intervals; "
                        + (
                            "all intervals starting above 0.25 NDVI were stressed, so no early post-peak unstressed control exists."
                            if all_high_stressed
                            else "the contrast is partly confounded with canopy stage and season timing."
                        )
                    )

    evidence: list[str] = [
        f"{n_post} post-peak scene interval(s) across {n_fields} field(s) met the ≥{MIN_CORRELATION_N} interval rule."
    ]
    if phenology_note:
        evidence.append(phenology_note)
    if overall.get("available"):
        evidence.append(
            "Stressed intervals median NDVI change "
            f"{overall['median_change_stressed']:+.3f}/30 d (n={overall['n_stressed']}) vs "
            f"{overall['median_change_unstressed']:+.3f}/30 d unstressed (n={overall['n_unstressed']})"
        )
    if dry.get("available"):
        evidence.append(
            "Dry-stress intervals: median change "
            f"{dry['median_change_stressed']:+.3f}/30 d vs {dry['median_change_unstressed']:+.3f}/30 d; "
            f"acceleration {dry['decline_acceleration']:+.3f}"
        )
    if heat.get("available"):
        evidence.append(
            "Heat-exposure intervals: median change "
            f"{heat['median_change_stressed']:+.3f}/30 d vs {heat['median_change_unstressed']:+.3f}/30 d; "
            f"acceleration {heat['decline_acceleration']:+.3f}"
        )
    if sensitivity.get("available"):
        evidence.append(
            "Excluding low-confidence fields: stressed "
            f"{sensitivity['median_change_stressed']:+.3f}/30 d vs unstressed "
            f"{sensitivity['median_change_unstressed']:+.3f}/30 d "
            f"(acceleration {sensitivity['decline_acceleration']:+.3f})"
        )
    else:
        evidence.append("Low-confidence exclusion sensitivity unavailable after sample-size filtering.")

    baseline = weather_context.get("baseline", {}) if isinstance(weather_context, dict) else {}
    target = baseline.get("target", {}) if isinstance(baseline, dict) else {}
    if target:
        evidence.append(
            f"Season context: precipitation {target.get('precip_mm', float('nan')):.0f} mm "
            f"({target.get('precip_anomaly_pct', float('nan')):+.1f}% vs 5-year reference); "
            f"≥35 °C days {target.get('extreme_heat_days', float('nan')):.1f} vs "
            f"{baseline.get('extreme_heat_days_mean', float('nan')):.1f} reference mean."
        )

    if not valid:
        verdict = "Insufficient evidence"
        confidence = "Insufficient"
        summary = "Too few post-peak intervals with contrasting stress exposure to test the hypothesis."
    else:
        accel = overall["decline_acceleration"]
        accel_sens = sensitivity.get("decline_acceleration") if sensitivity.get("available") else None
        dry_accel = dry.get("decline_acceleration") if dry.get("available") else None
        heat_accel = heat.get("decline_acceleration") if heat.get("available") else None
        if accel >= 0.02:
            stressor_agree = sum(
                1 for value in (dry_accel, heat_accel) if value is not None and value >= 0.01
            )
            if phenology_confounded:
                verdict = "Partially supported"
                confidence = "Low"
                summary = (
                    "Post-peak decline was faster in stressed intervals, but stressed intervals occur earlier "
                    "at higher NDVI and all early post-peak intervals were stressed; the faster decline cannot "
                    "be cleanly separated from normal canopy senescence with these scenes."
                )
            elif stressor_agree >= 2 and (accel_sens is None or accel_sens > 0):
                verdict = "Supported"
                confidence = "Moderate–low"
                summary = "Stressed intervals consistently showed faster post-peak canopy decline, including dry and heat subsets."
            else:
                verdict = "Partially supported"
                confidence = "Low–moderate"
                summary = "Post-peak decline was faster in stressed intervals, but evidence is not consistent across both stressors or sensitivity checks."
        elif accel <= -0.02:
            verdict = "Unsupported"
            confidence = "Low–moderate"
            summary = "Stressed intervals did not show faster post-peak decline; the observed difference was in the opposite direction."
        else:
            # Mixed evidence may still be partially consistent when one stressor agrees.
            stressor_support = [
                value for value in (dry_accel, heat_accel) if value is not None and value >= 0.02
            ]
            stressor_oppose = [
                value for value in (dry_accel, heat_accel) if value is not None and value <= -0.02
            ]
            if stressor_support and not stressor_oppose:
                verdict = "Partially supported"
                confidence = "Low"
                summary = "One stressor subset showed faster decline, but the combined interval contrast was small."
            else:
                verdict = "Unsupported"
                confidence = "Low"
                summary = "With adequate post-peak intervals, no meaningful acceleration of canopy decline was detected."

    return {
        "id": "H3",
        "title": "Heat and rainfall deficits accelerated canopy decline",
        "question": "Did post-peak NDVI decline faster in scene intervals that followed dry periods or ≥35 °C heat exposure?",
        "verdict": verdict,
        "confidence": confidence,
        "summary": summary,
        "sample_note": (
            "Temporal, event-aligned assessment of consecutive post-peak scene intervals. "
            "Cross-field weather correlations are suppressed because only "
            f"{weather_context.get('profile_count', 'few')} distinct seasonal weather profiles exist across fields."
        ),
        "evidence": evidence,
        "caveats": caveats,
        "signals": [],
        "interval_stats": {
            "overall": overall,
            "dry": dry,
            "heat": heat,
            "sensitivity_excluding_low_confidence": sensitivity,
            "n_intervals": n_post,
            "n_fields": n_fields,
            "phenology_confounded": bool(phenology_confounded),
            "phenology_note": phenology_note,
        },
    }


def _h4(pairs: dict[str, Any]) -> dict[str, Any]:
    signals: list[dict[str, Any]] = []
    for key_y, label in (
        ("within_field_iqr_ndvi", "Within-field IQR vs crop-relative peak NDVI"),
        ("persistent_low_pct", "Persistent low-canopy area vs crop-relative peak NDVI"),
    ):
        overall = pairs.get(_pair_key(key_y, "crop_peak_ndvi_dev"))
        signals.append(_signal(overall, -1, label))
        soy = (overall or {}).get("by_crop", {}).get("Soybeans")
        signals.append(_signal(soy, -1, label + " (Soybeans only)", crop="Soybeans"))
    return _directional_verdict(
        signals,
        hypothesis_id="H4",
        title="Better-performing fields showed less within-field canopy variability",
        question="Did fields with stronger crop-relative performance have lower within-field NDVI IQR and less persistent low-canopy area?",
        sample_note="Spatial metrics require aligned multi-scene rasters; all fields and Soybeans follow the ≥6-pair rule, Corn is descriptive only.",
        caveats=[
            "Within-field persistence requires at least three canopy-developed, aligned observations.",
            "Spatial patterns are not yet matched to high-resolution soil rasters; soil context remains field-level.",
        ],
        support_needed=2,
    )


def evaluate_hypotheses(
    fields: pd.DataFrame,
    matrix: dict[str, Any],
    weather_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return deterministic verdicts for H1-H4."""
    pairs = matrix.get("pairs", {}) if isinstance(matrix, dict) else {}
    weather_context = weather_context or {}
    intervals = weather_context.get("intervals")
    return [
        _h1(pairs),
        _h2(pairs),
        _h3(intervals if isinstance(intervals, pd.DataFrame) else pd.DataFrame(), fields, weather_context),
        _h4(pairs),
    ]


def relationship_rows(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten matrix results into a CSV-friendly sensitivity summary."""
    rows: list[dict[str, Any]] = []
    for key, stat in (matrix.get("pairs") or {}).items():
        loo = stat.get("leave_one_out") or {}
        sens = stat.get("exclude_low_confidence") or {}
        rows.append(
            {
                "pair": key,
                "x": stat.get("x"),
                "y": stat.get("y"),
                "crop": "All crops",
                "n": stat.get("n"),
                "method": stat.get("method"),
                "pearson_r": stat.get("pearson_r"),
                "spearman_rho": stat.get("spearman_rho"),
                "loo_min_r": loo.get("min_r"),
                "loo_max_r": loo.get("max_r"),
                "loo_most_influential_field": loo.get("most_influential_field"),
                "loo_most_influential_r": loo.get("most_influential_r"),
                "exclude_low_confidence_r": sens.get("r"),
                "exclude_low_confidence_sign_changed": sens.get("sign_changed"),
            }
        )
        for crop, crop_stat in (stat.get("by_crop") or {}).items():
            rows.append(
                {
                    "pair": key,
                    "x": stat.get("x"),
                    "y": stat.get("y"),
                    "crop": crop,
                    "n": crop_stat.get("n"),
                    "method": crop_stat.get("method"),
                    "pearson_r": crop_stat.get("pearson_r"),
                    "spearman_rho": crop_stat.get("spearman_rho"),
                    "loo_min_r": None,
                    "loo_max_r": None,
                    "loo_most_influential_field": None,
                    "loo_most_influential_r": None,
                    "exclude_low_confidence_r": None,
                    "exclude_low_confidence_sign_changed": None,
                }
            )
    return rows


def key_sensitivity_findings(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the small set of findings surfaced next to charts and hypotheses."""
    pairs = matrix.get("pairs") or {}
    wanted = [
        ("avg_om_pct", "peak_ndvi", "Organic matter vs peak NDVI"),
        ("soil_health_score", "crop_peak_ndvi_dev", "Soil Health Score vs crop-relative peak"),
        ("total_aws_inches", "post_peak_decline_per_30d", "AWC vs post-peak decline"),
        ("within_field_iqr_ndvi", "crop_peak_ndvi_dev", "Within-field IQR vs crop-relative peak"),
        ("persistent_low_pct", "crop_peak_ndvi_dev", "Persistent low area vs crop-relative peak"),
    ]
    findings: list[dict[str, Any]] = []
    for x_key, y_key, label in wanted:
        stat = pairs.get(_pair_key(x_key, y_key))
        if not stat:
            continue
        loo = stat.get("leave_one_out") or {}
        sens = stat.get("exclude_low_confidence") or {}
        findings.append(
            {
                "label": label,
                "x": x_key,
                "y": y_key,
                "n": stat.get("n"),
                "method": stat.get("method"),
                "pearson_r": stat.get("pearson_r"),
                "spearman_rho": stat.get("spearman_rho"),
                "loo_min_r": loo.get("min_r"),
                "loo_max_r": loo.get("max_r"),
                "most_influential_field": loo.get("most_influential_field"),
                "most_influential_r": loo.get("most_influential_r"),
                "exclude_low_confidence_r": sens.get("r"),
                "exclude_low_confidence_excluded": sens.get("excluded_fields", []),
                "sign_changed": sens.get("sign_changed"),
                "fragile": bool(
                    (loo.get("sign_stable") is False)
                    or (loo.get("notable_shift"))
                    or sens.get("sign_changed")
                ),
            }
        )
    return findings
