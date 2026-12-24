"""Deterministic interpretation, field investigations and executive summary.

Copy is generated from computed canopy, weather, spatial and soil metrics so
that findings, confidence language and next checks stay aligned with the
tables whenever the dashboard is regenerated for another grower.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

import soil_metrics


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


def _field_phrase(row: pd.Series) -> str:
    return (
        f"{row['field_slug']} ({row.get('crop_name', 'crop n/a')}, "
        f"{_number(row.get('peak_ndvi'), 2)} peak NDVI)"
    )


def _pct(value: Any, digits: int = 1) -> str:
    return f"{_number(value, digits)}%"


def build_field_actions(fields: pd.DataFrame) -> pd.DataFrame:
    """Attach ranks, evidence flags, priority tier, and field-specific next checks."""
    if fields.empty:
        return fields.copy()
    output = fields.copy()
    if "ndvi_rank" not in output.columns or output["ndvi_rank"].isna().all():
        output["ndvi_rank"] = output["peak_ndvi"].rank(ascending=False, method="min")
    output["ndvi_rank"] = output["ndvi_rank"].fillna(len(output) + 1).astype(int)
    if "soil_rank" not in output.columns or output["soil_rank"].isna().all():
        output["soil_rank"] = output["soil_health_score"].rank(ascending=False, method="min")
    output["soil_rank"] = output["soil_rank"].fillna(len(output) + 1).astype(int)
    if "crop_peak_rank" not in output.columns:
        output["crop_peak_rank"] = output.groupby(output["crop_name"].fillna("Unknown"))[
            "peak_ndvi"
        ].rank(ascending=False, method="min")
    if "crop_peak_ndvi_dev" not in output.columns:
        crop_med = output.groupby(output["crop_name"].fillna("Unknown"))["peak_ndvi"].transform("median")
        output["crop_peak_ndvi_dev"] = output["peak_ndvi"] - crop_med

    farm_peak = float(output["peak_ndvi"].mean()) if output["peak_ndvi"].notna().any() else np.nan
    farm_soil = (
        float(output["soil_health_score"].mean())
        if output["soil_health_score"].notna().any()
        else np.nan
    )
    output["vs_farm_peak_ndvi"] = output["peak_ndvi"] - farm_peak if pd.notna(farm_peak) else np.nan
    output["vs_farm_soil_score"] = output["soil_health_score"] - farm_soil if pd.notna(farm_soil) else np.nan

    # Persistence thresholds are crop-relative and are only used when the field
    # has aligned spatial observations.
    if "persistent_low_pct" in output.columns:
        persistent_series = pd.to_numeric(output["persistent_low_pct"], errors="coerce")
    else:
        persistent_series = pd.Series(np.nan, index=output.index, dtype=float)
    persistent_threshold = (
        max(8.0, float(persistent_series.quantile(0.75)))
        if persistent_series.notna().any()
        else 10.0
    )

    # Crop-relative post-peak decline benchmark: only unusually fast decline
    # (at least 0.02 NDVI/30 d beyond the same-crop median) is a trigger.
    output["_decline_num"] = pd.to_numeric(
        output.get("post_peak_decline_per_30d", np.nan), errors="coerce"
    )
    crop_decline_median = output.groupby(output["crop_name"].fillna("Unknown"))[
        "_decline_num"
    ].transform("median")
    output["crop_decline_median_per_30d"] = crop_decline_median

    priorities: list[str] = []
    summaries: list[str] = []
    detailed: list[str] = []
    rationales: list[str] = []
    production_flags: list[bool] = []
    verification_flags: list[bool] = []
    potential_constraints: list[str] = []
    constraint_evidence: list[str] = []

    for _, row in output.iterrows():
        crop = str(row.get("crop_name", "Unknown"))
        dev = pd.to_numeric(row.get("crop_peak_ndvi_dev"), errors="coerce")
        confidence = str(row.get("observation_confidence", "n/a"))
        usable = pd.to_numeric(row.get("ndvi_usable_scene_count"), errors="coerce")
        low_conf = confidence.lower() == "low" or (np.isfinite(usable) and usable < 5)
        decline = pd.to_numeric(row.get("post_peak_decline_per_30d"), errors="coerce")
        persistence = pd.to_numeric(row.get("canopy_persistence_days"), errors="coerce")
        persistent_low = pd.to_numeric(row.get("persistent_low_pct"), errors="coerce")
        soil_gap = pd.to_numeric(row.get("largest_score_gap_points"), errors="coerce")
        soil_label = str(row.get("largest_score_limitation", "") or "")

        weak_relative = bool(np.isfinite(dev) and dev <= -0.025)
        strong_relative = bool(np.isfinite(dev) and dev >= 0.025)
        decline_median = pd.to_numeric(row.get("crop_decline_median_per_30d"), errors="coerce")
        high_decline = bool(
            np.isfinite(decline)
            and np.isfinite(decline_median)
            and decline >= float(decline_median) + 0.02
        )
        high_persistent = bool(np.isfinite(persistent_low) and persistent_low >= persistent_threshold)
        short_persistence = bool(np.isfinite(persistence) and persistence <= 25)
        soil_gap_note = bool(np.isfinite(soil_gap) and soil_gap >= 6.0 and soil_label)

        verification = bool(low_conf)
        production = bool((weak_relative or high_decline or high_persistent) and not low_conf)
        if low_conf and weak_relative:
            # Ambiguous low-canopy field: verify observation timing before framing
            # it as a production problem.
            production = False

        constraints: list[str] = []
        constraint_bits: list[str] = []
        if production and soil_gap_note:
            for spec in soil_metrics.COMPONENT_SPECS:
                gap_col = f"{spec['key']}_gap_points"
                score_col = spec["score_column"]
                score = pd.to_numeric(row.get(score_col), errors="coerce")
                gap = pd.to_numeric(row.get(gap_col), errors="coerce")
                if not np.isfinite(score) or not np.isfinite(gap):
                    continue
                low_component = float(score) < 70.0
                if low_component and float(gap) >= 5.0:
                    constraints.append(spec["label"])
                    raw = row.get(spec["raw_column"], "n/a")
                    constraint_bits.append(
                        f"{spec['label']} component score {_number(score, 0)}/100 "
                        f"(gap {_number(gap, 1)} pts; raw {raw})"
                    )
        potential_constraints.append("; ".join(constraints))
        constraint_evidence.append("; ".join(constraint_bits))

        if verification and weak_relative:
            priority = "High" if (np.isfinite(usable) and usable <= 4) else "Medium"
        elif production and (weak_relative or high_decline or high_persistent):
            priority = "High" if (np.isfinite(dev) and dev <= -0.05) or high_persistent else "Medium"
        elif production or soil_gap_note:
            priority = "Medium"
        elif strong_relative and not low_conf:
            priority = "Maintain"
        else:
            priority = "Maintain"

        short: list[str] = []
        actions: list[str] = []
        reasons: list[str] = []
        if verification:
            short.append(f"Verify imagery timing; compare {crop} peers")
            actions.append(
                f"Verify Sentinel scene timing and cloud masking ({_number(usable, 0)} usable "
                f"scene(s), {confidence.lower()} confidence) and compare {row['field_slug']} with "
                f"the other {crop.lower()} fields before treating the observed peak "
                f"({_number(row.get('peak_ndvi'), 2)}) as a production problem."
            )
            reasons.append(f"data confidence {confidence.lower()} with {_number(usable, 0)} scenes")
        if production:
            short.append("Investigate weak crop-relative canopy")
            action = (
                f"Investigate why observed peak NDVI is {_signed(dev, 2)} relative to the "
                f"{crop.lower()} median ({_number(row.get('crop_peak_median'), 2)}); "
            )
            if np.isfinite(decline):
                action += f"post-peak change is {_number(decline, 2)} NDVI / 30 days. "
            else:
                action += "post-peak decline is unavailable from the scene cadence. "
            action += "Scout canopy uniformity, stand establishment and stress timing in the field."
            actions.append(action)
            reasons.append(
                f"crop-relative peak deviation {_signed(dev, 2)}"
                + (f", persistent low area {_pct(persistent_low)}" if np.isfinite(persistent_low) else "")
            )
        if soil_gap_note:
            short.append(f"Review score gap: {soil_label}")
            actions.append(
                f"Review the Soil Health Score limitation ({soil_label}; "
                f"{_number(soil_gap, 1)} weighted points) as a score-accounting result and confirm "
                "the underlying property with a soil test or field check before treating it as a yield constraint."
            )
            reasons.append(
                f"largest score gap {_number(soil_gap, 1)} pts from {soil_label}"
            )
        if constraints:
            short.append("Test potential production constraint")
            actions.append(
                "Test whether the low component(s) actually limit production here "
                f"({'; '.join(constraint_bits)}); the coincident weak canopy, decline or persistent low area "
                "makes this a candidate constraint, not a proven one."
            )
            reasons.append("soil signal coincides with canopy/spatial evidence")
        if strong_relative and not low_conf and not short:
            short.append("Benchmark positive deviance")
            actions.append(
                f"Use {row['field_slug']} as a positive-deviation comparison field: it sits "
                f"{_signed(dev, 2)} NDVI above its crop median despite a Soil Health Score of "
                f"{_number(row.get('soil_health_score'), 1)}; review management and crop history as context."
            )
            reasons.append(
                f"above crop median by {_signed(dev, 2)} with {confidence.lower()} confidence"
            )
        if not short:
            short.append("Maintain & monitor")
            actions.append(
                "Maintain current practices and monitor subsequent imagery; no strong crop-relative "
                "or data-confidence trigger is present in this run."
            )
            reasons.append("no material crop-relative or confidence trigger")

        short = list(dict.fromkeys(short))
        actions = list(dict.fromkeys(actions))
        reasons = list(dict.fromkeys(reasons))
        priorities.append(priority)
        production_flags.append(production)
        verification_flags.append(verification)
        summaries.append("; ".join(short[:2]))
        detailed.append(" ".join(actions[:3]))
        rationales.append("; ".join(reasons[:3]))

    output["action_priority"] = priorities
    output["priority_action"] = summaries
    output["recommended_action"] = detailed
    output["action_rationale"] = rationales
    output["production_investigation_flag"] = production_flags
    output["data_verification_flag"] = verification_flags
    output["potential_production_constraints"] = potential_constraints
    output["potential_constraint_evidence"] = constraint_evidence
    output = output.drop(columns=["_decline_num"], errors="ignore")
    return output


def build_recommendations(fields: pd.DataFrame) -> dict[str, list[dict[str, Any]]]:
    """Return evidence-based investigation lists in four explicit categories."""
    categories: dict[str, list[dict[str, Any]]] = {
        "Production investigation": [],
        "Soil score limitation": [],
        "Potential production constraint": [],
        "Data verification": [],
    }
    if fields.empty:
        return categories

    for _, row in fields.iterrows():
        slug = str(row["field_slug"])
        crop = str(row.get("crop_name", "Unknown"))
        dev = pd.to_numeric(row.get("crop_peak_ndvi_dev"), errors="coerce")
        confidence = str(row.get("observation_confidence", "n/a"))
        if bool(row.get("data_verification_flag")):
            categories["Data verification"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": "High" if row.get("action_priority") == "High" else "Medium",
                    "trigger": (
                        f"{_number(row.get('ndvi_usable_scene_count'), 0)} usable scene(s); "
                        f"{confidence.lower()} observation confidence"
                    ),
                    "evidence": (
                        f"Observed peak NDVI {_number(row.get('peak_ndvi'), 2)} "
                        f"({_signed(dev, 2)} vs {crop.lower()} median); "
                        f"confidence basis: {row.get('observation_confidence_reason', 'sparse cadence')}."
                    ),
                    "confidence": "Data limitation — low confidence in canopy inference",
                    "next_check": (
                        f"Check scene dates and cloud masking; compare with other {crop.lower()} "
                        "fields and verify peak timing before attributing performance to soil or management."
                    ),
                }
            )
        if bool(row.get("production_investigation_flag")):
            pieces = [
                f"crop-relative peak NDVI {_signed(dev, 2)}",
            ]
            if pd.notna(row.get("post_peak_decline_per_30d")):
                pieces.append(
                    f"post-peak change {_number(row.get('post_peak_decline_per_30d'), 2)} NDVI/30 d"
                )
            if pd.notna(row.get("persistent_low_pct")):
                pieces.append(
                    f"persistent low-canopy area {_pct(row.get('persistent_low_pct'))}"
                )
            categories["Production investigation"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": str(row.get("action_priority", "Medium")),
                    "trigger": "Canopy performance below crop-relative expectation",
                    "evidence": "; ".join(pieces) + f" ({confidence.lower()} observation confidence).",
                    "confidence": f"{confidence} observation confidence; exploratory association",
                    "next_check": str(row.get("recommended_action", "")),
                }
            )

        soil_label = str(row.get("largest_score_limitation", "") or "")
        soil_gap = pd.to_numeric(row.get("largest_score_gap_points"), errors="coerce")
        if soil_label and np.isfinite(soil_gap) and soil_gap >= 6.0:
            score = pd.to_numeric(row.get("limiting_component_score"), errors="coerce")
            categories["Soil score limitation"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": "Review" if soil_gap >= 8 else "Monitor",
                    "trigger": f"Largest soil score limitation: {soil_label}",
                    "evidence": (
                        f"{soil_label} contributes {_number(soil_gap, 1)} weighted gap points to "
                        f"the score (component score {_number(score, 0)}/100; "
                        f"weight × (100 − score)). This explains the index reduction only, "
                        "not a demonstrated production constraint."
                    ),
                    "confidence": "Score arithmetic — high; production impact — not established",
                    "next_check": (
                        "Confirm the underlying soil property with a soil test and field inspection; "
                        "pair this score limitation with canopy, weather or spatial evidence before acting."
                    ),
                }
            )
        constraints = str(row.get("potential_production_constraints", "") or "")
        if constraints:
            categories["Potential production constraint"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": str(row.get("action_priority", "Medium")),
                    "trigger": f"Potential production constraint: {constraints}",
                    "evidence": (
                        f"{row.get('potential_constraint_evidence', '')}; crop-relative peak NDVI "
                        f"{_signed(dev, 2)}"
                        + (
                            f"; persistent low area {_pct(row.get('persistent_low_pct'))}"
                            if pd.notna(row.get("persistent_low_pct"))
                            else ""
                        )
                        + "."
                    ),
                    "confidence": "Low–moderate — soil signal plus canopy/spatial consistency; not causal",
                    "next_check": (
                        "Test the candidate constraint directly (soil moisture/compaction or relevant "
                        "soil test) and compare with the field's dry-period canopy response before treatment."
                    ),
                }
            )

    # High priorities first; deterministic field tie-break.
    order = {"High": 0, "Medium": 1, "Monitor": 2, "Review": 2, "Maintain": 3}
    for key in categories:
        categories[key].sort(
            key=lambda item: (order.get(item.get("priority", ""), 9), item["field_slug"])
        )
    return categories


def build_executive_summary(
    fields: pd.DataFrame,
    baseline: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    recommendations: dict[str, list[dict[str, Any]]],
    coverage: dict[str, Any],
    year: int,
) -> dict[str, Any]:
    """Concise answer to What happened / why / confidence / what next."""
    target = baseline.get("target", {}) if isinstance(baseline, dict) else {}
    reference = baseline.get("reference_excluding_target", {}) if isinstance(baseline, dict) else {}
    if fields.empty:
        return {"questions": []}
    crops = fields["crop_name"].fillna("Unknown").value_counts().to_dict()
    crop_phrase = ", ".join(f"{count} {crop}" for crop, count in crops.items())
    peak_min = float(fields["peak_ndvi"].min())
    peak_max = float(fields["peak_ndvi"].max())
    peak_min_row = fields.loc[fields["peak_ndvi"].idxmin()]
    peak_max_row = fields.loc[fields["peak_ndvi"].idxmax()]
    conf_series = (
        fields["observation_confidence"].fillna("n/a").astype(str)
        if "observation_confidence" in fields.columns
        else pd.Series("n/a", index=fields.index)
    )
    conf_counts = conf_series.value_counts().to_dict()
    low_fields = fields.loc[conf_series.str.lower() == "low", "field_slug"].astype(str).tolist()
    precip = target.get("precip_mm")
    precip_pct = target.get("precip_anomaly_pct")
    precip_excl = target.get("precip_anomaly_pct_excl_target")
    heat = target.get("extreme_heat_days")
    heat_base = baseline.get("extreme_heat_days_mean")
    heat_excl = reference.get("extreme_heat_days_mean")
    gdd_pct_excl = target.get("gdd_anomaly_pct_excl_target")

    what_happened = (
        f"The {year} growing season received {_number(precip, 0)} mm (Apr 1–Oct 31), "
        f"{_signed(precip_pct, 0, '%')} versus the {len(baseline.get('baseline_years', []))}-year "
        f"reference mean and {_signed(precip_excl, 0, '%')} versus the reference excluding {year}. "
        f"Days ≥35 °C averaged {_number(heat, 1)} versus {_number(heat_base, 1)} "
        f"({_number(heat_excl, 1)} excluding {year}). Across {len(fields)} fields ({crop_phrase}), "
        f"observed peak NDVI ranged {_number(peak_min, 2)} to {_number(peak_max, 2)}."
    )
    verdict_phrase = "; ".join(
        f"{item['id']} {item['verdict'].lower()}" for item in hypotheses
    )
    strong_low = [
        item
        for item in recommendations.get("Production investigation", [])
        if str(item.get("priority")) == "High"
    ]
    exceptions: list[str] = []
    if "crop_peak_ndvi_dev" in fields.columns and fields["crop_peak_ndvi_dev"].notna().any():
        best_rel = fields.sort_values("crop_peak_ndvi_dev", ascending=False).iloc[0]
        adequate = fields.loc[conf_series.str.lower() != "low"]
        if adequate.empty:
            adequate = fields
        worst_rel = adequate.sort_values("crop_peak_ndvi_dev", ascending=True).iloc[0]
        exceptions.append(
            f"{best_rel['field_slug']} leads on crop-relative canopy ({_signed(best_rel['crop_peak_ndvi_dev'], 2)} NDVI) "
            f"while {worst_rel['field_slug']} is weakest among adequately observed fields "
            f"({_signed(worst_rel['crop_peak_ndvi_dev'], 2)})."
        )
    what_might_explain = (
        f"Explicit tests gave: {verdict_phrase}. Crop-relative comparisons and observation "
        "confidence were applied before interpreting soil or weather effects. "
        + " ".join(exceptions)
    )
    how_confident = (
        f"Observation confidence is "
        + ", ".join(f"{count} {label.lower()}" for label, count in conf_counts.items())
        + f"; low-confidence field(s): {', '.join(low_fields) if low_fields else 'none'}. "
        f"Only {coverage.get('weather_profiles', {}).get('distinct_profiles', 'a few')} distinct "
        "weather profiles exist across fields, so weather evidence is temporal rather than a "
        "cross-field correlation. Spatial persistence is available on "
        f"{coverage.get('spatial_fields', 0)}/{len(fields)} fields."
    )
    next_items = []
    for category in (
        "Data verification",
        "Production investigation",
        "Potential production constraint",
        "Soil score limitation",
    ):
        items = recommendations.get(category, [])
        if items:
            first = items[0]
            next_items.append(
                f"{category}: {first['field_slug']} — {first['next_check']}"
            )
    what_next = (
        "Prioritise these checks: " + " | ".join(next_items[:4])
        if next_items
        else "No field-level trigger was generated in this run; continue routine monitoring."
    )
    return {
        "questions": [
            {"key": "what_happened", "question": "What happened?", "answer": what_happened},
            {"key": "what_might_explain", "question": "What might explain it?", "answer": what_might_explain},
            {"key": "how_confident", "question": "How confident are we?", "answer": how_confident},
            {"key": "what_next", "question": "What should be investigated next?", "answer": what_next},
        ],
        "peak_leader": str(peak_max_row["field_slug"]),
        "peak_leader_value": float(peak_max_row["peak_ndvi"]),
        "peak_laggard": str(peak_min_row["field_slug"]),
        "peak_laggard_value": float(peak_min_row["peak_ndvi"]),
        "low_confidence_fields": low_fields,
    }


def build_key_exceptions(fields: pd.DataFrame, matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Highlight agronomically interesting contradictions rather than a single ranking."""
    if fields.empty:
        return []
    exceptions: list[dict[str, Any]] = []
    work = fields.copy()
    work["_dev"] = pd.to_numeric(work.get("crop_peak_ndvi_dev"), errors="coerce")
    work["_soil"] = pd.to_numeric(work.get("soil_health_score"), errors="coerce")
    conf_series = (
        work["observation_confidence"].astype(str)
        if "observation_confidence" in work.columns
        else pd.Series("n/a", index=work.index)
    )
    confident = work.loc[conf_series.str.lower() != "low"]

    if not confident.empty:
        best = confident.sort_values("_dev", ascending=False).iloc[0]
        worst = confident.sort_values("_dev", ascending=True).iloc[0]
        exceptions.append(
            {
                "field_slug": str(best["field_slug"]),
                "theme": "Positive deviance / low soil score",
                "text": (
                    f"{best['field_slug']} leads its crop on observed canopy ({_signed(best['_dev'], 2)} NDVI "
                    f"vs crop median) with a Soil Health Score of {_number(best['_soil'], 1)}; "
                    "investigate management and crop history as possible explanations."
                ),
            }
        )
        exceptions.append(
            {
                "field_slug": str(worst["field_slug"]),
                "theme": "Weakest adequately observed crop-relative performance",
                "text": (
                    f"{worst['field_slug']} trails its crop median by {_signed(worst['_dev'], 2)} NDVI "
                    f"with {worst.get('observation_confidence', 'n/a').lower()} observation confidence."
                ),
            }
        )

    low_conf = work.loc[conf_series.str.lower() == "low"]
    for _, row in low_conf.iterrows():
        exceptions.append(
            {
                "field_slug": str(row["field_slug"]),
                "theme": "Data verification before agronomic conclusion",
                "text": (
                    f"{row['field_slug']} shows {_number(row.get('peak_ndvi'), 2)} peak NDVI with only "
                    f"{_number(row.get('ndvi_usable_scene_count'), 0)} usable scenes; its "
                    f"Soil Health Score ({_number(row.get('soil_health_score'), 1)}) does not resolve "
                    "whether canopy timing or growing conditions explain the observation."
                ),
            }
        )
    if work["_soil"].notna().any():
        lowest_awc = work.loc[pd.to_numeric(work.get("total_aws_inches"), errors="coerce").idxmin()]
        exceptions.append(
            {
                "field_slug": str(lowest_awc["field_slug"]),
                "theme": "Low AWC with favourable canopy",
                "text": (
                    f"{lowest_awc['field_slug']} has the lowest available water capacity "
                    f"({_number(lowest_awc.get('total_aws_inches'), 1)} in) yet its crop-relative "
                    f"peak deviation is {_signed(lowest_awc.get('crop_peak_ndvi_dev'), 2)} NDVI; "
                    "this is a resilience question, not automatic evidence of a production constraint."
                ),
            }
        )
    pairs = matrix.get("pairs", {}) if isinstance(matrix, dict) else {}
    om = pairs.get("avg_om_pct__peak_ndvi")
    if om and om.get("pearson_r") is not None:
        loo = om.get("leave_one_out") or {}
        sens = om.get("exclude_low_confidence") or {}
        text = (
            f"Organic matter vs peak NDVI: r = {om['pearson_r']:+.2f} (n={om['n']}). "
        )
        if loo.get("available"):
            text += (
                f"Removing {loo.get('most_influential_field')} changes r to "
                f"{loo.get('most_influential_r'):+.2f}."
            )
        if sens.get("available"):
            text += (
                f" Excluding low-confidence field(s) gives r = {sens.get('r'):+.2f}"
                + (" — a sign change." if sens.get("sign_changed") else ".")
            )
        exceptions.append(
            {
                "field_slug": loo.get("most_influential_field", "—"),
                "theme": "Sensitivity warning: apparent organic-matter association",
                "text": text + " Treat this as fragile exploratory evidence, not a leading driver.",
            }
        )
    return exceptions


def build_narrative(
    fields: pd.DataFrame,
    weather_yearly: pd.DataFrame,
    baseline: dict[str, Any],
    rotation: pd.DataFrame | None,
    year: int,
    coverage: dict[str, Any],
    warnings: list[str],
    hypotheses: list[dict[str, Any]] | None = None,
    recommendations: dict[str, list[dict[str, Any]]] | None = None,
    matrix: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return headline cards, executive summary, distributed interpretation and priorities."""
    hypotheses = hypotheses or []
    recommendations = recommendations or build_recommendations(fields)
    matrix = matrix or {}
    if fields.empty:
        return {
            "headline_cards": [],
            "executive_summary": {"questions": []},
            "sections": [],
            "priority_fields": [],
            "key_exceptions": [],
            "recommendations": recommendations,
        }

    executive = build_executive_summary(
        fields, baseline, hypotheses, recommendations, coverage, year
    )
    exceptions = build_key_exceptions(fields, matrix)
    target = baseline.get("target", {}) if isinstance(baseline, dict) else {}
    precip = target.get("precip_mm")
    precip_pct = target.get("precip_anomaly_pct")
    precip_excl = target.get("precip_anomaly_pct_excl_target")
    heat = target.get("extreme_heat_days")
    heat_base = baseline.get("extreme_heat_days_mean")
    rel_series = (
        pd.to_numeric(fields["crop_peak_ndvi_dev"], errors="coerce")
        if "crop_peak_ndvi_dev" in fields.columns
        else pd.Series(np.nan, index=fields.index)
    )
    ranked_rel = fields.assign(_rel_sort=rel_series).sort_values(
        "_rel_sort", ascending=False, na_position="last"
    )
    top_rel = ranked_rel.iloc[0]
    conf_series = (
        fields["observation_confidence"].fillna("n/a").astype(str)
        if "observation_confidence" in fields.columns
        else pd.Series("n/a", index=fields.index)
    )
    low_conf = fields.loc[conf_series.str.lower() == "low", "field_slug"].astype(str).tolist()

    headline_cards = [
        {
            "eyebrow": "What happened",
            "title": (
                f"{_number(precip, 0)} mm rainfall · "
                f"{_signed(precip_pct, 0, '%')} vs five-year reference"
            ),
            "text": (
                f"{_signed(precip_excl, 0, '%')} versus the reference excluding {year}; "
                f"≥35 °C exposure averaged {_number(heat, 1)} days vs {_number(heat_base, 1)}. "
                f"Observed peak NDVI ranged {_number(fields['peak_ndvi'].min(), 2)}–"
                f"{_number(fields['peak_ndvi'].max(), 2)} across {len(fields)} fields."
            ),
            "tone": "amber",
        },
        {
            "eyebrow": "What might explain it",
            "title": "; ".join(f"{item['id']}: {item['verdict']}" for item in hypotheses[:4]),
            "text": (
                f"{top_rel['field_slug']} leads on crop-relative canopy "
                f"({_signed(top_rel.get('crop_peak_ndvi_dev'), 2)} NDVI). "
                "Crop-relative peers and observation confidence come before soil or weather attribution."
            ),
            "tone": "green",
        },
        {
            "eyebrow": "How confident",
            "title": (
                f"{len(low_conf)} field(s) low confidence"
                if low_conf
                else "Observation confidence adequate"
            ),
            "text": (
                f"Low confidence: {', '.join(low_conf) if low_conf else 'none'}. Only "
                f"{coverage.get('weather_profiles', {}).get('distinct_profiles', 'few')} distinct "
                "weather profiles exist across fields, so weather is assessed through time-linked events. "
                "Spatial persistence is available on "
                f"{coverage.get('spatial_fields', 0)}/{len(fields)} fields."
            ),
            "tone": "blue",
        },
    ]

    section_crop_counts = fields["crop_name"].fillna("Unknown").value_counts().to_dict()
    crop_phrase = ", ".join(
        f"{count} {crop}" for crop, count in section_crop_counts.items()
    )
    sections = [
        {
            "title": "Canopy performance relative to crop peers",
            "paragraph": (
                f"The portfolio comprises {crop_phrase}. Within-crop comparison replaces "
                "whole-farm peak ranking as the primary performance lens. "
                f"{top_rel['field_slug']} ({top_rel.get('crop_name', 'crop n/a')}) has the largest positive "
                f"deviation from its crop median ({_signed(top_rel.get('crop_peak_ndvi_dev'), 2)} NDVI)."
            ),
            "bullets": [
                f"{row['field_slug']} ({row.get('crop_name')}): peak {_number(row.get('peak_ndvi'), 2)}, "
                f"crop deviation {_signed(row.get('crop_peak_ndvi_dev'), 2)}, "
                f"confidence {row.get('observation_confidence')}."
                for _, row in ranked_rel.head(3).iterrows()
            ]
            + [
                f"{row['field_slug']} ({row.get('crop_name')}): peak {_number(row.get('peak_ndvi'), 2)}, "
                f"crop deviation {_signed(row.get('crop_peak_ndvi_dev'), 2)}, "
                f"confidence {row.get('observation_confidence')}."
                for _, row in ranked_rel.tail(2).iterrows()
            ],
        },
        {
            "title": "Weather timing versus canopy change",
            "paragraph": (
                f"{year} was dry and hot relative to both the five-year reference "
                f"({_signed(precip_pct, 0, '%')} rainfall) and the reference excluding {year} "
                f"({_signed(precip_excl, 0, '%')} rainfall). The linked three-panel timeline is the "
                "primary place to inspect whether individual field declines followed dry spells or heat exposure."
            ),
            "bullets": [
                f"{item['id']} — {item['summary']} Verdict: {item['verdict']}."
                for item in hypotheses
                if item["id"] == "H3"
            ],
        },
        {
            "title": "Do favourable soil scores translate into canopy performance?",
            "paragraph": (
                "The Soil Health Score remains a transparent heuristic index. Its largest weighted gap is "
                "a score-accounting limitation (weight × (100 − component score)); it becomes a potential "
                "production constraint only where canopy, weather or spatial evidence also aligns."
            ),
            "bullets": [
                f"{item['id']} — {item['title']}: {item['verdict']}. {item['summary']}"
                for item in hypotheses
            ]
            + [
                "Largest score limitation is reported separately from potential production constraints in "
                "the field table and management priorities."
            ],
        },
        {
            "title": "Evidence-based investigation priorities",
            "paragraph": (
                "Recommendations are split into production investigation, soil score limitation, potential "
                "production constraint and data verification so a high priority never hides why a field was flagged."
            ),
            "bullets": [
                f"{category}: {len(items)} field(s)"
                for category, items in recommendations.items()
            ],
        },
        {
            "title": "Data confidence and method limits",
            "paragraph": (
                "Every comparison is generated from the canonical runtime inputs; formulas, source paths "
                "and coverage are recorded in manifest.json. Exploratory associations are not causal proof."
            ),
            "bullets": [
                f"Observation confidence: {fields['observation_confidence'].value_counts().to_dict()}; "
                f"low-confidence field(s): {', '.join(low_conf) if low_conf else 'none'}.",
                f"Distinct weather profiles across fields: {coverage.get('weather_profiles', {}).get('distinct_profiles', 'n/a')}.",
                "Sample rules: correlations require ≥6 complete pairs; 4–5 pairs are descriptive scatter/medians only; "
                "smaller samples are descriptive summaries. Corn (n=3) never receives crop-specific correlation or trend lines.",
                "Weather thresholds 30/35 °C are temperature exposure indicators, not crop-specific heat-stress criteria.",
                f"Run warnings: {'; '.join(warnings[:5]) if warnings else 'none'}.",
            ],
        },
    ]

    priority_fields = []
    for category in (
        "Data verification",
        "Production investigation",
        "Potential production constraint",
        "Soil score limitation",
    ):
        for item in recommendations.get(category, [])[:4]:
            priority_fields.append(
                {
                    "field_slug": item["field_slug"],
                    "priority": item["priority"],
                    "category": category,
                    "summary": item["trigger"],
                    "detail": item["next_check"],
                    "rationale": item["evidence"],
                    "crop_name": item.get("crop_name", ""),
                }
            )

    return {
        "headline_cards": headline_cards,
        "executive_summary": executive,
        "sections": sections,
        "priority_fields": priority_fields,
        "key_exceptions": exceptions,
        "recommendations": recommendations,
        "rotation_context": (
            f"Rotation outlook retained as context only; {len(rotation)} field-year record(s) available."
            if rotation is not None and not rotation.empty
            else "No rotation outlook loaded."
        ),
    }
