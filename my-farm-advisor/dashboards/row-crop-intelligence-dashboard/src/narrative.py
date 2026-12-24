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


PRIORITY_LABELS = {
    "verify": "Verify",
    "priority": "Priority",
    "concern": "Concern",
    "positive": "Positive benchmark",
    "monitor": "Monitor",
}

MATERIALITY_THRESHOLDS: dict[str, float] = {
    "peak_strong": -0.05,
    "peak_moderate": -0.025,
    "peak_positive": 0.025,
    "iqr_excess": 0.05,
    "decline_excess": 0.02,
    "persistent_strong": 15.0,
    "persistent_moderate_min": 8.0,
    "moderate_count_for_priority": 3,
}


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _crop_label(crop: Any) -> str:
    text_value = str(crop or "crop")
    return text_value.lower()


def build_field_actions(
    fields: pd.DataFrame,
    thresholds: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Attach crop-relative ranks, materiality priorities and short field actions.

    Priority rules (documented in the dashboard methodology and manifest):

    * Verify: low observation confidence or fewer than 5 usable scenes.
    * Priority: a strong signal (persistent low-canopy area >=15% or
      crop-relative peak <=-0.05) or three moderate signals.
    * Concern: at least one moderate signal (crop-relative peak <=-0.025,
      IQR >= same-crop median + 0.05, post-peak decline >= same-crop median
      + 0.02 NDVI/30 d, or persistent low area >= max(8%, Q75)).
    * Positive benchmark: crop-relative peak >= +0.025 with adequate confidence.
    * Monitor: no material canopy/spatial trigger.

    Near-median peak differences never trigger a production concern by
    themselves, and low-confidence fields are always routed to verification.
    """
    if fields.empty:
        return fields.copy()
    limits = dict(MATERIALITY_THRESHOLDS)
    if thresholds:
        limits.update({key: float(value) for key, value in thresholds.items()})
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

    output["_decline_num"] = pd.to_numeric(
        output.get("post_peak_decline_per_30d", np.nan), errors="coerce"
    )
    output["_iqr_num"] = pd.to_numeric(
        output.get("within_field_iqr_ndvi", np.nan), errors="coerce"
    )
    crop_groups = output.groupby(output["crop_name"].fillna("Unknown"))
    output["crop_decline_median_per_30d"] = crop_groups["_decline_num"].transform("median")
    output["crop_iqr_median"] = crop_groups["_iqr_num"].transform("median")
    persistent_series = pd.to_numeric(output.get("persistent_low_pct", np.nan), errors="coerce")
    persistent_q75 = persistent_series.quantile(0.75) if persistent_series.notna().any() else 8.0
    persistent_threshold = max(8.0, float(persistent_q75)) if np.isfinite(persistent_q75) else 8.0
    output["materiality_persistent_threshold_pct"] = persistent_threshold

    work: list[dict[str, Any]] = []
    for _, row in output.iterrows():
        slug = str(row["field_slug"])
        crop = str(row.get("crop_name", "Unknown"))
        conf = str(row.get("observation_confidence", "n/a") or "n/a")
        usable = _finite(row.get("ndvi_usable_scene_count"))
        peak = _finite(row.get("peak_ndvi"))
        dev = _finite(row.get("crop_peak_ndvi_dev"))
        crop_peak_median = _finite(row.get("crop_peak_median"))
        iqr = _finite(row.get("within_field_iqr_ndvi"))
        iqr_med = _finite(row.get("crop_iqr_median"))
        decline = _finite(row.get("post_peak_decline_per_30d"))
        decline_med = _finite(row.get("crop_decline_median_per_30d"))
        persistent = _finite(row.get("persistent_low_pct"))
        stress = _finite(row.get("stress_induced_low_pct"))
        iqr_excess = (iqr - iqr_med) if (iqr is not None and iqr_med is not None) else None
        decline_excess = (
            (decline - decline_med) if (decline is not None and decline_med is not None) else None
        )

        verification = conf.lower() == "low" or (usable is not None and usable < 5)
        strong: list[str] = []
        moderate: list[str] = []
        if not verification:
            if persistent is not None:
                if persistent >= limits["persistent_strong"]:
                    strong.append("persistent_low")
                elif persistent >= max(limits["persistent_moderate_min"], persistent_threshold):
                    moderate.append("persistent_low")
            if dev is not None:
                if dev <= limits["peak_strong"]:
                    strong.append("peak_dev_strong")
                elif dev <= limits["peak_moderate"]:
                    moderate.append("peak_dev")
            if iqr_excess is not None and iqr_excess >= limits["iqr_excess"]:
                moderate.append("iqr_high")
            if decline_excess is not None and decline_excess >= limits["decline_excess"]:
                moderate.append("decline_fast")
            if strong or len(moderate) >= int(limits["moderate_count_for_priority"]):
                category = "priority"
            elif moderate:
                category = "concern"
            elif dev is not None and dev >= limits["peak_positive"]:
                category = "positive"
            else:
                category = "monitor"
        else:
            category = "verify"

        work.append(
            {
                "slug": slug,
                "crop": crop,
                "conf": conf,
                "usable": usable,
                "peak": peak,
                "dev": dev,
                "crop_peak_median": crop_peak_median,
                "iqr": iqr,
                "iqr_med": iqr_med,
                "iqr_excess": iqr_excess,
                "decline": decline,
                "decline_med": decline_med,
                "decline_excess": decline_excess,
                "persistent": persistent,
                "stress": stress,
                "category": category,
                "strong": strong,
                "moderate": moderate,
            }
        )

    positive_candidates = [item for item in work if item["category"] == "positive"]
    top_positive_slug = (
        max(positive_candidates, key=lambda item: item["dev"] if item["dev"] is not None else -9.0)["slug"]
        if positive_candidates
        else None
    )

    priorities: list[str] = []
    labels: list[str] = []
    summaries: list[str] = []
    short_actions: list[str] = []
    detailed_actions: list[str] = []
    rationales: list[str] = []
    signals: list[str] = []
    evidence_list: list[str] = []
    production_flags: list[bool] = []
    verification_flags: list[bool] = []
    overview_flags: list[bool] = []
    priority_keys: list[str] = []
    strong_counts: list[int] = []
    moderate_counts: list[int] = []
    potential_constraints: list[str] = []
    constraint_evidence: list[str] = []
    material_peak: list[bool] = []
    material_iqr: list[bool] = []
    material_decline: list[bool] = []
    material_persistent: list[bool] = []

    for item, (_, row) in zip(work, output.iterrows()):
        category = item["category"]
        crop = item["crop"]
        conf = item["conf"]
        usable = item["usable"]
        dev = item["dev"]
        peak = item["peak"]
        iqr = item["iqr"]
        iqr_med = item["iqr_med"]
        decline = item["decline"]
        decline_med = item["decline_med"]
        persistent = item["persistent"]
        stress = item["stress"]
        slug = item["slug"]
        soil_gap = _finite(row.get("largest_score_gap_points"))
        soil_label = str(row.get("largest_score_limitation", "") or "")
        reason = str(row.get("observation_confidence_reason", "") or "")

        evidence_bits: list[str] = []
        if peak is not None and dev is not None:
            crop_median_value = item["crop_peak_median"]
            median_text = (
                f" vs {_crop_label(crop)} median {_number(crop_median_value, 2)}"
                if crop_median_value is not None
                else ""
            )
            evidence_bits.append(
                f"Peak NDVI {_number(peak, 2)} ({_signed(dev, 3)} vs crop median)"
            )
        if iqr is not None:
            if iqr_med is not None:
                evidence_bits.append(f"IQR {_number(iqr, 2)} (crop median {_number(iqr_med, 2)})")
            else:
                evidence_bits.append(f"IQR {_number(iqr, 2)}")
        if persistent is not None:
            evidence_bits.append(f"Persistent low area {_pct(persistent)}")
        if stress is not None:
            evidence_bits.append(f"Stress-induced low area {_pct(stress)}")
        if decline is not None:
            if decline_med is not None:
                evidence_bits.append(
                    f"Post-peak decline {_number(decline, 2)} NDVI/30 d (crop median {_number(decline_med, 2)})"
                )
            else:
                evidence_bits.append(f"Post-peak decline {_number(decline, 2)} NDVI/30 d")
        evidence_bits.append(f"{conf} observation confidence")
        evidence = "; ".join(evidence_bits) + "."

        if category == "verify":
            usable_n = int(round(usable)) if usable is not None else 0
            signal = f"Only {usable_n} usable scenes" if usable_n < 5 else "Low observation confidence"
            action = "Verify canopy observations"
            detailed = (
                f"Verify Sentinel scene timing and cloud masking ({usable_n} usable scene(s), "
                f"{conf.lower()} confidence) and compare {slug} with other {_crop_label(crop)} fields "
                f"before treating the observed peak ({_number(peak, 2)}) as a production problem."
            )
            rationale = f"Data confidence {conf.lower()} with {usable_n} usable scene(s): {reason}."
            legacy_priority = "High" if usable_n <= 4 else "Medium"
        elif category in ("priority", "concern"):
            if "persistent_low" in item["strong"] or "persistent_low" in item["moderate"]:
                signal = f"{_pct(persistent)} persistent low-canopy area"
                action = "Inspect affected zones and compare soil moisture with stronger areas."
            elif "iqr_high" in item["moderate"]:
                signal = f"High canopy variability (IQR {_number(iqr, 2)})"
                action = "Check establishment uniformity and compare canopy variability across the field."
            elif "decline_fast" in item["moderate"]:
                signal = "Faster post-peak decline"
                action = "Inspect stress timing and compare decline with crop peers."
            else:
                signal = f"Below crop median by {_number(abs(dev) if dev is not None else np.nan, 3)} NDVI"
                action = "Scout canopy and verify the cause of weak performance."
            detailed = f"{action} Evidence: {evidence}"
            rationale = (
                f"{category} materiality: {', '.join(item['strong'] + item['moderate']) or 'moderate signal'}; "
                f"{conf.lower()} observation confidence."
            )
            legacy_priority = "High" if category == "priority" else "Medium"
        elif category == "positive":
            signal = (
                "Highest relative peak NDVI"
                if slug == top_positive_slug
                else f"Above crop median ({_signed(dev, 3)})"
            )
            action = "Review successful practices"
            detailed = (
                f"Use {slug} as a positive benchmark ({_signed(dev, 3)} NDVI above the "
                f"{_crop_label(crop)} median); review management and crop history as context."
            )
            rationale = f"Positive crop-relative canopy with {conf.lower()} observation confidence."
            legacy_priority = "Maintain"
        else:
            signal = "Within expected range"
            action = "Maintain current monitoring"
            detailed = "Maintain current practices and monitor subsequent imagery."
            rationale = "No material crop-relative, spatial or confidence trigger."
            legacy_priority = "Maintain"

        overview_flag = category in ("verify", "priority", "concern") or (
            category == "positive" and slug == top_positive_slug
        )

        constraints: list[str] = []
        constraint_bits: list[str] = []
        if category in ("priority", "concern"):
            for spec in soil_metrics.COMPONENT_SPECS:
                gap_col = f"{spec['key']}_gap_points"
                score_col = spec["score_column"]
                score = _finite(row.get(score_col))
                gap = _finite(row.get(gap_col))
                if score is None or gap is None:
                    continue
                if score < 70.0 and gap >= 5.0:
                    constraints.append(spec["label"])
                    raw = row.get(spec["raw_column"], "n/a")
                    constraint_bits.append(
                        f"{spec['label']} component score {_number(score, 0)}/100 "
                        f"(gap {_number(gap, 1)} pts; raw {raw})"
                    )

        priorities.append(legacy_priority)
        labels.append(PRIORITY_LABELS[category])
        priority_keys.append(category)
        summaries.append(action)
        short_actions.append(action)
        detailed_actions.append(detailed)
        rationales.append(rationale)
        signals.append(signal)
        evidence_list.append(evidence)
        production_flags.append(category in ("priority", "concern"))
        verification_flags.append(category == "verify")
        overview_flags.append(bool(overview_flag))
        strong_counts.append(len(item["strong"]))
        moderate_counts.append(len(item["moderate"]))
        potential_constraints.append("; ".join(constraints))
        constraint_evidence.append("; ".join(constraint_bits))
        material_peak.append("peak_dev_strong" in item["strong"] or "peak_dev" in item["moderate"])
        material_iqr.append("iqr_high" in item["moderate"])
        material_decline.append("decline_fast" in item["moderate"])
        material_persistent.append(
            "persistent_low" in item["strong"] or "persistent_low" in item["moderate"]
        )

    output["investigation_priority"] = priority_keys
    output["investigation_priority_label"] = labels
    output["priority_signal"] = signals
    output["priority_evidence"] = evidence_list
    output["priority_action_short"] = short_actions
    output["overview_priority_flag"] = overview_flags
    output["priority_strong_count"] = strong_counts
    output["priority_moderate_count"] = moderate_counts
    output["materiality_peak_flag"] = material_peak
    output["materiality_iqr_flag"] = material_iqr
    output["materiality_decline_flag"] = material_decline
    output["materiality_persistent_flag"] = material_persistent
    output["action_priority"] = priorities
    output["priority_action"] = summaries
    output["recommended_action"] = detailed_actions
    output["action_rationale"] = rationales
    output["production_investigation_flag"] = production_flags
    output["data_verification_flag"] = verification_flags
    output["potential_production_constraints"] = potential_constraints
    output["potential_constraint_evidence"] = constraint_evidence
    output = output.drop(columns=["_decline_num", "_iqr_num"], errors="ignore")
    return output


def materiality_sensitivity(fields: pd.DataFrame) -> dict[str, Any]:
    """Document thresholds and check priority stability under stricter/looser rules."""
    if fields.empty:
        return {
            "thresholds": dict(MATERIALITY_THRESHOLDS),
            "near_median_peak_fields": [],
            "near_median_peak_flagged": [],
            "strict_priority_counts": {},
            "loose_priority_counts": {},
            "strict_changed_fields": [],
            "loose_changed_fields": [],
        }
    base = fields.copy()
    base_priority = (
        base["investigation_priority"].astype(str)
        if "investigation_priority" in base.columns
        else pd.Series("monitor", index=base.index)
    )
    dev = pd.to_numeric(base.get("crop_peak_ndvi_dev"), errors="coerce")
    confidence = base.get("observation_confidence", pd.Series("n/a", index=base.index)).astype(str)
    near_mask = dev.abs() < abs(float(MATERIALITY_THRESHOLDS["peak_positive"])) if dev.notna().any() else pd.Series(False, index=base.index)
    near_fields = base.loc[near_mask, "field_slug"].astype(str).tolist()
    near_flagged = base.loc[
        near_mask
        & confidence.str.lower().ne("low")
        & base_priority.isin(["priority", "concern"])
        & (~base.get("materiality_iqr_flag", False).astype(bool))
        & (~base.get("materiality_decline_flag", False).astype(bool))
        & (~base.get("materiality_persistent_flag", False).astype(bool)),
        "field_slug",
    ].astype(str).tolist()
    strict = dict(MATERIALITY_THRESHOLDS)
    strict.update(
        {
            "peak_strong": -0.06,
            "peak_moderate": -0.03,
            "peak_positive": 0.035,
            "iqr_excess": 0.065,
            "decline_excess": 0.025,
            "persistent_strong": 20.0,
            "persistent_moderate_min": 10.0,
            "moderate_count_for_priority": 4,
        }
    )
    loose = dict(MATERIALITY_THRESHOLDS)
    loose.update(
        {
            "peak_strong": -0.04,
            "peak_moderate": -0.02,
            "peak_positive": 0.02,
            "iqr_excess": 0.04,
            "decline_excess": 0.015,
            "persistent_strong": 12.0,
            "persistent_moderate_min": 6.0,
            "moderate_count_for_priority": 2,
        }
    )
    drop_cols = [
        "investigation_priority",
        "investigation_priority_label",
        "priority_signal",
        "priority_evidence",
        "priority_action_short",
        "overview_priority_flag",
        "priority_strong_count",
        "priority_moderate_count",
        "materiality_peak_flag",
        "materiality_iqr_flag",
        "materiality_decline_flag",
        "materiality_persistent_flag",
        "production_investigation_flag",
        "data_verification_flag",
        "action_priority",
        "priority_action",
        "recommended_action",
        "action_rationale",
        "potential_production_constraints",
        "potential_constraint_evidence",
        "crop_iqr_median",
        "crop_decline_median_per_30d",
        "materiality_persistent_threshold_pct",
    ]
    clean = base.drop(columns=[col for col in drop_cols if col in base.columns])
    strict_result = build_field_actions(clean, thresholds=strict).set_index("field_slug")
    loose_result = build_field_actions(clean, thresholds=loose).set_index("field_slug")
    base_by_slug = base.set_index("field_slug")["investigation_priority"].astype(str) if "investigation_priority" in base.columns else pd.Series("monitor", index=base["field_slug"])
    strict_changed = [
        str(slug)
        for slug in base_by_slug.index
        if slug in strict_result.index and strict_result.loc[slug, "investigation_priority"] != base_by_slug.loc[slug]
    ]
    loose_changed = [
        str(slug)
        for slug in base_by_slug.index
        if slug in loose_result.index and loose_result.loc[slug, "investigation_priority"] != base_by_slug.loc[slug]
    ]
    return {
        "thresholds": dict(MATERIALITY_THRESHOLDS),
        "rule": "near-median peak differences (<|0.025| NDVI) never trigger a concern without a spatial or decline signal; low-confidence fields are verified first",
        "near_median_peak_fields": near_fields,
        "near_median_peak_flagged": near_flagged,
        "strict_priority_counts": {
            str(key): int(value)
            for key, value in strict_result["investigation_priority"].value_counts().items()
        },
        "loose_priority_counts": {
            str(key): int(value)
            for key, value in loose_result["investigation_priority"].value_counts().items()
        },
        "strict_changed_fields": strict_changed,
        "loose_changed_fields": loose_changed,
    }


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
        conf = str(row.get("observation_confidence", "n/a"))
        priority = str(row.get("action_priority", "Maintain"))
        if bool(row.get("data_verification_flag")):
            usable = _finite(row.get("ndvi_usable_scene_count"))
            categories["Data verification"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": priority,
                    "trigger": (
                        f"{_number(usable, 0)} usable scene(s); "
                        f"{conf.lower()} observation confidence"
                    ),
                    "evidence": str(row.get("priority_evidence", "") or ""),
                    "confidence": "Low observation confidence — verify before interpretation",
                    "next_check": str(row.get("recommended_action", "") or ""),
                }
            )
        if bool(row.get("production_investigation_flag")):
            categories["Production investigation"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": priority,
                    "trigger": str(row.get("priority_signal", "") or ""),
                    "evidence": str(row.get("priority_evidence", "") or ""),
                    "confidence": f"{conf} observation confidence; exploratory association",
                    "next_check": str(row.get("recommended_action", "") or ""),
                }
            )

        soil_label = str(row.get("largest_score_limitation", "") or "")
        soil_gap = _finite(row.get("largest_score_gap_points"))
        if soil_label and soil_gap is not None and soil_gap >= 6.0:
            score = _finite(row.get("limiting_component_score"))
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
            dev = _finite(row.get("crop_peak_ndvi_dev"))
            persistent = _finite(row.get("persistent_low_pct"))
            categories["Potential production constraint"].append(
                {
                    "field_slug": slug,
                    "crop_name": crop,
                    "priority": priority,
                    "trigger": f"Potential production constraint: {constraints}",
                    "evidence": (
                        f"{row.get('potential_constraint_evidence', '')}; crop-relative peak NDVI "
                        f"{_signed(dev, 3)}"
                        + (
                            f"; persistent low area {_pct(persistent)}"
                            if persistent is not None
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
