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
import soil_metrics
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

    # Sentinel NDVI scene statistics and target-year metrics.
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
            "ndvi_first_scene_date",
            "ndvi_last_scene_date",
            "ndvi_coverage_months",
        ],
    )

    # Field-level actions and ranks depend on merged NDVI + soil metrics.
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
    full_mask = (
        fields.get("peak_ndvi", pd.Series(dtype=float)).notna()
        & (fields.get("soil_health_coverage_pct", pd.Series(dtype=float)).fillna(0) > 0)
        & fields.get("slope_percent_p50", pd.Series(dtype=float)).notna()
        & fields.get("season_precip_mm", pd.Series(dtype=float)).notna()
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
        "cdl_fields": cdl_fields,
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

    narrative_payload = narrative_module.build_narrative(
        fields=fields,
        weather_yearly=weather_yearly,
        baseline=baseline,
        rotation=rotation,
        year=params.year,
        coverage=coverage,
        warnings=warnings,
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
        rows.append(
            "<tr>"
            f"<td><strong>{_esc(row['field_slug'])}</strong></td>"
            f"<td>{_soil_cell(row.get('avg_om_pct'), row.get('organic_matter_score'), 1, '%')}</td>"
            f"<td>{_soil_cell(row.get('avg_ph'), row.get('ph_score'), 2, '')}</td>"
            f"<td>{_soil_cell(row.get('total_aws_inches'), row.get('awc_score'), 1, ' in')}</td>"
            f"<td>{_soil_cell(row.get('avg_cec'), row.get('cec_score'), 1, '')}</td>"
            f"<td>{_soil_cell(row.get('drainage_class'), row.get('drainage_score'), 0, '')}</td>"
            f"<td>{_soil_cell(row.get('erosion_risk'), row.get('erosion_score'), 0, '')}</td>"
            f"<td>{_soil_cell(row.get('slope_percent_p50'), row.get('slope_score'), 2, '%')}</td>"
            f"<td><strong>{_fmt_number(row.get('soil_health_score'), 1)}</strong></td>"
            f"<td>{_esc(row.get('limiting_component', '—'))} <span class=\"muted\">"
            f"({_fmt_number(row.get('limiting_component_score'), 0)})</span></td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table data-table--soil">'
        "<thead><tr>"
        "<th>Field</th><th>OM %<br><span>score</span></th><th>pH<br><span>score</span></th>"
        "<th>AWC in<br><span>score</span></th><th>CEC<br><span>score</span></th>"
        "<th>Drainage<br><span>score</span></th><th>Erosion<br><span>score</span></th>"
        "<th>Slope %<br><span>score</span></th><th>Total<br><span>0–100</span></th>"
        "<th>Limiting component <span>(score)</span></th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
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


def _html_scorecard_table(fields: pd.DataFrame) -> str:
    if fields.empty:
        return '<p class="muted">No field scorecard rows available.</p>'
    priority_order = {"High": 0, "Medium": 1, "Maintain": 2}
    ordered = fields.copy()
    ordered["_priority_order"] = ordered["action_priority"].map(priority_order).fillna(3)
    ordered = ordered.sort_values(["_priority_order", "peak_ndvi"], ascending=[True, False])
    rows: list[str] = []
    for _, row in ordered.iterrows():
        priority = str(row.get("action_priority", "Maintain"))
        priority_class = priority.lower()
        crop = str(row.get("crop_name", "Unknown"))
        purity = row.get("crop_purity_pct")
        crop_text = crop if pd.isna(purity) else f"{crop} <span class=\"muted\">({_fmt_number(purity, 1)}%)</span>"
        next_crop = row.get("next_crop")
        confidence = row.get("rotation_confidence")
        next_text = "—"
        if pd.notna(next_crop) and str(next_crop):
            next_text = str(next_crop)
            if pd.notna(confidence) and str(confidence):
                next_text += f' <span class="muted">({_esc(confidence)})</span>'
        rows.append(
            "<tr>"
            f'<td class="sticky-col"><strong>{_esc(row["field_slug"])}</strong></td>'
            f"<td>{crop_text}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('area_acres'), 0)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('peak_ndvi'), 3)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('season_mean_ndvi'), 3)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('ndvi_usable_scene_count'), 0)}/"
            f"{_fmt_number(row.get('ndvi_scene_count'), 0)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('season_precip_mm'), 0)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('season_gdd'), 0)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('soil_health_score'), 1)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('avg_om_pct'), 1)}</td>"
            f"<td class=\"num\">{_fmt_number(row.get('total_aws_inches'), 1)}</td>"
            f"<td>{_esc(next_text)}</td>"
            f'<td><span class="badge badge--{priority_class}">{_esc(priority)}</span></td>'
            f"<td class=\"action-cell\">{_esc(row.get('priority_action', ''))}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table class="data-table data-table--scorecard">'
        "<thead><tr>"
        "<th>Field</th><th>2023 crop (CDL)</th><th>Acres</th><th>Peak NDVI</th>"
        "<th>Season mean NDVI</th><th>Scenes usable/total</th><th>Season precip mm</th>"
        "<th>Season GDD</th><th>Soil score</th><th>OM %</th><th>AWC in</th>"
        "<th>Next crop (confidence)</th><th>Priority</th><th>Priority action</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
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


def build_html(
    data: PreparedDashboard,
    figure_divs: dict[str, str],
    plotly_js: str,
) -> str:
    """Assemble the single-file interactive dashboard HTML."""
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
    avg_peak = float(fields["peak_ndvi"].mean()) if fields["peak_ndvi"].notna().any() else float("nan")
    top_peak = fields.sort_values("peak_ndvi", ascending=False).iloc[0] if fields["peak_ndvi"].notna().any() else None
    avg_soil = float(fields["soil_health_score"].mean()) if fields["soil_health_score"].notna().any() else float("nan")
    target_weather = data.baseline.get("target", {}) if isinstance(data.baseline, dict) else {}
    precip = target_weather.get("precip_mm")
    precip_pct = target_weather.get("precip_anomaly_pct")
    gdd = target_weather.get("gdd")
    gdd_anomaly = target_weather.get("gdd_anomaly")
    gdd_pct = target_weather.get("gdd_anomaly_pct")
    usable_scenes = data.coverage.get("ndvi_usable_scenes_2023", 0)
    total_scenes_2023 = data.coverage.get("ndvi_scenes_2023_total", 0)
    excluded_scenes = data.coverage.get("ndvi_low_valid_excluded_2023", 0)

    kpis = "".join(
        [
            _html_kpi(
                "Fields analyzed",
                f"{field_count}",
                f"{_fmt_number(total_acres, 0)} acres · {county_label or 'farm portfolio'}"
                + (
                    f" · peak: {top_peak['field_slug']} {_fmt_number(top_peak['peak_ndvi'], 2)}"
                    if top_peak is not None
                    else ""
                ),
                "green",
            ),
            _html_kpi(
                "Avg peak NDVI",
                _fmt_number(avg_peak, 2),
                "2023 field-mean peak across usable Sentinel scenes",
                "green",
            ),
            _html_kpi(
                "Season precipitation",
                f"{_fmt_number(precip, 0)} mm",
                f"{_fmt_signed(precip_pct, 0, '%')} vs 2021–{params.baseline_end} mean "
                f"({_fmt_number(data.baseline.get('precip_mm_mean'), 0)} mm)",
                "blue",
            ),
            _html_kpi(
                "Growing degree days",
                _fmt_number(gdd, 0),
                f"{_fmt_signed(gdd_anomaly, 0)} GDD ({_fmt_signed(gdd_pct, 1, '%')}) vs baseline",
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
                f"{data.coverage.get('fields_with_full_layers', 0)}/{field_count} fields",
                f"{usable_scenes} usable 2023 scenes"
                + (f" · {excluded_scenes} low-valid excluded" if excluded_scenes else "")
                + f" · soil {data.coverage.get('soil_fields', 0)} · terrain {data.coverage.get('terrain_fields', 0)}",
                "purple",
            ),
        ]
    )

    story_cards = "".join(_html_story_card(card) for card in data.narrative.get("headline_cards", []))

    crop_history_title = (
        f"CDL crop history ({data.cdl_history['year'].min()}–{data.cdl_history['year'].max()})"
        if not data.cdl_history.empty
        else "CDL crop history"
    )
    weather_table = _html_weather_table(data.weather_yearly, params.year)
    soil_table = _html_soil_table(fields)
    scorecard_table = _html_scorecard_table(fields)
    formula_panel = _html_formula_panel()
    narrative_cards = "".join(
        _html_narrative_section(section) for section in data.narrative.get("sections", [])
    )

    priority_fields = data.narrative.get("priority_fields", [])
    priority_pills = "".join(
        '<span class="priority-pill"><strong>'
        + _esc(item["field_slug"])
        + "</strong> · "
        + _esc(item["priority"])
        + "</span>"
        for item in priority_fields[:8]
    )
    priority_note = (
        f'<p class="footnote">{" ".join(priority_pills)}</p>' if priority_pills else ""
    )

    baseline_label = f"{params.baseline_start}–{params.baseline_end}"
    body = f"""
<header class="hero">
  <div class="hero__eyebrow">Final Project · Row Crop Intelligence Data Dashboard</div>
  <h1>{_esc(hero_label)} · {params.year} Crop Intelligence</h1>
  <p class="hero__sub">A grower-level view of canopy performance, weather stress, crop history, soil health, and field-level decision priorities across every field in the grower portfolio.</p>
  <div class="hero__chips">
    <span class="chip"><strong>Grower:</strong> {_esc(grower_label)} <span>({_esc(params.grower_slug)})</span></span>
    {farm_chip}
    <span class="chip"><strong>Analysis year:</strong> {params.year}</span>
    <span class="chip"><strong>Climate baseline:</strong> {_esc(baseline_label)}</span>
    <span class="chip"><strong>Fields:</strong> {field_count} · {_fmt_number(total_acres, 0)} acres</span>
    <span class="chip"><strong>Generated:</strong> {_esc(generated_at)}</span>
  </div>
</header>

<div class="kpi-grid">{kpis}</div>
<div class="story-strip">{story_cards}</div>

<section class="dash-section" id="map">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">01 / Geospatial layer</div>
      <h2>Where the 2023 signals sit across the grower's fields</h2>
    </div>
    <p>Field boundaries are displayed in WGS84 (EPSG:4326); the portfolio spans {_esc(county_label or "the grower footprint")}. Switch metric layers to connect spatial patterns with crop, soil, and weather context.</p>
  </div>
  <div class="grid">
    <article class="chart-card span-12 chart-card--map">
      <header class="chart-card__head"><h3>Field-boundary metric map</h3><p class="chart-card__sub">Hover for field details; drag to pan, scroll or use the controls to zoom. Field boundaries are drawn locally over an Esri World Imagery basemap.</p></header>
      <div class="chart-card__body">{figure_divs["map"]}</div>
    </article>
  </div>
</section>

<section class="dash-section" id="canopy">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">02 / Exploratory analysis</div>
      <h2>Canopy, crop mix & field comparisons</h2>
    </div>
    <p>NDVI curves come from usable Sentinel-2 scene field means; the ranking compares 2023 peak canopy vigour within the grower portfolio. CDL composition confirms the crop label for each field-year.</p>
  </div>
  <div class="grid">
    {_html_chart_card(figure_divs["ndvi"], "2023 NDVI seasonal curves by field", "Observed scene means; use the dropdown to focus one field against the farm average.", span="span-8")}
    {_html_chart_card(figure_divs["ranking"], "Peak NDVI field ranking", "Colored by 2023 dominant CDL crop; labels show peak NDVI.", span="span-4")}
    {_html_chart_card(figure_divs["scatter"], "Peak NDVI vs Soil Health Score", "Bubble area scales with field acres; labels identify each field.", span="span-6")}
    {_html_chart_card(figure_divs["crop_history"], crop_history_title, "Dominant CDL crop and field-year purity; hover for full crop labels.", span="span-6")}
  </div>
</section>

<section class="dash-section" id="weather">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">03 / Weather &amp; climate</div>
      <h2>2021–2025 growing-season climate context</h2>
    </div>
    <p>Fixed Apr 1–Oct 31 season across all fields and years. Bars show farm-mean seasonal precipitation; the line shows GDD (base 10 °C, cap 30 °C). Dotted lines mark the 5-year baseline means.</p>
  </div>
  <div class="grid">
    {_html_chart_card(figure_divs["weather_trends"], "Seasonal precipitation & GDD by year", f"Grower-field average across {field_count} fields; {params.year} highlighted.", span="span-6")}
    {_html_chart_card(figure_divs["precip_cumulative"], f"{params.year} cumulative precipitation vs baseline", "Baseline band shows the 2021–2025 min–max envelope; dashed line is the baseline mean.", span="span-6")}
    <article class="table-card span-12">
      <div class="table-card__head"><h3>5-year growing-season baseline table</h3><p>Precipitation, growing degree days, heat-stress days, and heavy-rain days per year.</p></div>
      {weather_table}
    </article>
  </div>
</section>

<section class="dash-section" id="soil">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">04 / Soil health &amp; sustainability</div>
      <h2>Transparent Soil Health Score across all fields</h2>
    </div>
    <p>The score combines SSURGO soil properties (organic matter, pH, AWC, CEC, drainage, erosion risk) with DEM median slope. Raw inputs and component scores are shown side by side.</p>
  </div>
  <div class="grid">
    {_html_chart_card(figure_divs["soil"], "Soil Health Score components (weighted points)", "Stacked bars sum to the 0–100 score; hover a segment to see its component score and raw input.", span="span-7")}
    <div class="panel-card formula-panel span-5">{formula_panel}</div>
    <article class="table-card span-12">
      <div class="table-card__head"><h3>Soil inputs, component scores & limiting factors</h3><p>Raw value shown with the normalized 0–100 component score in the badge; fields ranked by total score.</p></div>
      {soil_table}
    </article>
  </div>
</section>

<section class="dash-section" id="scorecard">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">05 / Decision support</div>
      <h2>Field scorecard & priority actions</h2>
    </div>
    <p>Priority tiers combine relative 2023 NDVI performance with soil constraints. Use the action column to sequence field visits and conservation planning, then validate in the field.</p>
  </div>
  <div class="grid">
    <article class="table-card span-12">
      <div class="table-card__head"><h3>All fields · 2023 crop intelligence scorecard</h3><p>Acres, canopy metrics, weather, soil score, rotation outlook, priority tier, and recommended action.</p></div>
      {scorecard_table}
      {priority_note}
    </article>
  </div>
</section>

<section class="dash-section" id="interpretation">
  <div class="section-head">
    <div>
      <div class="section-head__eyebrow">06 / Narrative &amp; methodology</div>
      <h2>Interpretation, priorities &amp; data notes</h2>
    </div>
    <p>Auto-generated from the same computed metrics shown above. Full formulas, inputs, coverage, and warnings are recorded in the accompanying manifest.json.</p>
  </div>
  <div class="narrative-grid">{narrative_cards}</div>
</section>

<footer class="footer">
  <div><strong>{_esc(farm_label)} · {params.year} Row Crop Intelligence Dashboard</strong> · Reusable subskill: <code>dashboards/row-crop-intelligence-dashboard</code></div>
  <div>Sources: USDA CDL · USDA SSURGO/SDA · NASA POWER · Sentinel-2 (Microsoft Planetary Computer) · FIBOA field boundaries · DEM terrain ingest</div>
</footer>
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
        "variable_importance": data.narrative.get("variable_importance"),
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
                "limiting_component": "component with largest weighted gap: weight * (100 - component_score)",
            },
            "variable_importance": {
                "method": "Absolute Pearson correlation between 2023 field peak NDVI and available field-level drivers, plus limiting-component counts and weather anomalies.",
                "caveat": "Across-field associations are screening signals, not causal proof, and peak NDVI is not a yield estimate.",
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
            "Variable-importance correlations are across-field screening associations, not causal inference or yield prediction.",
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
    }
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
        "ndvi_scene_count",
        "ndvi_usable_scene_count",
        "ndvi_low_valid_excluded",
        "ndvi_first_scene_date",
        "ndvi_last_scene_date",
        "ndvi_coverage_months",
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
        "ndvi_rank",
        "soil_rank",
        "vs_farm_peak_ndvi",
        "vs_farm_soil_score",
        "next_crop",
        "following_crop",
        "rotation_confidence",
        "rotation_outlook",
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
