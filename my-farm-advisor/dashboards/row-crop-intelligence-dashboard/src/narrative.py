"""Deterministic interpretation and field-level decision support text.

Narrative copy is generated from computed field metrics, weather anomalies, and
soil components so the dashboard story stays in sync with the tables whenever
the data are regenerated.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _number(value: Any, digits: int = 0) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(number):
        return "n/a"
    return f"{number:,.{digits}f}"


def _signed(value: Any, digits: int = 0, unit: str = "") -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(number):
        return "n/a"
    sign = "+" if number >= 0 else "−"
    return f"{sign}{abs(number):,.{digits}f}{unit}"


def _field_label(field_slug: str) -> str:
    return str(field_slug).replace("-", "-").upper().replace("IA-", "IA-")


def _field_phrase(row: pd.Series) -> str:
    return f"{row['field_slug']} ({row.get('crop_name', 'crop n/a')}, {_number(row.get('peak_ndvi'), 2)} peak NDVI)"


VARIABLE_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("soil_health_score", "Soil Health Score"),
    ("total_aws_inches", "Available water capacity"),
    ("avg_om_pct", "Organic matter"),
    ("avg_ph", "Soil pH"),
    ("season_precip_mm", "Season precipitation"),
    ("season_gdd", "Growing degree days"),
    ("slope_percent_p50", "Median slope"),
)


def _pearson_with_peak(fields: pd.DataFrame, column: str) -> tuple[float, int]:
    if column not in fields.columns or "peak_ndvi" not in fields.columns:
        return np.nan, 0
    pair = fields[[column, "peak_ndvi"]].copy()
    pair[column] = pd.to_numeric(pair[column], errors="coerce")
    pair["peak_ndvi"] = pd.to_numeric(pair["peak_ndvi"], errors="coerce")
    pair = pair.dropna()
    if len(pair) < 3 or pair[column].nunique() < 2 or pair["peak_ndvi"].nunique() < 2:
        return np.nan, int(len(pair))
    corr = pair[column].corr(pair["peak_ndvi"])
    return (float(corr) if pd.notna(corr) else np.nan), int(len(pair))


def build_variable_importance(
    fields: pd.DataFrame,
    target_row: dict[str, Any],
    baseline: dict[str, Any],
    year: int,
) -> dict[str, Any]:
    """Summarize the leading screening variables for the target year."""
    associations: list[dict[str, Any]] = []
    for column, label in VARIABLE_CANDIDATES:
        r, n = _pearson_with_peak(fields, column)
        if np.isfinite(r):
            associations.append(
                {
                    "variable": label,
                    "column": column,
                    "pearson_r": round(r, 3),
                    "n_fields": n,
                    "direction": "positive" if r >= 0 else "negative",
                }
            )
    associations.sort(key=lambda item: abs(item["pearson_r"]), reverse=True)

    limiting_series = fields["limiting_component"].fillna("Unknown")
    counts = limiting_series.value_counts()
    top_limiter = str(counts.index[0]) if not counts.empty else "n/a"
    limiter_count = int(counts.iloc[0]) if not counts.empty else 0

    leading: list[dict[str, Any]] = []
    for item in associations[:3]:
        leading.append(
            {
                **item,
                "evidence": (
                    f"r = {item['pearson_r']:+.2f} with {year} peak NDVI "
                    f"across {item['n_fields']} fields"
                ),
            }
        )
    if top_limiter != "n/a":
        leading.append(
            {
                "variable": top_limiter,
                "column": "limiting_component",
                "pearson_r": None,
                "n_fields": len(fields),
                "evidence": (
                    f"most frequent limiting soil component "
                    f"({limiter_count} of {len(fields)} fields)"
                ),
            }
        )

    return {
        "associations_with_peak_ndvi": associations,
        "most_common_limiting_component": {
            "component": top_limiter,
            "fields": limiter_count,
            "field_count": len(fields),
        },
        "weather_signal": {
            "precip_mm": target_row.get("precip_mm"),
            "precip_anomaly_pct": target_row.get("precip_anomaly_pct"),
            "gdd": target_row.get("gdd"),
            "gdd_anomaly": target_row.get("gdd_anomaly"),
            "extreme_heat_days": target_row.get("extreme_heat_days"),
            "baseline_extreme_heat_days_mean": baseline.get("extreme_heat_days_mean"),
        },
        "leading_variables": leading,
        "caveat": (
            "Across-field correlations and limiter counts are screening "
            "associations, not causal proof or yield estimates."
        ),
    }


def build_field_actions(fields: pd.DataFrame) -> pd.DataFrame:
    """Attach NDVI/soil ranks, priority tier, and concise recommended action."""
    if fields.empty:
        return fields.copy()
    output = fields.copy()
    output["ndvi_rank"] = output["peak_ndvi"].rank(ascending=False, method="min")
    output["soil_rank"] = output["soil_health_score"].rank(ascending=False, method="min")
    output["ndvi_rank"] = output["ndvi_rank"].fillna(len(output) + 1).astype(int)
    output["soil_rank"] = output["soil_rank"].fillna(len(output) + 1).astype(int)

    farm_peak = float(output["peak_ndvi"].mean()) if output["peak_ndvi"].notna().any() else np.nan
    farm_soil = (
        float(output["soil_health_score"].mean())
        if output["soil_health_score"].notna().any()
        else np.nan
    )
    n_fields = len(output)
    bottom_ndvi_cut = n_fields - max(1, round(n_fields * 0.3))
    bottom_soil_cut = n_fields - max(1, round(n_fields * 0.3))

    priorities: list[str] = []
    summaries: list[str] = []
    detailed: list[str] = []
    rationales: list[str] = []
    for _, row in output.iterrows():
        ndvi_rank = int(row["ndvi_rank"])
        soil_rank = int(row["soil_rank"])
        low_ndvi = ndvi_rank > bottom_ndvi_cut
        low_soil = soil_rank > bottom_soil_cut
        weak_awc = pd.notna(row.get("awc_score")) and float(row["awc_score"]) < 55.0
        weak_om = pd.notna(row.get("organic_matter_score")) and float(row["organic_matter_score"]) < 70.0
        erosion_label = str(row.get("erosion_risk", "")).strip().lower()
        slope_value = row.get("slope_percent_p50")
        steeper = (
            pd.notna(slope_value) and float(slope_value) > 2.15
        ) or erosion_label in {"severe", "high"}

        if low_ndvi or low_soil or weak_awc or weak_om:
            priority = (
                "High"
                if (low_ndvi and low_soil)
                or ndvi_rank >= n_fields - 1
                or soil_rank >= n_fields - 1
                else "Medium"
            )
        else:
            priority = "Maintain"

        actions: list[str] = []
        short_actions: list[str] = []
        reasons: list[str] = []
        if priority == "Maintain":
            short_actions.append("Maintain & benchmark")
            actions.append(
                "Maintain current practices and use this field as a reference for "
                "comparing seed, fertility, and tillage decisions across the farm."
            )
            reasons.append("top-half NDVI and soil score")
        else:
            if low_ndvi:
                short_actions.append("Scout canopy and stress")
                actions.append(
                    "Scout canopy vigor, stand uniformity, and moisture stress in the "
                    f"lower-performing zones (peak NDVI {_number(row['peak_ndvi'], 2)}, "
                    f"rank {ndvi_rank} of {n_fields}); ground-truth before making a "
                    "yield or input decision."
                )
                reasons.append(f"NDVI rank {ndvi_rank}/{n_fields}")
            if low_soil:
                short_actions.append("Build soil function")
                actions.append(
                    "Prioritize soil-building practices such as cover crops, reduced "
                    "tillage, and residue retention to improve organic matter, "
                    "aggregation, and water-holding capacity over time."
                )
                reasons.append(f"Soil score rank {soil_rank}/{n_fields}")
            if weak_awc:
                short_actions.append("Watch drought stress")
                actions.append(
                    "Available water capacity is low; monitor drought stress and "
                    "prioritize water-supply planning during dry stretches."
                )
                reasons.append("low AWC")
            if weak_om:
                short_actions.append("Protect organic matter")
                actions.append(
                    "Organic matter is on the lower end for this farm; protect residue "
                    "and consider cover-crop or manure opportunities."
                )
                reasons.append("low organic matter")
            if steeper:
                short_actions.append("Conserve erosion-prone ground")
                actions.append(
                    "Use conservation tillage or contour/buffer practices on steeper or "
                    "erosion-prone ground."
                )
                reasons.append("slope/erosion risk")

        if priority == "High" and len(short_actions) == 0:
            short_actions.append("Priority review")
        # De-duplicate while keeping order.
        short_actions = list(dict.fromkeys(short_actions))
        actions = list(dict.fromkeys(actions))
        reasons = list(dict.fromkeys(reasons))
        priorities.append(priority)
        summaries.append("; ".join(short_actions[:2]))
        detailed.append(" ".join(actions[:3]))
        rationales.append("; ".join(reasons[:3]))

    output["action_priority"] = priorities
    output["priority_action"] = summaries
    output["recommended_action"] = detailed
    output["action_rationale"] = rationales
    output["vs_farm_peak_ndvi"] = output["peak_ndvi"] - farm_peak if pd.notna(farm_peak) else np.nan
    output["vs_farm_soil_score"] = output["soil_health_score"] - farm_soil if pd.notna(farm_soil) else np.nan
    return output


def build_narrative(
    fields: pd.DataFrame,
    weather_yearly: pd.DataFrame,
    baseline: dict[str, Any],
    rotation: pd.DataFrame | None,
    year: int,
    coverage: dict[str, Any],
    warnings: list[str],
) -> dict[str, Any]:
    """Return headline cards, narrative sections, and priority summaries."""
    if fields.empty:
        return {
            "headline_cards": [],
            "sections": [],
            "priority_fields": [],
            "variable_importance": {},
        }

    ranked_ndvi = fields.sort_values("peak_ndvi", ascending=False, na_position="last")
    ranked_soil = fields.sort_values("soil_health_score", ascending=False, na_position="last")
    top_ndvi = ranked_ndvi.iloc[0]
    bottom_ndvi = ranked_ndvi.iloc[-1]
    second_ndvi = ranked_ndvi.iloc[1] if len(ranked_ndvi) > 1 else None
    top_soil = ranked_soil.iloc[0]
    bottom_soil = ranked_soil.iloc[-1]
    farm_peak = float(fields["peak_ndvi"].mean())
    farm_soil = float(fields["soil_health_score"].mean())
    total_acres = float(fields["area_acres"].sum())
    crop_counts = fields["crop_name"].fillna("Unknown").value_counts().to_dict()
    crop_phrase = ", ".join(f"{count} {crop}" for crop, count in crop_counts.items())

    target_row = {}
    if not weather_yearly.empty:
        target_rows = weather_yearly.loc[weather_yearly["year"] == int(year)]
        if not target_rows.empty:
            target_row = target_rows.iloc[0].to_dict()
    precip = target_row.get("precip_mm")
    precip_base = baseline.get("precip_mm_mean")
    precip_anom = target_row.get("precip_anomaly_mm")
    precip_pct = target_row.get("precip_anomaly_pct")
    gdd = target_row.get("gdd")
    gdd_base = baseline.get("gdd_mean")
    gdd_anom = target_row.get("gdd_anomaly")
    gdd_pct = target_row.get("gdd_anomaly_pct")
    extreme_heat = target_row.get("extreme_heat_days")
    extreme_base = baseline.get("extreme_heat_days_mean")
    heat_days = target_row.get("heat_days")
    heat_base = baseline.get("heat_days_mean")
    heavy_rain = target_row.get("heavy_rain_days")
    heavy_base = baseline.get("heavy_rain_days_mean")

    limiting_counts = fields["limiting_component"].fillna("Unknown").value_counts()
    most_common_limiter = limiting_counts.index[0] if not limiting_counts.empty else "n/a"
    drainage_counts = fields["drainage_class"].fillna("Unknown").value_counts()
    drainage_phrase = "; ".join(f"{count} {label}" for label, count in drainage_counts.items())

    weather_condition = "drier than the 5-year baseline"
    if isinstance(precip_anom, (int, float)) and precip_anom > 20:
        weather_condition = "wetter than the 5-year baseline"
    elif isinstance(precip_anom, (int, float)) and abs(precip_anom) <= 20:
        weather_condition = "close to the 5-year baseline"

    headline_cards = [
        {
            "eyebrow": "Canopy performance",
            "title": f"{top_ndvi['field_slug']} leads 2023 peak NDVI",
            "text": (
                f"Farm-average peak NDVI is {_number(farm_peak, 2)}, ranging from "
                f"{_number(bottom_ndvi['peak_ndvi'], 2)} ({bottom_ndvi['field_slug']}) to "
                f"{_number(top_ndvi['peak_ndvi'], 2)} ({top_ndvi['field_slug']}). "
                f"The 2023 portfolio is {crop_phrase} across {len(fields):,} fields and "
                f"{_number(total_acres, 0)} acres."
            ),
            "tone": "green",
        },
        {
            "eyebrow": "Weather & water",
            "title": f"2023 was {weather_condition}",
            "text": (
                f"Season precipitation averaged {_number(precip, 0)} mm "
                f"({_signed(precip_pct, 0, '%')} vs the 2021–2025 mean of "
                f"{_number(precip_base, 0)} mm), while growing degree days reached "
                f"{_number(gdd, 0)} ({_signed(gdd_anom, 0)} vs baseline). Extreme-heat "
                f"days averaged {_number(extreme_heat, 1)} versus "
                f"{_number(extreme_base, 1)} in the baseline."
            ),
            "tone": "amber",
        },
        {
            "eyebrow": "Soil sustainability",
            "title": f"Soil Health Score averages {_number(farm_soil, 0)} / 100",
            "text": (
                f"{top_soil['field_slug']} scores highest at "
                f"{_number(top_soil['soil_health_score'], 1)}, led by "
                f"{_number(top_soil.get('avg_om_pct'), 1)}% organic matter and "
                f"{_number(top_soil.get('total_aws_inches'), 1)} in available water. "
                f"{bottom_soil['field_slug']} is lowest at "
                f"{_number(bottom_soil['soil_health_score'], 1)}; {most_common_limiter.lower()} "
                "is the most frequent limiting factor across the farm."
            ),
            "tone": "blue",
        },
    ]

    variable_importance = build_variable_importance(
        fields, target_row, baseline, year
    )

    sections: list[dict[str, Any]] = []

    # 0. What mattered most: explicit variable-importance synthesis.
    importance_bullets: list[str] = []
    associations = variable_importance["associations_with_peak_ndvi"]
    if associations:
        association_text = ", ".join(
            f"{item['variable']} (r = {item['pearson_r']:+.2f}, n = {item['n_fields']})"
            for item in associations[:3]
        )
        importance_bullets.append(
            f"Strongest field-level associations with {year} peak NDVI: "
            + association_text
            + ". Ranked by absolute Pearson correlation; treat as screening clues."
        )
    limiter = variable_importance["most_common_limiting_component"]
    if limiter["component"] != "n/a":
        importance_bullets.append(
            f"Most frequent soil constraint: {limiter['component']} "
            f"({limiter['fields']} of {limiter['field_count']} fields), which connects "
            "the soil limitation to the canopy and soil priority ranks."
        )
    importance_bullets.append(
        f"Weather backdrop: season precipitation averaged {_number(precip, 0)} mm "
        f"({_signed(precip_pct, 0, '%')} vs baseline) with {_number(gdd, 0)} GDD "
        f"({_signed(gdd_anom, 0)} vs baseline) and {_number(extreme_heat, 1)} "
        f"extreme-heat days vs {_number(extreme_base, 1)} in the baseline."
    )
    bottom_count = max(1, round(len(fields) * 0.3))
    lowest_fields = ranked_ndvi.tail(bottom_count)
    if not lowest_fields.empty:
        lowest_names = ", ".join(
            f"{row['field_slug']} ({row.get('crop_name', 'crop n/a')}, "
            f"{_number(row.get('peak_ndvi'), 2)})"
            for _, row in lowest_fields.iterrows()
        )
        importance_bullets.append(
            "Lowest-NDVI fields to cross-check first: " + lowest_names
            + "; compare their soil, moisture, and weather flags before acting."
        )
    importance_bullets.append(variable_importance["caveat"])
    leading_phrase = ", ".join(
        item["variable"] for item in variable_importance["leading_variables"][:3]
    ) or "canopy, weather, and soil signals"
    sections.append(
        {
            "title": f"What mattered most in {year}",
            "paragraph": (
                f"In {year}, the leading screening signals were {leading_phrase}. "
                "Canopy vigour plus these soil and weather signals should be read "
                "together as first-pass filters, not as a yield model: crop mix and "
                "sparse scene cadence can also shape the pattern."
            ),
            "bullets": importance_bullets,
        }
    )

    # 1. Canopy and crop performance.
    performance_bullets = [
        f"Top peak NDVI: {_field_phrase(top_ndvi)}"
        + (f", followed by {_field_phrase(second_ndvi)}." if second_ndvi is not None else "."),
        f"Lowest peak NDVI: {_field_phrase(bottom_ndvi)}; farm spread is "
        f"{_number(float(top_ndvi['peak_ndvi']) - float(bottom_ndvi['peak_ndvi']), 2)} NDVI units.",
        f"2023 CDL crop mix: {crop_phrase}; dominant-crop purity is "
        f"{_number(fields['crop_purity_pct'].min(), 1)}–{_number(fields['crop_purity_pct'].max(), 1)}% across fields.",
    ]
    sparse_fields = fields.loc[fields["ndvi_usable_scene_count"] < 6]
    if not sparse_fields.empty:
        sparse_names = ", ".join(
            f"{row['field_slug']} ({int(row['ndvi_usable_scene_count'])} scenes)"
            for _, row in sparse_fields.iterrows()
        )
        performance_bullets.append(
            "Sparse 2023 Sentinel cadence on "
            + sparse_names
            + " means peak timing and seasonal curves should be read with extra caution."
        )
    low_valid_total = int(fields["ndvi_low_valid_excluded"].sum())
    if low_valid_total:
        performance_bullets.append(
            f"{low_valid_total} low-valid scene(s) (<10% valid pixels) were excluded from "
            "NDVI metrics and plots to avoid cloud/mask artefacts."
        )
    sections.append(
        {
            "title": "Canopy performance & crop pattern",
            "paragraph": (
                f"Peak NDVI is the highest usable scene-level field mean for {year} and is a "
                "relative canopy-vigour indicator, not a yield forecast. "
                f"The {year} CDL composition is {crop_phrase}, so compare fields "
                "within crop first."
            ),
            "bullets": performance_bullets,
        }
    )

    # 2. Weather and climate.
    precip_text = (
        f"Season precipitation (Apr 1–Oct 31) averaged {_number(precip, 0)} mm, "
        f"{_signed(precip_anom, 0)} mm ({_signed(precip_pct, 0, '%')}) versus the "
        f"{len(baseline.get('baseline_years', []))}-year baseline mean of "
        f"{_number(precip_base, 0)} mm."
    )
    gdd_text = (
        f"Growing degree days (base 10 °C, cap 30 °C) averaged {_number(gdd, 0)}, "
        f"{_signed(gdd_anom, 0)} GDD ({_signed(gdd_pct, 0, '%')}) versus the "
        f"baseline mean of {_number(gdd_base, 0)}."
    )
    heat_text = (
        f"Days with maximum temperature ≥30 °C averaged {_number(heat_days, 1)} "
        f"({_signed(heat_days - heat_base if isinstance(heat_days, (int, float)) and isinstance(heat_base, (int, float)) else np.nan, 1)} vs baseline), "
        f"and extreme-heat days ≥35 °C averaged {_number(extreme_heat, 1)} vs "
        f"{_number(extreme_base, 1)} in the baseline."
    )
    rain_text = (
        f"Heavy-rain days (≥25 mm/day) averaged {_number(heavy_rain, 1)} vs "
        f"{_number(heavy_base, 1)} in the baseline."
    )
    sections.append(
        {
            "title": "Weather & climate context",
            "paragraph": precip_text,
            "bullets": [gdd_text, heat_text, rain_text],
        }
    )

    # 3. Soil health.
    top_soil_list = ", ".join(
        f"{row['field_slug']} ({_number(row['soil_health_score'], 1)})"
        for _, row in ranked_soil.head(3).iterrows()
    )
    bottom_soil_list = ", ".join(
        f"{row['field_slug']} ({_number(row['soil_health_score'], 1)})"
        for _, row in ranked_soil.tail(3).sort_values("soil_health_score").iterrows()
    )
    soil_bullets = [
        f"Highest Soil Health Scores: {top_soil_list}.",
        f"Lowest Soil Health Scores: {bottom_soil_list}.",
        f"Drainage classes: {drainage_phrase}. "
        f"Most common limiting component: {most_common_limiter} "
        f"({int(limiting_counts.iloc[0])} of {len(fields)} fields).",
        f"Organic matter ranges {_number(fields['avg_om_pct'].min(), 1)}–"
        f"{_number(fields['avg_om_pct'].max(), 1)}% and available water capacity "
        f"ranges {_number(fields['total_aws_inches'].min(), 1)}–"
        f"{_number(fields['total_aws_inches'].max(), 1)} in.",
    ]
    terrain_status = coverage.get("terrain_statuses")
    if terrain_status:
        status_parts: list[str] = []
        for status, count in terrain_status.items():
            label = str(status)
            if label == "skipped_backend_unavailable":
                status_parts.append(
                    f"conditioning backend unavailable for {count} field(s) (unconditioned DEM used)"
                )
            elif label in {"ok", "conditioned", "complete", "completed", "success"}:
                status_parts.append(f"conditioned for {count} field(s)")
            else:
                status_parts.append(f"{label} for {count} field(s)")
        soil_bullets.append(
            "DEM conditioning: " + "; ".join(status_parts)
            + ". Slope and risk components are screening proxies."
        )
    sections.append(
        {
            "title": "Soil health & sustainability",
            "paragraph": (
                "The Soil Health Score is a transparent 0–100 weighted index of organic "
                "matter (25%), pH (15%), available water capacity (20%), CEC (15%), "
                "drainage class (10%), erosion risk (7.5%), and median slope (7.5%). "
                "It is designed for comparing fields and prioritising scouting, not for "
                "replacing lab tests or soil conservation planning."
            ),
            "bullets": soil_bullets,
        }
    )

    # 4. Recommended next steps by priority tier.
    priority_order = {"High": 0, "Medium": 1, "Maintain": 2}
    ranked_fields = fields.copy()
    ranked_fields["_order"] = ranked_fields["action_priority"].map(priority_order).fillna(3)
    ranked_fields = ranked_fields.sort_values(
        ["_order", "ndvi_rank", "soil_rank", "field_slug"]
    )
    next_steps = [
        f"{row['field_slug']} ({row['action_priority']}): {row['priority_action']} — "
        f"{row['action_rationale']}."
        for _, row in ranked_fields.head(6).iterrows()
    ]
    rotation_bullets: list[str] = []
    if rotation is not None and not rotation.empty and "predicted_next_crop" in rotation.columns:
        next_counts = rotation["predicted_next_crop"].fillna("Unknown").value_counts()
        rotation_bullets.append(
            "Heuristic rotation outlook for the next crop: "
            + ", ".join(f"{count} field(s) {crop}" for crop, count in next_counts.items())
            + "."
        )
        lower_confidence = rotation.loc[
            rotation.get("rotation_confidence", pd.Series(dtype=str)).astype(str).str.lower() != "high"
        ]
        if not lower_confidence.empty:
            names = ", ".join(str(slug) for slug in lower_confidence["field_slug"])
            rotation_bullets.append(
                "Lower-confidence rotation outlook on " + names + "; verify before planning."
            )
    sections.append(
        {
            "title": "Priority scouting & management",
            "paragraph": (
                "Priorities blend relative 2023 canopy performance with soil constraints. "
                "Use them to sequence field visits and conservation planning, then validate "
                "with in-field observations."
            ),
            "bullets": next_steps + rotation_bullets,
        }
    )

    # 5. Coverage, methods, and limitations.
    coverage_bullets = [
        f"Fields analyzed: {coverage.get('fields_with_full_layers', len(fields))} "
        f"of {coverage.get('field_count', len(fields))} discovered fields.",
        f"Data coverage: NDVI {coverage.get('ndvi_fields', 0)}/{coverage.get('field_count', len(fields))} "
        f"fields ({coverage.get('ndvi_usable_scenes_2023', 0)} usable 2023 scenes); "
        f"soil {coverage.get('soil_fields', 0)}/{coverage.get('field_count', len(fields))}; "
        f"terrain {coverage.get('terrain_fields', 0)}/{coverage.get('field_count', len(fields))}; "
        f"weather {coverage.get('weather_fields', 0)}/{coverage.get('field_count', len(fields))}.",
        "Climate baseline uses a fixed Apr 1–Oct 31 growing season for 2021–2025; "
        "GDD uses base 10 °C and cap 30 °C.",
        "Sentinel NDVI is a sparse scene series; low-valid scenes (<10% valid pixels) are "
        "excluded and the remaining scene means are not daily measurements.",
        "Weather comes from NASA POWER grid cells near each field centroid, not on-farm "
        "sensors, so it does not capture tile drainage or field microclimate.",
        "CDL is an annual classified crop layer confirming a label, not management, variety, "
        "or yield; field-level CDL tables in this runtime stop at 2023.",
        "The Soil Health Score is a heuristic comparative index; field-specific lab testing "
        "and conservation planning should guide final decisions.",
    ]
    if warnings:
        coverage_bullets.append("Run warnings: " + "; ".join(warnings[:6]))
    sections.append(
        {
            "title": "Data coverage, methods & limitations",
            "paragraph": (
                "Every chart and table is generated directly from the canonical runtime "
                "inputs; formulas, input paths, and coverage are recorded in manifest.json "
                "alongside the HTML and CSV outputs."
            ),
            "bullets": coverage_bullets,
        }
    )

    priority_fields = [
        {
            "field_slug": row["field_slug"],
            "priority": row["action_priority"],
            "summary": row["priority_action"],
            "detail": row["recommended_action"],
            "rationale": row["action_rationale"],
            "crop_name": row.get("crop_name", ""),
            "peak_ndvi": row.get("peak_ndvi"),
            "soil_health_score": row.get("soil_health_score"),
        }
        for _, row in ranked_fields.iterrows()
        if row["action_priority"] in {"High", "Medium"}
    ]

    return {
        "headline_cards": headline_cards,
        "sections": sections,
        "priority_fields": priority_fields,
        "variable_importance": variable_importance,
    }
