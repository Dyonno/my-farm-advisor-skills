"""Orchestrate the field-year NDVI + weather + CDL dashboard."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

import checks as checks_module
import inputs as inputs_module
import ndvi_metrics
import plotting
import season as season_module
import weather_metrics


@dataclass
class DashboardParams:
    """Inputs, thresholds, and output locations for one dashboard run."""

    data_root: Path
    grower_slug: str
    farm_slug: str
    field_slug: str
    year: int
    output_path: Path | None = None
    artifacts_dir: Path | None = None

    season_mode: str = "frost"
    season_start: str | None = None
    season_end: str | None = None
    frost_c: float = 0.0
    frost_split_month: int = 7

    gdd_base_c: float = 10.0
    gdd_cap_c: float = 30.0

    heavy_rain_mm: float = 25.0
    wet_spell_mm: float = 50.0
    wet_spell_days: int = 3
    heat_c: float = 30.0
    heat_min_days: int = 3
    extreme_heat_c: float = 35.0
    frost_min_days: int = 2
    hard_freeze_c: float = -5.0
    dry_spell_days: int = 14
    dry_day_mm: float = 1.0

    min_crop_purity_pct: float = 50.0
    ndvi_gap_warn_days: int = 30
    ndvi_min_change: float = 0.15
    max_events: int = 6
    dpi: int = 180
    max_bytes: int = 1_000_000
    dry_run: bool = False

    @property
    def label(self) -> str:
        return f"{self.field_slug} / {self.year}"


@dataclass
class DashboardData:
    """Everything prepared before files are written."""

    inputs: inputs_module.DashboardInputs
    ndvi: pd.DataFrame
    sentinel_meta: dict[str, Any]
    weather: pd.DataFrame
    cdl: pd.DataFrame
    crop_join: dict[str, Any] | None
    crop: dict[str, Any]
    season: season_module.SeasonWindow
    aligned: pd.DataFrame
    totals: dict[str, Any]
    events: list[dict[str, Any]]
    headline: list[dict[str, Any]]
    checks: list[dict[str, Any]]
    checks_summary: dict[str, Any]


def _resolve_season(
    weather: pd.DataFrame,
    params: DashboardParams,
) -> season_module.SeasonWindow:
    if params.season_start or params.season_end:
        if not (params.season_start and params.season_end):
            raise ValueError("Provide both --season-start and --season-end, or neither")
        start = pd.Timestamp(params.season_start).normalize()
        end = pd.Timestamp(params.season_end).normalize()
        if start >= end:
            raise ValueError("season-start must be earlier than season-end")
        return season_module.SeasonWindow(start=start, end=end, mode="explicit")

    if params.season_mode == "fixed":
        return season_module.fixed_season(params.year)
    if params.season_mode == "frost":
        return season_module.detect_frost_free_season(
            weather,
            params.year,
            frost_c=params.frost_c,
            split_month=params.frost_split_month,
        )
    raise ValueError(
        f"Unknown season mode {params.season_mode!r}; use 'frost' or 'fixed'"
    )


def _best(events: list[dict[str, Any]], event_type: str) -> dict[str, Any] | None:
    matches = [event for event in events if event["event_type"] == event_type]
    if not matches:
        return None
    return sorted(matches, key=lambda event: (-event["score"], event["start_date"]))[0]


def select_headline_events(
    events: list[dict[str, Any]],
    max_events: int = 6,
) -> list[dict[str, Any]]:
    """Select a compact, cross-panel set of headline events."""
    if max_events <= 0 or not events:
        return []

    unique: dict[str, dict[str, Any]] = {}
    for event in events:
        unique.setdefault(event["event_id"], event)

    chosen: list[dict[str, Any]] = []
    chosen_ids: set[str] = set()

    def add(event: dict[str, Any] | None) -> None:
        if event is None or event["event_id"] in chosen_ids:
            return
        chosen.append(event)
        chosen_ids.add(event["event_id"])

    for event_type in ("ndvi_greenup", "ndvi_peak", "ndvi_senescence"):
        add(_best(list(unique.values()), event_type))
        if len(chosen) >= max_events:
            return chosen[:max_events]

    add(_best(list(unique.values()), "heat_period"))
    if len(chosen) >= max_events:
        return chosen[:max_events]

    precipitation = [
        event
        for event in unique.values()
        if event["event_type"] in {"wet_spell", "heavy_rain"}
    ]
    precipitation.sort(key=lambda event: (event["priority"], -event["score"], event["start_date"]))
    add(precipitation[0] if precipitation else None)
    if len(chosen) >= max_events:
        return chosen[:max_events]

    cold_or_dry = [
        event
        for event in unique.values()
        if event["event_type"] in {"frost_bookends", "frost_period", "hard_freeze", "dry_spell"}
    ]
    cold_or_dry.sort(key=lambda event: (event["priority"], -event["score"], event["start_date"]))
    add(cold_or_dry[0] if cold_or_dry else None)

    remaining = sorted(
        unique.values(),
        key=lambda event: (event["priority"], -event["score"], event["start_date"]),
    )
    for event in remaining:
        if len(chosen) >= max_events:
            break
        add(event)
    return chosen[:max_events]


def _mark_headlines(
    events: list[dict[str, Any]],
    headline: list[dict[str, Any]],
) -> None:
    headline_ids = {event["event_id"] for event in headline}
    index_by_id = {
        event["event_id"]: index for index, event in enumerate(headline, start=1)
    }
    for event in events:
        event["selected_for_headline"] = event["event_id"] in headline_ids
        event["headline_index"] = index_by_id.get(event["event_id"])


def prepare(params: DashboardParams) -> DashboardData:
    """Load and align all inputs, then detect events and run checks."""
    inputs = inputs_module.resolve_inputs(
        params.data_root,
        params.grower_slug,
        params.farm_slug,
        params.field_slug,
        params.year,
    )
    ndvi, sentinel_meta = inputs_module.load_sentinel_ndvi(inputs)
    weather = inputs_module.load_weather(inputs)
    cdl = inputs_module.load_cdl(inputs)
    crop_join = inputs_module.load_crop_join(inputs)
    crop = inputs_module.confirm_crop(
        cdl, crop_join, params.min_crop_purity_pct
    )
    season = _resolve_season(weather, params)

    aligned = season_module.build_shared_axis(weather, ndvi, season)
    aligned = weather_metrics.add_daily_metrics(
        aligned,
        gdd_base_c=params.gdd_base_c,
        gdd_cap_c=params.gdd_cap_c,
        season_start=season.start,
    )
    totals = weather_metrics.season_totals(aligned, season)

    ndvi_events = ndvi_metrics.detect_ndvi_events(
        ndvi, min_delta=params.ndvi_min_change
    )
    weather_events = weather_metrics.detect_weather_events(
        aligned,
        season,
        heavy_rain_mm=params.heavy_rain_mm,
        wet_spell_mm=params.wet_spell_mm,
        wet_spell_days=params.wet_spell_days,
        heat_c=params.heat_c,
        heat_min_days=params.heat_min_days,
        extreme_heat_c=params.extreme_heat_c,
        frost_c=params.frost_c,
        frost_min_days=params.frost_min_days,
        hard_freeze_c=params.hard_freeze_c,
        dry_spell_days=params.dry_spell_days,
        dry_day_mm=params.dry_day_mm,
    )
    events = ndvi_events + weather_events
    headline = select_headline_events(events, params.max_events)
    _mark_headlines(events, headline)

    checks = (
        checks_module.check_axis(aligned["date"], season)
        + checks_module.check_weather(weather, aligned["date"])
        + checks_module.check_ndvi(
            ndvi,
            sentinel_meta,
            season,
            gap_warn_days=params.ndvi_gap_warn_days,
        )
        + checks_module.check_crop(crop, crop_join, params.min_crop_purity_pct)
    )
    checks_summary = checks_module.summarize_checks(checks)

    return DashboardData(
        inputs=inputs,
        ndvi=ndvi,
        sentinel_meta=sentinel_meta,
        weather=weather,
        cdl=cdl,
        crop_join=crop_join,
        crop=crop,
        season=season,
        aligned=aligned,
        totals=totals,
        events=events,
        headline=headline,
        checks=checks,
        checks_summary=checks_summary,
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


def _artifact_dir(data: DashboardData, params: DashboardParams) -> Path:
    if params.artifacts_dir is not None:
        return Path(params.artifacts_dir).expanduser().resolve()
    return (
        data.inputs.data_root
        / "dashboards"
        / "field-year-dashboard"
        / data.inputs.field_slug
        / str(data.inputs.year)
    )


def _dashboard_path(
    data: DashboardData,
    params: DashboardParams,
    artifacts_dir: Path,
) -> Path:
    if params.output_path is not None:
        return Path(params.output_path).expanduser().resolve()
    return artifacts_dir / f"{data.inputs.field_slug}_{data.inputs.year}_dashboard.png"


def _write_csv(frame: pd.DataFrame, path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    output = frame.copy()
    for column in output.columns:
        if pd.api.types.is_datetime64_any_dtype(output[column]):
            output[column] = output[column].dt.strftime("%Y-%m-%d")
    output.to_csv(path, index=False)
    return _file_record(path) or {}


def _event_frame(events: list[dict[str, Any]]) -> pd.DataFrame:
    if not events:
        return pd.DataFrame(
            columns=[
                "event_id",
                "event_type",
                "category",
                "panel",
                "start_date",
                "end_date",
                "duration_days",
                "severity_value",
                "severity_unit",
                "caption",
                "short_label",
                "priority",
                "score",
                "selected_for_headline",
                "headline_index",
            ]
        )
    frame = pd.DataFrame(events)
    for column in ("start_date", "end_date", "spring_frost_date", "fall_frost_date"):
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column]).dt.strftime("%Y-%m-%d")
    ordered = [
        "event_id",
        "event_type",
        "category",
        "panel",
        "start_date",
        "end_date",
        "duration_days",
        "severity_value",
        "severity_unit",
        "caption",
        "short_label",
        "priority",
        "score",
        "selected_for_headline",
        "headline_index",
    ]
    extras = [column for column in frame.columns if column not in ordered]
    frame = frame[[*ordered, *extras]]
    if "priority" in frame.columns:
        frame = frame.sort_values(["priority", "start_date"]).reset_index(drop=True)
    return frame


def _manifest(
    data: DashboardData,
    params: DashboardParams,
    artifacts_dir: Path,
    dashboard_path: Path,
    artifact_dashboard_copy: Path,
    aligned_path: Path,
    events_path: Path,
    checks_path: Path,
) -> dict[str, Any]:
    return {
        "dataset_name": "field_year_dashboard",
        "generated_at": datetime.now(UTC).isoformat(),
        "grower_slug": data.inputs.grower_slug,
        "farm_slug": data.inputs.farm_slug,
        "field_slug": data.inputs.field_slug,
        "year": data.inputs.year,
        "crop": data.crop,
        "season": {
            "mode": data.season.mode,
            "start": str(data.season.start.date()),
            "end": str(data.season.end.date()),
            "days": data.season.days,
            "last_spring_frost": (
                str(data.season.last_spring_frost.date())
                if data.season.last_spring_frost is not None
                else None
            ),
            "first_fall_frost": (
                str(data.season.first_fall_frost.date())
                if data.season.first_fall_frost is not None
                else None
            ),
        },
        "axis": {
            "start": str(pd.Timestamp(data.aligned["date"].min()).date()),
            "end": str(pd.Timestamp(data.aligned["date"].max()).date()),
            "days": int(len(data.aligned)),
        },
        "inputs": {
            "sentinel_manifest": _file_record(data.inputs.manifest_path),
            "sentinel_year_dir": str(data.inputs.sentinel_year_dir),
            "weather": _file_record(data.inputs.weather_path),
            "cdl": _file_record(data.inputs.cdl_path),
            "crop_join": _file_record(data.inputs.crop_join_path),
            "farm_weather": _file_record(data.inputs.farm_weather_path),
            "ndvi_scenes": [
                {
                    "date": str(pd.Timestamp(row["date"]).date()),
                    "scene_id": row["scene_id"],
                    "cloud_cover_pct": float(row["cloud_cover"]),
                    "ndvi_mean": float(row["ndvi"]),
                    "valid_pct": float(row["valid_pct"]),
                    "path": row["ndvi_path"],
                    "sha256": _sha256(Path(row["ndvi_path"])),
                }
                for _, row in data.ndvi.iterrows()
            ],
        },
        "outputs": {
            "dashboard": _file_record(dashboard_path),
            "dashboard_artifact_copy": _file_record(artifact_dashboard_copy),
            "aligned_daily": _file_record(aligned_path),
            "events": _file_record(events_path),
            "data_checks": _file_record(checks_path),
        },
        "thresholds": {
            "season_mode": params.season_mode,
            "frost_c": params.frost_c,
            "frost_split_month": params.frost_split_month,
            "gdd_base_c": params.gdd_base_c,
            "gdd_cap_c": params.gdd_cap_c,
            "heavy_rain_mm": params.heavy_rain_mm,
            "wet_spell_mm": params.wet_spell_mm,
            "wet_spell_days": params.wet_spell_days,
            "heat_c": params.heat_c,
            "heat_min_days": params.heat_min_days,
            "extreme_heat_c": params.extreme_heat_c,
            "frost_min_days": params.frost_min_days,
            "hard_freeze_c": params.hard_freeze_c,
            "dry_spell_days": params.dry_spell_days,
            "dry_day_mm": params.dry_day_mm,
            "min_crop_purity_pct": params.min_crop_purity_pct,
            "ndvi_gap_warn_days": params.ndvi_gap_warn_days,
            "ndvi_min_change": params.ndvi_min_change,
            "max_events": params.max_events,
            "dpi": params.dpi,
            "max_bytes": params.max_bytes,
        },
        "summaries": {
            "season_totals": data.totals,
            "checks": data.checks_summary,
            "headline_events": [
                {
                    "index": event["headline_index"],
                    "event_id": event["event_id"],
                    "caption": event["caption"],
                    "panel": event["panel"],
                }
                for event in data.headline
            ],
            "all_event_count": len(data.events),
        },
        "limitations": [
            "Sentinel NDVI is a sparse scene series, not a daily observation.",
            "The dashed NDVI line is interpolated for display only; events use observed scenes.",
            "Weather is a NASA POWER field-centroid grid cell, not an on-field sensor.",
            "GDD is air-temperature based and not crop-specific.",
            "Field-level CDL tables in this runtime stop at 2023.",
        ],
        "command": sys.argv,
    }


def _json_safe(value: Any) -> Any:
    """Recursively convert numpy scalars and paths into JSON-safe values."""
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except (AttributeError, ValueError):
            return value
    return value


def write_outputs(data: DashboardData, params: DashboardParams) -> dict[str, Any]:
    """Write the dashboard PNG, aligned table, events, checks, and manifest."""
    artifacts_dir = _artifact_dir(data, params)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    dashboard_path = _dashboard_path(data, params, artifacts_dir)
    artifact_dashboard_copy = (
        artifacts_dir
        / f"{data.inputs.field_slug}_{data.inputs.year}_dashboard.png"
    )

    aligned_path = artifacts_dir / "aligned_daily.csv"
    events_path = artifacts_dir / "events.csv"
    checks_path = artifacts_dir / "data_checks.csv"
    manifest_path = artifacts_dir / "manifest.json"

    aligned_output = data.aligned.copy()
    aligned_output["date"] = pd.to_datetime(aligned_output["date"]).dt.strftime("%Y-%m-%d")
    _write_csv(aligned_output, aligned_path)
    _write_csv(_event_frame(data.events), events_path)
    _write_csv(pd.DataFrame(data.checks), checks_path)

    plotting.plot_dashboard(
        aligned=data.aligned,
        ndvi=data.ndvi,
        season=data.season,
        crop=data.crop,
        checks=data.checks,
        checks_summary=data.checks_summary,
        totals=data.totals,
        sentinel_meta=data.sentinel_meta,
        headline=data.headline,
        output_path=dashboard_path,
        field_slug=data.inputs.field_slug,
        grower_slug=data.inputs.grower_slug,
        farm_slug=data.inputs.farm_slug,
        year=data.inputs.year,
        dpi=params.dpi,
        max_bytes=params.max_bytes,
        gdd_base_c=params.gdd_base_c,
        gdd_cap_c=params.gdd_cap_c,
        heat_c=params.heat_c,
        heavy_rain_mm=params.heavy_rain_mm,
    )
    if dashboard_path.resolve() != artifact_dashboard_copy.resolve():
        shutil.copy2(dashboard_path, artifact_dashboard_copy)

    manifest = _manifest(
        data,
        params,
        artifacts_dir,
        dashboard_path,
        artifact_dashboard_copy,
        aligned_path,
        events_path,
        checks_path,
    )
    manifest_path.write_text(
        json.dumps(_json_safe(manifest), indent=2) + "\n", encoding="utf-8"
    )
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def run_dashboard(params: DashboardParams) -> dict[str, Any]:
    """Prepare inputs and write a complete dashboard run."""
    data = prepare(params)
    if params.dry_run:
        return {
            "dry_run": True,
            "data": data,
        }
    return write_outputs(data, params)


def describe(params: DashboardParams) -> str:
    """Return a short, human-readable plan without writing outputs."""
    data = prepare(params)
    lines = [
        "Field-year dashboard plan",
        f"  field: {data.inputs.grower_slug}/{data.inputs.farm_slug}/{data.inputs.field_slug} / {data.inputs.year}",
        (
            f"  crop: {data.crop['crop_name']} (CDL {data.crop['crop_code']}), "
            f"{data.crop['purity_pct']:.2f}%"
            + (
                f"; join: {data.crop['ndvi_join_crop']} "
                f"({'agree' if data.crop['join_agreement'] else 'disagree'})"
                if data.crop["ndvi_join_crop"]
                else "; join: missing"
            )
        ),
        (
            f"  season: {data.season.mode} {data.season.start:%Y-%m-%d} to "
            f"{data.season.end:%Y-%m-%d} ({data.season.days} days)"
        ),
        (
            f"  axis: {pd.Timestamp(data.aligned['date'].min()):%Y-%m-%d} to "
            f"{pd.Timestamp(data.aligned['date'].max()):%Y-%m-%d} "
            f"({len(data.aligned)} daily rows)"
        ),
        (
            f"  NDVI: {len(data.ndvi)} scenes; "
            f"max gap {int(data.ndvi['date'].diff().dt.days.max())} days"
        ),
        (
            f"  weather: {int(data.aligned['T2M'].notna().sum())}/{len(data.aligned)} "
            f"axis days; {data.totals['season_days']} season days"
        ),
        (
            f"  checks: {data.checks_summary['pass']} PASS, "
            f"{data.checks_summary['warn']} WARN, "
            f"{data.checks_summary['fail']} FAIL"
        ),
        "  headline events:",
    ]
    for event in data.headline:
        lines.append(
            f"    {event['headline_index']}. [{event['panel']}] {event['caption']}"
        )
    if params.output_path is not None:
        lines.append(f"  output: {Path(params.output_path).expanduser().resolve()}")
    else:
        lines.append(
            "  output: "
            + str(
                _artifact_dir(data, params)
                / f"{data.inputs.field_slug}_{data.inputs.year}_dashboard.png"
            )
        )
    return "\n".join(lines)
