"""Orchestrate the grower-level Row Crop Intelligence Plotly dashboard."""

from __future__ import annotations

import hashlib
import html
import json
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
            "Canopy performance below crop-relative expectation with adequate observation confidence: "
            "scout stand, canopy uniformity and stress timing."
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
    priority_order = {"High": 0, "Medium": 1, "Maintain": 2}
    ordered = fields.copy()
    ordered["_priority_order"] = ordered["action_priority"].map(priority_order).fillna(3)
    ordered = ordered.sort_values(["_priority_order", "field_slug"])
    rows: list[str] = []
    for _, row in ordered.iterrows():
        crop = str(row.get("crop_name", "Unknown"))
        priority = str(row.get("action_priority", "Maintain"))
        slug = str(row["field_slug"])
        priority_html = _esc(priority)
        action_html = _esc(row.get("priority_action", ""))
        recommended_html = _esc(row.get("recommended_action", ""))
        rationale_html = _esc(row.get("action_rationale", ""))
        rows.append(
            f'<tr data-crop-row="{_esc(crop)}" data-field-row="{_esc(slug)}">'
            f'<td><strong>{_esc(slug)}</strong></td>'
            f"<td>{_esc(crop)}</td>"
            f'<td><span class="badge badge--{_esc(priority.lower())}">{priority_html}</span></td>'
            f"<td>{action_html}</td>"
            f'<td class="action-cell">{recommended_html}</td>'
            f'<td class="action-cell">{rationale_html}</td>'
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table">'
        "<thead><tr><th>Field</th><th>Crop</th><th>Priority</th><th>Priority action</th>"
        "<th>Recommended investigation</th><th>Why this field was flagged</th></tr></thead>"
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


CSS = """
:root {
  --bg: #f4f7f1;
  --surface: #ffffff;
  --surface-soft: #f8faf6;
  --ink: #1f2a24;
  --muted: #5d6b61;
  --line: #dfe7da;
  --green-900: #173d2b;
  --green-700: #245c3f;
  --green-500: #3d7a54;
  --green-100: #e8f1e5;
  --amber: #b67622;
  --amber-100: #fbf1df;
  --blue: #2f6f8f;
  --blue-100: #e9f2f7;
  --radius: 16px;
  --shadow: 0 10px 30px rgba(23, 61, 43, 0.07);
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  background:
    radial-gradient(circle at 12% 0%, rgba(61, 122, 84, 0.08), transparent 32rem),
    var(--bg);
  color: var(--ink);
  font-family: Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  font-size: 15px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--green-700); }
.page { max-width: 1360px; margin: 0 auto; padding: 28px 28px 56px; }
.hero {
  position: relative;
  overflow: hidden;
  border-radius: 22px;
  padding: 42px 44px 34px;
  color: #fff;
  background:
    radial-gradient(circle at 88% 8%, rgba(255, 255, 255, 0.16), transparent 20rem),
    radial-gradient(circle at 4% 100%, rgba(208, 232, 197, 0.14), transparent 24rem),
    linear-gradient(135deg, #153b2a 0%, #235b3f 56%, #43815b 100%);
  box-shadow: 0 18px 44px rgba(21, 59, 42, 0.18);
}
.hero__eyebrow { font-size: 11px; letter-spacing: 0.16em; text-transform: uppercase; opacity: 0.84; font-weight: 700; }
.hero h1 { margin: 10px 0 8px; font-size: clamp(28px, 4vw, 46px); line-height: 1.08; letter-spacing: -0.025em; font-weight: 800; }
.hero__sub { margin: 0; max-width: 880px; font-size: 16px; color: rgba(255, 255, 255, 0.88); }
.hero__chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 22px; }
.chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 11px; border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.18);
  font-size: 11.5px; color: #fff;
}
.chip strong { font-weight: 700; }
.kpi-grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.kpi {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 17px 17px 15px;
  box-shadow: var(--shadow);
  border-top: 4px solid var(--green-500);
}
.kpi--amber { border-top-color: #d39a3f; }
.kpi--blue { border-top-color: #5a99b5; }
.kpi--purple { border-top-color: #8b7bb0; }
.kpi__label { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.09em; color: var(--muted); font-weight: 700; }
.kpi__value { font-size: clamp(21px, 2vw, 29px); font-weight: 800; letter-spacing: -0.02em; margin: 5px 0 3px; color: var(--green-900); font-variant-numeric: tabular-nums; }
.kpi__sub { font-size: 11.5px; color: var(--muted); line-height: 1.35; }
.story-strip { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.story-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 4px solid var(--green-500);
  border-radius: var(--radius);
  padding: 16px 18px;
  box-shadow: 0 6px 20px rgba(23, 61, 43, 0.05);
}
.story-card--amber { border-left-color: #d39a3f; }
.story-card--blue { border-left-color: #5a99b5; }
.story-card__eyebrow { font-size: 10px; text-transform: uppercase; letter-spacing: 0.1em; color: var(--muted); font-weight: 800; }
.story-card h3 { margin: 5px 0 5px; font-size: 16px; line-height: 1.25; color: var(--green-900); }
.story-card p { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
section.dash-section { margin-top: 34px; }
.section-head { display: flex; align-items: baseline; justify-content: space-between; gap: 16px; margin-bottom: 12px; flex-wrap: wrap; }
.section-head__eyebrow { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.14em; color: var(--green-700); font-weight: 800; }
.section-head h2 { margin: 4px 0 0; font-size: clamp(20px, 2.2vw, 27px); letter-spacing: -0.02em; color: var(--green-900); }
.section-head p { margin: 0; color: var(--muted); font-size: 13px; max-width: 640px; }
.grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 14px; }
.span-12 { grid-column: span 12; }
.span-8 { grid-column: span 8; }
.span-7 { grid-column: span 7; }
.span-6 { grid-column: span 6; }
.span-5 { grid-column: span 5; }
.span-4 { grid-column: span 4; }
.chart-card, .panel-card, .narrative-card, .table-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  min-width: 0;
}
.chart-card { padding: 16px 16px 10px; }
.chart-card__head { padding: 0 4px 6px; }
.chart-card__head h3, .panel-card h3, .narrative-card h3, .table-card h3 { margin: 0 0 3px; font-size: 15px; color: var(--green-900); letter-spacing: -0.01em; }
.chart-card__sub { margin: 0; font-size: 11.5px; color: var(--muted); }
.chart-card__body { min-width: 0; }
.table-card { padding: 16px 16px 12px; }
.table-card__head { margin-bottom: 10px; }
.table-card__head p { margin: 0; font-size: 11.5px; color: var(--muted); }
.formula-panel { padding: 18px 20px; }
.formula-panel h3 { font-size: 16px; margin-bottom: 5px; }
.formula-panel p { margin: 0 0 12px; font-size: 12.5px; }
.formula-list { display: grid; grid-template-columns: 1fr; gap: 7px; }
.formula-item { padding: 8px 10px; border-radius: 10px; background: var(--surface-soft); border: 1px solid #e8eee4; }
.formula-item__top { display: flex; align-items: center; gap: 7px; font-size: 12px; }
.formula-item__top .weight { margin-left: auto; font-weight: 700; color: var(--green-700); font-variant-numeric: tabular-nums; }
.formula-item__rule { margin-top: 2px; font-size: 10.5px; color: var(--muted); font-family: var(--mono); line-height: 1.4; }
.swatch { width: 10px; height: 10px; border-radius: 3px; display: inline-block; flex: 0 0 auto; }
.narrative-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 14px; }
.narrative-card { padding: 18px 20px; }
.narrative-card:first-child { grid-column: span 2; }
.narrative-card h3 { font-size: 16px; margin-bottom: 8px; }
.narrative-card p { margin: 0 0 9px; font-size: 13px; color: var(--ink); }
.narrative-card ul { margin: 0; padding-left: 18px; display: grid; gap: 5px; }
.narrative-card li { font-size: 12.5px; color: var(--muted); line-height: 1.45; }
.table-wrap { width: 100%; overflow-x: auto; border: 1px solid var(--line); border-radius: 12px; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.data-table th { position: sticky; top: 0; background: #eef4eb; color: #314438; text-align: left; font-size: 10px; letter-spacing: 0.05em; text-transform: uppercase; padding: 9px 10px; border-bottom: 1px solid var(--line); vertical-align: bottom; }
.data-table th span { font-weight: 500; letter-spacing: 0; text-transform: none; color: var(--muted); font-size: 9.5px; }
.data-table td { padding: 8px 10px; border-bottom: 1px solid #edf2ea; vertical-align: middle; }
.data-table tbody tr:last-child td { border-bottom: 0; }
.data-table tbody tr:hover td { background: #f7faf5; }
.data-table tr.is-target td { background: #edf6ee; font-weight: 600; }
.data-table .num { text-align: right; }
.data-table .muted, .muted { color: var(--muted); }
.data-table th:first-child, .data-table td:first-child { padding-left: 12px; }
.sticky-col { position: sticky; left: 0; background: var(--surface); z-index: 1; }
.data-table th:first-child { z-index: 2; }
.action-cell { white-space: normal; min-width: 210px; max-width: 320px; color: var(--muted); }
.cell-raw { color: var(--ink); font-weight: 600; }
.cell-score { margin-left: 5px; padding: 1px 5px; border-radius: 6px; background: var(--green-100); color: var(--green-700); font-size: 10.5px; font-weight: 700; }
.badge { display: inline-block; padding: 3px 7px; border-radius: 999px; font-size: 10px; font-weight: 800; letter-spacing: 0.03em; }
.badge--high { background: #fbe8df; color: #9c3f1d; }
.badge--medium { background: #fbf1df; color: #8a5a15; }
.badge--maintain { background: #e6f1e8; color: #25613e; }
.footnote { margin: 10px 2px 2px; font-size: 10.5px; color: var(--muted); line-height: 1.45; }
.map-hint { margin: 0 4px 8px; font-size: 11.5px; color: var(--muted); }
.footer { margin-top: 34px; padding: 18px 4px 0; border-top: 1px solid var(--line); color: var(--muted); font-size: 11.5px; display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
@media (max-width: 1120px) {
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .span-8, .span-7, .span-6, .span-5, .span-4 { grid-column: span 12; }
  .story-strip { grid-template-columns: 1fr; }
}
@media (max-width: 760px) {
  .page { padding: 16px 14px 40px; }
  .hero { padding: 28px 22px 24px; border-radius: 18px; }
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .narrative-grid { grid-template-columns: 1fr; }
  .narrative-card:first-child { grid-column: span 1; }
}
"""

CSS = CSS + "\n" + map_panel.MAP_CSS
CSS = CSS + """
.lens-bar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 12px 18px;
  margin-top: 18px; padding: 14px 18px;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  box-shadow: var(--shadow);
}
.lens-bar__label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; font-weight: 800; color: var(--green-700); }
.lens-control { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); }
.lens-control select {
  appearance: auto; padding: 7px 11px; border-radius: 9px; border: 1px solid #cfdcd2;
  background: var(--surface-soft); color: var(--ink); font: inherit; font-weight: 700;
}
.lens-bar__hint { flex: 1 1 280px; font-size: 11.5px; color: var(--muted); }
.lens-bar__state { font-size: 11.5px; color: var(--green-700); font-weight: 700; }
.exec-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.exec-card {
  background: var(--surface); border: 1px solid var(--line); border-top: 4px solid var(--green-500);
  border-radius: var(--radius); padding: 17px 19px; box-shadow: var(--shadow);
}
.exec-card--what_happened { border-top-color: #5a99b5; }
.exec-card--what_might_explain { border-top-color: #d39a3f; }
.exec-card--how_confident { border-top-color: #8b7bb0; }
.exec-card--what_next { border-top-color: #b4533c; }
.exec-card__eyebrow { font-size: 10px; text-transform: uppercase; letter-spacing: 0.1em; color: var(--muted); font-weight: 800; }
.exec-card h3 { margin: 5px 0 6px; font-size: 17px; color: var(--green-900); }
.exec-card p { margin: 0; font-size: 12.8px; color: var(--ink); line-height: 1.55; }
.hypothesis-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 16px; }
.hypothesis-card {
  background: var(--surface); border: 1px solid var(--line); border-left: 4px solid #9aa8a0;
  border-radius: var(--radius); padding: 17px 19px; box-shadow: 0 6px 20px rgba(23, 61, 43, 0.05);
  display: flex; flex-direction: column; gap: 7px;
}
.hypothesis-card--supported { border-left-color: #2f7d52; }
.hypothesis-card--partial { border-left-color: #c47c2b; }
.hypothesis-card--unsupported { border-left-color: #a24f3f; }
.hypothesis-card--insufficient { border-left-color: #7b8794; }
.hypothesis-card__top { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.hypothesis-id { font-size: 11px; font-weight: 800; letter-spacing: 0.08em; color: var(--muted); }
.verdict { display: inline-block; padding: 4px 9px; border-radius: 999px; font-size: 10.5px; font-weight: 800; white-space: nowrap; }
.verdict--supported { background: #dff0e4; color: #1e5e3a; }
.verdict--partial { background: #fbf1df; color: #8a5a15; }
.verdict--unsupported { background: #fbe5df; color: #8f3524; }
.verdict--insufficient { background: #e9edf1; color: #46525e; }
.hypothesis-card h3 { margin: 0; font-size: 15.5px; color: var(--green-900); line-height: 1.3; }
.hypothesis-q { margin: 0; font-size: 12px; color: var(--muted); font-style: italic; }
.hypothesis-summary { margin: 0; font-size: 12.5px; color: var(--ink); }
.hypothesis-meta { font-size: 11.5px; color: var(--muted); }
.sample-note { margin: 0; font-size: 11px; color: var(--muted); line-height: 1.45; }
.hypothesis-details { margin-top: 2px; font-size: 11.5px; color: var(--muted); }
.hypothesis-details summary { cursor: pointer; font-weight: 700; color: var(--green-700); }
.hypothesis-evidence, .hypothesis-caveats { margin-top: 8px; }
.hypothesis-details ul { margin: 4px 0 0; padding-left: 18px; display: grid; gap: 4px; }
.hypothesis-details li { font-size: 11.5px; line-height: 1.45; }
.interpretation-card {
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 16px 18px; font-size: 12.5px; color: var(--muted); display: flex; flex-direction: column; gap: 8px;
}
.interpretation-card h3 { margin: 0; font-size: 14px; color: var(--green-900); }
.interpretation-card p { margin: 0; line-height: 1.55; }
.interpretation-card ul { margin: 0; padding-left: 18px; display: grid; gap: 5px; line-height: 1.45; }
.section-subhead { margin: 22px 0 10px; font-size: 15px; color: var(--green-900); letter-spacing: -0.01em; }
.section-subhead:first-child { margin-top: 0; }
.badge--conf-high { background: #dff0e4; color: #1e5e3a; }
.badge--conf-medium { background: #fbf1df; color: #8a5a15; }
.badge--conf-low { background: #fbe5df; color: #8f3524; }
.badge--conf-na { background: #e9edf1; color: #46525e; }
.badge--rec-high { background: #fbe5df; color: #8f3524; }
.badge--rec-medium { background: #fbf1df; color: #8a5a15; }
.badge--rec-review { background: #e8f1e5; color: #245c3f; }
.flag { display: inline-block; padding: 3px 7px; border-radius: 7px; font-size: 10.5px; font-weight: 700; line-height: 1.35; }
.flag--warning { background: #fbf1df; color: #8a5a15; }
.flag--ok { background: #e8f1e5; color: #245c3f; }
.timeline-shell, .relationship-shell, .spatial-shell { font-size: 12px; }
.timeline-controls, .relationship-controls {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px; margin-bottom: 8px;
}
.field-select-label, .control-label { font-size: 11.5px; color: var(--muted); display: flex; align-items: center; gap: 7px; font-weight: 700; }
.timeline-controls select, .relationship-controls select {
  padding: 6px 9px; border-radius: 8px; border: 1px solid #cfdcd2; background: var(--surface-soft);
  color: var(--ink); font: inherit; font-size: 12px; max-width: 280px;
}
.timeline-toggle { font-size: 12px; color: var(--muted); display: inline-flex; align-items: center; gap: 6px; }
.rc-timeline-plot { width: 100%; min-height: 760px; }
.relationship-grid { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(260px, 1fr); gap: 14px; align-items: start; }
.rc-relationship-plot { min-width: 0; }
.relationship-summary {
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: 12px; padding: 14px 15px;
  display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: var(--muted);
}
.relationship-summary p { margin: 0; line-height: 1.5; }
.rel-stat-line { color: var(--ink); font-size: 12.5px; }
.rel-rule { font-size: 11.5px; }
.rel-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 3px 0; }
.rel-metrics > div { background: #fff; border: 1px solid var(--line); border-radius: 9px; padding: 7px 8px; display: flex; flex-direction: column; gap: 2px; }
.rel-metrics span { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 700; }
.rel-metrics strong { font-size: 15px; color: var(--green-900); font-variant-numeric: tabular-nums; }
.rel-note { font-size: 11.5px; }
.spatial-layout { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(0, 1.1fr); gap: 16px; align-items: start; }
.spatial-surface-card { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 12px; padding: 12px; }
.spatial-surface-head { display: flex; flex-direction: column; gap: 2px; margin-bottom: 8px; font-size: 12px; }
.spatial-surface { width: 100%; background: #eef3eb; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; aspect-ratio: 277 / 203; }
.spatial-surface svg { display: block; width: 100%; height: 100%; }
.spatial-surface .chronic-cell { stroke: #b4533c; stroke-width: 0.7; }
.spatial-empty { padding: 34px 16px; text-align: center; color: var(--muted); font-size: 12px; }
.spatial-legend { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; font-size: 10.5px; color: var(--muted); }
.spatial-legend__ramp { width: 70px; height: 10px; border-radius: 3px; background: linear-gradient(to right, #e9f3e6, #266339); display: inline-block; }
.spatial-legend__chronic { width: 12px; height: 12px; border: 2px solid #b4533c; border-radius: 3px; display: inline-block; background: #dfe8dc; }
.spatial-meta-grid {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px;
}
.spatial-meta-grid > div { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 9px; padding: 8px 10px; display: flex; flex-direction: column; gap: 2px; }
.spatial-meta-grid span { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 700; }
.spatial-meta-grid strong { font-size: 12px; color: var(--green-900); font-weight: 700; }
.weather-profiles { margin-top: 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 7px; font-size: 12px; }
.profile-chip { display: inline-block; padding: 5px 9px; border-radius: 999px; background: var(--blue-100); color: #24506a; font-size: 11px; }
.rec-categories { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.rec-category { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); padding: 16px 17px; min-width: 0; }
.rec-category__head h3 { margin: 0 0 4px; font-size: 15.5px; color: var(--green-900); display: flex; align-items: center; gap: 8px; }
.rec-category__head p { margin: 0 0 11px; font-size: 11.5px; color: var(--muted); line-height: 1.45; }
.rec-count { display: inline-flex; align-items: center; justify-content: center; min-width: 22px; height: 22px; padding: 0 7px; border-radius: 999px; background: var(--green-100); color: var(--green-700); font-size: 11px; font-weight: 800; }
.rec-list { display: grid; gap: 9px; }
.rec-card { border: 1px solid var(--line); border-radius: 11px; padding: 11px 12px; background: var(--surface-soft); font-size: 11.5px; color: var(--muted); }
.rec-card__head { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 12.5px; color: var(--ink); margin-bottom: 5px; }
.rec-card__head .badge { margin-left: auto; }
.rec-trigger { margin: 0 0 7px; color: var(--ink); line-height: 1.45; }
.rec-grid { display: grid; grid-template-columns: 1fr; gap: 6px; }
.rec-grid > div { display: flex; flex-direction: column; gap: 1px; }
.rec-grid span { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.07em; font-weight: 800; color: var(--green-700); }
.rec-grid p { margin: 0; line-height: 1.5; }
.rec-empty { margin: 0; font-size: 11.5px; }
.methodology-details { margin-top: 18px; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); padding: 15px 18px; }
.methodology-details summary { cursor: pointer; font-weight: 800; font-size: 14px; color: var(--green-900); }
.methodology-body { margin-top: 12px; }
.methodology-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.method-item { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.method-item strong { font-size: 12px; color: var(--green-900); }
.method-item p { margin: 3px 0 0; font-size: 11.5px; color: var(--muted); line-height: 1.5; }
.methodology-body h4 { margin: 15px 0 5px; font-size: 12.5px; color: var(--green-900); }
.method-list { margin: 0; padding-left: 18px; display: grid; gap: 4px; font-size: 11.5px; color: var(--muted); line-height: 1.5; }
.is-crop-hidden { display: none !important; }
[data-field-row] { cursor: pointer; }
[data-field-row]:hover td { background: #f0f6ee; }
@media (max-width: 1120px) {
  .exec-grid, .hypothesis-grid, .rec-categories, .methodology-grid { grid-template-columns: 1fr; }
  .relationship-grid, .spatial-layout { grid-template-columns: 1fr; }
}
@media (max-width: 760px) {
  .spatial-meta-grid, .rel-metrics { grid-template-columns: 1fr; }
  .lens-bar { padding: 12px 14px; }
}
"""



DASHBOARD_JS = r"""
(function () {
  var state = { crop: 'All crops', field: '' };
  var stateEl = document.getElementById('dashboard-state-data');
  var info = {};
  try { info = JSON.parse(stateEl.textContent); } catch (err) { info = {}; }
  state.field = info.default_field || '';

  window.RC_GET_STATE = function () { return { crop: state.crop, field: state.field }; };

  var cropSelect = document.querySelector('[data-crop-select]');
  var lensState = document.querySelector('[data-lens-state]');
  var fieldSelect = document.querySelector('[data-timeline-field]');

  function updateLensState() {
    if (!lensState) { return; }
    var count = state.crop === 'All crops'
      ? info.field_count
      : (info.crop_counts || {})[state.crop];
    lensState.textContent = state.crop + ' · n=' + (count === undefined ? '—' : count) +
      (state.crop !== 'All crops' && String(state.crop).toLowerCase() === 'corn'
        ? ' · descriptive only (no crop-specific correlations or trend lines)'
        : '');
  }

  function setPlotVisibility(id) {
    var gd = document.getElementById(id);
    if (!gd || !gd.data || !window.Plotly) { return; }
    var visible = gd.data.map(function (trace) {
      if (state.crop === 'All crops') { return true; }
      var traceCrop = trace.meta && trace.meta.crop ? String(trace.meta.crop) : '';
      return traceCrop === state.crop;
    });
    window.Plotly.restyle(gd, { visible: visible });
  }

  function filterRows() {
    var rows = document.querySelectorAll('[data-crop-row]');
    Array.prototype.forEach.call(rows, function (row) {
      var match = state.crop === 'All crops' || row.getAttribute('data-crop-row') === state.crop;
      row.classList.toggle('is-crop-hidden', !match);
    });
    var recs = document.querySelectorAll('[data-rec-category]');
    Array.prototype.forEach.call(recs, function (section) {
      var cards = section.querySelectorAll('.rec-card');
      var shown = 0;
      Array.prototype.forEach.call(cards, function (card) {
        if (!card.classList.contains('is-crop-hidden')) { shown += 1; }
      });
      var countEl = section.querySelector('[data-rec-count]');
      if (countEl) { countEl.textContent = String(shown); }
      var list = section.querySelector('.rec-list');
      var empty = section.querySelector('.rec-empty');
      if (list) { list.classList.toggle('is-crop-hidden', shown === 0 && cards.length > 0); }
      if (empty) { empty.classList.toggle('is-crop-hidden', shown > 0 || cards.length === 0); }
    });
  }

  function filterTimelineOptions() {
    if (!fieldSelect) { return; }
    var firstAllowed = '';
    Array.prototype.forEach.call(fieldSelect.options, function (option) {
      var crop = (info.crop_by_field || {})[option.value];
      var match = state.crop === 'All crops' || crop === state.crop;
      option.hidden = !match;
      option.disabled = !match;
      if (match && !firstAllowed) { firstAllowed = option.value; }
    });
    var currentCrop = (info.crop_by_field || {})[state.field];
    if (state.crop !== 'All crops' && currentCrop !== state.crop && firstAllowed &&
        window.RCSelectField) {
      window.RCSelectField(firstAllowed, 'crop-filter');
    }
  }

  function applyCrop(nextCrop) {
    state.crop = nextCrop || 'All crops';
    if (cropSelect && cropSelect.value !== state.crop) { cropSelect.value = state.crop; }
    updateLensState();
    filterRows();
    ['ndvi-curves', 'field-ranking', 'soil-gap', 'spatial-variability', 'spatial-low-area']
      .forEach(setPlotVisibility);
    window.dispatchEvent(new CustomEvent('rc-crop-change', { detail: { crop: state.crop } }));
    filterTimelineOptions();
  }

  function syncFieldControls(slug) {
    if (fieldSelect && fieldSelect.value !== slug) { fieldSelect.value = slug; }
    Array.prototype.forEach.call(document.querySelectorAll('[data-field-label]'), function (el) {
      el.textContent = slug;
    });
  }

  window.RCSelectField = function (slug, source) {
    if (!slug) { return; }
    state.field = slug;
    syncFieldControls(slug);
    if (window.RCRenderTimeline) { window.RCRenderTimeline(slug); }
    window.dispatchEvent(new CustomEvent('rc-field-select', {
      detail: { slug: slug, source: source || 'dashboard' }
    }));
  };

  window.addEventListener('rc-field-select', function (event) {
    var slug = event && event.detail ? event.detail.slug : '';
    if (!slug || slug === state.field) { return; }
    state.field = slug;
    syncFieldControls(slug);
    if (window.RCRenderTimeline) { window.RCRenderTimeline(slug); }
  });

  if (cropSelect) {
    cropSelect.addEventListener('change', function () { applyCrop(cropSelect.value); });
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-field-row]'), function (row) {
    row.addEventListener('click', function (event) {
      if (event.target && event.target.closest &&
          event.target.closest('a, button, select, input')) { return; }
      var slug = row.getAttribute('data-field-row');
      if (slug && window.RCSelectField) { window.RCSelectField(slug, 'table'); }
    });
  });

  applyCrop(cropSelect ? cropSelect.value : 'All crops');
  if (state.field) {
    syncFieldControls(state.field);
    window.dispatchEvent(new CustomEvent('rc-field-select', {
      detail: { slug: state.field, source: 'init' }
    }));
  }
})();
"""


def build_html(
    data: PreparedDashboard,
    figure_divs: dict[str, str],
    plotly_js: str,
) -> str:
    """Assemble the single-file interactive five-section investigation dashboard."""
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
        farm_chip = (
            f'<span class="chip"><strong>Farm:</strong> {_esc(farm_label)} '
            f'<span>({_esc(params.farm_slug)})</span></span>'
        )
    elif farm_count == 1:
        slug = farm_slugs[0] if farm_slugs else "farm"
        farm_label = farm_display or _pretty_entity(slug, state, "farm")
        farm_chip = (
            f'<span class="chip"><strong>Farm:</strong> {_esc(farm_label)} '
            f'<span>({_esc(slug)})</span></span>'
        )
    else:
        farm_label = f"{farm_count} farms"
        farm_chip = (
            f'<span class="chip"><strong>Farms:</strong> {_esc(farm_label)} '
            f'<span>({_esc(", ".join(farm_slugs))})</span></span>'
        )
    hero_label = grower_label if farm_count > 1 and not params.farm_slug else farm_label
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    field_count = int(data.coverage.get("field_count", len(fields)))
    total_acres = float(fields["area_acres"].sum()) if "area_acres" in fields else float("nan")
    avg_peak = float(fields["peak_ndvi"].mean()) if "peak_ndvi" in fields and fields["peak_ndvi"].notna().any() else float("nan")
    peak_min = float(fields["peak_ndvi"].min()) if "peak_ndvi" in fields and fields["peak_ndvi"].notna().any() else float("nan")
    peak_max = float(fields["peak_ndvi"].max()) if "peak_ndvi" in fields and fields["peak_ndvi"].notna().any() else float("nan")
    avg_soil = float(fields["soil_health_score"].mean()) if "soil_health_score" in fields and fields["soil_health_score"].notna().any() else float("nan")
    target_weather = data.baseline.get("target", {}) if isinstance(data.baseline, dict) else {}
    reference = data.baseline.get("reference_excluding_target", {}) if isinstance(data.baseline, dict) else {}
    precip = target_weather.get("precip_mm")
    precip_pct = target_weather.get("precip_anomaly_pct")
    precip_excl = target_weather.get("precip_anomaly_pct_excl_target")
    gdd = target_weather.get("gdd")
    gdd_anomaly = target_weather.get("gdd_anomaly")
    gdd_pct = target_weather.get("gdd_anomaly_pct")
    gdd_excl = target_weather.get("gdd_anomaly_pct_excl_target")
    heat_days = target_weather.get("extreme_heat_days")
    heat_base_excl = reference.get("extreme_heat_days_mean")
    usable_scenes = data.coverage.get("ndvi_usable_scenes_2023", 0)
    total_scenes_2023 = data.coverage.get("ndvi_scenes_2023_total", 0)
    excluded_scenes = data.coverage.get("ndvi_low_valid_excluded_2023", 0)
    spatial_fields = int(data.coverage.get("spatial_fields", 0))
    parcel_count = int(data.coverage.get("crop_counts", {}).get("Soybeans", 0)) if isinstance(data.coverage.get("crop_counts"), dict) else 0

    kpis = "".join(
        [
            _html_kpi(
                "Fields analyzed",
                f"{field_count}",
                f"{_fmt_number(total_acres, 0)} acres · {county_label or 'farm portfolio'}",
                "green",
            ),
            _html_kpi(
                "Observed peak NDVI",
                f"{_fmt_number(avg_peak, 2)} avg",
                f"Range {_fmt_number(peak_min, 2)}–{_fmt_number(peak_max, 2)} across usable 2023 scenes",
                "green",
            ),
            _html_kpi(
                "Season precipitation",
                f"{_fmt_number(precip, 0)} mm",
                f"{_fmt_signed(precip_pct, 0, '%')} vs {params.baseline_start}–{params.baseline_end}; "
                f"{_fmt_signed(precip_excl, 0, '%')} excluding {params.year}",
                "blue",
            ),
            _html_kpi(
                "Growing degree days",
                _fmt_number(gdd, 0),
                f"{_fmt_signed(gdd_anomaly, 0)} GDD ({_fmt_signed(gdd_pct, 1, '%')} vs baseline; "
                f"{_fmt_signed(gdd_excl, 1, '%')} excluding {params.year})",
                "amber",
            ),
            _html_kpi(
                "Avg Soil Health Score",
                f"{_fmt_number(avg_soil, 1)} / 100",
                "Transparent 7-component weighted index (0–100)",
                "green",
            ),
            _html_kpi(
                "Data coverage",
                f"{data.coverage.get('fields_with_full_layers', 0)}/{field_count} full",
                f"{usable_scenes} usable 2023 scenes"
                + (f" · {excluded_scenes} low-valid excluded" if excluded_scenes else "")
                + f" · spatial {spatial_fields}/{field_count} fields"
                + f" · {_fmt_number(heat_days, 1)} days ≥35 °C",
                "purple",
            ),
        ]
    )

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

    exec_summary_html = _html_exec_summary(
        data.narrative.get("executive_summary", {}) if isinstance(data.narrative, dict) else {}
    )
    hypothesis_cards = _html_hypothesis_cards(getattr(data, "hypotheses", []) or [])
    hypotheses = getattr(data, "hypotheses", []) or []
    h3 = next((item for item in hypotheses if item.get("id") == "H3"), None)

    scorecard_table = _html_scorecard_table(fields)
    soil_table = _html_soil_table(fields)
    canopy_table = _html_canopy_table(fields)
    action_table = _html_action_table(fields)
    formula_panel = _html_formula_panel()
    weather_table = _html_weather_table(data.weather_yearly, params.year)
    weather_profiles_html = _html_weather_profiles(getattr(data, "weather_profiles", {}) or {})
    recommendations_html = _html_recommendation_sections(
        getattr(data, "recommendations", {}) or {}
    )
    sensitivity_html = _html_sensitivity_findings(
        getattr(data, "relationship_matrix", {}) or {}
    )
    methodology_html = _html_methodology_details(data, params)

    timeline_payload = getattr(data, "timeline_payload", None)
    if timeline_payload:
        timeline_block = (
            timeline_panel.TIMELINE_HTML
            + '<script type="application/json" id="timeline-data">'
            + _script_json(timeline_payload)
            + "</script>\n<script>"
            + timeline_panel.TIMELINE_JS
            + "</script>"
        )
    else:
        timeline_block = '<p class="muted">Field-linked timeline unavailable for this run.</p>'

    relationship_html = figure_divs.get("relationship_panel") or (
        '<p class="muted">Relationship explorer unavailable for this run.</p>'
    )
    spatial_html = figure_divs.get("spatial_panel") or (
        '<p class="muted">Spatial explorer unavailable for this run.</p>'
    )

    default_field = ""
    if timeline_payload and isinstance(timeline_payload, dict):
        default_field = str(timeline_payload.get("default_field") or "")
    if not default_field and not fields.empty:
        default_field = str(fields.iloc[0]["field_slug"])
    crop_by_field = (
        {str(row["field_slug"]): str(row.get("crop_name", "Unknown")) for _, row in fields.iterrows()}
        if not fields.empty
        else {}
    )
    state_payload = {
        "default_field": default_field,
        "field_count": field_count,
        "crop_counts": crop_counts,
        "crop_by_field": crop_by_field,
    }

    h3_summary = ""
    if h3:
        vclass = _verdict_class(h3.get("verdict"))
        h3_summary = (
            f'<p><span class="verdict verdict--{vclass}">{_esc(h3.get("verdict", ""))}</span> '
            f'<strong>H3 confidence:</strong> {_esc(h3.get("confidence", "—"))}</p>'
            f'<p>{_esc(h3.get("summary", ""))}</p>'
        )

    baseline_label = f"{params.baseline_start}–{params.baseline_end}"
    body = f"""
<header class="hero">
  <div class="hero__eyebrow">Investigation brief · Row Crop Intelligence</div>
  <h1>{_esc(hero_label)} · {params.year} Canopy, Water &amp; Soil</h1>
  <p class="hero__sub">How did soil water and nutrient constraints, crop differences and the {params.year} heat and rainfall deficit relate to canopy development across every field — and what should be investigated first?</p>
  <div class="hero__chips">
    <span class="chip"><strong>Grower:</strong> {_esc(grower_label)} <span>({_esc(params.grower_slug)})</span></span>
    {farm_chip}
    <span class="chip"><strong>Analysis year:</strong> {params.year}</span>
    <span class="chip"><strong>Climate baseline:</strong> {_esc(baseline_label)} · excl. target shown separately</span>
    <span class="chip"><strong>Fields:</strong> {field_count} · {_fmt_number(total_acres, 0)} acres</span>
    <span class="chip"><strong>Generated:</strong> {_esc(generated_at)}</span>
  </div>
</header>

<div class="lens-bar">
  <span class="lens-bar__label">Crop lens</span>
  <label class="lens-control" for="crop-select"><span>Show</span>
    <select id="crop-select" data-crop-select aria-label="Filter dashboard by crop">{''.join(crop_options)}</select>
  </label>
  <span class="lens-bar__state" data-lens-state>All crops · n={field_count}</span>
  <span class="lens-bar__hint">Links charts, tables, map, timeline options, relationship scatter and spatial explorer. Corn (n=3) remains descriptive only: no crop-specific correlation or trend line.</span>
</div>

<section class="dash-section" id="summary">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">Investigation brief</div>
      <h2>What happened, what might explain it, and what next?</h2>
    </div>
    <p>Four explicit hypotheses were tested with sample-size guardrails. Verdicts use supported / partially supported / unsupported / insufficient evidence; associations are exploratory, not causal proof.</p>
  </div>
  {exec_summary_html}
  <div class="kpi-grid">{kpis}</div>
  <h3 class="section-subhead">Explicit hypothesis tests</h3>
  {hypothesis_cards}
</section>

<section class="dash-section" id="overview">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">01 / Farm overview</div>
      <h2>Where the {params.year} signals sit across the portfolio</h2>
    </div>
    <p>Field boundaries are plotted in WGS84 (EPSG:4326) over an Esri World Imagery basemap. Click a field to link the map, timeline, relationship scatter and spatial explorer; switch metric layers to compare crop-relative canopy, confidence, soil and spatial signals.</p>
  </div>
  <div class="grid">
    <article class="chart-card span-8 chart-card--map">
      <header class="chart-card__head"><h3>Field-boundary metric map</h3><p class="chart-card__sub">Hover for field details; drag to pan, scroll or use the controls to zoom. Selected field: <strong data-field-label>{_esc(default_field)}</strong>.</p></header>
      <div class="chart-card__body">{figure_divs.get("map", "")}</div>
    </article>
    <aside class="interpretation-card span-4">
      <h3>Reading the farm overview</h3>
      <p>Colour layers default to crop-relative peak NDVI deviation so each field is judged against same-crop peers rather than against unrelated crops. Observation confidence is a separate layer because sparse scenes can create an apparent leader or laggard.</p>
      <ul>
        <li>Use the crop lens above to isolate Soybeans or Corn in every linked view.</li>
        <li>Click any field — on the map or in the table — to update the timeline and spatial explorer.</li>
        <li>Low-confidence fields are directed to data verification before any production conclusion.</li>
      </ul>
    </aside>
    <article class="table-card span-12">
      <div class="table-card__head"><h3>Field portfolio · crop-relative scorecard</h3><p>Observed canopy metrics, observation confidence, soil score, priority tier and next action. Next-crop prediction is intentionally excluded from this primary scorecard.</p></div>
      {scorecard_table}
    </article>
  </div>
</section>

<section class="dash-section" id="canopy">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">02 / Crop performance and variability</div>
      <h2>Canopy development relative to same-crop peers</h2>
    </div>
    <p>NDVI curves are observed Sentinel scene field means. The ranking and canopy table compare each field with the median of fields growing the same dominant CDL crop; within-field spread comes from aligned multi-scene rasters.</p>
  </div>
  <div class="grid">
    {_html_chart_card(figure_divs.get("ndvi", ""), f"{params.year} NDVI seasonal curves by field", "Observed scene means; use the dropdown to focus one field. The crop lens filters traces.", span="span-7")}
    <aside class="interpretation-card span-5">
      <h3>Reading canopy curves</h3>
      <p>Use the crop lens to compare shapes within a single crop. Peak timing and post-peak decline depend on scene cadence; a field with few usable scenes is flagged rather than over-interpreted.</p>
      <ul>
        <li>Seasonal integral and peak date describe canopy development timing, not yield.</li>
        <li>Post-peak decline per 30 days and persistence are suppressed when no post-peak scene exists or observation confidence is Low.</li>
        <li>Rows marked with + have censored persistence: canopy was still above 80% of peak at the last usable scene.</li>
      </ul>
    </aside>
    {_html_chart_card(figure_divs.get("ranking", ""), "Crop-relative peak NDVI deviation", "Bars show each field's peak NDVI minus its same-crop median; hover for crop rank and confidence.", span="span-6")}
    {_html_chart_card(figure_divs.get("crop_history", ""), (
        f"CDL crop history ({int(data.cdl_history['year'].min())}–{int(data.cdl_history['year'].max())})"
        if not data.cdl_history.empty
        else "CDL crop history"
    ), "Dominant CDL crop and field-year purity; hover for full crop labels.", span="span-6")}
    {_html_chart_card(figure_divs.get("spatial_variability", ""), "Within-field canopy variability by field", "P10 – median – P90 of the median canopy surface; colour marks crop. Hover for IQR and persistent low area.", span="span-6")}
    {_html_chart_card(figure_divs.get("spatial_low_area", ""), "Chronic vs stress-induced low-canopy area", "Persistent low area sustained across developed scenes versus low area appearing only after the observed peak.", span="span-6")}
    <article class="table-card span-12">
      <div class="table-card__head"><h3>Canopy metrics, observation confidence &amp; low-confidence suppression</h3><p>Peak, crop-relative deviation, seasonal integral, post-peak decline, persistence, within-field IQR and confidence basis per field.</p></div>
      {canopy_table}
    </article>
    <article class="chart-card span-12">
      <header class="chart-card__head"><h3>Spatial pattern explorer · <span data-field-label>{_esc(default_field)}</span></h3><p class="chart-card__sub">Median canopy surface and persistent low-canopy cells for the selected field, with available soil and terrain context. Use the map, table rows or timeline selector to change field.</p></header>
      <div class="chart-card__body">{spatial_html}</div>
    </article>
  </div>
</section>

<section class="dash-section" id="weather">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">03 / Environmental influences</div>
      <h2>Weather timing against canopy change</h2>
    </div>
    <p>The three-panel timeline links the selected field's observed and interpolated NDVI, daily rainfall and maximum temperature on one Apr 1–Oct 31 date axis. Interpolation is drawn only between observed scenes; no extrapolation beyond the observed window.</p>
  </div>
  <div class="grid">
    <article class="chart-card span-12">
      <header class="chart-card__head"><h3>Field-linked NDVI, rainfall &amp; temperature timeline</h3><p class="chart-card__sub">Observed scenes are filled markers; dotted NDVI segments are linear interpolation between observations. Same-crop peer benchmark shows per-date peer count; hover is synchronised across panels; optional cumulative rainfall deficit compares the field with the reference mean.</p></header>
      <div class="chart-card__body">{timeline_block}</div>
    </article>
    <aside class="interpretation-card span-4">
      <h3>H3 · Weather timing verdict</h3>
      {h3_summary}
      {weather_profiles_html}
      <p class="footnote">30 °C and 35 °C are temperature exposure thresholds, not crop- or stage-specific heat-stress criteria. Weather grid cells are not on-farm sensors and do not capture tile drainage.</p>
    </aside>
    {_html_chart_card(figure_divs.get("weather_trends", ""), "Seasonal precipitation & GDD by year", f"Farm-mean growing season across {field_count} fields; {params.year} highlighted. Solid/dotted references include the reference excluding the target year.", span="span-8")}
    {_html_chart_card(figure_divs.get("precip_cumulative", ""), f"{params.year} cumulative precipitation vs baseline", "Band shows the baseline min–max envelope; dashed line is the baseline mean; dash-dot line excludes the target year.", span="span-6")}
    <article class="table-card span-6">
      <div class="table-card__head"><h3>5-year growing-season baseline table</h3><p>Precipitation, growing degree days, heat-exposure days and heavy-rain days per year.</p></div>
      {weather_table}
    </article>
  </div>
</section>

<section class="dash-section" id="soil">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">04 / Soil constraints and relationships</div>
      <h2>Soil score limitations, exploratory relationships &amp; spatial patterns</h2>
    </div>
    <p>The Soil Health Score is a transparent 0–100 screening index. A weighted gap is called the largest soil score limitation; the phrase potential production constraint is reserved for low components that coincide with weak canopy, weather or spatial evidence.</p>
  </div>
  <div class="grid">
    {_html_chart_card(figure_divs.get("soil_gap", ""), "Largest soil score limitation by field", "Weighted gap points below a full component score (weight × (100 − component score)); hover for component score and total gap.", span="span-7")}
    <aside class="interpretation-card span-5">
      <h3>Score limitation vs production constraint</h3>
      <p>The largest weighted gap explains why a field's composite score is lower; it is not evidence that the soil property is limiting yield in {params.year}.</p>
      <ul>
        <li><strong>Soil score limitation:</strong> reported for every field where a component drives the index down.</li>
        <li><strong>Potential production constraint:</strong> flagged only where the low component coincides with weak crop-relative canopy, faster post-peak decline or persistent low-canopy area.</li>
        <li>Field-level AWC, organic matter and slope remain available in the soil table as context; high-resolution soil/terrain rasters are not yet aligned pixel-by-pixel to the NDVI grid.</li>
      </ul>
    </aside>
    {_html_chart_card(figure_divs.get("soil", ""), "Soil Health Score components (weighted points)", "Stacked bars sum to the 0–100 score; hover a segment to see its component score and raw input.", span="span-7")}
    <div class="panel-card formula-panel span-5">{formula_panel}</div>
    <article class="chart-card span-12">
      <header class="chart-card__head"><h3>Exploratory relationships with sample-size guardrails</h3><p class="chart-card__sub">Choose an explanatory variable and a canopy/spatial response. The scatter, summary and sensitivity checks update together and respect the active crop lens.</p></header>
      <div class="chart-card__body">{relationship_html}</div>
    </article>
    <article class="table-card span-12">
      <div class="table-card__head"><h3>Pre-specified sensitivity findings</h3><p>Small set of agronomically relevant pairs with leave-one-out and low-confidence exclusion checks. Not a variable-importance ranking.</p></div>
      {sensitivity_html}
    </article>
    <article class="table-card span-12">
      <div class="table-card__head"><h3>Soil inputs, component scores &amp; largest score limitation</h3><p>Raw value with normalized 0–100 component score badge; fields ranked by total Soil Health Score.</p></div>
      {soil_table}
    </article>
  </div>
</section>

<section class="dash-section" id="priorities">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">05 / Management priorities</div>
      <h2>What should be investigated first?</h2>
    </div>
    <p>Recommendations are split into four investigation categories so each flagged field shows its evidence, confidence and next check. Priority is investigative urgency, not a prescription.</p>
  </div>
  {recommendations_html}
  <h3 class="section-subhead">Field-level action sequence</h3>
  <article class="table-card span-12">
    <div class="table-card__head"><h3>Recommended investigation by field</h3><p>Priority action, detailed next steps and rationale for every field; filtered by the crop lens.</p></div>
    {action_table}
  </article>
  {methodology_html}
</section>

<footer class="footer">
  <div><strong>{_esc(farm_label)} · {params.year} Row Crop Intelligence Dashboard</strong> · Reusable subskill: <code>dashboards/row-crop-intelligence-dashboard</code></div>
  <div>Sources: USDA CDL · USDA SSURGO/SDA · NASA POWER · Sentinel-2 (Microsoft Planetary Computer) · FIBOA field boundaries · DEM terrain ingest</div>
</footer>
<script type="application/json" id="dashboard-state-data">{_script_json(state_payload)}</script>
<script>{DASHBOARD_JS}</script>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(grower_label)} · {params.year} Row Crop Intelligence Dashboard</title>
<style>{CSS}</style>
<script type="text/javascript">{plotly_js}</script>
</head>
<body>
<div class="page">
{body}
</div>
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
        "relationship": plotting.figure_to_div(relationship_fig, "relationship-plot"),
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
