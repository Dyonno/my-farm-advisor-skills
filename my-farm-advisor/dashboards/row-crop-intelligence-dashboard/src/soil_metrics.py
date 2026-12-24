"""Transparent Soil Health Score (0-100) for grower-level comparison.

The score is a heuristic screening index built from SSURGO soil properties and
DEM terrain derivatives. It is intentionally simple, weighted, and shown in
full on the dashboard so a grower or agronomist can inspect every component.

Weights sum to 1.0. Each component is normalized to 0-100 before weighting:

    organic matter (25%)  clip((OM% - 1) / 5) * 100
    pH (15%)              100 between pH 6.0 and 7.0, linear decline to 0 at 4.5 / 8.5
    AWC (20%)             clip((AWC in - 2) / 8) * 100
    CEC (15%)             clip((CEC - 5) / 25) * 100
    drainage (10%)        class mapping (poorly drained = 55, well drained = 95)
    erosion risk (7.5%)   slight/none = 100, moderate = 70, severe = 35
    slope (7.5%)          100 at <= 1% median slope, -15 points per point above 1%

A missing component is omitted and the remaining weights are renormalized, so
partial data never silently produces a zero score.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

COMPONENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "organic_matter",
        "label": "Organic matter",
        "short_label": "Organic\nmatter",
        "weight": 0.25,
        "raw_column": "avg_om_pct",
        "raw_label": "Organic matter (%)",
        "score_column": "organic_matter_score",
        "normalization": "clip((OM% - 1) / 5, 0, 1) × 100 (1% = 0; 6%+ = 100)",
        "color": "#6b8f4e",
    },
    {
        "key": "ph",
        "label": "pH",
        "short_label": "pH",
        "weight": 0.15,
        "raw_column": "avg_ph",
        "raw_label": "pH",
        "score_column": "ph_score",
        "normalization": "100 between pH 6.0 and 7.0; linear decline to 0 at 4.5 or 8.5",
        "color": "#d0a13f",
    },
    {
        "key": "awc",
        "label": "Available water capacity",
        "short_label": "AWC",
        "weight": 0.20,
        "raw_column": "total_aws_inches",
        "raw_label": "AWC (in)",
        "score_column": "awc_score",
        "normalization": "clip((AWC in - 2) / 8, 0, 1) × 100 (2 in = 0; 10+ in = 100)",
        "color": "#4d8fa8",
    },
    {
        "key": "cec",
        "label": "Cation exchange capacity",
        "short_label": "CEC",
        "weight": 0.15,
        "raw_column": "avg_cec",
        "raw_label": "CEC (meq/100g)",
        "score_column": "cec_score",
        "normalization": "clip((CEC - 5) / 25, 0, 1) × 100 (5 = 0; 30+ = 100)",
        "color": "#8b7bb0",
    },
    {
        "key": "drainage",
        "label": "Drainage class",
        "short_label": "Drainage",
        "weight": 0.10,
        "raw_column": "drainage_class",
        "raw_label": "Drainage",
        "score_column": "drainage_score",
        "normalization": "Well drained 95; moderately well 85; somewhat poorly 70; poorly 55; excessively 70; unknown 60",
        "color": "#7aa6c2",
    },
    {
        "key": "erosion",
        "label": "Erosion risk",
        "short_label": "Erosion",
        "weight": 0.075,
        "raw_column": "erosion_risk",
        "raw_label": "Erosion risk",
        "score_column": "erosion_score",
        "normalization": "Slight/none 100; moderate 70; severe 35; unknown 60",
        "color": "#c47c5a",
    },
    {
        "key": "slope",
        "label": "Slope (median)",
        "short_label": "Slope",
        "weight": 0.075,
        "raw_column": "slope_percent_p50",
        "raw_label": "Median slope (%)",
        "score_column": "slope_score",
        "normalization": "clip(100 - max(0, slope% - 1) × 15, 0, 100)",
        "color": "#a08963",
    },
)

DRAINAGE_SCORES = {
    "well drained": 95.0,
    "moderately well drained": 85.0,
    "somewhat poorly drained": 70.0,
    "poorly drained": 55.0,
    "excessively drained": 70.0,
    "somewhat excessively drained": 75.0,
    "unknown": 60.0,
}
EROSION_SCORES = {
    "none": 100.0,
    "slight": 100.0,
    "low": 100.0,
    "moderate": 70.0,
    "high": 50.0,
    "severe": 35.0,
    "unknown": 60.0,
}


def _clip_score(value: float) -> float:
    return float(np.clip(value, 0.0, 100.0))


def _valid_number(value: Any) -> bool:
    if value is None:
        return False
    try:
        return bool(np.isfinite(float(value)))
    except (TypeError, ValueError):
        return False


def organic_matter_score(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    return _clip_score((float(value) - 1.0) / 5.0 * 100.0)


def ph_score(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    ph = float(value)
    if 6.0 <= ph <= 7.0:
        return 100.0
    if ph < 6.0:
        return _clip_score(100.0 - (6.0 - ph) / 1.5 * 100.0)
    return _clip_score(100.0 - (ph - 7.0) / 1.5 * 100.0)


def awc_score(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    return _clip_score((float(value) - 2.0) / 8.0 * 100.0)


def cec_score(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    return _clip_score((float(value) - 5.0) / 25.0 * 100.0)


def drainage_score(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip().lower()
    if not text or text == "nan":
        return None
    return DRAINAGE_SCORES.get(text, 60.0)


def erosion_score(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip().lower()
    if not text or text == "nan":
        return None
    return EROSION_SCORES.get(text, 60.0)


def slope_score(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    slope = float(value)
    return _clip_score(100.0 - max(0.0, slope - 1.0) * 15.0)


SCORERS = {
    "organic_matter": organic_matter_score,
    "ph": ph_score,
    "awc": awc_score,
    "cec": cec_score,
    "drainage": drainage_score,
    "erosion": erosion_score,
    "slope": slope_score,
}


def compute_soil_health(frame: pd.DataFrame) -> pd.DataFrame:
    """Attach component scores, weighted points, total score, and limiting factor.

    `frame` is expected to contain `field_slug` plus any of the raw columns in
    `COMPONENT_SPECS`. Rows with no soil/terrain values return a NaN score and
    no limiting component instead of raising.
    """
    if frame.empty:
        output = frame.copy()
        for spec in COMPONENT_SPECS:
            output[spec["score_column"]] = pd.Series(dtype="float64")
            output[f"{spec['key']}_points"] = pd.Series(dtype="float64")
        output["soil_health_score"] = pd.Series(dtype="float64")
        output["soil_health_coverage_pct"] = pd.Series(dtype="float64")
        output["limiting_component"] = pd.Series(dtype="object")
        output["limiting_component_score"] = pd.Series(dtype="float64")
        output["largest_score_limitation"] = pd.Series(dtype="object")
        output["largest_score_gap_points"] = pd.Series(dtype="float64")
        output["total_weighted_gap_points"] = pd.Series(dtype="float64")
        output["second_score_limitation"] = pd.Series(dtype="object")
        output["second_score_gap_points"] = pd.Series(dtype="float64")
        return output

    output = frame.copy()
    for spec in COMPONENT_SPECS:
        raw_column = spec["raw_column"]
        if raw_column not in output.columns:
            output[raw_column] = np.nan
        scorer = SCORERS[spec["key"]]
        output[spec["score_column"]] = output[raw_column].map(scorer).astype("float64")
        output[f"{spec['key']}_points"] = output[spec["score_column"]] * spec["weight"]
        # A weight gap isolates how many score points this component removes from 100.
        output[f"{spec['key']}_gap_points"] = (
            (100.0 - output[spec["score_column"]]) * spec["weight"]
        )

    totals: list[float] = []
    coverages: list[float] = []
    limiting_labels: list[str] = []
    limiting_scores: list[float] = []
    top_gaps: list[float] = []
    total_gaps: list[float] = []
    second_labels: list[str] = []
    second_gaps: list[float] = []
    for _, row in output.iterrows():
        available_weight = 0.0
        weighted_sum = 0.0
        gaps: list[tuple[float, str, float]] = []
        for spec in COMPONENT_SPECS:
            score = row[spec["score_column"]]
            if pd.isna(score):
                continue
            available_weight += spec["weight"]
            weighted_sum += spec["weight"] * float(score)
            gap = spec["weight"] * (100.0 - float(score))
            gaps.append((gap, spec["label"], float(score)))
        gaps.sort(key=lambda item: item[0], reverse=True)
        if available_weight <= 0:
            totals.append(float("nan"))
            coverages.append(0.0)
            limiting_labels.append("")
            limiting_scores.append(float("nan"))
            top_gaps.append(float("nan"))
            total_gaps.append(float("nan"))
            second_labels.append("")
            second_gaps.append(float("nan"))
        else:
            totals.append(weighted_sum / available_weight)
            coverages.append(100.0 * available_weight)
            limiting_labels.append(gaps[0][1] if gaps else "")
            limiting_scores.append(gaps[0][2] if gaps else float("nan"))
            top_gaps.append(gaps[0][0] if gaps else float("nan"))
            total_gaps.append(sum(item[0] for item in gaps))
            second_labels.append(gaps[1][1] if len(gaps) > 1 else "")
            second_gaps.append(gaps[1][0] if len(gaps) > 1 else float("nan"))
    output["soil_health_score"] = np.round(totals, 2)
    output["soil_health_coverage_pct"] = np.round(coverages, 1)
    output["limiting_component"] = limiting_labels
    output["limiting_component_score"] = np.round(limiting_scores, 1)
    output["largest_score_limitation"] = limiting_labels
    output["largest_score_gap_points"] = np.round(top_gaps, 2)
    output["total_weighted_gap_points"] = np.round(total_gaps, 2)
    output["second_score_limitation"] = second_labels
    output["second_score_gap_points"] = np.round(second_gaps, 2)
    return output


def component_specs_for_manifest() -> list[dict[str, Any]]:
    """Return a JSON-safe description of the score definition."""
    return [
        {
            "key": spec["key"],
            "label": spec["label"],
            "weight": spec["weight"],
            "weight_pct": round(spec["weight"] * 100.0, 1),
            "raw_column": spec["raw_column"],
            "normalization": spec["normalization"],
        }
        for spec in COMPONENT_SPECS
    ]
