"""Load Sentinel scene NDVI statistics and summarize the target crop year."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import rasterio

from inputs import DashboardInputs

NDVI_SCENE_COLUMNS = [
    "field_slug",
    "year",
    "date",
    "scene_id",
    "cloud_cover",
    "mean_ndvi",
    "median_ndvi",
    "p95_ndvi",
    "min_ndvi",
    "max_ndvi",
    "valid_pixels",
    "total_pixels",
    "valid_pct",
    "usable",
    "ndvi_path",
    "crs",
    "width",
    "height",
]


def _scene_ndvi_path(
    data_root: Path,
    sentinel_year_dir: Path,
    scene: dict[str, Any],
    date: pd.Timestamp,
) -> Path | None:
    raw_path = scene.get("ndvi_tif", "")
    if raw_path:
        candidate = data_root / raw_path
        if candidate.exists():
            return candidate
    candidates = sorted(
        (sentinel_year_dir / f"sentinel_{date:%Y%m%d}").glob("*_ndvi.tif")
    )
    return candidates[0] if candidates else None


def load_ndvi_scenes(
    inputs: DashboardInputs,
    min_valid_pct: float = 10.0,
) -> tuple[pd.DataFrame, list[str]]:
    """Read Sentinel NDVI scene statistics for all fields in the baseline window."""
    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    years_to_load = sorted(
        set(range(inputs.baseline_start, inputs.baseline_end + 1)) | {inputs.year}
    )

    for field_slug in inputs.field_slugs:
        field_root = inputs.field_roots[field_slug]
        manifest_path = field_root / "satellite" / "sentinel" / "manifest.json"
        if not manifest_path.exists():
            warnings.append(f"Sentinel manifest missing for {field_slug}.")
            continue
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(f"Sentinel manifest unreadable for {field_slug}: {exc}")
            continue

        entries_by_year = {
            int(entry.get("year")): entry
            for entry in payload.get("years", [])
            if entry.get("year") is not None
        }
        skipped_manifests = 0
        skipped_scenes = 0
        for year in years_to_load:
            entry = entries_by_year.get(year)
            if entry is None or not entry.get("scenes"):
                if year == inputs.year:
                    warnings.append(f"No Sentinel scenes for {field_slug} in {year}.")
                continue
            sentinel_year_dir = field_root / "satellite" / "sentinel" / str(year)
            for scene in entry.get("scenes", []):
                try:
                    date = pd.Timestamp(scene["scene_date"]).normalize()
                    ndvi_path = _scene_ndvi_path(
                        inputs.data_root, sentinel_year_dir, scene, date
                    )
                    if ndvi_path is None or not ndvi_path.exists():
                        skipped_scenes += 1
                        continue
                    with rasterio.open(ndvi_path) as source:
                        band = source.read(1, masked=True)
                        values = band.compressed()
                        values = values[np.isfinite(values)]
                        total = int(band.size)
                        valid = int(values.size)
                        valid_pct = 100.0 * valid / total if total else 0.0
                        if valid:
                            mean_ndvi = float(values.mean())
                            median_ndvi = float(np.median(values))
                            p95_ndvi = float(np.percentile(values, 95))
                            min_ndvi = float(values.min())
                            max_ndvi = float(values.max())
                        else:
                            mean_ndvi = median_ndvi = p95_ndvi = float("nan")
                            min_ndvi = max_ndvi = float("nan")
                        rows.append(
                            {
                                "field_slug": field_slug,
                                "year": int(year),
                                "date": date,
                                "scene_id": scene.get("scene_id"),
                                "cloud_cover": float(scene.get("cloud_cover", np.nan)),
                                "mean_ndvi": mean_ndvi,
                                "median_ndvi": median_ndvi,
                                "p95_ndvi": p95_ndvi,
                                "min_ndvi": min_ndvi,
                                "max_ndvi": max_ndvi,
                                "valid_pixels": valid,
                                "total_pixels": total,
                                "valid_pct": valid_pct,
                                "usable": bool(valid and valid_pct >= min_valid_pct),
                                "ndvi_path": str(ndvi_path),
                                "crs": str(source.crs),
                                "width": int(source.width),
                                "height": int(source.height),
                            }
                        )
                        if not valid:
                            skipped_manifests += 1
                except Exception as exc:  # pragma: no cover - defensive on bad rasters
                    warnings.append(
                        f"NDVI scene failed for {field_slug} {year}: {exc}"
                    )
        if skipped_scenes:
            warnings.append(
                f"Skipped {skipped_scenes} scene(s) with missing NDVI rasters for {field_slug}."
            )

    if not rows:
        warnings.append("No Sentinel NDVI scenes were loaded.")
        return pd.DataFrame(columns=NDVI_SCENE_COLUMNS), warnings

    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame = frame.sort_values(["field_slug", "year", "date"]).reset_index(drop=True)
    return frame, warnings


def summarize_target_year(scenes: pd.DataFrame, year: int) -> pd.DataFrame:
    """Summarize target-year NDVI per field from usable scene means."""
    columns = [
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
    ]
    if scenes.empty:
        return pd.DataFrame(columns=columns)

    target = scenes.loc[scenes["year"] == year].copy()
    records: list[dict[str, Any]] = []
    for field_slug, group in target.groupby("field_slug", sort=True):
        usable = group.loc[group["usable"]].copy()
        if usable.empty:
            usable = group.copy()
        usable = usable.sort_values("date")
        in_season = usable.loc[
            (usable["date"].dt.month >= 4) & (usable["date"].dt.month <= 10)
        ]
        if in_season.empty:
            in_season = usable
        peak_row = usable.loc[usable["mean_ndvi"].idxmax()]
        records.append(
            {
                "field_slug": field_slug,
                "ndvi_scene_count": int(len(group)),
                "ndvi_usable_scene_count": int(len(usable)),
                "ndvi_low_valid_excluded": int((~group["usable"]).sum()),
                "peak_ndvi": float(peak_row["mean_ndvi"]),
                "peak_ndvi_date": pd.Timestamp(peak_row["date"]),
                "peak_ndvi_p95": float(usable["p95_ndvi"].max()),
                "season_mean_ndvi": float(in_season["mean_ndvi"].mean()),
                "ndvi_first_scene_date": pd.Timestamp(usable["date"].min()),
                "ndvi_last_scene_date": pd.Timestamp(usable["date"].max()),
                "ndvi_coverage_months": int(usable["date"].dt.month.nunique()),
            }
        )
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(records).sort_values("field_slug").reset_index(drop=True)


def farm_ndvi_curve(scenes: pd.DataFrame, year: int) -> pd.DataFrame:
    """Return the daily farm-average NDVI across usable target-year field scenes."""
    if scenes.empty:
        return pd.DataFrame(columns=["date", "farm_mean_ndvi", "fields_reporting"])
    target = scenes.loc[(scenes["year"] == year) & (scenes["usable"])]
    if target.empty:
        target = scenes.loc[scenes["year"] == year]
    curve = (
        target.groupby("date")
        .agg(farm_mean_ndvi=("mean_ndvi", "mean"), fields_reporting=("field_slug", "nunique"))
        .reset_index()
        .sort_values("date")
    )
    return curve.reset_index(drop=True)


def summarize_all_years(scenes: pd.DataFrame) -> pd.DataFrame:
    """Summarize usable scene count and peak NDVI per field-year."""
    if scenes.empty:
        return pd.DataFrame(columns=["field_slug", "year", "usable_scene_count", "peak_ndvi"])
    usable = scenes.loc[scenes["usable"]]
    if usable.empty:
        usable = scenes
    summary = (
        usable.groupby(["field_slug", "year"])
        .agg(
            usable_scene_count=("mean_ndvi", "size"),
            peak_ndvi=("mean_ndvi", "max"),
            season_mean_ndvi=("mean_ndvi", "mean"),
        )
        .reset_index()
        .sort_values(["field_slug", "year"])
    )
    return summary.reset_index(drop=True)
