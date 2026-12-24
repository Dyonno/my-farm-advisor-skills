"""Orchestrate the grower-level Row Crop Intelligence Plotly dashboard."""

from __future__ import annotations

import hashlib
import html
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import inputs as inputs_module
import map_panel
import narrative as narrative_module
import ndvi_metrics
import plotting
import relationship_panel
import relationships
import soil_metrics
import spatial_metrics
import spatial_panel
import timeline_panel
import weather_metrics

DASHBOARD_SUBDIR = "row-crop-intelligence"
STATE_NAMES = {
    "IA": "Iowa",
    "IL": "Illinois",
    "NE": "Nebraska",
    "KS": "Kansas",
    "MN": "Minnesota",
    "MO": "Missouri",
    "WI": "Wisconsin",
    "US": "",
}


@dataclass
class DashboardParams:
    """Inputs, thresholds, and output locations for one grower-year run."""

    data_root: Path
    grower_slug: str = "ia-demo-grower"
    farm_slug: str | None = None
    year: int = 2023
    baseline_start: int = 2021
    baseline_end: int = 2025
    output_path: Path | None = None
    artifacts_dir: Path | None = None
    ndvi_min_valid_pct: float = 10.0
    dry_run: bool = False

    @property
    def baseline_years(self) -> tuple[int, ...]:
        return tuple(range(self.baseline_start, self.baseline_end + 1))

    @property
    def label(self) -> str:
        farm_label = self.farm_slug or "all farms"
        return f"{self.grower_slug}/{farm_label} / {self.year}"


@dataclass
class PreparedDashboard:
    """Everything computed before figures and files are written."""

    params: DashboardParams
    inputs: inputs_module.GrowerInputs
    farm_metadata: dict[str, Any]
    boundaries: dict[str, Any]
    fields: pd.DataFrame
    soil_components: pd.DataFrame
    ndvi_scenes: pd.DataFrame
    weather_field_yearly: pd.DataFrame
    weather_yearly: pd.DataFrame
    baseline: dict[str, Any]
    precip_cumulative: pd.DataFrame
    cdl_history: pd.DataFrame
    rotation: pd.DataFrame
    weather: pd.DataFrame
    weather_events: pd.DataFrame
    weather_intervals: pd.DataFrame
    weather_profiles: dict[str, Any]
    spatial_scenes: pd.DataFrame
    spatial_surfaces: dict[str, dict[str, Any]]
    relationship_matrix: dict[str, Any]
    hypotheses: list[dict[str, Any]]
    timeline_payload: dict[str, Any]
    recommendations: dict[str, list[dict[str, Any]]]
    narrative: dict[str, Any]
    coverage: dict[str, Any]
    warnings: list[str]


def _fmt_number(value: Any, digits: int = 0, missing: str = "—") -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return missing
    if not np.isfinite(number):
        return missing
    return f"{number:,.{digits}f}"


def _fmt_signed(value: Any, digits: int = 0, suffix: str = "") -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not np.isfinite(number):
        return "—"
    sign = "+" if number >= 0 else "−"
    return f"{sign}{abs(number):,.{digits}f}{suffix}"


def _fmt_date(value: Any, fmt: str = "%Y-%m-%d") -> str:
    if value is None or pd.isna(value):
        return "—"
    try:
        return pd.Timestamp(value).strftime(fmt)
    except Exception:
        return str(value)


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def summarize_crop_history(
    cdl: pd.DataFrame,
    field_order: list[str],
    end_year: int,
) -> pd.DataFrame:
    """Return dominant CDL crop and purity per field-year up to `end_year`."""
    columns = [
        "field_slug",
        "year",
        "crop_code",
        "crop_name",
        "purity_pct",
        "pixel_count",
        "total_pixels",
        "crop_source",
    ]
    if cdl.empty:
        return pd.DataFrame(columns=columns)
    frame = cdl.copy()
    frame["year"] = pd.to_numeric(frame["year"], errors="coerce")
    frame = frame.dropna(subset=["year"])
    frame["year"] = frame["year"].astype(int)
    frame = frame.loc[frame["year"] <= int(end_year)]
    frame["pixel_count"] = pd.to_numeric(frame["pixel_count"], errors="coerce").fillna(0.0)
    rows: list[dict[str, Any]] = []
    for slug in field_order:
        for year in sorted(frame["year"].unique().tolist()):
            group = frame.loc[
                (frame["field_slug"].astype(str) == slug) & (frame["year"] == int(year))
            ].sort_values("pixel_count", ascending=False)
            if group.empty:
                continue
            total = float(group["pixel_count"].sum())
            dominant = group.iloc[0]
            rows.append(
                {
                    "field_slug": slug,
                    "year": int(year),
                    "crop_code": int(pd.to_numeric(dominant.get("crop_code"), errors="coerce") or 0),
                    "crop_name": str(dominant.get("crop_name", "")),
                    "purity_pct": 100.0 * float(dominant["pixel_count"]) / total if total else np.nan,
                    "pixel_count": int(float(dominant["pixel_count"])),
                    "total_pixels": int(total),
                    "crop_source": str(dominant.get("crop_source", "cdl")),
                }
            )
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows).sort_values(["field_slug", "year"]).reset_index(drop=True)


def _pretty_entity(slug: str, state: str, kind: str) -> str:
    state_name = STATE_NAMES.get(str(state).upper(), "")
    if "demo" in slug and state_name:
        return f"{state_name} Demo {kind.capitalize()}"
    return slug.replace("-", " ").replace("_", " ").title()


def _county_label(fields: pd.DataFrame) -> str:
    if fields.empty:
        return ""
    counties = [str(value) for value in fields["county"].dropna().unique() if str(value)]
    states = [str(value) for value in fields["state"].dropna().unique() if str(value)]
    if len(counties) == 1 and len(states) == 1:
        state_name = STATE_NAMES.get(states[0].upper(), states[0])
        return f"{counties[0]} County, {state_name}" if state_name else f"{counties[0]} County"
    return f"{len(counties)} counties" if counties else ""


def _select_columns(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    available = [column for column in columns if column in frame.columns]
    return frame[available].copy() if available else pd.DataFrame(index=frame.index)


def _merge_frame(base: pd.DataFrame, extra: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if extra.empty or "field_slug" not in extra.columns:
        return base
    use = extra[[column for column in columns if column in extra.columns]].copy()
    if use.empty:
        return base
    use = use.drop_duplicates(subset=["field_slug"], keep="first")
    overlap = [column for column in use.columns if column != "field_slug" and column in base.columns]
    if overlap:
        use = use.drop(columns=overlap)
    return base.merge(use, on="field_slug", how="left")


def _concat_frames(frames: list[pd.DataFrame]) -> pd.DataFrame:
    usable = [frame for frame in frames if frame is not None and not frame.empty]
    if not usable:
        for frame in frames:
            if frame is not None:
                return frame.copy()
        return pd.DataFrame()
    return pd.concat(usable, ignore_index=True)


def _prepare_farm(
    farm_inputs: inputs_module.DashboardInputs,
    params: DashboardParams,
) -> dict[str, Any]:
    """Load and merge every layer for one farm before grower-level aggregation."""
    warnings: list[str] = []
    boundaries = inputs_module.load_boundaries(farm_inputs)
    fields = inputs_module.load_field_metadata(farm_inputs, boundaries)
    fields["farm_slug"] = farm_inputs.farm_slug

    soil, soil_warnings = inputs_module.load_soil_summary(farm_inputs)
    terrain, terrain_warnings = inputs_module.load_terrain_summary(farm_inputs)
    weather, weather_warnings = inputs_module.load_weather(farm_inputs)
    cdl, cdl_warnings = inputs_module.load_cdl(farm_inputs)
    rotation, rotation_warnings = inputs_module.load_crop_rotation(farm_inputs)
    warnings.extend(
        soil_warnings + terrain_warnings + weather_warnings + cdl_warnings + rotation_warnings
    )

    fields = _merge_frame(
        fields,
        soil,
        [
            "field_slug",
            "n_mukeys",
            "n_components",
            "n_horizons",
            "avg_om_pct",
            "avg_ph",
            "total_aws_inches",
            "avg_cec",
            "avg_clay_pct",
            "avg_sand_pct",
            "dominant_soil",
            "drainage_class",
            "soil_source",
            "ph_constraint",
            "erosion_risk",
        ],
    )
    fields = _merge_frame(
        fields,
        terrain,
        [
            "field_slug",
            "conditioning_status",
            "elevation_min_m",
            "elevation_max_m",
            "elevation_range_m",
            "slope_percent_p05",
            "slope_percent_p50",
            "slope_percent_p95",
            "ponding_risk_area",
            "erosion_proxy_area",
            "quality_warning_count",
        ],
    )
    fields = soil_metrics.compute_soil_health(fields)

    ndvi_scenes, ndvi_warnings = ndvi_metrics.load_ndvi_scenes(
        farm_inputs, min_valid_pct=params.ndvi_min_valid_pct
    )
    warnings.extend(ndvi_warnings)

    return {
        "farm_slug": farm_inputs.farm_slug,
        "warnings": warnings,
        "boundaries": boundaries,
        "fields": fields,
        "weather": weather,
        "cdl": cdl,
        "rotation": rotation,
        "ndvi_scenes": ndvi_scenes,
        "metadata": inputs_module.load_farm_metadata(farm_inputs),
    }


def prepare(params: DashboardParams) -> PreparedDashboard:
    """Load all farms for the grower, compute metrics and narrative, build coverage."""
    grower_inputs = inputs_module.resolve_grower_inputs(
        data_root=params.data_root,
        grower_slug=params.grower_slug,
        year=params.year,
        farm_slug=params.farm_slug,
        baseline_start=params.baseline_start,
        baseline_end=params.baseline_end,
    )
    parts = [_prepare_farm(farm_inputs, params) for farm_inputs in grower_inputs.farms]
    multi_farm = len(parts) > 1
    warnings: list[str] = []
    for part in parts:
        prefix = f"{part['farm_slug']}: " if multi_farm else ""
        warnings.extend(prefix + warning for warning in part["warnings"])

    farm_metadata: dict[str, Any] = {"farms": [], "grower": {}}
    boundary_features: list[dict[str, Any]] = []
    for part in parts:
        metadata = part["metadata"] if isinstance(part["metadata"], dict) else {}
        farm_entry = metadata.get("farm") if isinstance(metadata.get("farm"), dict) else {}
        farm_entry = dict(farm_entry)
        farm_entry["farm_slug"] = part["farm_slug"]
        farm_metadata["farms"].append(farm_entry)
        if isinstance(metadata.get("grower"), dict) and metadata["grower"]:
            farm_metadata["grower"] = metadata["grower"]
        collection = part["boundaries"] if isinstance(part["boundaries"], dict) else {}
        for feature in collection.get("features", []):
            if not isinstance(feature, dict):
                continue
            item = dict(feature)
            props = dict(item.get("properties") or {})
            props.setdefault("farm_slug", part["farm_slug"])
            item["properties"] = props
            boundary_features.append(item)
    boundaries = {"type": "FeatureCollection", "features": boundary_features}

    fields = _concat_frames([part["fields"] for part in parts])
    weather = _concat_frames([part["weather"] for part in parts])
    cdl = _concat_frames([part["cdl"] for part in parts])
    rotation = _concat_frames([part["rotation"] for part in parts])
    ndvi_scenes = _concat_frames([part["ndvi_scenes"] for part in parts])

    # Weather baseline and target-year field summaries across all reporting fields.
    weather_field_yearly = weather_metrics.compute_field_year_weather(
        weather, sorted(set(params.baseline_years) | {params.year})
    )
    weather_yearly, baseline = weather_metrics.compute_farm_yearly_weather(
        weather_field_yearly, params.baseline_years, params.year
    )
    precip_cumulative = weather_metrics.compute_cumulative_precipitation(
        weather, params.year, params.baseline_years
    )

    target_weather = weather_field_yearly.loc[
        weather_field_yearly["year"] == int(params.year)
    ].copy()
    if not target_weather.empty:
        target_weather = target_weather.rename(
            columns={
                "precip_mm": "season_precip_mm",
                "gdd": "season_gdd",
                "mean_t2m": "season_mean_t2m",
                "heat_days": "season_heat_days",
                "extreme_heat_days": "season_extreme_heat_days",
                "heavy_rain_days": "season_heavy_rain_days",
                "data_coverage_pct": "weather_data_coverage_pct",
                "max_t2m_max": "season_max_t2m_max",
            }
        )
    fields = _merge_frame(
        fields,
        target_weather,
        [
            "field_slug",
            "season_precip_mm",
            "season_gdd",
            "season_mean_t2m",
            "season_heat_days",
            "season_extreme_heat_days",
            "season_heavy_rain_days",
            "weather_data_coverage_pct",
            "season_max_t2m_max",
        ],
    )

    # Crop history and rotation outlook.
    cdl_history = summarize_crop_history(
        cdl, list(grower_inputs.field_slugs), params.year
    )
    if not cdl_history.empty:
        crop_target = cdl_history.loc[cdl_history["year"] == int(params.year)].rename(
            columns={
                "crop_name": "crop_name",
                "purity_pct": "crop_purity_pct",
                "crop_code": "crop_code",
            }
        )
        fields = _merge_frame(
            fields,
            crop_target,
            ["field_slug", "crop_name", "crop_purity_pct", "crop_code"],
        )
    if "crop_name" not in fields.columns:
        fields["crop_name"] = "Unknown"
    fields["crop_name"] = fields["crop_name"].fillna("Unknown").astype(str)
    if "crop_purity_pct" not in fields.columns:
        fields["crop_purity_pct"] = np.nan

    rotation_keep = [
        "field_slug",
        "predicted_next_crop",
        "predicted_following_crop",
        "rotation_confidence",
        "rotation_outlook",
        "rotation_sequence",
    ]
    if not rotation.empty:
        rotation_use = rotation[[c for c in rotation_keep if c in rotation.columns]].copy()
        rotation_use = rotation_use.rename(
            columns={
                "predicted_next_crop": "next_crop",
                "predicted_following_crop": "following_crop",
            }
        )
        fields = _merge_frame(
            fields,
            rotation_use,
            [
                "field_slug",
                "next_crop",
                "following_crop",
                "rotation_confidence",
                "rotation_outlook",
                "rotation_sequence",
            ],
        )
    for column in ("next_crop", "following_crop", "rotation_confidence", "rotation_outlook"):
        if column not in fields.columns:
            fields[column] = np.nan

    # Sentinel NDVI scene statistics, canopy metrics and observation confidence.
    ndvi_summary = ndvi_metrics.summarize_target_year(ndvi_scenes, params.year)
    fields = _merge_frame(
        fields,
        ndvi_summary,
        [
            "field_slug",
            "ndvi_scene_count",
            "ndvi_usable_scene_count",
            "ndvi_low_valid_excluded",
            "peak_ndvi",
            "peak_ndvi_date",
            "peak_ndvi_p95",
            "season_mean_ndvi",
            "seasonal_ndvi_integral",
            "post_peak_ndvi_decline",
            "post_peak_decline_per_30d",
            "post_peak_scene_count",
            "post_peak_days",
            "canopy_persistence_days",
            "canopy_persistence_censored",
            "ndvi_first_scene_date",
            "ndvi_last_scene_date",
            "ndvi_coverage_months",
            "observation_confidence",
            "observation_confidence_score",
            "observation_confidence_reason",
            "post_peak_metric_status",
            "canopy_metric_flags",
            "ndvi_median_valid_pct",
        ],
    )
    fields = ndvi_metrics.add_crop_relative_metrics(fields)

    # Within-field spatial patterns require usable scenes that share one grid.
    spatial_scenes, spatial_field_metrics, spatial_surfaces, spatial_warnings = (
        spatial_metrics.compute_spatial_metrics(ndvi_scenes, fields, params.year)
    )
    warnings.extend(spatial_warnings)
    fields = _merge_frame(
        fields,
        spatial_field_metrics,
        [
            "field_slug",
            "spatial_available",
            "spatial_scene_count",
            "spatial_developed_scene_count",
            "spatial_peak_window_median_ndvi",
            "spatial_p10_ndvi",
            "spatial_p90_ndvi",
            "within_field_iqr_ndvi",
            "pct_below_crop_benchmark",
            "persistent_low_pct",
            "stress_induced_low_pct",
            "pre_peak_low_pct",
            "post_peak_low_pct",
            "spatial_persistence_confidence",
            "spatial_confidence_reason",
        ],
    )

    # Time-linked weather exposure around each field's observed peak.
    weather_events, weather_intervals, weather_event_warnings = (
        weather_metrics.compute_weather_event_metrics(
            weather, fields, ndvi_scenes, params.year
        )
    )
    warnings.extend(weather_event_warnings)
    weather_profiles = weather_metrics.summarize_weather_profiles(fields)

    # Field-level actions and evidence flags depend on all merged field layers.
    fields = narrative_module.build_field_actions(fields)
    field_order_map = {
        slug: index for index, slug in enumerate(grower_inputs.field_slugs)
    }
    fields["_field_order"] = fields["field_slug"].map(field_order_map).fillna(len(field_order_map))
    fields = fields.sort_values("_field_order", kind="stable").drop(columns="_field_order").reset_index(drop=True)

    # Coverage summary.
    field_count = len(grower_inputs.field_slugs)
    ndvi_fields = int(fields["peak_ndvi"].notna().sum()) if "peak_ndvi" in fields else 0
    soil_fields = (
        int((fields.get("soil_health_coverage_pct", pd.Series(dtype=float)).fillna(0) > 0).sum())
        if field_count
        else 0
    )
    terrain_fields = (
        int(fields["slope_percent_p50"].notna().sum())
        if "slope_percent_p50" in fields.columns
        else 0
    )
    weather_fields = (
        int(fields["season_precip_mm"].notna().sum())
        if "season_precip_mm" in fields.columns
        else 0
    )
    cdl_fields = int((fields["crop_name"] != "Unknown").sum()) if "crop_name" in fields else 0
    boundary_fields = int(fields["has_boundary"].fillna(False).sum()) if "has_boundary" in fields else 0
    spatial_fields = (
        int(fields["spatial_available"].fillna(False).astype(bool).sum())
        if "spatial_available" in fields.columns
        else 0
    )
    full_mask = (
        fields.get("peak_ndvi", pd.Series(dtype=float)).notna()
        & (fields.get("soil_health_coverage_pct", pd.Series(dtype=float)).fillna(0) > 0)
        & fields.get("slope_percent_p50", pd.Series(dtype=float)).notna()
        & fields.get("season_precip_mm", pd.Series(dtype=float)).notna()
        & fields.get("spatial_available", pd.Series(dtype=bool)).fillna(False)
        & (fields["crop_name"] != "Unknown")
    )
    target_scenes = ndvi_scenes.loc[ndvi_scenes["year"] == int(params.year)] if not ndvi_scenes.empty else ndvi_scenes
    coverage = {
        "field_count": field_count,
        "farm_count": len(grower_inputs.farms),
        "farm_slugs": list(grower_inputs.farm_slugs),
        "fields_with_full_layers": int(full_mask.sum()) if not fields.empty else 0,
        "boundary_fields": boundary_fields,
        "ndvi_fields": ndvi_fields,
        "ndvi_usable_scenes_2023": int(target_scenes["usable"].sum()) if not target_scenes.empty else 0,
        "ndvi_scenes_2023_total": int(len(target_scenes)),
        "ndvi_low_valid_excluded_2023": int((~target_scenes["usable"]).sum()) if not target_scenes.empty else 0,
        "ndvi_years_available": sorted(int(y) for y in ndvi_scenes["year"].unique()) if not ndvi_scenes.empty else [],
        "soil_fields": soil_fields,
        "terrain_fields": terrain_fields,
        "weather_fields": weather_fields,
        "spatial_fields": spatial_fields,
        "weather_profiles": weather_profiles,
        "cdl_fields": cdl_fields,
        "crop_counts": {
            str(crop): int(count)
            for crop, count in fields["crop_name"].value_counts().items()
        },
        "observation_confidence_counts": {
            str(label): int(count)
            for label, count in fields["observation_confidence"].fillna("n/a").value_counts().items()
        },
        "terrain_statuses": (
            fields["conditioning_status"].fillna("unknown").value_counts().to_dict()
            if "conditioning_status" in fields.columns
            else {}
        ),
    }
    if coverage["fields_with_full_layers"] < field_count:
        warnings.append(
            f"{field_count - coverage['fields_with_full_layers']} field(s) are missing one or more data layers."
        )
    if coverage["ndvi_low_valid_excluded_2023"]:
        warnings.append(
            f"{coverage['ndvi_low_valid_excluded_2023']} low-valid 2023 Sentinel scene(s) excluded (<{params.ndvi_min_valid_pct:.0f}% valid pixels)."
        )

    # Exploratory relationships, explicit hypothesis verdicts and priorities.
    matrix = relationships.build_relationship_matrix(fields)
    weather_context = {
        "intervals": weather_intervals,
        "baseline": baseline,
        "profile_count": weather_profiles.get("distinct_profiles", 0),
        "profiles": weather_profiles,
    }
    hypotheses = relationships.evaluate_hypotheses(fields, matrix, weather_context)
    recommendations = narrative_module.build_recommendations(fields)
    narrative_payload = narrative_module.build_narrative(
        fields=fields,
        weather_yearly=weather_yearly,
        baseline=baseline,
        rotation=rotation,
        year=params.year,
        coverage=coverage,
        warnings=warnings,
        hypotheses=hypotheses,
        recommendations=recommendations,
        matrix=matrix,
    )
    timeline_payload = timeline_panel.build_timeline_payload(
        fields,
        ndvi_scenes,
        weather,
        params.year,
        precip_cumulative,
        baseline,
        weather_events,
    )
    if not fields.empty:
        timeline_payload["default_field"] = _default_field_slug(fields)

    soil_component_columns = ["field_slug"]
    for spec in soil_metrics.COMPONENT_SPECS:
        soil_component_columns.extend(
            [spec["raw_column"], spec["score_column"], f"{spec['key']}_points"]
        )
    soil_component_columns.extend(
        [
            "soil_health_score",
            "soil_health_coverage_pct",
            "limiting_component",
            "limiting_component_score",
            "dominant_soil",
        ]
    )
    soil_components = _select_columns(fields, soil_component_columns)

    return PreparedDashboard(
        params=params,
        inputs=grower_inputs,
        farm_metadata=farm_metadata,
        boundaries=boundaries,
        fields=fields,
        soil_components=soil_components,
        ndvi_scenes=ndvi_scenes,
        weather_field_yearly=weather_field_yearly,
        weather_yearly=weather_yearly,
        baseline=baseline,
        precip_cumulative=precip_cumulative,
        cdl_history=cdl_history,
        rotation=rotation,
        weather=weather,
        weather_events=weather_events,
        weather_intervals=weather_intervals,
        weather_profiles=weather_profiles,
        spatial_scenes=spatial_scenes,
        spatial_surfaces=spatial_surfaces,
        relationship_matrix=matrix,
        hypotheses=hypotheses,
        timeline_payload=timeline_payload,
        recommendations=recommendations,
        narrative=narrative_payload,
        coverage=coverage,
        warnings=warnings,
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_record(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    path = Path(path)
    if not path.exists():
        return None
    return {
        "path": str(path),
        "bytes": int(path.stat().st_size),
        "sha256": _sha256(path),
    }


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if np.isfinite(number) else None
    if isinstance(value, (str, bytes)):
        return value
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except (AttributeError, ValueError):
            return value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _html_kpi(label: str, value: str, sub: str, accent: str = "green") -> str:
    return (
        f'<div class="kpi kpi--{accent}">'
        f'<div class="kpi__label">{_esc(label)}</div>'
        f'<div class="kpi__value">{_esc(value)}</div>'
        f'<div class="kpi__sub">{_esc(sub)}</div>'
        "</div>"
    )


def _html_story_card(card: dict[str, Any]) -> str:
    tone = card.get("tone", "green")
    return (
        f'<article class="story-card story-card--{_esc(tone)}">'
        f'<div class="story-card__eyebrow">{_esc(card.get("eyebrow", ""))}</div>'
        f'<h3>{_esc(card.get("title", ""))}</h3>'
        f'<p>{_esc(card.get("text", ""))}</p>'
        "</article>"
    )


def _html_chart_card(
    figure_html: str,
    title: str,
    subtitle: str = "",
    *,
    span: str = "span-6",
    extra_class: str = "",
) -> str:
    subtitle_html = f'<p class="chart-card__sub">{_esc(subtitle)}</p>' if subtitle else ""
    return (
        f'<article class="chart-card {span} {extra_class}">'
        f'<header class="chart-card__head"><h3>{_esc(title)}</h3>{subtitle_html}</header>'
        f'<div class="chart-card__body">{figure_html}</div>'
        "</article>"
    )


def _html_weather_table(weather_yearly: pd.DataFrame, target_year: int) -> str:
    if weather_yearly.empty:
        return '<p class="muted">No weather baseline rows available.</p>'
    rows: list[str] = []
    for _, row in weather_yearly.sort_values("year").iterrows():
        highlight = " class=\"is-target\"" if int(row["year"]) == int(target_year) else ""
        rows.append(
            "<tr"
            + highlight
            + ">"
            f"<td><strong>{int(row['year'])}</strong></td>"
            f"<td>{_fmt_number(row['precip_mm'], 0)}</td>"
            f"<td>{_fmt_signed(row.get('precip_anomaly_mm'), 0)} mm</td>"
            f"<td>{_fmt_signed(row.get('precip_anomaly_pct'), 1, '%')}</td>"
            f"<td>{_fmt_number(row['gdd'], 0)}</td>"
            f"<td>{_fmt_signed(row.get('gdd_anomaly'), 0)}</td>"
            f"<td>{_fmt_signed(row.get('gdd_anomaly_pct'), 1, '%')}</td>"
            f"<td>{_fmt_number(row['heat_days'], 1)}</td>"
            f"<td>{_fmt_number(row['extreme_heat_days'], 1)}</td>"
            f"<td>{_fmt_number(row['heavy_rain_days'], 1)}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table">'
        "<thead><tr>"
        "<th>Year</th><th>Precip (mm)</th><th>Precip anomaly</th><th>Precip anomaly %</th>"
        "<th>GDD</th><th>GDD anomaly</th><th>GDD anomaly %</th>"
        "<th>Heat days ≥30 °C</th><th>Extreme heat ≥35 °C</th><th>Heavy rain ≥25 mm</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        '<p class="footnote">Farm mean across reporting fields for the fixed Apr 1–Oct 31 growing season. '
        "Anomalies compare each year with the 2021–2025 baseline mean; the target year is highlighted.</p>"
    )


def _html_soil_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No soil component rows available.</p>'
    ordered = fields.sort_values("soil_health_score", ascending=False, na_position="last")
    rows: list[str] = []
    for _, row in ordered.iterrows():
        crop = str(row.get("crop_name", "Unknown"))
        limitation = str(row.get("largest_score_limitation", "") or "—")
        gap = row.get("largest_score_gap_points")
        second = str(row.get("second_score_limitation", "") or "")
        rows.append(
            f'<tr data-crop-row="{_esc(crop)}">'
            f"<td><strong>{_esc(row['field_slug'])}</strong></td>"
            f"<td>{_esc(crop)}</td>"
            f"<td>{_soil_cell(row.get('avg_om_pct'), row.get('organic_matter_score'), 1, '%')}</td>"
            f"<td>{_soil_cell(row.get('avg_ph'), row.get('ph_score'), 2, '')}</td>"
            f"<td>{_soil_cell(row.get('total_aws_inches'), row.get('awc_score'), 1, ' in')}</td>"
            f"<td>{_soil_cell(row.get('avg_cec'), row.get('cec_score'), 1, '')}</td>"
            f"<td>{_soil_cell(row.get('drainage_class'), row.get('drainage_score'), 0, '')}</td>"
            f"<td>{_soil_cell(row.get('erosion_risk'), row.get('erosion_score'), 0, '')}</td>"
            f"<td>{_soil_cell(row.get('slope_percent_p50'), row.get('slope_score'), 2, '%')}</td>"
            f"<td><strong>{_fmt_number(row.get('soil_health_score'), 1)}</strong></td>"
            f"<td>{_esc(limitation)} "
            f'<span class="muted">({_fmt_number(gap, 1)} pts)</span>'
            + (f'<br><span class="muted">Next: {_esc(second)}</span>' if second else "")
            + "</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table data-table--soil">'
        "<thead><tr>"
        "<th>Field</th><th>Crop</th><th>OM %<br><span>score</span></th><th>pH<br><span>score</span></th>"
        "<th>AWC in<br><span>score</span></th><th>CEC<br><span>score</span></th>"
        "<th>Drainage<br><span>score</span></th><th>Erosion<br><span>score</span></th>"
        "<th>Slope %<br><span>score</span></th><th>Total<br><span>0–100</span></th>"
        "<th>Largest score limitation <span>(weighted gap)</span></th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        + '<p class="footnote">The largest score limitation is the component contributing the biggest weighted '
        "score gap (weight × (100 − component score)). It explains the index arithmetic only and is not a "
        "demonstrated production constraint; potential production constraints are listed separately where "
        "canopy, weather or spatial evidence also aligns.</p>"
    )


def _soil_cell(raw_value: Any, score: Any, digits: int, suffix: str) -> str:
    if raw_value is None or (isinstance(raw_value, float) and not np.isfinite(raw_value)) or pd.isna(raw_value):
        raw_text = "—"
    elif isinstance(raw_value, (int, float, np.integer, np.floating)):
        raw_text = f"{_fmt_number(raw_value, digits)}{suffix}"
    else:
        raw_text = str(raw_value)
    return (
        f'<span class="cell-raw">{_esc(raw_text)}</span>'
        f'<span class="cell-score">{_fmt_number(score, 0)}</span>'
    )


def _confidence_badge(label: Any, title: str = "") -> str:
    text = str(label if label is not None else "n/a")
    cls = text.lower() if text.lower() in {"high", "medium", "low"} else "na"
    title_attr = f' title="{_esc(title)}"' if title else ""
    return f'<span class="badge badge--conf-{_esc(cls)}"{title_attr}>{_esc(text)}</span>'


def _html_scorecard_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No field scorecard rows available.</p>'
    priority_order = {"High": 0, "Medium": 1, "Maintain": 2}
    ordered = fields.copy()
    ordered["_priority_order"] = ordered["action_priority"].map(priority_order).fillna(3)
    ordered["_dev_sort"] = pd.to_numeric(
        ordered.get("crop_peak_ndvi_dev"), errors="coerce"
    ).fillna(-9)
    ordered = ordered.sort_values(
        ["_priority_order", "_dev_sort", "peak_ndvi"], ascending=[True, True, False]
    )
    rows: list[str] = []
    for _, row in ordered.iterrows():
        priority = str(row.get("action_priority", "Maintain"))
        priority_class = priority.lower()
        crop = str(row.get("crop_name", "Unknown"))
        purity = row.get("crop_purity_pct")
        crop_text = _esc(crop)
        if pd.notna(purity):
            crop_text += (
                f' <span class="muted">({_fmt_number(purity, 0)}% CDL)</span>'
            )
        rank = row.get("crop_peak_rank")
        crop_count = row.get("crop_field_count")
        rank_text = (
            f"{_fmt_number(rank, 0)} of {_fmt_number(crop_count, 0)}"
            if pd.notna(rank) and pd.notna(crop_count)
            else "—"
        )
        conf = row.get("observation_confidence", "n/a")
        reason = str(row.get("observation_confidence_reason", "") or "")
        flags = str(row.get("canopy_metric_flags", "") or "")
        dev = row.get("crop_peak_ndvi_dev")
        conf_title = reason + ((" · " + flags) if flags else "")
        label_html = _esc(row.get("crop_performance_label", "—"))
        if flags:
            label_html += f'<br><span class="muted">{_esc(flags)}</span>'
        row_html = (
            f'<tr data-crop-row="{_esc(crop)}" data-field-row="{_esc(row["field_slug"])}">'
            f'<td class="sticky-col"><strong>{_esc(row["field_slug"])}</strong></td>'
            f"<td>{crop_text}</td>"
            f'<td class="num">{_fmt_number(row.get("area_acres"), 0)}</td>'
            f'<td class="num">{_fmt_number(row.get("peak_ndvi"), 3)}</td>'
            f'<td class="num">{_fmt_signed(dev, 3)}</td>'
            f'<td class="num">{_esc(rank_text)}</td>'
            f'<td class="num">{_fmt_number(row.get("season_mean_ndvi"), 3)}</td>'
            f'<td class="num">{_fmt_number(row.get("ndvi_usable_scene_count"), 0)}/'
            f'{_fmt_number(row.get("ndvi_scene_count"), 0)}</td>'
            f"<td>{_confidence_badge(conf, conf_title)}</td>"
            f"<td>{label_html}</td>"
            f'<td class="num">{_fmt_number(row.get("soil_health_score"), 1)}</td>'
            f'<td><span class="badge badge--{_esc(priority_class)}">{_esc(priority)}</span></td>'
            f'<td class="action-cell">{_esc(row.get("priority_action", ""))}</td>'
            "</tr>"
        )
        rows.append(row_html)
    return (
        '<div class="table-wrap"><table class="data-table data-table--scorecard">'
        "<thead><tr>"
        "<th>Field</th><th>2023 crop (CDL)</th><th>Acres</th><th>Peak NDVI</th>"
        "<th>vs crop median</th><th>Within-crop rank</th><th>Season mean NDVI</th>"
        "<th>Scenes usable/total</th><th>Observation confidence</th>"
        "<th>Crop-relative label</th><th>Soil score</th><th>Priority</th>"
        "<th>Priority action</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        + '<p class="footnote">Peak NDVI is the highest usable 2023 scene mean per field. Crop-relative '
        "comparisons use the same-crop median. Observation confidence reflects usable scene cadence, valid "
        "pixel coverage and peak timing; low-confidence canopy signals are flagged and suppressed from "
        "production-investigation triggers. Next-crop prediction has been removed from this primary scorecard.</p>"
    )


def _verdict_class(verdict: Any) -> str:
    text = str(verdict or "").lower()
    if "partial" in text:
        return "partial"
    if "insufficient" in text:
        return "insufficient"
    if "unsupported" in text:
        return "unsupported"
    if "supported" in text:
        return "supported"
    return "insufficient"


def _html_exec_summary(executive: dict[str, Any]) -> str:
    questions = executive.get("questions", []) if isinstance(executive, dict) else []
    if not questions:
        return '<p class="muted">Executive summary unavailable for this run.</p>'
    keys = {
        "what_happened": "01",
        "what_might_explain": "02",
        "how_confident": "03",
        "what_next": "04",
    }
    cards = []
    for item in questions:
        key = str(item.get("key", ""))
        cards.append(
            f'<article class="exec-card exec-card--{_esc(key)}">'
            f'<div class="exec-card__eyebrow">{_esc(keys.get(key, ""))} / Investigation question</div>'
            f'<h3>{_esc(item.get("question", ""))}</h3>'
            f'<p>{_esc(item.get("answer", ""))}</p>'
            "</article>"
        )
    return '<div class="exec-grid">' + "".join(cards) + "</div>"


def _html_hypothesis_cards(hypotheses: list[dict[str, Any]]) -> str:
    if not hypotheses:
        return '<p class="muted">No hypothesis verdicts were computed.</p>'
    cards: list[str] = []
    for item in hypotheses:
        verdict = str(item.get("verdict", "Insufficient evidence"))
        vclass = _verdict_class(verdict)
        evidence = "".join(
            f"<li>{_esc(line)}</li>" for line in item.get("evidence", [])
        )
        caveats = "".join(
            f"<li>{_esc(line)}</li>" for line in item.get("caveats", [])
        )
        cards.append(
            f'<article class="hypothesis-card hypothesis-card--{vclass}" data-hypothesis="{_esc(item.get("id", ""))}">'
            f'<div class="hypothesis-card__top"><span class="hypothesis-id">{_esc(item.get("id", ""))}</span>'
            f'<span class="verdict verdict--{vclass}">{_esc(verdict)}</span></div>'
            f'<h3>{_esc(item.get("title", ""))}</h3>'
            f'<p class="hypothesis-q">{_esc(item.get("question", ""))}</p>'
            f'<p class="hypothesis-summary">{_esc(item.get("summary", ""))}</p>'
            f'<div class="hypothesis-meta"><span>Confidence: <strong>{_esc(item.get("confidence", "—"))}</strong></span></div>'
            f'<p class="sample-note">{_esc(item.get("sample_note", ""))}</p>'
            + (
                f'<details class="hypothesis-details"><summary>Evidence &amp; caveats</summary>'
                f'<div class="hypothesis-evidence"><strong>Evidence</strong><ul>{evidence}</ul></div>'
                + (
                    f'<div class="hypothesis-caveats"><strong>Caveats</strong><ul>{caveats}</ul></div>'
                    if caveats
                    else ""
                )
                + "</details>"
                if evidence or caveats
                else ""
            )
            + "</article>"
        )
    return '<div class="hypothesis-grid">' + "".join(cards) + "</div>"


def _html_recommendation_sections(recommendations: dict[str, list[dict[str, Any]]]) -> str:
    descriptions = {
        "Production investigation": (
            "Priority or concern fields from the materiality rules: persistent low-canopy area, "
            "elevated variability, faster decline or a material crop-relative peak deficit."
        ),
        "Soil score limitation": (
            "Largest weighted score gap (weight × (100 − component score)). This explains the index "
            "arithmetic only, not demonstrated yield loss."
        ),
        "Potential production constraint": (
            "A low soil component coincides with weak crop-relative canopy, post-peak decline or "
            "persistent low-canopy area. Test the candidate constraint directly before treatment."
        ),
        "Data verification": (
            "Sparse scene cadence or low observation confidence: verify scene timing and cloud masking "
            "before attributing performance to soil, weather or management."
        ),
    }
    blocks: list[str] = []
    for category in (
        "Production investigation",
        "Soil score limitation",
        "Potential production constraint",
        "Data verification",
    ):
        items = recommendations.get(category, []) if isinstance(recommendations, dict) else []
        cards: list[str] = []
        for item in items:
            crop = str(item.get("crop_name", "Unknown"))
            priority = str(item.get("priority", "—"))
            pclass = priority.lower() if priority.lower() in {"high", "medium"} else "review"
            cards.append(
                f'<article class="rec-card" data-crop-row="{_esc(crop)}">'
                f'<div class="rec-card__head"><strong>{_esc(item.get("field_slug", ""))}</strong>'
                f'<span class="muted"> · {_esc(crop)}</span>'
                f'<span class="badge badge--rec-{_esc(pclass)}">{_esc(priority)}</span></div>'
                f'<p class="rec-trigger"><strong>Trigger:</strong> {_esc(item.get("trigger", ""))}</p>'
                f'<div class="rec-grid">'
                f'<div><span>Evidence</span><p>{_esc(item.get("evidence", ""))}</p></div>'
                f'<div><span>Confidence</span><p>{_esc(item.get("confidence", ""))}</p></div>'
                f'<div><span>Next check</span><p>{_esc(item.get("next_check", ""))}</p></div>'
                f"</div></article>"
            )
        body = (
            '<div class="rec-list">' + "".join(cards) + "</div>"
            if cards
            else '<p class="muted rec-empty">No field currently triggers this category in the selected crop lens.</p>'
        )
        blocks.append(
            f'<section class="rec-category" data-rec-category="{_esc(category)}">'
            f'<header class="rec-category__head"><div>'
            f'<h3>{_esc(category)} <span class="rec-count" data-rec-count="{_esc(category)}">{len(items)}</span></h3>'
            f'<p>{_esc(descriptions[category])}</p></div></header>'
            f"{body}</section>"
        )
    return '<div class="rec-categories">' + "".join(blocks) + "</div>"


def _html_sensitivity_findings(matrix: dict[str, Any]) -> str:
    findings = relationships.key_sensitivity_findings(matrix)
    if not findings:
        return '<p class="muted">No sensitivity findings available for this run.</p>'
    rows: list[str] = []
    for item in findings:
        r = item.get("pearson_r")
        rho = item.get("spearman_rho")
        method = str(item.get("method", ""))
        if method == "exploratory_correlation" and r is not None:
            r_text = f"{float(r):+.2f}"
            rho_text = f"{float(rho):+.2f}" if rho is not None else "—"
            loo = (
                f"{float(item['loo_min_r']):+.2f} to {float(item['loo_max_r']):+.2f}"
                if item.get("loo_min_r") is not None and item.get("loo_max_r") is not None
                else "—"
            )
            sens = (
                f"{float(item['exclude_low_confidence_r']):+.2f}"
                if item.get("exclude_low_confidence_r") is not None
                else "n/a"
            )
            sens_note = " (sign flips)" if item.get("sign_changed") else ""
            flag = (
                f'<span class="flag flag--warning">Fragile: influential field '
                f'{_esc(item.get("most_influential_field", "—"))}'
                + (
                    f' (r {float(item["most_influential_r"]):+.2f})'
                    if item.get("most_influential_r") is not None
                    else ""
                )
                + "</span>"
                if item.get("fragile")
                else '<span class="flag flag--ok">Direction stable in checks</span>'
            )
            rows.append(
                "<tr>"
                f"<td><strong>{_esc(item.get('label', ''))}</strong></td>"
                f'<td class="num">{item.get("n", "—")}</td>'
                f'<td class="num">{_esc(r_text)}</td>'
                f'<td class="num">{_esc(rho_text)}</td>'
                f'<td class="num">{_esc(loo)}</td>'
                f'<td class="num">{_esc(sens)}{_esc(sens_note)}</td>'
                f"<td>{flag}</td>"
                "</tr>"
            )
        else:
            rows.append(
                "<tr>"
                f"<td><strong>{_esc(item.get('label', ''))}</strong></td>"
                f'<td class="num">{item.get("n", "—")}</td>'
                f'<td class="num" colspan="5"><span class="muted">Descriptive only at this sample size</span></td>'
                "</tr>"
            )
    return (
        '<div class="table-wrap"><table class="data-table">'
        "<thead><tr><th>Exploratory pair</th><th>n</th><th>Pearson r</th><th>Spearman ρ</th>"
        "<th>Leave-one-out r</th><th>Excluding low confidence</th><th>Stability</th></tr></thead>"
        + f"<tbody>{''.join(rows)}</tbody></table></div>"
        + '<p class="footnote">Sensitivity checks are reported for a small pre-specified set of pairs; '
        "variables are not ranked by correlation strength. Correlations require ≥6 complete pairs; "
        "4–5 pairs are descriptive scatter/medians only; Corn (n=3) receives descriptive comparisons only.</p>"
    )


def _html_formula_panel() -> str:
    cards = []
    for spec in soil_metrics.COMPONENT_SPECS:
        cards.append(
            '<div class="formula-item">'
            f'<div class="formula-item__top"><span class="swatch" style="background:{spec["color"]}"></span>'
            f'<strong>{_esc(spec["label"])}</strong><span class="weight">{spec["weight"] * 100:.1f}%</span></div>'
            f'<div class="formula-item__rule">{_esc(spec["normalization"])}</div>'
            "</div>"
        )
    return (
        '<div class="formula-panel">'
        '<h3>How the Soil Health Score is built</h3>'
        '<p class="muted">Each raw input is normalized to a 0–100 component score, multiplied by its weight, '
        "and summed. Weights total 100%; all seven components are shown in the chart and table.</p>"
        f'<div class="formula-list">{"".join(cards)}</div>'
        '<p class="footnote">Missing components are omitted and remaining weights renormalized in code; '
        "the score is a comparative screening index, not a lab certification or yield prediction.</p>"
        "</div>"
    )


def _html_narrative_section(section: dict[str, Any]) -> str:
    bullets = "".join(f"<li>{_esc(item)}</li>" for item in section.get("bullets", []))
    paragraph = section.get("paragraph", "")
    return (
        '<article class="narrative-card">'
        f'<h3>{_esc(section.get("title", ""))}</h3>'
        + (f"<p>{_esc(paragraph)}</p>" if paragraph else "")
        + (f"<ul>{bullets}</ul>" if bullets else "")
        + "</article>"
    )


def _script_json(payload: Any) -> str:
    return (
        json.dumps(_json_safe(payload), separators=(",", ":"), allow_nan=False).replace(
            "</", "<\\/"
        )
    )


def _html_canopy_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No canopy metric rows available.</p>'
    ordered = fields.sort_values("crop_peak_ndvi_dev", ascending=False, na_position="last")
    rows: list[str] = []
    for _, row in ordered.iterrows():
        slug = str(row["field_slug"])
        crop = str(row.get("crop_name", "Unknown"))
        conf = row.get("observation_confidence", "n/a")
        reason = str(row.get("observation_confidence_reason", "") or "")
        flags = str(row.get("canopy_metric_flags", "") or "")
        status = str(row.get("post_peak_metric_status", "") or "").replace("_", " ")
        persistence = row.get("canopy_persistence_days")
        censored = bool(row.get("canopy_persistence_censored", False))
        if pd.isna(persistence):
            persistence_text = "suppressed"
        else:
            suffix = "+" if censored else ""
            persistence_text = f"{_fmt_number(persistence, 0)}{suffix} d"
        decline = row.get("post_peak_decline_per_30d")
        decline_text = (
            "suppressed"
            if pd.isna(decline) or str(conf).lower() == "low"
            else _fmt_signed(decline, 2)
        )
        peak_date = _fmt_date(row.get("peak_ndvi_date"), "%b %d")
        peak_text = _fmt_number(row.get("peak_ndvi"), 3)
        badge_html = _confidence_badge(conf, reason)
        reason_html = _esc(reason)
        flags_html = _esc(flags or status or "—")
        rows.append(
            f'<tr data-crop-row="{_esc(crop)}" data-field-row="{_esc(slug)}">'
            f'<td><strong>{_esc(slug)}</strong></td>'
            f"<td>{_esc(crop)}</td>"
            f'<td class="num">{peak_text} <span class="muted">({peak_date})</span></td>'
            f'<td class="num">{_fmt_signed(row.get("crop_peak_ndvi_dev"), 3)}</td>'
            f'<td class="num">{_fmt_number(row.get("seasonal_ndvi_integral"), 1)}</td>'
            f'<td class="num">{_esc(decline_text)}</td>'
            f'<td class="num">{_esc(persistence_text)}</td>'
            f'<td class="num">{_fmt_number(row.get("within_field_iqr_ndvi"), 3)}</td>'
            f"<td>{badge_html}<br><span class=\"muted\">{reason_html}</span></td>"
            f"<td>{flags_html}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table">'
        "<thead><tr><th>Field</th><th>Crop</th><th>Peak NDVI (date)</th>"
        "<th>vs crop median</th><th>Seasonal integral</th><th>Post-peak decline /30d</th>"
        "<th>Persistence ≥80%</th><th>Within-field IQR</th><th>Observation confidence</th>"
        "<th>Metric flags</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        + '<p class="footnote">Decline per 30 days and persistence are shown only where usable post-peak scenes '
        "support them and observation confidence is not Low; suppressed values are labelled explicitly. "
        "Persistence marked with + is censored at the last usable scene (canopy had not yet dropped below 80% "
        "of peak). Within-field IQR comes from aligned multi-scene spatial observations and is n/a when unavailable.</p>"
    )


def _html_action_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No field action rows available.</p>'
    priority_order = {"verify": 0, "priority": 1, "concern": 2, "positive": 3, "monitor": 4}
    ordered = fields.copy()
    key_col = "investigation_priority" if "investigation_priority" in ordered.columns else "action_priority"
    ordered["_priority_order"] = ordered[key_col].map(priority_order).fillna(4)
    ordered = ordered.sort_values(["_priority_order", "field_slug"])
    rows: list[str] = []
    for _, row in ordered.iterrows():
        crop = str(row.get("crop_name", "Unknown"))
        priority = str(
            row.get("investigation_priority", "monitor") or "monitor"
        ).lower()
        label = str(row.get("investigation_priority_label", priority.title()) or priority.title())
        slug = str(row["field_slug"])
        signal_html = _esc(row.get("priority_signal", ""))
        action_html = _esc(row.get("priority_action_short", ""))
        evidence_html = _esc(row.get("priority_evidence", ""))
        recommended_html = _esc(row.get("recommended_action", ""))
        rows.append(
            f'<tr data-crop-row="{_esc(crop)}" data-field-row="{_esc(slug)}">'
            f'<td><strong>{_esc(slug)}</strong></td>'
            f"<td>{_esc(crop)}</td>"
            f'<td><span class="badge badge--{_esc(priority)}">{_esc(label)}</span></td>'
            f"<td>{signal_html}</td>"
            f"<td>{action_html}</td>"
            f'<td class="action-cell">{evidence_html}</td>'
            f'<td class="action-cell">{recommended_html}</td>'
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table">'
        "<thead><tr><th>Field</th><th>Crop</th><th>Status</th><th>Primary signal</th>"
        "<th>Next action</th><th>Evidence</th><th>Detailed next check</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _html_weather_profiles(profiles: dict[str, Any]) -> str:
    if not isinstance(profiles, dict) or not profiles:
        return ""
    items = profiles.get("profiles", [])
    distinct = int(profiles.get("distinct_profiles", 0) or 0)
    if not items:
        return (
            '<p class="footnote">Seasonal weather profiles: unavailable. '
            "Weather interpretation is temporal only.</p>"
        )
    chips = []
    for index, item in enumerate(items, start=1):
        chips.append(
            '<span class="profile-chip">'
            f'<strong>Profile {index}</strong> · {_fmt_number(item.get("fields"), 0)} field(s) · '
            f'{_fmt_number(item.get("precip_mm"), 0)} mm · {_fmt_number(item.get("gdd"), 0)} GDD · '
            f'{_fmt_number(item.get("extreme_heat_days"), 1)} days ≥35 °C'
            "</span>"
        )
    return (
        '<div class="weather-profiles"><strong>'
        f"{distinct} distinct seasonal weather profile(s) across {profiles.get('field_count', 0)} fields.</strong>"
        f'{"".join(chips)}'
        '<p class="footnote">Only three distinct weather profiles exist across the portfolio, so weather '
        "is evaluated primarily through time-linked events on the selected field's timeline; cross-field "
        "weather correlations are suppressed.</p></div>"
    )


def _html_methodology_details(data: "PreparedDashboard", params: DashboardParams) -> str:
    baseline = data.baseline if isinstance(data.baseline, dict) else {}
    target = baseline.get("target", {})
    reference = baseline.get("reference_excluding_target", {})
    methods = [
        (
            "Fixed growing season",
            "Apr 1 – Oct 31 (214 days) for every year in the baseline window.",
        ),
        (
            "Weather baseline",
            f"{params.baseline_start}–{params.baseline_end} farm-mean seasonal values; the target year is "
            "shown against both the full reference and the reference excluding the target year.",
        ),
        (
            "Weather thresholds",
            "≥30 °C days and ≥35 °C days are temperature exposure indicators, not crop- or stage-specific "
            "heat-stress criteria. Daily rainfall ≥25 mm is a heavy-rain indicator; dry spells are ≥7 days with <1 mm.",
        ),
        (
            "GDD",
            "Daily growing degree days = clip((T2M_MAX + T2M_MIN)/2 − 10, 0, 20), summed over the season.",
        ),
        (
            "Canopy metrics",
            "Peak NDVI = maximum usable scene mean; seasonal integral integrates linearly only between observed "
            "scenes; post-peak decline is measured from the observed peak to the last post-peak scene; persistence "
            "is days ≥80% of peak (censored when still above threshold at last scene).",
        ),
        (
            "Observation confidence",
            "High / Medium / Low combines usable scene count, valid-pixel coverage, seasonal span and peak timing. "
            "Low-confidence fields are flagged; decline and persistence are suppressed when no post-peak scene exists.",
        ),
        (
            "Sample-size guardrails",
            "Correlations (Pearson + Spearman with leave-one-out and low-confidence checks) require ≥6 complete pairs. "
            "4–5 pairs show descriptive scatter and medians only; <4 pairs are descriptive summaries. Corn (n=3) is "
            "descriptive only and receives no crop-specific correlation or trend line. Explanatory variables are not "
            "ranked by correlation strength.",
        ),
        (
            "Spatial persistence",
            "Per usable scene, within-field median, P10/P90, IQR and share of area below 80% of the crop peak benchmark "
            "are computed on a shared grid. A cell is persistent-low when below benchmark in ≥60% of qualifying "
            "canopy-developed observations (≥3 scenes); stress-induced low area is low after peak but not before. "
            "Fields without ≥3 aligned scenes are marked unavailable.",
        ),
        (
            "Soil Health Score",
            "0–100 weighted sum of seven normalized components (organic matter, pH, AWC, CEC, drainage, erosion risk, "
            "slope). Missing components are omitted and weights renormalized. The largest weighted gap is called the "
            "largest soil score limitation; it is a potential production constraint only where canopy/weather/spatial "
            "evidence also aligns.",
        ),
        (
            "Crop-relative performance",
            "Each field is compared with the median of fields growing the same dominant CDL crop; within-crop ranks "
            "and deviations are used instead of whole-farm ranking.",
        ),
    ]
    method_html = "".join(
        f'<div class="method-item"><strong>{_esc(title)}</strong><p>{_esc(text)}</p></div>'
        for title, text in methods
    )
    limitations = "".join(
        f"<li>{_esc(item)}</li>"
        for item in (
            "Sentinel NDVI is a sparse scene series, not a daily measurement; scene timing can shift the observed peak and post-peak decline.",
            "Weather comes from NASA POWER grid cells near field centroids, not on-farm sensors, and does not capture tile drainage or field microclimate.",
            "GDD is air-temperature based and not crop-specific.",
            "CDL confirms an annual crop label, not management, variety, or yield.",
            "The Soil Health Score is a heuristic comparative index; field-specific lab testing and conservation planning should guide decisions.",
            "Terrain derivatives are screening proxies; high-resolution soil and terrain rasters are not yet aligned pixel-by-pixel to the NDVI grids.",
            "Exploratory associations are screening evidence, not causal proof or yield prediction.",
        )
    )
    warnings = list(getattr(data, "warnings", []) or [])
    warnings_html = (
        "<ul>"
        + "".join(f"<li>{_esc(item)}</li>" for item in warnings)
        + "</ul>"
        if warnings
        else '<p class="muted">No runtime warnings.</p>'
    )
    coverage = data.coverage if isinstance(data.coverage, dict) else {}
    return f"""
<details class="methodology-details">
  <summary>Methodology, sample rules &amp; data notes</summary>
  <div class="methodology-body">
    <div class="methodology-grid">{method_html}</div>
    <h4>Coverage &amp; baseline snapshot</h4>
    <ul class="method-list">
      <li>Fields analyzed: {coverage.get('field_count', 0)} across {coverage.get('farm_count', 0)} farm(s); full-layer fields: {coverage.get('fields_with_full_layers', 0)}.</li>
      <li>2023 Sentinel scenes: {coverage.get('ndvi_usable_scenes_2023', 0)} usable of {coverage.get('ndvi_scenes_2023_total', 0)} total; {coverage.get('ndvi_low_valid_excluded_2023', 0)} low-valid scene(s) excluded.</li>
      <li>Spatial persistence available on {coverage.get('spatial_fields', 0)} field(s); distinct weather profiles: {coverage.get('weather_profiles', {}).get('distinct_profiles', 'n/a')}.</li>
      <li>Target season: {_fmt_number(target.get('precip_mm'), 0)} mm ({_fmt_signed(target.get('precip_anomaly_pct_excl_target'), 1, '%')} vs reference excluding {params.year}); GDD {_fmt_number(target.get('gdd'), 0)} ({_fmt_signed(target.get('gdd_anomaly_pct_excl_target'), 1, '%')} excluding {params.year}); ≥35 °C days {_fmt_number(target.get('extreme_heat_days'), 1)} vs {_fmt_number(baseline.get('extreme_heat_days_mean'), 1)} reference mean ({_fmt_number(reference.get('extreme_heat_days_mean'), 1)} excluding {params.year}).</li>
      <li>Rotation outlook is retained in outputs as context only and is not a next-crop prediction in the primary scorecard.</li>
    </ul>
    <h4>Runtime warnings</h4>
    {warnings_html}
    <h4>Limitations</h4>
    <ul class="method-list">{limitations}</ul>
    <p class="footnote">Full formulas, source file paths, hashes and summaries are recorded in manifest.json alongside this dashboard.</p>
  </div>
</details>
"""



PRIORITY_TABLE_ORDER = {"verify": 0, "priority": 1, "concern": 2, "positive": 3, "monitor": 4}
PRIORITY_FIELD_ORDER = {"priority": 0, "concern": 1, "verify": 2, "positive": 3, "monitor": 4}
PRIORITY_SHORT_LABELS = {
    "verify": "Verify",
    "priority": "Priority",
    "concern": "Concern",
    "positive": "Positive",
    "monitor": "Monitor",
}
HYPOTHESIS_QUESTIONS = {
    "H1": {
        "question": "Did higher water capacity sustain canopy growth?",
        "x": "total_aws_inches",
        "y": "post_peak_decline_per_30d",
        "target": "relationship",
    },
    "H2": {
        "question": "Did healthier soils produce stronger canopies?",
        "x": "soil_health_score",
        "y": "crop_peak_ndvi_dev",
        "target": "relationship",
    },
    "H3": {
        "question": "Did hot and dry periods accelerate canopy decline?",
        "x": None,
        "y": None,
        "target": "timeline",
    },
    "H4": {
        "question": "Were stronger canopies more spatially uniform?",
        "x": "within_field_iqr_ndvi",
        "y": "crop_peak_ndvi_dev",
        "target": "relationship",
    },
}


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _mini_compare_svg(value: Any, reference: Any, color: str) -> str:
    actual = _finite_number(value)
    ref = _finite_number(reference)
    if actual is None or ref is None:
        return ""
    scale = max(actual, ref, 1e-9) * 1.05
    width = 116.0
    actual_w = max(2.0, min(width, width * actual / scale))
    ref_x = max(2.0, min(width, width * ref / scale))
    return (
        f'<svg class="mini-compare" viewBox="0 0 118 18" role="img" '
        f'aria-label="Actual {actual:.1f} versus reference {ref:.1f}">'
        '<rect x="0" y="5" width="116" height="8" rx="4" fill="#e7ede7"></rect>'
        f'<rect x="0" y="5" width="{actual_w:.1f}" height="8" rx="4" fill="{_esc(color)}"></rect>'
        f'<line x1="{ref_x:.1f}" y1="1.5" x2="{ref_x:.1f}" y2="16.5" stroke="#5d6b61" stroke-width="1.6"></line>'
        "</svg>"
    )


def _range_svg(values: list[float], average: float) -> str:
    vals = [v for v in values if np.isfinite(v)]
    if not vals:
        return ""
    lo_domain = max(0.0, math.floor((min(vals) - 0.03) * 20) / 20)
    hi_domain = min(1.0, math.ceil((max(vals) + 0.03) * 20) / 20)
    if hi_domain <= lo_domain:
        hi_domain = lo_domain + 0.05
    def x_of(value: float) -> float:
        return 4.0 + 110.0 * (value - lo_domain) / (hi_domain - lo_domain)
    left = x_of(min(vals))
    right = x_of(max(vals))
    avg_x = x_of(average)
    return (
        f'<svg class="mini-compare" viewBox="0 0 118 18" role="img" '
        f'aria-label="Peak NDVI range {min(vals):.2f} to {max(vals):.2f}, average {average:.2f}">'
        '<line x1="4" y1="9" x2="114" y2="9" stroke="#dfe7da" stroke-width="3" stroke-linecap="round"></line>'
        f'<line x1="{left:.1f}" y1="9" x2="{right:.1f}" y2="9" stroke="#2f7d52" stroke-width="5" stroke-linecap="round"></line>'
        f'<circle cx="{avg_x:.1f}" cy="9" r="4" fill="#ffffff" stroke="#173d2b" stroke-width="2"></circle>'
        "</svg>"
    )


def _confidence_dots(fields: pd.DataFrame) -> str:
    if fields.empty or "observation_confidence" not in fields.columns:
        return ""
    labels = fields["observation_confidence"].fillna("n/a").astype(str).tolist()
    ordered = sorted(labels, key=lambda item: {"High": 0, "Medium": 1, "Low": 2}.get(item, 3))
    dots = []
    for label in ordered:
        cls = {"High": "high", "Medium": "medium", "Low": "low"}.get(label, "na")
        dots.append(f'<i class="conf-dot conf-dot--{cls}" title="{_esc(label)} confidence"></i>')
    return '<span class="conf-dots" aria-hidden="true">' + "".join(dots) + "</span>"


def _html_indicators(data: "PreparedDashboard", params: DashboardParams) -> str:
    fields = data.fields
    baseline = data.baseline if isinstance(data.baseline, dict) else {}
    target = baseline.get("target", {}) if isinstance(baseline.get("target"), dict) else {}
    precip = _finite_number(target.get("precip_mm"))
    precip_ref = _finite_number(baseline.get("precip_mm_mean"))
    precip_pct = _finite_number(target.get("precip_anomaly_pct"))
    heat = _finite_number(target.get("extreme_heat_days"))
    heat_ref = _finite_number(baseline.get("extreme_heat_days_mean"))
    heat_pct = ((heat - heat_ref) / heat_ref * 100.0) if (heat is not None and heat_ref not in (None, 0)) else None
    peaks = [
        float(value)
        for value in pd.to_numeric(fields.get("peak_ndvi", pd.Series(dtype=float)), errors="coerce").dropna()
    ]
    avg_peak = float(np.mean(peaks)) if peaks else float("nan")

    def delta_text(pct: float | None) -> str:
        if pct is None:
            return "—"
        arrow = "↑" if pct >= 0 else "↓"
        direction = "above" if pct >= 0 else "below"
        return f"{arrow} {abs(pct):.0f}% {direction} reference"

    rain_sub = delta_text(precip_pct)
    rain_ref = f"Reference {_fmt_number(precip_ref, 0)} mm · {params.baseline_start}–{params.baseline_end}"
    rain_svg = _mini_compare_svg(precip, precip_ref, "#2f6f8f")

    heat_sub = delta_text(heat_pct)
    heat_ref_text = f"Reference {_fmt_number(heat_ref, 1)} days · {params.baseline_start}–{params.baseline_end}"
    heat_svg = _mini_compare_svg(heat, heat_ref, "#c7831f")

    canopy_sub = (
        f"{_fmt_number(min(peaks), 2)}–{_fmt_number(max(peaks), 2)} range · {len(fields)} fields"
        if peaks
        else "No usable scenes"
    )
    canopy_svg = _range_svg(peaks, avg_peak) if peaks else ""

    conf_counts = (
        fields["observation_confidence"].fillna("n/a").astype(str).value_counts().to_dict()
        if "observation_confidence" in fields.columns
        else {}
    )
    high = int(conf_counts.get("High", 0))
    medium = int(conf_counts.get("Medium", 0))
    low = int(conf_counts.get("Low", 0))
    total_fields = len(fields)
    reliable = high + medium
    conf_value = f"{reliable}/{total_fields}" if total_fields else "—"
    conf_sub = "Medium or high"
    conf_ref = f"{low} field needs verification" if low == 1 else (
        f"{low} fields need verification" if low > 1 else "All fields adequate"
    )
    conf_svg = _confidence_dots(fields)

    return f"""
<div class="indicators" data-overview-indicators>
  <article class="indicator" data-indicator="rainfall">
    <div class="indicator__label">Seasonal rainfall</div>
    <div class="indicator__row"><div class="indicator__value">{_fmt_number(precip, 0)} <span>mm</span></div>{rain_svg}</div>
    <div class="indicator__sub">{_esc(rain_sub)}</div>
    <div class="indicator__ref">{_esc(rain_ref)}</div>
  </article>
  <article class="indicator" data-indicator="heat">
    <div class="indicator__label">Extreme heat days ≥35°C</div>
    <div class="indicator__row"><div class="indicator__value">{_fmt_number(heat, 1)} <span>days</span></div>{heat_svg}</div>
    <div class="indicator__sub">{_esc(heat_sub)}</div>
    <div class="indicator__ref">{_esc(heat_ref_text)}</div>
  </article>
  <article class="indicator" data-indicator="canopy">
    <div class="indicator__label">Average peak canopy</div>
    <div class="indicator__row"><div class="indicator__value">{_fmt_number(avg_peak, 2)} <span>NDVI</span></div>{canopy_svg}</div>
    <div class="indicator__sub">{_esc(canopy_sub)}</div>
    <div class="indicator__ref">Mean, range and {len(fields)} fields</div>
  </article>
  <article class="indicator" data-indicator="imagery">
    <div class="indicator__label">Imagery confidence</div>
    <div class="indicator__row"><div class="indicator__value">{_esc(conf_value)}</div>{conf_svg}</div>
    <div class="indicator__sub">{_esc(conf_sub)}</div>
    <div class="indicator__ref">{_esc(conf_ref)}</div>
  </article>
</div>"""


def _priority_sorted_fields(fields: pd.DataFrame) -> pd.DataFrame:
    if fields.empty:
        return fields.copy()
    ordered = fields.copy()
    key = ordered.get("investigation_priority", pd.Series("monitor", index=ordered.index)).astype(str)
    ordered["_priority_order"] = key.map(PRIORITY_FIELD_ORDER).fillna(9)
    strong = pd.to_numeric(ordered.get("priority_strong_count", 0), errors="coerce").fillna(0)
    ordered["_strong_order"] = strong
    ordered["_dev_order"] = pd.to_numeric(ordered.get("crop_peak_ndvi_dev", 0), errors="coerce").fillna(0)
    return ordered.sort_values(["_priority_order", "_strong_order", "_dev_order"], ascending=[True, False, True]).drop(
        columns=["_priority_order", "_strong_order", "_dev_order"]
    )


def _default_field_slug(fields: pd.DataFrame) -> str:
    if fields.empty:
        return ""
    ordered = _priority_sorted_fields(fields)
    for _, row in ordered.iterrows():
        if str(row.get("investigation_priority", "")) in {"priority", "concern"}:
            return str(row["field_slug"])
    return str(ordered.iloc[0]["field_slug"])


def _html_overview_rank_chart(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No canopy comparison rows available.</p>'
    work = fields.copy()
    work["_dev"] = pd.to_numeric(work.get("crop_peak_ndvi_dev", np.nan), errors="coerce")
    work["_conf"] = work.get("observation_confidence", pd.Series("n/a", index=work.index)).astype(str)
    work = work.sort_values("_dev", ascending=False, na_position="last")
    confident = work.loc[work["_conf"].str.lower() != "low", "_dev"].abs().dropna()
    max_abs = float(confident.max()) if len(confident) else 0.05
    scale = max(0.05, math.ceil(max_abs * 100.0) / 100.0)
    rows: list[str] = []
    for _, row in work.iterrows():
        slug = str(row["field_slug"])
        crop = str(row.get("crop_name", "Unknown"))
        key = str(row.get("investigation_priority", "monitor") or "monitor")
        if key not in PRIORITY_SHORT_LABELS:
            key = "monitor"
        dev = _finite_number(row.get("_dev"))
        if dev is None:
            value_text = "—"
            bar_html = ""
            extra_class = ""
        else:
            clipped = abs(dev) > scale or (str(row.get("_conf", "")).lower() == "low" and abs(dev) > scale * 0.6)
            width = min(abs(dev) / scale, 1.0) * 50.0
            left = 50.0 if dev >= 0 else 50.0 - width
            bar_class = "rank-row__bar--pos" if dev >= 0 else "rank-row__bar--neg"
            clip_class = " is-clipped" if clipped else ""
            bar_html = (
                '<span class="rank-row__zero" aria-hidden="true"></span>'
                f'<span class="rank-row__bar {bar_class} rank-row__bar--{_esc(key)}{clip_class}" '
                f'style="left:{left:.2f}%;width:{width:.2f}%"></span>'
            )
            value_text = _fmt_signed(dev, 3)
            if str(row.get("_conf", "")).lower() == "low":
                value_text += "*"
            extra_class = " rank-row--verified" if key == "verify" else ""
        title = f"{slug} · {crop} · {_fmt_signed(dev, 3) if dev is not None else '—'} vs crop median · {row.get('priority_signal', '')}"
        rows.append(
            f'<button type="button" class="rank-row rank-row--{_esc(key)}{extra_class}" '
            f'data-overview-field="{_esc(slug)}" data-crop-row="{_esc(crop)}" '
            f'title="{_esc(title)}">'
            f'<span class="rank-row__label"><strong>{_esc(slug)}</strong><small>{_esc(crop)}</small></span>'
            f'<span class="rank-row__track" aria-hidden="true">{bar_html}</span>'
            f'<span class="rank-row__value">{_esc(value_text)}</span>'
            "</button>"
        )
    return f"""
<div class="rank-chart" data-overview-rank-chart>
  <div class="card-head">
    <div><h2>Crop-relative canopy</h2><p>Difference from same-crop median (NDVI)</p></div>
    <span class="rank-chart__scale">±{scale:.2f}</span>
  </div>
  <div class="rank-chart__axis" aria-hidden="true"><span>−{scale:.2f}</span><span>0</span><span>+{scale:.2f}</span></div>
  <div class="rank-chart__rows">{''.join(rows)}</div>
  <p class="chart-note">Purple = low confidence; clipped bar requires verification before interpretation.</p>
</div>"""


def _html_priority_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No field priorities available.</p>'
    work = fields.copy()
    if "overview_priority_flag" in work.columns:
        work = work.loc[work["overview_priority_flag"].fillna(False).astype(bool)].copy()
    else:
        work = work.loc[work.get("investigation_priority", "").isin(["verify", "priority", "concern"])].copy()
    work["_order"] = work.get("investigation_priority", "monitor").astype(str).map(PRIORITY_TABLE_ORDER).fillna(9)
    work["_dev"] = pd.to_numeric(work.get("crop_peak_ndvi_dev", 0), errors="coerce").fillna(0)
    work = work.sort_values(["_order", "_dev"])
    rows: list[str] = []
    for _, row in work.iterrows():
        slug = str(row["field_slug"])
        crop = str(row.get("crop_name", "Unknown"))
        key = str(row.get("investigation_priority", "monitor") or "monitor")
        label = PRIORITY_SHORT_LABELS.get(key, "Monitor")
        signal = str(row.get("priority_signal", "") or "")
        action = str(row.get("priority_action_short", "") or "")
        rows.append(
            f'<tr class="priority-row priority-row--{_esc(key)}" data-overview-field="{_esc(slug)}" '
            f'data-crop-row="{_esc(crop)}" tabindex="0" role="button" '
            f'aria-label="Open field investigation for {_esc(slug)}">'
            f'<td><span class="priority-tag priority-tag--{_esc(key)}"><i></i>{_esc(label)}</span>'
            f'<strong>{_esc(slug)}</strong> <small>{_esc(crop)}</small></td>'
            f'<td>{_esc(signal)}</td>'
            f'<td>{_esc(action)}</td>'
            "</tr>"
        )
    body = "".join(rows) or '<tr class="priority-empty"><td colspan="3">No priority fields in this crop.</td></tr>'
    return (
        '<div class="table-wrap"><table class="priority-table" data-priority-table>'
        "<thead><tr><th>Field</th><th>Primary signal</th><th>Next action</th></tr></thead>"
        f"<tbody>{body}</tbody></table></div>"
    )


def _hypothesis_evidence_html(item: dict[str, Any] | None) -> str:
    if not item:
        return '<p class="muted">Select a question to see its evidence.</p>'
    evidence = "".join(f"<li>{_esc(line)}</li>" for line in (item.get("evidence") or []))
    caveats = "".join(f"<li>{_esc(line)}</li>" for line in (item.get("caveats") or []))
    verdict_class = _verdict_class(item.get("verdict"))
    return (
        f'<div class="hypothesis-evidence__top">'
        f'<strong>{_esc(item.get("id"))} · {_esc(item.get("title", ""))}</strong>'
        f'<span class="verdict verdict--{verdict_class}">{_esc(item.get("verdict", ""))}</span></div>'
        f'<p class="hypothesis-evidence__summary">{_esc(item.get("summary", ""))}</p>'
        f'<p class="muted">Confidence: {_esc(item.get("confidence", "—"))} · {_esc(item.get("sample_note", ""))}</p>'
        f'<details class="evidence-details"><summary>Supporting evidence &amp; caveats</summary>'
        f'<ul>{evidence}</ul>'
        + (f'<p class="muted">Caveats</p><ul>{caveats}</ul>' if caveats else "")
        + "</details>"
    )


def _html_hypothesis_matrix(hypotheses: list[dict[str, Any]], active_id: str = "H2") -> str:
    by_id = {str(item.get("id")): item for item in hypotheses}
    rows: list[str] = []
    for hid in ("H1", "H2", "H3", "H4"):
        meta = HYPOTHESIS_QUESTIONS[hid]
        item = by_id.get(hid, {})
        verdict = str(item.get("verdict", "Insufficient evidence"))
        vclass = _verdict_class(verdict)
        rows.append(
            f'<button type="button" class="hyp-row{" is-active" if hid == active_id else ""}" '
            f'data-hypothesis="{hid}" data-hyp-x="{_esc(meta.get("x") or "")}" '
            f'data-hyp-y="{_esc(meta.get("y") or "")}" data-hyp-target="{_esc(meta.get("target", ""))}" '
            f'aria-pressed="{"true" if hid == active_id else "false"}">'
            f'<span class="hyp-row__q">{_esc(meta["question"])}</span>'
            f'<span class="verdict verdict--{vclass}">{_esc(verdict)}</span>'
            "</button>"
        )
    active_item = by_id.get(active_id)
    return f"""
<div class="hypothesis-matrix" data-hypothesis-matrix role="group" aria-label="Hypothesis matrix">
  <div class="hypothesis-matrix__head"><h2>Hypothesis check</h2><span class="muted">Select a question to configure the analysis</span></div>
  <div class="hypothesis-rows">{''.join(rows)}</div>
  <div class="hypothesis-evidence" data-hypothesis-evidence aria-live="polite">{_hypothesis_evidence_html(active_item)}</div>
</div>"""


def _soil_profiles_payload(fields: pd.DataFrame) -> dict[str, Any]:
    if fields.empty:
        return {"rows": []}
    configs = [
        ("awc", "Available water capacity", "total_aws_inches", 1, " in", None, "total_aws_inches"),
        ("om", "Organic matter", "avg_om_pct", 1, "%", None, "avg_om_pct"),
        ("ph", "pH", "avg_ph", 2, "", (6.0, 7.0), "avg_ph"),
        ("cec", "Cation exchange capacity", "avg_cec", 1, "", None, "avg_cec"),
        ("drainage", "Drainage class", "drainage_score", 0, "", None, "drainage_class"),
        ("slope", "Slope (median)", "slope_percent_p50", 2, "%", (0.0, 2.0), "slope_percent_p50"),
    ]
    rows: list[dict[str, Any]] = []
    for key, label, column, digits, unit, target, display_column in configs:
        if column not in fields.columns:
            continue
        values: list[float] = []
        field_values: dict[str, dict[str, Any]] = {}
        for _, row in fields.iterrows():
            slug = str(row["field_slug"])
            value = _finite_number(row.get(column))
            if value is not None:
                values.append(value)
            display = row.get(display_column)
            if key == "drainage" and display is not None and str(display) not in {"", "nan", "None"}:
                text = f"{display} · {_fmt_number(value, 0)}/100"
            else:
                text = f"{_fmt_number(value, digits)}{unit}" if value is not None else "—"
            field_values[slug] = {"value": value, "text": text}
        if not values:
            continue
        median = float(np.median(values))
        if key == "ph":
            domain = [4.5, 8.5]
        else:
            hi = max(values + ([target[1]] if target else [0.0]))
            domain = [0.0, max(hi * 1.15, 1.0)]
        rows.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "digits": digits,
                "domain": [float(domain[0]), float(domain[1])],
                "target": list(target) if target else None,
                "median": median,
                "fields": field_values,
            }
        )
    return {"rows": rows}


def _field_summary_payload(fields: pd.DataFrame) -> dict[str, dict[str, Any]]:
    payload: dict[str, dict[str, Any]] = {}
    for _, row in fields.iterrows():
        slug = str(row["field_slug"])
        payload[slug] = {
            "slug": slug,
            "crop": str(row.get("crop_name", "Unknown") or "Unknown"),
            "area_acres": _finite_number(row.get("area_acres")),
            "confidence": str(row.get("observation_confidence", "n/a") or "n/a"),
            "confidence_score": _finite_number(row.get("observation_confidence_score")),
            "confidence_reason": str(row.get("observation_confidence_reason", "") or ""),
            "peak_ndvi": _finite_number(row.get("peak_ndvi")),
            "peak_ndvi_date": _fmt_date(row.get("peak_ndvi_date"), "%b %d") if pd.notna(row.get("peak_ndvi_date", None)) else "—",
            "crop_peak_median": _finite_number(row.get("crop_peak_median")),
            "crop_peak_ndvi_dev": _finite_number(row.get("crop_peak_ndvi_dev")),
            "persistent_low_pct": _finite_number(row.get("persistent_low_pct")),
            "stress_induced_low_pct": _finite_number(row.get("stress_induced_low_pct")),
            "within_field_iqr_ndvi": _finite_number(row.get("within_field_iqr_ndvi")),
            "post_peak_decline_per_30d": _finite_number(row.get("post_peak_decline_per_30d")),
            "spatial_available": bool(row.get("spatial_available", False)),
            "spatial_persistence_confidence": str(row.get("spatial_persistence_confidence", "Unavailable") or "Unavailable"),
            "soil_health_score": _finite_number(row.get("soil_health_score")),
            "largest_score_limitation": str(row.get("largest_score_limitation", "") or ""),
            "limiting_component_score": _finite_number(row.get("limiting_component_score")),
            "priority_key": str(row.get("investigation_priority", "monitor") or "monitor"),
            "priority_label": str(row.get("investigation_priority_label", "Monitor") or "Monitor"),
            "priority_signal": str(row.get("priority_signal", "") or ""),
            "priority_action_short": str(row.get("priority_action_short", "") or ""),
            "priority_evidence": str(row.get("priority_evidence", "") or ""),
            "recommended_action": str(row.get("recommended_action", "") or ""),
            "action_rationale": str(row.get("action_rationale", "") or ""),
        }
    return payload


def _field_metrics_initial_html(fields: pd.DataFrame, slug: str) -> str:
    row = fields.loc[fields["field_slug"].astype(str) == slug]
    if row.empty:
        return ""
    r = row.iloc[0]
    peak = _fmt_number(r.get("peak_ndvi"), 2)
    median = _fmt_number(r.get("crop_peak_median"), 2)
    dev = _fmt_signed(r.get("crop_peak_ndvi_dev"), 3)
    persistent = (
        f"{_fmt_number(r.get('persistent_low_pct'), 1)}%"
        if pd.notna(r.get("persistent_low_pct"))
        else "Unavailable"
    )
    soil = f"{_fmt_number(r.get('soil_health_score'), 1)}/100"
    return f"""
    <div class="field-metric" data-field-metric="peak"><span>Peak NDVI</span><strong>{peak}</strong><small>{dev} vs crop median</small></div>
    <div class="field-metric" data-field-metric="median"><span>Crop median</span><strong>{median}</strong><small>Same-crop peak</small></div>
    <div class="field-metric" data-field-metric="persistent"><span>Persistent low area</span><strong>{persistent}</strong><small>Aligned spatial observations</small></div>
    <div class="field-metric" data-field-metric="soil"><span>Soil Health Score</span><strong>{soil}</strong><small>0–100 screening index</small></div>
"""


def _html_methodology_body(
    data: "PreparedDashboard",
    params: DashboardParams,
    generated_at: str,
    grower_label: str,
    farm_label: str,
) -> str:
    baseline = data.baseline if isinstance(data.baseline, dict) else {}
    target = baseline.get("target", {}) if isinstance(baseline.get("target"), dict) else {}
    reference = baseline.get("reference_excluding_target", {}) if isinstance(baseline.get("reference_excluding_target"), dict) else {}
    methods = [
        ("Fixed growing season", "Apr 1 – Oct 31 (214 days) for every year in the baseline window."),
        (
            "Weather baseline",
            f"{params.baseline_start}–{params.baseline_end} farm-mean seasonal values. Overview indicators use the five-year reference; the reference excluding the target year is retained in detailed data and evidence checks.",
        ),
        (
            "Weather thresholds",
            "≥30 °C and ≥35 °C days are temperature exposure indicators, not crop- or stage-specific heat-stress criteria. Daily rainfall ≥25 mm is a heavy-rain indicator; dry spells are ≥7 days with <1 mm.",
        ),
        ("GDD", "Daily growing degree days = clip((T2M_MAX + T2M_MIN)/2 − 10, 0, 20), summed over the season."),
        (
            "Canopy metrics",
            "Peak NDVI = maximum usable scene mean; seasonal integral integrates linearly only between observed scenes; post-peak decline is from observed peak to last post-peak scene; persistence is days ≥80% of peak (censored at the last scene).",
        ),
        (
            "Observation confidence",
            "High / Medium / Low combines usable scene count, valid-pixel coverage, seasonal span and peak bracketing. Low-confidence fields are directed to verification; post-peak decline and persistence are suppressed at source.",
        ),
        (
            "Materiality priorities",
            "Verify: low observation confidence or <5 usable scenes. Priority: persistent low-canopy area ≥15% or crop-relative peak ≤−0.05, or three moderate signals. Concern: a moderate signal (crop-relative peak ≤−0.025, within-field IQR ≥ same-crop median + 0.05, post-peak decline ≥ same-crop median + 0.02 NDVI/30 d, or persistent low area ≥ max(8%, Q75)). Positive benchmark: crop-relative peak ≥+0.025 with adequate confidence. Near-median peak differences never trigger a production concern alone.",
        ),
        (
            "Sample-size guardrails",
            "Correlations (Pearson + Spearman with leave-one-out and low-confidence checks) require ≥6 complete pairs. 4–5 pairs show descriptive scatter and medians only; <4 pairs are descriptive summaries. Corn (n=3) is descriptive only with no crop-specific correlation or trend line. Explanatory variables are not ranked by correlation strength.",
        ),
        (
            "Spatial persistence",
            "Per usable scene, within-field median, P10/P90, IQR and share below 80% of the crop peak benchmark are computed on a shared grid. Persistent low area is below benchmark in ≥60% of canopy-developed observations (≥3 scenes); stress-induced low area appears after peak but not before. Fields without aligned scenes are unavailable.",
        ),
        (
            "Soil Health Score",
            "0–100 weighted sum of seven normalized components (organic matter, pH, AWC, CEC, drainage, erosion risk, slope). Missing components are omitted and weights renormalized. The largest weighted gap is the largest soil score limitation; it is a potential production constraint only where canopy/weather/spatial evidence also aligns.",
        ),
        (
            "Crop-relative performance",
            "Each field is compared with the median of fields growing the same dominant CDL crop; within-crop ranks and deviations replace whole-farm ranking.",
        ),
        (
            "Timeline",
            "NDVI is interpolated only between observed scenes (no extrapolation); the shared visible date axis is fixed to Apr 1–Oct 31. Dry spells and ≥35 °C periods are shaded. Weather profiles: only 3 distinct seasonal profiles exist across fields, so weather is assessed temporally rather than as a cross-field correlation.",
        ),
    ]
    method_html = "".join(
        f'<div class="method-item"><strong>{_esc(title)}</strong><p>{_esc(text)}</p></div>'
        for title, text in methods
    )
    limitations = "".join(
        f"<li>{_esc(item)}</li>"
        for item in (
            "Sentinel NDVI is a sparse scene series, not a daily measurement; scene timing can shift observed peak and post-peak decline.",
            "Weather comes from NASA POWER grid cells near field centroids, not on-farm sensors, and does not capture tile drainage or field microclimate.",
            "GDD is air-temperature based and not crop-specific; temperature thresholds are exposure indicators only.",
            "CDL confirms an annual crop label, not management, variety, or yield; rotation outlook is heuristic context only.",
            "The Soil Health Score is a heuristic comparative index; field-specific lab testing and conservation planning should guide decisions.",
            "Terrain derivatives are screening proxies; high-resolution soil and terrain rasters are not yet aligned pixel-by-pixel to the NDVI grids.",
            "Exploratory associations are screening evidence, not causal proof or yield prediction; explanatory variables are not ranked.",
        )
    )
    warnings = list(getattr(data, "warnings", []) or [])
    warnings_html = (
        "<ul class=\"method-list\">" + "".join(f"<li>{_esc(item)}</li>" for item in warnings) + "</ul>"
        if warnings
        else '<p class="muted">No runtime warnings.</p>'
    )
    coverage = data.coverage if isinstance(data.coverage, dict) else {}
    farm_slugs = ", ".join(str(slug) for slug in (coverage.get("farm_slugs") or []))
    return f"""
<div class="methodology-meta">
  <span><strong>Grower:</strong> {_esc(grower_label)} ({_esc(params.grower_slug)})</span>
  <span><strong>Farm:</strong> {_esc(farm_label)} ({_esc(farm_slugs)})</span>
  <span><strong>Generated:</strong> {_esc(generated_at)}</span>
</div>
<div class="methodology-grid">{method_html}</div>
<h3>Soil Health Score formula</h3>
<div class="formula-panel">{_html_formula_panel()}</div>
<h4>Coverage &amp; baseline snapshot</h4>
<ul class="method-list">
  <li>Fields analyzed: {coverage.get('field_count', 0)} across {coverage.get('farm_count', 0)} farm(s); spatial persistence available on {coverage.get('spatial_fields', 0)} field(s).</li>
  <li>2023 Sentinel scenes: {coverage.get('ndvi_usable_scenes_2023', 0)} usable of {coverage.get('ndvi_scenes_2023_total', 0)} total; {coverage.get('ndvi_low_valid_excluded_2023', 0)} low-valid scene(s) excluded.</li>
  <li>Distinct weather profiles: {coverage.get('weather_profiles', {}).get('distinct_profiles', 'n/a')}; cross-field weather inference suppressed.</li>
  <li>Target season: {_fmt_number(target.get('precip_mm'), 0)} mm ({_fmt_signed(target.get('precip_anomaly_pct'), 1, '%')} vs five-year reference; {_fmt_signed(target.get('precip_anomaly_pct_excl_target'), 1, '%')} excluding {params.year}); GDD {_fmt_number(target.get('gdd'), 0)} ({_fmt_signed(target.get('gdd_anomaly_pct_excl_target'), 1, '%')} excluding {params.year}); ≥35 °C days {_fmt_number(target.get('extreme_heat_days'), 1)} vs {_fmt_number(baseline.get('extreme_heat_days_mean'), 1)} reference mean ({_fmt_number(reference.get('extreme_heat_days_mean'), 1)} excluding {params.year}).</li>
</ul>
<h4>Runtime warnings</h4>
{warnings_html}
<h4>Limitations</h4>
<ul class="method-list">{limitations}</ul>
<p class="footnote">Full formulas, source file paths, hashes and summaries are recorded in manifest.json alongside this dashboard. Rotation outlook is retained in outputs as context only; no next-crop prediction is shown.</p>
"""


CSS = """
:root {
  --bg: #f4f7f2;
  --surface: #ffffff;
  --surface-soft: #f8faf7;
  --ink: #1f2a24;
  --muted: #5d6b61;
  --line: #dfe7da;
  --soft-line: #edf2ea;
  --green: #2f7d52;
  --green-700: #245c3f;
  --green-900: #173d2b;
  --green-bg: #e6f2e9;
  --amber: #b67622;
  --amber-bg: #fbf1df;
  --red: #b23a2c;
  --red-bg: #f9e5e0;
  --blue: #2f6f8f;
  --blue-bg: #e9f2f7;
  --purple: #7456b8;
  --purple-bg: #efe9fa;
  --grey: #7d8a83;
  --grey-bg: #eef1ee;
  --radius: 13px;
  --shadow: 0 3px 14px rgba(23, 61, 43, 0.06);
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font-family: Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  font-size: 13px; line-height: 1.45; -webkit-font-smoothing: antialiased;
}
a { color: var(--green-700); }
button, select, input { font: inherit; }
button { cursor: pointer; }
.topbar {
  display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
  padding: 13px 24px 11px; background: var(--surface); border-bottom: 1px solid var(--line);
}
.brand__eyebrow { font-size: 10px; text-transform: uppercase; letter-spacing: 0.13em; color: var(--green-700); font-weight: 800; }
.topbar h1 { margin: 2px 0 1px; font-size: clamp(20px, 2.1vw, 27px); line-height: 1.12; letter-spacing: -0.02em; color: var(--green-900); }
.topbar__meta { margin: 0; font-size: 11.5px; color: var(--muted); }
.topbar__controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.crop-control { display: flex; align-items: center; gap: 7px; font-size: 11px; color: var(--muted); font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; }
.crop-control select, .field-select-wrap select {
  appearance: auto; padding: 7px 10px; border-radius: 8px; border: 1px solid #cbd9ce;
  background: var(--surface-soft); color: var(--ink); font-size: 12.5px; font-weight: 700; letter-spacing: 0;
  text-transform: none;
}
.btn {
  border: 1px solid #cbd9ce; background: var(--surface); color: var(--green-900);
  padding: 7px 11px; border-radius: 8px; font-size: 12px; font-weight: 700; line-height: 1.1;
}
.btn:hover { background: var(--green-bg); border-color: #a9c4b1; }
.btn:focus-visible, .tab:focus-visible, .rank-row:focus-visible, .hyp-row:focus-visible, .priority-row:focus-visible {
  outline: 2px solid var(--green); outline-offset: 2px;
}
.tabs {
  display: flex; gap: 2px; padding: 0 24px; background: var(--surface);
  border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 20;
}
.tab {
  appearance: none; border: 0; border-bottom: 3px solid transparent; background: transparent;
  padding: 10px 18px 8px; display: flex; flex-direction: column; align-items: flex-start; gap: 1px;
  color: var(--muted); text-align: left; min-width: 150px;
}
.tab:hover { color: var(--green-900); background: var(--surface-soft); }
.tab.is-active { color: var(--green-900); border-bottom-color: var(--green); }
.tab__name { font-size: 13.5px; font-weight: 800; letter-spacing: -0.01em; }
.tab__question { font-size: 10.5px; color: var(--muted); }
.page { max-width: 1480px; margin: 0 auto; padding: 14px 24px 28px; }
.tab-panel[hidden] { display: none !important; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); min-width: 0; }
.card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.card-head h2 { margin: 0; font-size: 14.5px; color: var(--green-900); letter-spacing: -0.01em; }
.card-head p { margin: 2px 0 0; font-size: 11px; color: var(--muted); }
.chart-note, .footnote { margin: 6px 0 0; font-size: 10.5px; color: var(--muted); line-height: 1.4; }
.muted { color: var(--muted); }
.indicators { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
.indicator { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 13px 9px; box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.indicator__label { font-size: 10px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 800; }
.indicator__row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.indicator__value { font-size: clamp(22px, 2vw, 29px); line-height: 1.08; font-weight: 800; letter-spacing: -0.025em; color: var(--green-900); white-space: nowrap; font-variant-numeric: tabular-nums; }
.indicator__value span { font-size: 11px; font-weight: 700; color: var(--muted); letter-spacing: 0; }
.indicator__sub { font-size: 11.5px; font-weight: 700; color: var(--ink); }
[data-indicator="rainfall"] .indicator__sub { color: var(--blue); }
[data-indicator="heat"] .indicator__sub { color: #9a5a16; }
[data-indicator="canopy"] .indicator__sub { color: var(--green-700); }
[data-indicator="imagery"] .indicator__sub { color: #5d439e; }
.indicator__ref { font-size: 10.5px; color: var(--muted); }
.mini-compare { width: 118px; height: 18px; flex: 0 0 auto; overflow: visible; }
.conf-dots { display: inline-flex; gap: 3px; align-items: center; }
.conf-dot { width: 10px; height: 10px; border-radius: 2px; display: inline-block; background: var(--grey-bg); }
.conf-dot--high { background: var(--green); }
.conf-dot--medium { background: var(--amber); }
.conf-dot--low { background: var(--purple); }
.conf-dot--na { background: #aeb7aa; }
.overview-grid { display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(330px, 1fr); gap: 12px; align-items: stretch; margin-bottom: 12px; }
.map-card { padding: 0; overflow: hidden; display: flex; flex-direction: column; }
.map-card__head { padding: 9px 13px 8px; display: flex; justify-content: space-between; align-items: baseline; gap: 10px; border-bottom: 1px solid var(--soft-line); }
.map-card__head h2 { margin: 0; font-size: 14px; color: var(--green-900); }
.map-card__head p { margin: 0; font-size: 10.5px; color: var(--muted); }
.map-card__body { flex: 1 1 auto; min-height: 0; }
.rank-chart { padding: 10px 12px 8px; display: flex; flex-direction: column; min-width: 0; }
.rank-chart__scale { font-size: 10.5px; color: var(--muted); white-space: nowrap; }
.rank-chart__axis { display: flex; justify-content: space-between; margin: 7px 60px 3px 88px; font-size: 9.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.rank-chart__rows { display: flex; flex-direction: column; gap: 1px; }
.rank-row { display: grid; grid-template-columns: 84px minmax(90px, 1fr) 60px; align-items: center; gap: 6px; border: 0; background: transparent; padding: 2.5px 2px; border-radius: 5px; text-align: left; width: 100%; }
.rank-row:hover { background: var(--surface-soft); }
.rank-row__label { display: flex; flex-direction: column; line-height: 1.1; min-width: 0; }
.rank-row__label strong { font-size: 11px; color: var(--ink); font-weight: 700; }
.rank-row__label small { font-size: 9.5px; color: var(--muted); }
.rank-row__track { position: relative; height: 15px; border-radius: 4px; background: rgba(31, 42, 36, 0.035); overflow: hidden; }
.rank-row__zero { position: absolute; left: 50%; top: 0; bottom: 0; width: 1px; background: #9ca99f; z-index: 2; }
.rank-row__bar { position: absolute; top: 3px; height: 9px; border-radius: 3px; z-index: 1; }
.rank-row__bar--monitor { background: #b8c2ba; }
.rank-row__bar--positive { background: var(--green); }
.rank-row__bar--concern { background: #c7831f; }
.rank-row__bar--priority { background: var(--red); }
.rank-row__bar--verify { background: repeating-linear-gradient(45deg, var(--purple), var(--purple) 3px, #d9cff0 3px, #d9cff0 6px); }
.rank-row__value { text-align: right; font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--ink); }
.rank-row--verify .rank-row__value { color: #5d439e; }
.priority-card { padding: 10px 13px 9px; }
.priority-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.priority-table th { text-align: left; font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 800; padding: 4px 8px 5px; border-bottom: 1px solid var(--line); }
.priority-table td { padding: 6px 8px; border-bottom: 1px solid var(--soft-line); vertical-align: middle; }
.priority-table tbody tr:last-child td { border-bottom: 0; }
.priority-row { cursor: pointer; }
.priority-row:hover td, .priority-row:focus-visible td { background: #f2f7f1; }
.priority-row small { color: var(--muted); font-size: 10.5px; }
.priority-tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 800; margin-right: 5px; white-space: nowrap; }
.priority-tag i { width: 6px; height: 6px; border-radius: 50%; display: inline-block; background: currentColor; }
.priority-tag--verify { color: #5d439e; background: var(--purple-bg); }
.priority-tag--priority { color: #8f2d21; background: var(--red-bg); }
.priority-tag--concern { color: #8a5a15; background: var(--amber-bg); }
.priority-tag--positive { color: var(--green-700); background: var(--green-bg); }
.priority-tag--monitor { color: var(--muted); background: var(--grey-bg); }
.field-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 10px 14px; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 9px 13px; margin-bottom: 10px; box-shadow: var(--shadow); }
.field-select-wrap { display: flex; align-items: center; gap: 7px; font-size: 11px; font-weight: 800; color: var(--muted); text-transform: uppercase; letter-spacing: 0.07em; }
.field-toolbar__crop { font-size: 12px; color: var(--muted); font-weight: 600; }
.field-toolbar__spacer { flex: 1 1 auto; }
.field-metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 10px; }
.field-metric { background: var(--surface); border: 1px solid var(--line); border-radius: 11px; padding: 8px 12px; display: flex; flex-direction: column; gap: 1px; box-shadow: var(--shadow); }
.field-metric span { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.07em; color: var(--muted); font-weight: 800; }
.field-metric strong { font-size: 22px; line-height: 1.15; color: var(--green-900); font-variant-numeric: tabular-nums; }
.field-metric small { font-size: 10.5px; color: var(--muted); }
.panel-section { margin-bottom: 10px; }
.panel-section > .card { padding: 11px 13px 10px; }
.section-title-row { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; margin-bottom: 7px; flex-wrap: wrap; }
.section-title-row h2 { margin: 0; font-size: 14px; color: var(--green-900); }
.section-title-row p { margin: 0; font-size: 10.5px; color: var(--muted); }
.field-action { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--green); border-radius: 11px; padding: 9px 13px; box-shadow: var(--shadow); }
.field-action--verify { border-left-color: var(--purple); }
.field-action--priority { border-left-color: var(--red); }
.field-action--concern { border-left-color: #c7831f; }
.field-action--positive { border-left-color: var(--green); }
.field-action--monitor { border-left-color: #aeb7aa; }
.field-action__label { font-size: 10px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 800; }
.field-action strong { font-size: 13.5px; color: var(--green-900); }
.why-details { font-size: 11px; color: var(--muted); }
.why-details summary { cursor: pointer; color: var(--green-700); font-weight: 700; }
.why-details p { margin: 5px 0 0; font-size: 11px; line-height: 1.45; }
.spatial-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 400px)); gap: 14px; justify-content: center; }
.spatial-surface-card { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 10px; padding: 8px 9px; min-width: 0; }
.spatial-surface-head { display: flex; flex-direction: column; gap: 1px; margin-bottom: 5px; font-size: 11.5px; }
.spatial-surface-head strong { color: var(--green-900); }
.spatial-surface-head span { font-size: 10px; }
.spatial-surface { width: 100%; background: #eef3eb; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; aspect-ratio: 277 / 203; }
.spatial-surface svg { display: block; width: 100%; height: 100%; }
.spatial-surface .chronic-cell { stroke: none; }
.spatial-surface svg rect.is-hover { stroke: #173d2b; stroke-width: 1.1; }
.spatial-empty { padding: 30px 14px; text-align: center; color: var(--muted); font-size: 11.5px; }
.spatial-legend { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 5px; font-size: 9.5px; color: var(--muted); }
.spatial-legend__ramp { width: 58px; height: 8px; border-radius: 3px; background: linear-gradient(to right, #e9f3e6, #266339); display: inline-block; }
.spatial-legend__chronic { width: 10px; height: 10px; border-radius: 2px; display: inline-block; background: #b23a2c; }
.spatial-legend__muted { width: 10px; height: 10px; border-radius: 2px; display: inline-block; background: #dfe8dc; border: 1px solid #c9d8cb; }
.spatial-meta { margin-top: 8px; }
.spatial-meta-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
.spatial-meta-grid > div { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; display: flex; flex-direction: column; gap: 1px; }
.spatial-meta-grid span { font-size: 9px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 800; }
.spatial-meta-grid strong { font-size: 11px; color: var(--green-900); }
.mini-details { margin-top: 6px; font-size: 10.5px; color: var(--muted); }
.mini-details summary { cursor: pointer; color: var(--green-700); font-weight: 700; }
.mini-details .method-list { margin-top: 4px; }
.rc-timeline-plot { width: 100%; min-height: 720px; }
.timeline-shell { font-size: 12px; }
.timeline-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; margin-bottom: 4px; }
.timeline-toggle { font-size: 11.5px; color: var(--muted); display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
.timeline-hint { font-size: 10.5px; color: var(--muted); }
.h3-evidence { background: var(--surface-soft); border: 1px solid var(--line); border-left: 4px solid var(--amber); border-radius: 9px; padding: 8px 10px; margin-bottom: 8px; font-size: 11.5px; }
.h3-evidence[hidden] { display: none; }
.h3-evidence__top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.soil-chart { display: flex; flex-direction: column; gap: 7px; }
.soil-row { display: grid; grid-template-columns: 168px minmax(0, 1fr) 190px; align-items: center; gap: 10px; font-size: 11.5px; }
.soil-row__label { font-weight: 700; color: var(--ink); }
.soil-row__track { position: relative; height: 18px; border-radius: 4px; background: #f1f5f0; }
.soil-row__target { position: absolute; top: 0; bottom: 0; background: rgba(47, 125, 82, 0.15); border-left: 1px dashed rgba(47, 125, 82, 0.45); border-right: 1px dashed rgba(47, 125, 82, 0.45); }
.soil-row__median { position: absolute; top: -2px; bottom: -2px; width: 2px; background: #7d8a83; }
.soil-row__dot { position: absolute; top: 4px; width: 10px; height: 10px; border-radius: 50%; background: var(--green-900); transform: translateX(-50%); box-shadow: 0 0 0 2px #fff; }
.soil-row__value { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.soil-legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 10px; color: var(--muted); margin-top: 1px; }
.soil-legend span { display: inline-flex; align-items: center; gap: 4px; }
.soil-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; }
.relationship-main { padding: 11px 13px 10px; margin-bottom: 10px; }
.relationship-controls { display: flex; flex-wrap: wrap; gap: 10px 16px; margin-bottom: 4px; }
.control-label { display: flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 700; color: var(--muted); }
.relationship-controls select { padding: 6px 9px; border-radius: 8px; border: 1px solid #cbd9ce; background: var(--surface-soft); font-size: 12px; max-width: 250px; }
.rc-relationship-plot { min-width: 0; }
.relationship-summary { margin-top: 4px; }
.evidence-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
.evidence-tile { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 9px; padding: 7px 9px; display: flex; flex-direction: column; gap: 1px; }
.evidence-tile span { font-size: 9px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 800; }
.evidence-tile strong { font-size: 16px; color: var(--green-900); font-variant-numeric: tabular-nums; }
.evidence-status--stable { color: var(--green-700); }
.evidence-status--sensitive { color: #8a5a15; }
.evidence-status--descriptive { color: #5d439e; }
.evidence-sentence { margin: 7px 0 2px; font-size: 12.5px; font-weight: 600; color: var(--ink); }
.evidence-details { margin-top: 5px; font-size: 11px; color: var(--muted); }
.evidence-details summary { cursor: pointer; color: var(--green-700); font-weight: 700; }
.evidence-details ul { margin: 4px 0 0; padding-left: 16px; display: grid; gap: 3px; }
.rel-stat-line, .rel-note, .rel-rule { margin: 4px 0 0; line-height: 1.45; }
.rel-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin-top: 5px; }
.rel-metrics > div { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 7px; padding: 5px 7px; display: flex; flex-direction: column; gap: 1px; }
.rel-metrics span { font-size: 9px; text-transform: uppercase; color: var(--muted); font-weight: 800; }
.rel-metrics strong { font-size: 12px; color: var(--green-900); }
.hypothesis-card { padding: 11px 13px; }
.hypothesis-matrix__head { display: flex; align-items: baseline; gap: 9px; flex-wrap: wrap; margin-bottom: 7px; }
.hypothesis-matrix__head h2 { margin: 0; font-size: 14px; color: var(--green-900); }
.hypothesis-matrix__head span { font-size: 10.5px; }
.hypothesis-rows { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.hyp-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 7px 9px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface); text-align: left; color: var(--ink); }
.hyp-row:hover { background: var(--surface-soft); }
.hyp-row.is-active { border-color: var(--green); box-shadow: inset 3px 0 0 var(--green); }
.hyp-row__q { font-size: 12px; font-weight: 600; }
.hypothesis-evidence { margin-top: 8px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 9px; padding: 9px 10px; font-size: 11.5px; }
.hypothesis-evidence__top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.hypothesis-evidence__summary { margin: 5px 0 2px; font-size: 12px; color: var(--ink); }
.verdict { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 10px; font-weight: 800; white-space: nowrap; }
.verdict--supported { background: var(--green-bg); color: var(--green-700); }
.verdict--partial { background: var(--amber-bg); color: #8a5a15; }
.verdict--unsupported { background: var(--red-bg); color: #8f2d21; }
.verdict--insufficient { background: var(--grey-bg); color: #46525e; }
.footer { margin-top: 18px; padding: 12px 2px 0; border-top: 1px solid var(--line); color: var(--muted); font-size: 10.5px; display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.table-wrap { width: 100%; overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; }
.data-table { width: 100%; border-collapse: collapse; font-size: 11.5px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.data-table th { position: sticky; top: 0; background: #eef4eb; color: #314438; text-align: left; font-size: 9.5px; letter-spacing: 0.05em; text-transform: uppercase; padding: 7px 8px; border-bottom: 1px solid var(--line); vertical-align: bottom; }
.data-table td { padding: 6px 8px; border-bottom: 1px solid var(--soft-line); vertical-align: middle; }
.data-table tbody tr:last-child td { border-bottom: 0; }
.data-table tbody tr:hover td { background: #f7faf5; }
.data-table tr.is-target td { background: #edf6ee; font-weight: 600; }
.data-table .num { text-align: right; }
.data-table .muted { color: var(--muted); }
.data-table th:first-child, .data-table td:first-child { padding-left: 10px; }
.action-cell { white-space: normal; min-width: 150px; max-width: 300px; color: var(--muted); }
.cell-raw { color: var(--ink); font-weight: 600; }
.cell-score { margin-left: 5px; padding: 1px 5px; border-radius: 6px; background: var(--green-bg); color: var(--green-700); font-size: 10px; font-weight: 700; }
.badge { display: inline-block; padding: 2px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 800; letter-spacing: 0.02em; }
.badge--high, .badge--priority { background: var(--red-bg); color: #8f2d21; }
.badge--medium, .badge--concern { background: var(--amber-bg); color: #8a5a15; }
.badge--maintain, .badge--positive { background: var(--green-bg); color: var(--green-700); }
.badge--verify { background: var(--purple-bg); color: #5d439e; }
.badge--monitor, .badge--maintain { background: var(--grey-bg); color: var(--muted); }
.badge--rec-high, .badge--conf-low { background: var(--red-bg); color: #8f2d21; }
.badge--rec-medium, .badge--conf-medium { background: var(--amber-bg); color: #8a5a15; }
.badge--rec-review, .badge--conf-high { background: var(--green-bg); color: var(--green-700); }
.badge--conf-na { background: var(--grey-bg); color: var(--muted); }
.badge--conf-low { background: var(--purple-bg); color: #5d439e; }
.flag { display: inline-block; padding: 3px 7px; border-radius: 7px; font-size: 10.5px; font-weight: 700; line-height: 1.35; }
.flag--warning { background: var(--amber-bg); color: #8a5a15; }
.flag--ok { background: var(--green-bg); color: var(--green-700); }
.formula-list { display: grid; grid-template-columns: 1fr; gap: 6px; }
.formula-item { padding: 7px 9px; border-radius: 8px; background: var(--surface-soft); border: 1px solid var(--soft-line); }
.formula-item__top { display: flex; align-items: center; gap: 6px; font-size: 11.5px; }
.formula-item__top .weight { margin-left: auto; font-weight: 700; color: var(--green-700); font-variant-numeric: tabular-nums; }
.formula-item__rule { margin-top: 2px; font-size: 10px; color: var(--muted); font-family: var(--mono); line-height: 1.4; }
.swatch { width: 9px; height: 9px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
.methodology-meta { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 11px; color: var(--muted); margin-bottom: 8px; }
.methodology-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.method-item { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
.method-item strong { font-size: 11.5px; color: var(--green-900); }
.method-item p { margin: 2px 0 0; font-size: 10.5px; color: var(--muted); line-height: 1.45; }
.method-list { margin: 4px 0 0; padding-left: 16px; display: grid; gap: 3px; font-size: 10.5px; color: var(--muted); line-height: 1.45; }
.dialog-body h3 { margin: 14px 0 6px; font-size: 13px; color: var(--green-900); }
.dialog-body h4 { margin: 12px 0 4px; font-size: 12px; color: var(--green-900); }
.dialog-body section { margin-bottom: 14px; }
.rec-categories { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.rec-category { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 10px 11px; }
.rec-category__head h3 { margin: 0 0 3px; font-size: 12.5px; display: flex; align-items: center; gap: 6px; }
.rec-category__head p { margin: 0 0 7px; font-size: 10.5px; color: var(--muted); }
.rec-count { display: inline-flex; align-items: center; justify-content: center; min-width: 19px; height: 19px; padding: 0 5px; border-radius: 999px; background: var(--green-bg); color: var(--green-700); font-size: 10px; font-weight: 800; }
.rec-list { display: grid; gap: 7px; }
.rec-card { border: 1px solid var(--line); border-radius: 8px; padding: 8px 9px; background: var(--surface-soft); font-size: 10.5px; color: var(--muted); }
.rec-card__head { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; font-size: 11.5px; color: var(--ink); margin-bottom: 4px; }
.rec-card__head .badge { margin-left: auto; }
.rec-trigger { margin: 0 0 5px; color: var(--ink); line-height: 1.4; }
.rec-grid { display: grid; gap: 4px; }
.rec-grid > div { display: flex; flex-direction: column; gap: 1px; }
.rec-grid span { font-size: 9px; text-transform: uppercase; letter-spacing: 0.06em; font-weight: 800; color: var(--green-700); }
.rec-grid p { margin: 0; line-height: 1.4; }
.rec-empty { margin: 0; font-size: 10.5px; }
.supporting-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-top: 8px; }
.supporting-grid > div { min-width: 0; }
details.supporting-details { margin-top: 10px; }
details.supporting-details > summary { cursor: pointer; font-weight: 800; color: var(--green-900); font-size: 12.5px; margin-bottom: 6px; }
dialog.drawer-dialog { border: 0; border-radius: 14px; padding: 0; width: min(1120px, 94vw); max-height: 88vh; box-shadow: 0 24px 60px rgba(15, 23, 18, 0.35); }
dialog.drawer-dialog::backdrop { background: rgba(15, 23, 18, 0.45); }
.dialog__head { position: sticky; top: 0; z-index: 3; display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 11px 16px; background: var(--surface); border-bottom: 1px solid var(--line); }
.dialog__head h2 { margin: 0; font-size: 15px; color: var(--green-900); }
.dialog__body { padding: 12px 16px 20px; overflow: auto; max-height: calc(88vh - 49px); }
.dialog__close { border: 1px solid #cbd9ce; background: var(--surface); color: var(--ink); border-radius: 8px; padding: 5px 9px; font-size: 11.5px; font-weight: 700; }
.is-crop-hidden { display: none !important; }
[data-field-row] { cursor: pointer; }
[data-field-row]:hover td { background: #f0f6ee; }
@media (max-width: 1120px) {
  .indicators { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .overview-grid { grid-template-columns: 1fr; }
  .field-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .methodology-grid, .rec-categories, .supporting-grid { grid-template-columns: 1fr; }
  .spatial-pair { grid-template-columns: 1fr; }
  .hypothesis-rows { grid-template-columns: 1fr; }
}
@media (max-width: 760px) {
  .topbar { padding: 11px 14px; }
  .tabs { padding: 0 8px; overflow-x: auto; }
  .tab { min-width: 128px; padding: 9px 10px 7px; }
  .page { padding: 12px 12px 24px; }
  .indicators, .field-metrics, .evidence-strip, .spatial-meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .soil-row { grid-template-columns: 112px minmax(0, 1fr) 120px; }
  .rank-row { grid-template-columns: 76px minmax(80px, 1fr) 54px; }
  .rank-chart__axis { margin-left: 78px; margin-right: 56px; }
  .map-card .rc-map { height: 360px; }
}
"""

CSS = CSS + "\n" + map_panel.MAP_CSS
CSS = CSS + """
.rc-map { height: 430px; }
.rc-map__layer-button { font-size: 10.5px; padding: 5px 8px; }
.rc-map__legend { top: 64px; }
.rc-map__legend-title { font-size: 9.5px; }
@media (max-width: 760px) {
  .rc-map { height: 360px; }
  .rc-map__layers { max-width: calc(100% - 24px); right: 12px; }
  .rc-map__legend { top: 92px; width: 86px; padding: 6px 7px; }
  .rc-map__legend--categories { width: 118px; }
  .rc-map__legend-bar { height: 100px; }
}
"""

DASHBOARD_JS = r"""
(function () {
  var state = { tab: 'overview', crop: 'All crops', field: '' };
  var stateEl = document.getElementById('dashboard-state-data');
  var info = {};
  try { info = JSON.parse(stateEl.textContent); } catch (err) { info = {}; }
  var fieldsInfo = info.fields || {};
  var fieldOrder = info.field_order || Object.keys(fieldsInfo);
  state.field = info.default_field || fieldOrder[0] || '';
  var cropByField = info.crop_by_field || {};
  var cropCounts = info.crop_counts || {};
  var hypothesisMap = info.hypotheses_by_id || {};

  var cropSelect = document.querySelector('[data-crop-select]');
  var fieldSelect = document.querySelector('[data-timeline-field]');
  var soilEl = document.querySelector('[data-soil-chart]');
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-tab]'));
  var panels = Array.prototype.slice.call(document.querySelectorAll('[data-tab-panel]'));

  window.RC_GET_STATE = function () {
    return { tab: state.tab, crop: state.crop, field: state.field };
  };

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt(value, digits, signed) {
    if (value === null || value === undefined || !isFinite(Number(value))) { return '—'; }
    var n = Number(value);
    var d = digits === undefined ? 2 : digits;
    if (signed) { return (n >= 0 ? '+' : '−') + Math.abs(n).toFixed(d); }
    return n.toFixed(d);
  }
  function confidenceClass(value) {
    var key = String(value || '').toLowerCase();
    return ['high', 'medium', 'low'].indexOf(key) >= 0 ? key : 'na';
  }
  function allowedField(slug) {
    return state.crop === 'All crops' || String(cropByField[slug] || '') === String(state.crop);
  }

  function updateHash() {
    var hash = state.tab === 'investigation' && state.field
      ? '#investigation/' + encodeURIComponent(state.field)
      : '#' + state.tab;
    if (window.history && window.history.replaceState) {
      try { window.history.replaceState(null, '', hash); } catch (err) { /* file:// */ }
    }
  }
  function parseHash() {
    var raw = String(window.location.hash || '').replace(/^#/, '');
    if (!raw) { return {}; }
    var parts = raw.split('/');
    var tab = parts[0];
    if (['overview', 'investigation', 'relationship'].indexOf(tab) < 0) { return {}; }
    return { tab: tab, field: parts[1] ? decodeURIComponent(parts[1]) : '' };
  }

  function resizePlots(root) {
    if (!window.Plotly || !window.Plotly.Plots || !root) { return; }
    Array.prototype.forEach.call(root.querySelectorAll('.js-plotly-plot'), function (el) {
      try { window.Plotly.Plots.resize(el); } catch (err) { /* noop */ }
    });
  }
  function activateTab(tab, opts) {
    if (['overview', 'investigation', 'relationship'].indexOf(tab) < 0) { tab = 'overview'; }
    state.tab = tab;
    tabs.forEach(function (button) {
      var active = button.getAttribute('data-tab') === tab;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
      button.setAttribute('tabindex', active ? '0' : '-1');
    });
    panels.forEach(function (panel) {
      var active = panel.getAttribute('data-tab-panel') === tab;
      panel.hidden = !active;
    });
    var panel = document.querySelector('[data-tab-panel="' + tab + '"]');
    if (tab === 'investigation' && window.RCRenderTimeline && state.field) {
      window.RCRenderTimeline(state.field);
    }
    if (tab === 'relationship' && window.RCRefreshRelationship) {
      window.RCRefreshRelationship();
    }
    resizePlots(panel);
    if (!opts || !opts.silentHash) { updateHash(); }
    window.dispatchEvent(new CustomEvent('rc-tab-change', { detail: { tab: tab } }));
  }
  window.RCActivateTab = activateTab;

  function filterCropRows() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-crop-row]'), function (row) {
      var crop = row.getAttribute('data-crop-row');
      var match = state.crop === 'All crops' || crop === state.crop;
      row.classList.toggle('is-crop-hidden', !match);
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-priority-table]'), function (table) {
      var rows = Array.prototype.slice.call(table.querySelectorAll('tbody tr.priority-row'));
      if (!rows.length) { return; }
      var any = rows.some(function (row) { return !row.classList.contains('is-crop-hidden'); });
      var empty = table.querySelector('tbody tr.priority-empty');
      if (!empty) {
        empty = document.createElement('tr');
        empty.className = 'priority-empty';
        empty.innerHTML = '<td colspan="3">No priority fields in this crop.</td>';
        table.querySelector('tbody').appendChild(empty);
      } else {
        table.querySelector('tbody').appendChild(empty);
      }
      empty.style.display = any ? 'none' : '';
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-rec-category]'), function (section) {
      var cards = Array.prototype.slice.call(section.querySelectorAll('.rec-card'));
      var shown = 0;
      cards.forEach(function (card) {
        var crop = card.getAttribute('data-crop-row');
        var match = state.crop === 'All crops' || crop === state.crop;
        card.classList.toggle('is-crop-hidden', !match);
        if (match) { shown += 1; }
      });
      var countEl = section.querySelector('[data-rec-count]');
      if (countEl) { countEl.textContent = String(shown); }
    });
  }
  function filterTimelineOptions() {
    if (!fieldSelect) { return; }
    Array.prototype.forEach.call(fieldSelect.options, function (option) {
      var crop = cropByField[option.value];
      var match = state.crop === 'All crops' || crop === state.crop;
      option.hidden = !match;
      option.disabled = !match;
    });
    if (!allowedField(state.field)) {
      var next = '';
      for (var i = 0; i < fieldOrder.length; i += 1) {
        if (allowedField(fieldOrder[i])) { next = fieldOrder[i]; break; }
      }
      if (!next) {
        for (var j = 0; j < fieldSelect.options.length; j += 1) {
          if (!fieldSelect.options[j].disabled) { next = fieldSelect.options[j].value; break; }
        }
      }
      if (next) { window.RCSelectField(next, 'crop-filter'); }
    }
  }
  function applyCrop(nextCrop) {
    state.crop = nextCrop || 'All crops';
    if (cropSelect && cropSelect.value !== state.crop) { cropSelect.value = state.crop; }
    filterCropRows();
    window.dispatchEvent(new CustomEvent('rc-crop-change', { detail: { crop: state.crop } }));
    filterTimelineOptions();
  }

  function updateFieldSummary(slug) {
    var f = fieldsInfo[slug];
    if (!f) { return; }
    Array.prototype.forEach.call(document.querySelectorAll('[data-field-label]'), function (el) {
      el.textContent = slug;
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-field-name]'), function (el) {
      el.textContent = slug;
    });
    var cropEl = document.querySelector('[data-field-crop]');
    if (cropEl) { cropEl.textContent = f.crop + ' · ' + (f.priority_label || 'Monitor'); }
    var confEl = document.querySelector('[data-field-confidence]');
    if (confEl) {
      confEl.className = 'badge badge--conf-' + confidenceClass(f.confidence);
      confEl.textContent = f.confidence + ' confidence';
      confEl.title = f.confidence_reason || '';
    }
    var peakEl = document.querySelector('[data-field-metric="peak"]');
    if (peakEl) {
      var peakStrong = peakEl.querySelector('strong');
      var peakSmall = peakEl.querySelector('small');
      if (peakStrong) { peakStrong.textContent = fmt(f.peak_ndvi, 2); }
      if (peakSmall) { peakSmall.textContent = fmt(f.crop_peak_ndvi_dev, 3, true) + ' vs crop median'; }
    }
    var medianEl = document.querySelector('[data-field-metric="median"]');
    if (medianEl) {
      var medianStrong = medianEl.querySelector('strong');
      var medianSmall = medianEl.querySelector('small');
      if (medianStrong) { medianStrong.textContent = fmt(f.crop_peak_median, 2); }
      if (medianSmall) { medianSmall.textContent = f.crop + ' peak median'; }
    }
    var persistentEl = document.querySelector('[data-field-metric="persistent"]');
    if (persistentEl) {
      var pStrong = persistentEl.querySelector('strong');
      var pSmall = persistentEl.querySelector('small');
      var hasPersistent = f.persistent_low_pct !== null && f.persistent_low_pct !== undefined && isFinite(Number(f.persistent_low_pct));
      if (pStrong) {
        pStrong.textContent = hasPersistent ? fmt(f.persistent_low_pct, 1) + '%' : 'Unavailable';
      }
      if (pSmall) {
        if (String(f.confidence).toLowerCase() === 'low') {
          pSmall.textContent = 'Verify observation confidence';
        } else if (f.spatial_available && hasPersistent) {
          pSmall.textContent = (f.spatial_persistence_confidence || 'Medium') + ' persistence confidence';
        } else {
          pSmall.textContent = 'No aligned spatial grid';
        }
      }
    }
    var soilElMetric = document.querySelector('[data-field-metric="soil"]');
    if (soilElMetric) {
      var sStrong = soilElMetric.querySelector('strong');
      var sSmall = soilElMetric.querySelector('small');
      if (sStrong) { sStrong.textContent = fmt(f.soil_health_score, 1) + '/100'; }
      if (sSmall) {
        sSmall.textContent = f.largest_score_limitation
          ? 'Largest limitation: ' + f.largest_score_limitation
          : '0–100 screening index';
      }
    }
    var actionEl = document.querySelector('[data-field-action]');
    if (actionEl) { actionEl.textContent = f.priority_action_short || 'Maintain current monitoring'; }
    var evidenceEl = document.querySelector('[data-field-action-evidence]');
    if (evidenceEl) {
      evidenceEl.textContent = [f.priority_evidence, f.recommended_action].filter(Boolean).join(' ');
    }
    var actionBar = document.querySelector('[data-field-action-bar]');
    if (actionBar) {
      actionBar.className = 'field-action field-action--' + (f.priority_key || 'monitor');
    }
  }

  function renderSoil(slug) {
    if (!soilEl || !info.soil_profiles) { return; }
    var rows = info.soil_profiles.rows || [];
    var html = '';
    rows.forEach(function (row) {
      var field = (row.fields || {})[slug] || {};
      var span = (row.domain[1] - row.domain[0]) || 1;
      function pos(value) {
        return Math.max(0, Math.min(100, ((Number(value) - row.domain[0]) / span) * 100));
      }
      var targetHtml = '';
      if (row.target) {
        var left = pos(row.target[0]);
        var right = pos(row.target[1]);
        targetHtml = '<span class="soil-row__target" style="left:' + left.toFixed(1) + '%;width:' +
          Math.max(0, right - left).toFixed(1) + '%"></span>';
      }
      var dot = (field.value !== null && field.value !== undefined && isFinite(Number(field.value)))
        ? '<span class="soil-row__dot" style="left:' + pos(field.value).toFixed(1) + '%"></span>'
        : '';
      var tooltip = row.label + ' · farm median ' + fmt(row.median, row.digits) +
        (row.target ? ' · target ' + fmt(row.target[0], row.digits) + '–' + fmt(row.target[1], row.digits) : '');
      html += '<div class="soil-row" data-soil-row="' + esc(row.key) + '">' +
        '<span class="soil-row__label">' + esc(row.label) + '</span>' +
        '<span class="soil-row__track" title="' + esc(tooltip) + '">' + targetHtml +
        '<span class="soil-row__median" style="left:' + pos(row.median).toFixed(1) + '%"></span>' +
        dot + '</span>' +
        '<span class="soil-row__value">' + esc(field.text || '—') + '</span></div>';
    });
    html += '<div class="soil-legend">' +
      '<span><i style="background:var(--green-900);border-radius:50%"></i>Selected field</span>' +
      '<span><i style="background:#7d8a83;width:3px"></i>Farm median</span>' +
      '<span><i style="background:rgba(47,125,82,.22);border:1px dashed rgba(47,125,82,.55)"></i>Target band where relevant</span>' +
      '</div>';
    soilEl.innerHTML = html;
  }
  window.RCRenderSoilChart = renderSoil;

  function syncFieldControls(slug) {
    if (fieldSelect && fieldSelect.value !== slug) { fieldSelect.value = slug; }
  }
  window.RCSelectField = function (slug, source, opts) {
    if (!slug || !fieldsInfo[slug]) { return; }
    state.field = slug;
    syncFieldControls(slug);
    updateFieldSummary(slug);
    renderSoil(slug);
    if (window.RCRenderTimeline) { window.RCRenderTimeline(slug); }
    if (source === 'overview' || source === 'priority' || source === 'map') {
      activateTab('investigation');
    }
    if (!opts || !opts.silentEvent) {
      window.dispatchEvent(new CustomEvent('rc-field-select', { detail: { slug: slug, source: 'dashboard' } }));
    }
    updateHash();
  };

  window.addEventListener('rc-field-select', function (event) {
    var detail = event && event.detail ? event.detail : {};
    var slug = detail.slug || '';
    if (!slug || !fieldsInfo[slug]) { return; }
    if (detail.source === 'dashboard') { return; }
    window.RCSelectField(slug, detail.source || '', { silentEvent: true });
  });

  function renderHypothesisEvidence(hid) {
    var item = hypothesisMap[hid];
    var panel = document.querySelector('[data-hypothesis-evidence]');
    if (!panel) { return; }
    if (!item) {
      panel.innerHTML = '<p class="muted">Select a question to see its evidence.</p>';
      return;
    }
    var verdictClass = 'insufficient';
    var v = String(item.verdict || '').toLowerCase();
    if (v.indexOf('partial') >= 0) { verdictClass = 'partial'; }
    else if (v.indexOf('insufficient') >= 0) { verdictClass = 'insufficient'; }
    else if (v.indexOf('unsupported') >= 0) { verdictClass = 'unsupported'; }
    else if (v.indexOf('supported') >= 0) { verdictClass = 'supported'; }
    var evidence = (item.evidence || []).map(function (line) { return '<li>' + esc(line) + '</li>'; }).join('');
    var caveats = (item.caveats || []).map(function (line) { return '<li>' + esc(line) + '</li>'; }).join('');
    panel.innerHTML =
      '<div class="hypothesis-evidence__top"><strong>' + esc(item.id) + ' · ' + esc(item.title) + '</strong>' +
      '<span class="verdict verdict--' + verdictClass + '">' + esc(item.verdict) + '</span></div>' +
      '<p class="hypothesis-evidence__summary">' + esc(item.summary || '') + '</p>' +
      '<p class="muted">Confidence: ' + esc(item.confidence || '—') + ' · ' + esc(item.sample_note || '') + '</p>' +
      '<details class="evidence-details"><summary>Supporting evidence &amp; caveats</summary>' +
      '<ul>' + evidence + '</ul>' + (caveats ? '<p class="muted">Caveats</p><ul>' + caveats + '</ul>' : '') + '</details>';
  }

  function selectHypothesis(hid) {
    var button = document.querySelector('[data-hypothesis="' + hid + '"]');
    if (!button) { return; }
    Array.prototype.forEach.call(document.querySelectorAll('[data-hypothesis]'), function (row) {
      var active = row.getAttribute('data-hypothesis') === hid;
      row.classList.toggle('is-active', active);
      row.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    renderHypothesisEvidence(hid);
    var item = hypothesisMap[hid];
    if (hid === 'H3') {
      var h3Panel = document.querySelector('[data-h3-evidence]');
      if (h3Panel && item) {
        h3Panel.innerHTML =
          '<div class="h3-evidence__top"><strong>H3 · Weather timing</strong>' +
          '<span class="verdict verdict--partial">' + esc(item.verdict || '') + '</span></div>' +
          '<p>' + esc(item.summary || '') + '</p>' +
          '<details class="evidence-details"><summary>Interval evidence &amp; caveats</summary><ul>' +
          (item.evidence || []).map(function (line) { return '<li>' + esc(line) + '</li>'; }).join('') +
          '</ul></details>';
        h3Panel.hidden = false;
      }
      activateTab('investigation');
      var timeline = document.querySelector('[data-rc-timeline]');
      if (timeline && timeline.scrollIntoView) {
        timeline.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    } else {
      var h3Panel = document.querySelector('[data-h3-evidence]');
      if (h3Panel) { h3Panel.hidden = true; }
      activateTab('relationship');
      if (window.RCSetRelationshipPair) {
        window.RCSetRelationshipPair(button.getAttribute('data-hyp-x'), button.getAttribute('data-hyp-y'));
      }
    }
  }

  tabs.forEach(function (button) {
    button.addEventListener('click', function () {
      activateTab(button.getAttribute('data-tab'));
    });
    button.addEventListener('keydown', function (event) {
      if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') { return; }
      event.preventDefault();
      var index = tabs.indexOf(button);
      var next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : (index - 1 + tabs.length) % tabs.length;
      tabs[next].focus();
      activateTab(tabs[next].getAttribute('data-tab'));
    });
  });

  if (cropSelect) {
    cropSelect.addEventListener('change', function () { applyCrop(cropSelect.value); });
  }
  if (fieldSelect) {
    fieldSelect.addEventListener('change', function () {
      if (window.RCSelectField) { window.RCSelectField(fieldSelect.value, 'timeline'); }
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-overview-field]'), function (row) {
    function openField() {
      var slug = row.getAttribute('data-overview-field');
      if (slug && window.RCSelectField) { window.RCSelectField(slug, 'overview'); }
    }
    row.addEventListener('click', openField);
    row.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        openField();
      }
    });
  });

  Array.prototype.forEach.call(document.querySelectorAll('[data-hypothesis]'), function (row) {
    row.addEventListener('click', function () {
      selectHypothesis(row.getAttribute('data-hypothesis'));
    });
  });

  function openDialog(id) {
    var targetId = id === 'methodology' ? 'methodology-dialog' : (id === 'data' ? 'data-dialog' : id);
    var dialog = document.getElementById(targetId);
    if (!dialog) { return; }
    if (dialog.showModal) { dialog.showModal(); } else { dialog.setAttribute('open', ''); }
    if (id === 'data') {
      window.setTimeout(function () { resizePlots(dialog); }, 80);
    }
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-open-dialog]'), function (button) {
    button.addEventListener('click', function () { openDialog(button.getAttribute('data-open-dialog')); });
  });
  Array.prototype.forEach.call(document.querySelectorAll('dialog.drawer-dialog'), function (dialog) {
    Array.prototype.forEach.call(dialog.querySelectorAll('[data-close-dialog]'), function (button) {
      button.addEventListener('click', function () {
        if (dialog.close) { dialog.close(); } else { dialog.removeAttribute('open'); }
      });
    });
    dialog.addEventListener('click', function (event) {
      if (event.target === dialog) {
        if (dialog.close) { dialog.close(); } else { dialog.removeAttribute('open'); }
      }
    });
  });

  window.addEventListener('hashchange', function () {
    var parsed = parseHash();
    if (parsed.field && fieldsInfo[parsed.field] && parsed.field !== state.field) {
      window.RCSelectField(parsed.field, parsed.tab || 'overview', { silentEvent: false });
    }
    if (parsed.tab && parsed.tab !== state.tab) {
      activateTab(parsed.tab, { silentHash: true });
    }
  });

  // Initial state from URL hash where present.
  var initial = parseHash();
  if (initial.tab) { state.tab = initial.tab; }
  if (initial.field && fieldsInfo[initial.field]) { state.field = initial.field; }
  filterCropRows();
  window.dispatchEvent(new CustomEvent('rc-crop-change', { detail: { crop: state.crop } }));
  activateTab(state.tab, { silentHash: true });
  if (state.field) {
    window.RCSelectField(state.field, 'init');
  } else {
    updateHash();
  }
})();
"""

def build_html(
    data: PreparedDashboard,
    figure_divs: dict[str, str],
    plotly_js: str,
) -> str:
    """Assemble the single-file three-view investigation dashboard."""
    params = data.params
    fields = data.fields
    county_label = _county_label(fields)
    state = str(fields["state"].dropna().iloc[0]) if not fields.empty and fields["state"].notna().any() else ""
    grower_label = _pretty_entity(params.grower_slug, state, "grower")
    farm_count = int(data.coverage.get("farm_count", 1))
    farm_slugs = list(data.coverage.get("farm_slugs") or [])
    farm_display = None
    farms_meta = data.farm_metadata.get("farms") if isinstance(data.farm_metadata, dict) else None
    if isinstance(farms_meta, list) and farms_meta:
        first_farm = farms_meta[0] if isinstance(farms_meta[0], dict) else {}
        display = first_farm.get("display_name")
        if display and str(display).lower() not in {"default farm", "none"}:
            farm_display = str(display)
    else:
        farm_json = data.farm_metadata.get("farm", {}) if isinstance(data.farm_metadata, dict) else {}
        if isinstance(farm_json, dict):
            display = farm_json.get("display_name")
            if display and str(display).lower() not in {"default farm", "none"}:
                farm_display = str(display)
    if params.farm_slug:
        farm_label = farm_display or _pretty_entity(params.farm_slug, state, "farm")
    elif farm_count == 1:
        slug = farm_slugs[0] if farm_slugs else "farm"
        farm_label = farm_display or _pretty_entity(slug, state, "farm")
    else:
        farm_label = f"{farm_count} farms"
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    field_count = int(data.coverage.get("field_count", len(fields)))
    total_acres = float(fields["area_acres"].sum()) if "area_acres" in fields else float("nan")
    crop_counts = data.coverage.get("crop_counts", {}) if isinstance(data.coverage.get("crop_counts"), dict) else {}
    ordered_crops = sorted(
        crop_counts.items(),
        key=lambda item: (0 if item[0] == "Soybeans" else 1 if item[0] == "Corn" else 2, item[0]),
    )
    crop_options = ['<option value="All crops">All crops '
                    f'(n={field_count})</option>']
    for crop, count in ordered_crops:
        suffix = " · descriptive only" if str(crop).lower() == "corn" and int(count) <= 3 else ""
        crop_options.append(
            f'<option value="{_esc(crop)}">{_esc(crop)} (n={int(count)}){suffix}</option>'
        )

    timeline_payload = getattr(data, "timeline_payload", None)
    default_field = ""
    if isinstance(timeline_payload, dict):
        default_field = str(timeline_payload.get("default_field") or "")
    if not default_field:
        default_field = _default_field_slug(fields)
    if not default_field and not fields.empty:
        default_field = str(fields.iloc[0]["field_slug"])
    field_order = [str(slug) for slug in _priority_sorted_fields(fields)["field_slug"]] if not fields.empty else []
    crop_by_field = (
        {str(row["field_slug"]): str(row.get("crop_name", "Unknown")) for _, row in fields.iterrows()}
        if not fields.empty
        else {}
    )
    default_row = (
        fields.loc[fields["field_slug"].astype(str) == default_field]
        if not fields.empty and "field_slug" in fields.columns
        else pd.DataFrame()
    )
    default_crop = str(default_row.iloc[0].get("crop_name", "")) if not default_row.empty else ""
    default_conf = str(default_row.iloc[0].get("observation_confidence", "n/a")) if not default_row.empty else "n/a"
    default_conf_class = str(default_conf).lower() if str(default_conf).lower() in {"high", "medium", "low"} else "na"
    default_action = (
        str(default_row.iloc[0].get("priority_action_short", "") or "Maintain current monitoring")
        if not default_row.empty
        else "Maintain current monitoring"
    )
    default_action_key = (
        str(default_row.iloc[0].get("investigation_priority", "monitor") or "monitor")
        if not default_row.empty
        else "monitor"
    )
    default_evidence = (
        " ".join(
            part
            for part in (
                str(default_row.iloc[0].get("priority_evidence", "") or ""),
                str(default_row.iloc[0].get("recommended_action", "") or ""),
            )
            if part
        )
        if not default_row.empty
        else ""
    )
    field_options = "".join(
        f'<option value="{_esc(slug)}"{" selected" if slug == default_field else ""}>'
        f'{_esc(slug)} · {_esc(crop_by_field.get(slug, "Unknown"))}</option>'
        for slug in field_order
    )

    indicators_html = _html_indicators(data, params)
    rank_html = _html_overview_rank_chart(fields)
    priority_html = _html_priority_table(fields)
    field_metrics_html = _field_metrics_initial_html(fields, default_field)
    hypotheses = getattr(data, "hypotheses", []) or []
    hypothesis_matrix_html = _html_hypothesis_matrix(hypotheses, active_id="H2")
    hypotheses_by_id = {str(item.get("id")): item for item in hypotheses if isinstance(item, dict)}

    timeline_html = ""
    if timeline_payload:
        timeline_html = (
            timeline_panel.TIMELINE_HTML
            + '<script type="application/json" id="timeline-data">'
            + _script_json(timeline_payload)
            + "</script>\n<script>"
            + timeline_panel.TIMELINE_JS
            + "</script>"
        )
    else:
        timeline_html = '<p class="muted">Field-linked timeline unavailable for this run.</p>'
    relationship_html = figure_divs.get("relationship_panel") or (
        '<p class="muted">Relationship explorer unavailable for this run.</p>'
    )
    spatial_html = figure_divs.get("spatial_panel") or (
        '<p class="muted">Spatial explorer unavailable for this run.</p>'
    )

    canopy_table = _html_canopy_table(fields)
    action_table = _html_action_table(fields)
    soil_table = _html_soil_table(fields)
    weather_table = _html_weather_table(data.weather_yearly, params.year)
    weather_profiles_html = _html_weather_profiles(getattr(data, "weather_profiles", {}) or {})
    recommendations_html = _html_recommendation_sections(
        getattr(data, "recommendations", {}) or {}
    )
    methodology_body = _html_methodology_body(
        data, params, generated_at, grower_label, farm_label
    )

    supporting_charts = "".join(
        f'<div><h4>{_esc(title)}</h4>{figure_divs.get(key, "")}</div>'
        for key, title in (
            ("ndvi", "NDVI seasonal curves by field"),
            ("scatter", "Peak NDVI vs Soil Health Score"),
            ("crop_history", "CDL crop history"),
            ("spatial_variability", "Within-field canopy variability"),
            ("spatial_low_area", "Chronic vs stress-induced low-canopy area"),
            ("weather_trends", "Seasonal precipitation & GDD by year"),
            ("precip_cumulative", "Cumulative precipitation vs baseline"),
            ("soil_gap", "Largest soil score limitation by field"),
            ("soil", "Soil Health Score components"),
        )
        if figure_divs.get(key)
    )
    data_body = f"""
<section><h3>Canopy metrics by field</h3>{canopy_table}</section>
<section><h3>Field evidence register</h3>{action_table}</section>
<section><h3>Soil inputs, component scores &amp; largest score limitation</h3>{soil_table}</section>
<section><h3>Weather baseline by year</h3>{weather_table}{weather_profiles_html}</section>
<section><h3>Investigation categories · detailed evidence</h3>{recommendations_html}</section>
<details class="supporting-details"><summary>Supporting analysis charts</summary><div class="supporting-grid">{supporting_charts}</div></details>
"""

    soil_payload = _soil_profiles_payload(fields)
    field_summary = _field_summary_payload(fields)
    state_payload = {
        "default_field": default_field,
        "field_count": field_count,
        "crop_counts": crop_counts,
        "crop_by_field": crop_by_field,
        "field_order": field_order,
        "fields": field_summary,
        "soil_profiles": soil_payload,
        "hypotheses_by_id": hypotheses_by_id,
    }
    meta_bits = [f"{field_count} fields", f"{_fmt_number(total_acres, 0)} acres"]
    if county_label:
        meta_bits.append(county_label)

    body = f"""
<header class="topbar">
  <div class="brand">
    <div class="brand__eyebrow">Row Crop Intelligence</div>
    <h1>{_esc(farm_label)} · {params.year}</h1>
    <p class="topbar__meta">{_esc(' · '.join(meta_bits))}</p>
  </div>
  <div class="topbar__controls">
    <label class="crop-control" for="crop-select">Crop
      <select id="crop-select" data-crop-select aria-label="Filter dashboard by crop">{''.join(crop_options)}</select>
    </label>
    <button type="button" class="btn" data-open-dialog="methodology">Methodology</button>
    <button type="button" class="btn" data-open-dialog="data">Detailed data</button>
  </div>
</header>
<nav class="tabs" role="tablist" aria-label="Dashboard views">
  <button type="button" class="tab is-active" role="tab" id="tab-overview" data-tab="overview" aria-controls="panel-overview" aria-selected="true" tabindex="0">
    <span class="tab__name">Farm overview</span><span class="tab__question">Where should I look?</span>
  </button>
  <button type="button" class="tab" role="tab" id="tab-investigation" data-tab="investigation" aria-controls="panel-investigation" aria-selected="false" tabindex="-1">
    <span class="tab__name">Field investigation</span><span class="tab__question">What’s happening here?</span>
  </button>
  <button type="button" class="tab" role="tab" id="tab-relationship" data-tab="relationship" aria-controls="panel-relationship" aria-selected="false" tabindex="-1">
    <span class="tab__name">Relationship analysis</span><span class="tab__question">What might explain it?</span>
  </button>
</nav>
<main class="page">
  <section class="tab-panel" id="panel-overview" role="tabpanel" aria-labelledby="tab-overview" data-tab-panel="overview">
    {indicators_html}
    <div class="overview-grid">
      <article class="card map-card">
        <header class="map-card__head"><h2>Farm map</h2><p>Colour = investigation priority · click a field to investigate</p></header>
        <div class="map-card__body">{figure_divs.get("map", "")}</div>
      </article>
      <article class="card">{rank_html}</article>
    </div>
    <article class="card priority-card">
      <div class="card-head"><div><h2>Investigation priorities</h2><p>One action per field · click a row to open its investigation</p></div><button type="button" class="btn" data-open-dialog="data">Detailed data</button></div>
      {priority_html}
    </article>
  </section>

  <section class="tab-panel" id="panel-investigation" role="tabpanel" aria-labelledby="tab-investigation" data-tab-panel="investigation" hidden>
    <div class="field-toolbar">
      <label class="field-select-wrap" for="timeline-field-select">Field
        <select id="timeline-field-select" data-timeline-field aria-label="Select field for investigation">{field_options}</select>
      </label>
      <span class="field-toolbar__crop" data-field-crop>{_esc(default_crop)}</span>
      <span class="badge badge--conf-{_esc(default_conf_class)}" data-field-confidence title="">{_esc(default_conf)} confidence</span>
      <span class="field-toolbar__spacer"></span>
      <button type="button" class="btn" data-open-dialog="data">Detailed data</button>
    </div>
    <div class="field-metrics" data-field-metrics>{field_metrics_html}</div>
    <section class="panel-section">
      <article class="card">
        <div class="section-title-row"><h2>Within-field spatial pattern · <span data-field-label>{_esc(default_field)}</span></h2><p>Same extent · hover cells to link maps</p></div>
        {spatial_html}
      </article>
    </section>
    <section class="panel-section">
      <article class="card">
        <div class="section-title-row"><h2>Seasonal timeline</h2><p>NDVI vs crop peers · rainfall · maximum temperature</p></div>
        <div class="h3-evidence" data-h3-evidence hidden></div>
        {timeline_html}
      </article>
    </section>
    <section class="panel-section">
      <article class="card">
        <div class="section-title-row"><h2>Soil characteristics · <span data-field-label>{_esc(default_field)}</span></h2><p>Selected field vs farm median · target band where relevant</p><button type="button" class="btn" data-open-dialog="methodology">Score method</button></div>
        <div class="soil-chart" data-soil-chart></div>
      </article>
    </section>
    <div class="field-action field-action--{_esc(default_action_key)}" data-field-action-bar>
      <span class="field-action__label">Recommended action</span>
      <strong data-field-action>{_esc(default_action)}</strong>
      <details class="why-details"><summary>Why?</summary><p data-field-action-evidence>{_esc(default_evidence)}</p></details>
    </div>
  </section>

  <section class="tab-panel" id="panel-relationship" role="tabpanel" aria-labelledby="tab-relationship" data-tab-panel="relationship" hidden>
    <article class="card relationship-main">
      <div class="card-head"><div><h2>Relationship analysis</h2><p>Explanatory property vs canopy response · sample guardrails applied</p></div></div>
      {relationship_html}
    </article>
    <article class="card hypothesis-card">{hypothesis_matrix_html}</article>
  </section>
</main>
<footer class="footer">
  <div><strong>{_esc(farm_label)} · {params.year}</strong> · Sources: USDA CDL · USDA SSURGO/SDA · NASA POWER · Sentinel-2 (Microsoft Planetary Computer) · FIBOA boundaries · DEM terrain</div>
  <div>Generated {_esc(generated_at)} · Row Crop Intelligence</div>
</footer>
<dialog id="methodology-dialog" class="drawer-dialog" aria-labelledby="methodology-title">
  <div class="dialog__head"><h2 id="methodology-title">Methodology &amp; data notes</h2><button type="button" class="dialog__close" data-close-dialog>Close</button></div>
  <div class="dialog__body dialog-body">{methodology_body}</div>
</dialog>
<dialog id="data-dialog" class="drawer-dialog" aria-labelledby="data-title">
  <div class="dialog__head"><h2 id="data-title">Detailed data</h2><button type="button" class="dialog__close" data-close-dialog>Close</button></div>
  <div class="dialog__body dialog-body">{data_body}</div>
</dialog>
<script type="application/json" id="dashboard-state-data">{_script_json(state_payload)}</script>
<script>{DASHBOARD_JS}</script>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(farm_label)} · {params.year} Row Crop Intelligence Dashboard</title>
<style>{CSS}</style>
<script type="text/javascript">{plotly_js}</script>
</head>
<body>
{body}
</body>
</html>
"""


def _artifact_dir(data: PreparedDashboard, params: DashboardParams) -> Path:
    if params.artifacts_dir is not None:
        return Path(params.artifacts_dir).expanduser().resolve()
    return (
        data.inputs.data_root
        / "dashboards"
        / DASHBOARD_SUBDIR
        / data.inputs.grower_slug
        / str(data.inputs.year)
    )


def _dashboard_path(
    data: PreparedDashboard,
    params: DashboardParams,
    artifacts_dir: Path,
) -> Path:
    if params.output_path is not None:
        return Path(params.output_path).expanduser().resolve()
    return (
        artifacts_dir
        / f"{data.inputs.grower_slug}_{data.inputs.year}_row_crop_intelligence_dashboard.html"
    )


def _write_csv(frame: pd.DataFrame, path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    output = frame.copy()
    for column in output.columns:
        if pd.api.types.is_datetime64_any_dtype(output[column]):
            output[column] = output[column].dt.strftime("%Y-%m-%d")
    output.to_csv(path, index=False)
    return _file_record(path) or {}


def _manifest(
    data: PreparedDashboard,
    params: DashboardParams,
    artifacts_dir: Path,
    dashboard_path: Path,
    output_records: dict[str, dict[str, Any] | None],
) -> dict[str, Any]:
    ndvi_manifest_records: dict[str, dict[str, Any] | None] = {}
    farm_records: list[dict[str, Any]] = []
    for farm in data.inputs.farms:
        farm_records.append(
            {
                "farm_slug": farm.farm_slug,
                "field_slugs": [str(slug) for slug in farm.field_slugs],
                "boundaries": _file_record(farm.boundaries_path),
                "weather": _file_record(farm.weather_path),
                "cdl": _file_record(farm.cdl_path),
                "crop_rotation": _file_record(farm.crop_rotation_path),
                "soil_summary": _file_record(farm.soil_summary_path),
                "soil_fields": _file_record(farm.soil_fields_path),
                "terrain_farm_summary": _file_record(farm.terrain_farm_summary_path),
            }
        )
        for slug in farm.field_slugs:
            path = farm.field_roots[slug] / "satellite" / "sentinel" / "manifest.json"
            ndvi_manifest_records[slug] = _file_record(path)

    fields = data.fields
    top_ndvi = None
    if not fields.empty and fields["peak_ndvi"].notna().any():
        row = fields.sort_values("peak_ndvi", ascending=False).iloc[0]
        top_ndvi = {
            "field_slug": str(row["field_slug"]),
            "peak_ndvi": float(row["peak_ndvi"]),
            "crop_name": str(row["crop_name"]),
        }
    soil_ranked = fields.sort_values("soil_health_score", ascending=False, na_position="last") if not fields.empty else fields
    summary = {
        "fields_analyzed": int(data.coverage.get("field_count", len(fields))),
        "farm_count": len(data.inputs.farms),
        "farm_slugs": list(data.inputs.farm_slugs),
        "total_acres": float(fields["area_acres"].sum()) if "area_acres" in fields else None,
        "avg_peak_ndvi": float(fields["peak_ndvi"].mean()) if "peak_ndvi" in fields and fields["peak_ndvi"].notna().any() else None,
        "top_peak_ndvi_field": top_ndvi,
        "avg_soil_health_score": float(fields["soil_health_score"].mean()) if "soil_health_score" in fields and fields["soil_health_score"].notna().any() else None,
        "top_soil_score_field": (
            {
                "field_slug": str(soil_ranked.iloc[0]["field_slug"]),
                "soil_health_score": float(soil_ranked.iloc[0]["soil_health_score"]),
            }
            if not soil_ranked.empty and pd.notna(soil_ranked.iloc[0].get("soil_health_score"))
            else None
        ),
        "target_weather": data.baseline.get("target", {}),
        "baseline": data.baseline,
        "coverage": data.coverage,
        "weather_profiles": data.weather_profiles,
        "hypotheses": data.hypotheses,
        "recommendation_counts": {
            category: len(items)
            for category, items in (data.recommendations or {}).items()
        },
        "investigation_priority_counts": (
            {
                str(key): int(value)
                for key, value in fields["investigation_priority"].value_counts().items()
            }
            if "investigation_priority" in fields.columns
            else {}
        ),
        "overview_priority_fields": [
            {
                "field_slug": str(row["field_slug"]),
                "crop_name": str(row.get("crop_name", "Unknown")),
                "investigation_priority": str(row.get("investigation_priority", "monitor")),
                "priority_label": str(row.get("investigation_priority_label", "Monitor")),
                "priority_signal": str(row.get("priority_signal", "")),
                "priority_action_short": str(row.get("priority_action_short", "")),
                "priority_evidence": str(row.get("priority_evidence", "")),
            }
            for _, row in (
                fields.loc[fields["overview_priority_flag"].fillna(False).astype(bool)]
                if "overview_priority_flag" in fields.columns
                else fields
            )
            .assign(
                _overview_order=lambda frame: frame["investigation_priority"]
                .astype(str)
                .map(PRIORITY_TABLE_ORDER)
                .fillna(9),
                _overview_dev=lambda frame: pd.to_numeric(
                    frame.get("crop_peak_ndvi_dev", 0), errors="coerce"
                ).fillna(0),
            )
            .sort_values(["_overview_order", "_overview_dev"])
            .iterrows()
        ],
        "materiality_validation": narrative_module.materiality_sensitivity(fields),
        "key_sensitivity_findings": relationships.key_sensitivity_findings(
            data.relationship_matrix
        ),
        "observation_confidence_counts": (
            data.coverage.get("observation_confidence_counts", {})
            if isinstance(data.coverage, dict)
            else {}
        ),
    }
    single_farm = data.inputs.farms[0].farm_slug if len(data.inputs.farms) == 1 else None
    return {
        "dataset_name": "row_crop_intelligence_dashboard",
        "generated_at": datetime.now(UTC).isoformat(),
        "grower_slug": data.inputs.grower_slug,
        "farm_slug": single_farm,
        "farm_slugs": list(data.inputs.farm_slugs),
        "farm_count": len(data.inputs.farms),
        "year": data.inputs.year,
        "baseline": {
            "start_year": data.inputs.baseline_start,
            "end_year": data.inputs.baseline_end,
            "years": list(data.inputs.baseline_years),
            "season_window": {
                "start": f"{data.inputs.year}-04-01",
                "end": f"{data.inputs.year}-10-31",
                "rule": "Fixed Apr 1 - Oct 31 growing season for every year",
            },
            "weather_baseline_summary": data.baseline,
        },
        "field_count": int(len(fields)),
        "field_order": [str(slug) for slug in data.inputs.field_slugs],
        "inputs": {
            "data_root": str(data.inputs.data_root),
            "farms": farm_records,
            "ndvi_manifests": ndvi_manifest_records,
        },
        "methods": {
            "ndvi": {
                "definition": "Scene-level field statistics from Sentinel-2 NDVI rasters listed in each field's satellite/sentinel/manifest.json",
                "scene_metric": "mean of valid masked pixels per scene; peak_ndvi is the maximum usable scene mean in the target year",
                "valid_pixel_filter": f"usable if valid_pct >= {params.ndvi_min_valid_pct:.1f}% and at least one valid pixel; low-valid scenes excluded from metrics and plots",
                "season_mean": "mean of usable scene means with scene month in Apr-Oct (falls back to all usable scenes when none in season)",
                "peak_ndvi_p95": "maximum scene-level 95th percentile NDVI across usable target-year scenes",
            },
            "weather": {
                "season": "Apr 1 - Oct 31 fixed 214-day window",
                "gdd": "clip((T2M_MAX + T2M_MIN)/2 - 10, 0, 20) per day, summed over season",
                "precipitation": "PRECTOTCORR clipped at 0, summed over season",
                "heat_day": "T2M_MAX >= 30 C",
                "extreme_heat_day": "T2M_MAX >= 35 C",
                "heavy_rain_day": "daily precipitation >= 25 mm",
                "baseline": "mean across 2021-2025 grower-field mean values (including target year)",
            },
            "soil_health_score": {
                "range": "0-100",
                "components": soil_metrics.component_specs_for_manifest(),
                "component_weights_sum": round(sum(spec["weight"] for spec in soil_metrics.COMPONENT_SPECS), 6),
                "missing_data_rule": "missing components omitted and remaining weights renormalized; coverage_pct shows available weight",
                "largest_score_limitation": "component with largest weighted gap: weight * (100 - component_score); this is a score-accounting limitation, not a production constraint by itself",
                "potential_production_constraint": "reported only where a low soil component coincides with weak crop-relative canopy, faster post-peak decline or persistent low-canopy area",
            },
            "canopy": {
                "peak_ndvi": "maximum usable 2023 scene mean per field",
                "crop_relative": "field metric minus same-crop median; ranks are within crop",
                "seasonal_ndvi_integral": "trapezoidal integral of linearly interpolated daily NDVI, confined to the observed scene window, no extrapolation",
                "post_peak_decline_per_30d": "NDVI drop from observed peak to last post-peak usable scene divided by post-peak days and scaled to 30 days; suppressed when no post-peak scene or Low confidence",
                "canopy_persistence_days": "days after peak until interpolated NDVI falls below 80% of peak, censored at last scene if not crossed; suppressed when no post-peak scene",
                "observation_confidence": "High/Medium/Low from usable scene count, valid-pixel coverage, seasonal span and peak timing",
            },
            "spatial_persistence": {
                "grid_rule": "usable target-year scenes must share the same raster shape, CRS and geotransform",
                "per_scene": "within-field median, P10, P90, IQR and percent area below 80% of the crop peak benchmark",
                "persistent_low": "cell below benchmark in >=60% of canopy-developed observations (>=3 developed scenes)",
                "stress_induced_low": "cell low after peak but not before peak",
                "caveat": "high-resolution soil/terrain rasters are not yet aligned pixel-by-pixel to NDVI grids; soil context is field-level",
            },
            "relationships": {
                "guardrails": "correlations require >=6 complete pairs; 4-5 pairs are descriptive scatter/medians only; <4 pairs are descriptive summaries; Corn (n=3) receives descriptive comparisons only with no crop-specific correlation or trend line",
                "tests": "Pearson r and Spearman rho with leave-one-out ranges (at n>=7) and low-confidence exclusion checks",
                "hypotheses": "H1 AWC maintained canopy vigour longer; H2 higher Soil Health Score produced stronger crop-relative canopy; H3 heat/rainfall deficits accelerated post-peak decline in scene intervals; H4 better-performing fields had less within-field variability",
                "verdicts": "Supported / Partially supported / Unsupported / Insufficient evidence",
                "ranking": "explanatory variables are not ranked by correlation strength",
            },
            "materiality_priorities": {
                "verify": "low observation confidence or <5 usable scenes",
                "priority": "persistent low-canopy area >=15% or crop-relative peak <=-0.05, or three moderate signals",
                "concern": "at least one moderate signal: crop-relative peak <=-0.025, within-field IQR >= same-crop median + 0.05, post-peak decline >= same-crop median + 0.02 NDVI/30 d, or persistent low area >= max(8%, Q75)",
                "positive": "crop-relative peak >=+0.025 with adequate observation confidence",
                "near_median": "near-median peak differences never trigger a production concern by themselves; low-confidence fields are always routed to verification first",
                "thresholds": {
                    "peak_strong_ndvi": -0.05,
                    "peak_moderate_ndvi": -0.025,
                    "peak_positive_ndvi": 0.025,
                    "iqr_excess_over_crop_median": 0.05,
                    "decline_excess_over_crop_median_per_30d": 0.02,
                    "persistent_low_strong_pct": 15.0,
                    "persistent_low_moderate_min_pct": 8.0,
                },
            },
            "weather_events": {
                "event_window": "pre/post-peak precipitation, dry spells and heat exposure around each field's observed peak",
                "interval_test": "consecutive usable scene intervals evaluate NDVI change per 30 days against dry-stress or heat-exposure flags over the weather-observed days in that interval",
                "cross_field_weather": "suppressed because only a small number of distinct seasonal weather profiles exist across fields",
            },
            "crop": {
                "source": "USDA CDL full composition; dominant crop by pixel_count per field-year; purity recomputed as 100 * dominant_pixel_count / total_pixel_count",
                "rotation": "heuristic outlook from runtime crop_rotation table when available",
            },
        },
        "outputs": {
            "dashboard_html": _file_record(dashboard_path),
            **output_records,
        },
        "summaries": summary,
        "warnings": data.warnings,
        "limitations": [
            "Sentinel NDVI is a sparse scene series, not a daily measurement; some fields have noticeably fewer 2023 scenes than others.",
            "Weather is from NASA POWER grid cells near field centroids, not on-farm sensors, and does not capture tile drainage or field microclimate.",
            "GDD is air-temperature based and not crop-specific.",
            "CDL confirms an annual crop label, not management, variety, or yield; field-level CDL tables in this runtime stop at 2023.",
            "The Soil Health Score is a heuristic comparative index; field-specific lab testing and conservation planning should guide final decisions.",
            "Terrain derivatives are screening proxies; the runtime's DEM conditioning backend status is recorded in terrain summaries.",
            "Exploratory correlations and hypothesis verdicts are screening associations, not causal inference or yield prediction; explanatory variables are not ranked by correlation strength.",
            "Spatial persistence requires aligned multi-scene rasters and at least three canopy-developed observations; fields lacking alignment are marked unavailable.",
            "Corn (n=3) is descriptive only and never receives crop-specific correlations or trend lines; 4-5 pairs are descriptive scatter/medians only.",
        ],
        "command": sys.argv,
    }


def write_outputs(data: PreparedDashboard, params: DashboardParams) -> dict[str, Any]:
    """Render HTML, write support CSVs and manifest, and return the manifest."""
    artifacts_dir = _artifact_dir(data, params)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    dashboard_path = _dashboard_path(data, params, artifacts_dir)

    # Figures are built lazily so dry-run and prepare-time loaders stay light.
    import plotly.offline as plotly_offline

    relationship_fig = plotting.relationship_scatter_figure(
        data.fields,
        x_key=getattr(data.relationship_matrix, "get", lambda *_: None)("default_x") or "soil_health_score",
        y_key=getattr(data.relationship_matrix, "get", lambda *_: None)("default_y") or "crop_peak_ndvi_dev",
        matrix=data.relationship_matrix,
    )
    figure_divs = {
        "map": map_panel.build_map_panel(
            data.fields,
            data.boundaries,
            params.year,
        ),
        "ndvi": plotting.figure_to_div(
            plotting.ndvi_curves_figure(data.ndvi_scenes, data.fields, params.year),
            "ndvi-curves",
        ),
        "ranking": plotting.figure_to_div(
            plotting.field_ranking_figure(data.fields),
            "field-ranking",
        ),
        "scatter": plotting.figure_to_div(
            plotting.ndvi_soil_scatter_figure(data.fields),
            "ndvi-soil-scatter",
        ),
        "crop_history": plotting.figure_to_div(
            plotting.crop_history_figure(
                data.cdl_history,
                list(data.inputs.field_slugs),
                params.year,
            ),
            "crop-history",
        ),
        "weather_trends": plotting.figure_to_div(
            plotting.weather_trends_figure(data.weather_yearly, data.baseline, params.year),
            "weather-trends",
        ),
        "precip_cumulative": plotting.figure_to_div(
            plotting.precip_cumulative_figure(data.precip_cumulative, params.year),
            "precip-cumulative",
        ),
        "soil": plotting.figure_to_div(
            plotting.soil_health_figure(data.fields),
            "soil-health-chart",
        ),
        "soil_gap": plotting.figure_to_div(
            plotting.soil_gap_figure(data.fields),
            "soil-gap",
        ),
        "spatial_variability": plotting.figure_to_div(
            plotting.spatial_variability_figure(data.fields),
            "spatial-variability",
        ),
        "spatial_low_area": plotting.figure_to_div(
            plotting.spatial_low_area_figure(data.fields),
            "spatial-low-area",
        ),
        "relationship": plotting.figure_to_div(relationship_fig, "relationship-figure"),
    }
    figure_divs["relationship_panel"] = relationship_panel.build_relationship_panel(
        data.fields,
        data.relationship_matrix,
        figure_divs["relationship"],
    )
    default_field = None
    if isinstance(data.timeline_payload, dict):
        default_field = data.timeline_payload.get("default_field")
    figure_divs["spatial_panel"] = spatial_panel.build_spatial_panel(
        data.fields,
        data.spatial_surfaces,
        default_field=str(default_field) if default_field else None,
    )
    plotly_js = plotly_offline.get_plotlyjs()
    html_text = build_html(data, figure_divs, plotly_js)
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(html_text, encoding="utf-8")

    outputs: dict[str, dict[str, Any] | None] = {}
    field_metric_columns = [
        "field_slug",
        "farm_slug",
        "field_id",
        "boundary_id",
        "county",
        "state",
        "area_acres",
        "area_ha_est",
        "crop_name",
        "crop_code",
        "crop_purity_pct",
        "peak_ndvi",
        "peak_ndvi_date",
        "peak_ndvi_p95",
        "season_mean_ndvi",
        "seasonal_ndvi_integral",
        "post_peak_ndvi_decline",
        "post_peak_decline_per_30d",
        "post_peak_scene_count",
        "post_peak_days",
        "canopy_persistence_days",
        "canopy_persistence_censored",
        "crop_field_count",
        "crop_peak_median",
        "crop_peak_ndvi_dev",
        "crop_season_mean_median",
        "crop_season_mean_ndvi_dev",
        "crop_peak_rank",
        "crop_performance_label",
        "within_field_iqr_ndvi",
        "pct_below_crop_benchmark",
        "persistent_low_pct",
        "stress_induced_low_pct",
        "pre_peak_low_pct",
        "post_peak_low_pct",
        "spatial_available",
        "spatial_developed_scene_count",
        "spatial_persistence_confidence",
        "spatial_confidence_reason",
        "ndvi_scene_count",
        "ndvi_usable_scene_count",
        "ndvi_low_valid_excluded",
        "ndvi_first_scene_date",
        "ndvi_last_scene_date",
        "ndvi_coverage_months",
        "observation_confidence",
        "observation_confidence_score",
        "observation_confidence_reason",
        "post_peak_metric_status",
        "canopy_metric_flags",
        "season_precip_mm",
        "season_gdd",
        "season_mean_t2m",
        "season_heat_days",
        "season_extreme_heat_days",
        "season_heavy_rain_days",
        "weather_data_coverage_pct",
        "avg_om_pct",
        "avg_ph",
        "total_aws_inches",
        "avg_cec",
        "avg_clay_pct",
        "avg_sand_pct",
        "dominant_soil",
        "drainage_class",
        "erosion_risk",
        "slope_percent_p50",
        "slope_percent_p95",
        "elevation_range_m",
        "conditioning_status",
        "soil_health_score",
        "soil_health_coverage_pct",
        "limiting_component",
        "limiting_component_score",
        "largest_score_limitation",
        "largest_score_gap_points",
        "second_score_limitation",
        "second_score_gap_points",
        "total_weighted_gap_points",
        "ndvi_rank",
        "soil_rank",
        "vs_farm_peak_ndvi",
        "vs_farm_soil_score",
        "next_crop",
        "following_crop",
        "rotation_confidence",
        "rotation_outlook",
        "crop_iqr_median",
        "crop_decline_median_per_30d",
        "materiality_persistent_threshold_pct",
        "priority_strong_count",
        "priority_moderate_count",
        "materiality_peak_flag",
        "materiality_iqr_flag",
        "materiality_decline_flag",
        "materiality_persistent_flag",
        "investigation_priority",
        "investigation_priority_label",
        "priority_signal",
        "priority_evidence",
        "priority_action_short",
        "overview_priority_flag",
        "production_investigation_flag",
        "data_verification_flag",
        "potential_production_constraints",
        "potential_constraint_evidence",
        "action_priority",
        "priority_action",
        "recommended_action",
        "action_rationale",
    ]
    field_metrics = _select_columns(data.fields, field_metric_columns)
    outputs["field_metrics_csv"] = _write_csv(
        field_metrics, artifacts_dir / f"field_metrics_{params.year}.csv"
    )

    soil_columns = ["field_slug"]
    for spec in soil_metrics.COMPONENT_SPECS:
        soil_columns.extend(
            [spec["raw_column"], spec["score_column"], f"{spec['key']}_points"]
        )
    soil_columns.extend(
        [
            "soil_health_score",
            "soil_health_coverage_pct",
            "limiting_component",
            "limiting_component_score",
            "dominant_soil",
        ]
    )
    outputs["soil_health_components_csv"] = _write_csv(
        _select_columns(data.fields, soil_columns),
        artifacts_dir / "soil_health_components.csv",
    )

    outputs["weather_seasonal_csv"] = _write_csv(
        data.weather_field_yearly,
        artifacts_dir / f"weather_field_yearly_{params.baseline_start}_{params.baseline_end}.csv",
    )
    outputs["weather_farm_yearly_csv"] = _write_csv(
        data.weather_yearly,
        artifacts_dir / f"weather_farm_yearly_{params.baseline_start}_{params.baseline_end}.csv",
    )
    outputs["precip_cumulative_csv"] = _write_csv(
        data.precip_cumulative,
        artifacts_dir / f"precip_cumulative_{params.year}_vs_baseline.csv",
    )
    outputs["ndvi_scenes_csv"] = _write_csv(
        data.ndvi_scenes,
        artifacts_dir / f"ndvi_scenes_{params.baseline_start}_{params.baseline_end}.csv",
    )
    outputs["crop_history_csv"] = _write_csv(
        data.cdl_history,
        artifacts_dir / f"crop_history_2019_{params.year}.csv",
    )
    outputs["spatial_scenes_csv"] = _write_csv(
        data.spatial_scenes,
        artifacts_dir / f"spatial_scene_metrics_{params.year}.csv",
    )
    outputs["weather_events_csv"] = _write_csv(
        data.weather_events,
        artifacts_dir / f"weather_event_metrics_{params.year}.csv",
    )
    outputs["weather_intervals_csv"] = _write_csv(
        data.weather_intervals,
        artifacts_dir / f"weather_scene_intervals_{params.year}.csv",
    )
    outputs["relationship_sensitivity_csv"] = _write_csv(
        pd.DataFrame(relationships.relationship_rows(data.relationship_matrix)),
        artifacts_dir / f"relationship_sensitivity_{params.year}.csv",
    )
    hypotheses_frame = pd.DataFrame(
        [
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "verdict": item.get("verdict"),
                "confidence": item.get("confidence"),
                "summary": item.get("summary"),
                "sample_note": item.get("sample_note"),
                "support_count": item.get("support_count"),
                "oppose_count": item.get("oppose_count"),
                "evidence": " | ".join(item.get("evidence", [])),
                "caveats": " | ".join(item.get("caveats", [])),
            }
            for item in data.hypotheses
        ]
    )
    outputs["hypotheses_csv"] = _write_csv(
        hypotheses_frame,
        artifacts_dir / f"hypotheses_{params.year}.csv",
    )

    manifest = _manifest(data, params, artifacts_dir, dashboard_path, outputs)
    manifest_path = artifacts_dir / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(_json_safe(manifest), indent=2) + "\n", encoding="utf-8"
    )
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def describe(params: DashboardParams) -> str:
    """Return a short plan description without writing outputs."""
    data = prepare(params)
    fields = data.fields
    top = fields.sort_values("peak_ndvi", ascending=False).head(1)
    farm_list = ", ".join(data.inputs.farm_slugs)
    lines = [
        "Row Crop Intelligence dashboard plan",
        f"  grower/year: {params.grower_slug} / {params.year}",
        f"  farms: {len(data.inputs.farms)} ({farm_list})",
        f"  climate baseline: {params.baseline_start}-{params.baseline_end} (fixed Apr 1-Oct 31 season)",
        f"  fields: {len(fields)} · acres: {_fmt_number(fields['area_acres'].sum(), 0)}",
        f"  coverage: {data.coverage.get('fields_with_full_layers')}/{data.coverage.get('field_count')} fields with full layers; "
        f"NDVI {data.coverage.get('ndvi_usable_scenes_2023')} usable 2023 scenes",
        f"  avg peak NDVI: {_fmt_number(fields['peak_ndvi'].mean(), 3)}"
        + (f" (top: {top.iloc[0]['field_slug']} {_fmt_number(top.iloc[0]['peak_ndvi'], 3)})" if not top.empty else ""),
        f"  avg Soil Health Score: {_fmt_number(fields['soil_health_score'].mean(), 1)} / 100",
        f"  target weather: precip {_fmt_number(data.baseline.get('target', {}).get('precip_mm'), 0)} mm, "
        f"GDD {_fmt_number(data.baseline.get('target', {}).get('gdd'), 0)}",
        f"  warnings: {len(data.warnings)}",
    ]
    for warning in data.warnings:
        lines.append(f"    - {warning}")
    if params.output_path is not None:
        lines.append(f"  output: {Path(params.output_path).expanduser().resolve()}")
    else:
        artifacts_dir = _artifact_dir(data, params)
        lines.append(
            "  output: "
            + str(artifacts_dir / f"{params.grower_slug}_{params.year}_row_crop_intelligence_dashboard.html")
        )
    return "\n".join(lines)


def run_dashboard(params: DashboardParams) -> dict[str, Any]:
    """Prepare inputs and write a complete dashboard run."""
    data = prepare(params)
    if params.dry_run:
        return {"dry_run": True, "data": data}
    return write_outputs(data, params)
