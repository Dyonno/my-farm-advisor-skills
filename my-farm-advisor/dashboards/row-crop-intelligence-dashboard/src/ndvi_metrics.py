"""Load Sentinel NDVI scenes and derive crop-aware canopy performance metrics.

NDVI values are scene-level field means from masked Sentinel-2 rasters.  The
extra canopy metrics below are deliberately conservative: values that require
post-peak observations are suppressed when those observations do not exist, and
an explicit observation-confidence rating travels with every field so sparse
scene cadence is visible in charts, tables and hypothesis tests.
"""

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

CANOPY_PERSISTENCE_FRACTION = 0.80
SEASON_START_MONTH = 4
SEASON_END_MONTH = 10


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


def _interp_days(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Daily interpolation inside the observed window; never extrapolates."""
    dates = frame["date"].to_numpy(dtype="datetime64[ns]")
    values = frame["mean_ndvi"].to_numpy(dtype=float)
    if len(frame) == 0:
        return np.array([], dtype="datetime64[ns]"), np.array([], dtype=float)
    if len(frame) == 1:
        return dates.copy(), values.copy()
    order = np.argsort(dates)
    dates, values = dates[order], values[order]
    calendar = np.arange(dates[0], dates[-1] + np.timedelta64(1, "D"), dtype="datetime64[D]").astype("datetime64[ns]")
    x = (dates - dates[0]) / np.timedelta64(1, "D")
    grid = (calendar - dates[0]) / np.timedelta64(1, "D")
    return calendar, np.interp(grid.astype(float), x.astype(float), values)


def _observation_confidence(
    usable: pd.DataFrame,
    in_season: pd.DataFrame,
    peak_date: pd.Timestamp,
    excluded_low_valid: int,
) -> tuple[str, float, str, dict[str, Any]]:
    """Return rating, 0-100 score, reason, and diagnostic components."""
    count = int(len(usable))
    if count:
        span_days = int((usable["date"].max() - usable["date"].min()).days)
        before_peak = int((usable["date"] < peak_date).sum())
        after_peak = int((usable["date"] > peak_date).sum())
        bracketed = before_peak > 0 and after_peak > 0
        valid_pct_median = (
            float(pd.to_numeric(usable.get("valid_pct"), errors="coerce").median())
            if "valid_pct" in usable.columns
            else 100.0
        )
        if not np.isfinite(valid_pct_median):
            valid_pct_median = 100.0
    else:
        span_days = 0
        before_peak = after_peak = 0
        bracketed = False
        valid_pct_median = 0.0

    score = 0.0
    score += min(40.0, 40.0 * count / 8.0)  # 8+ usable scenes earns full cadence points
    score += min(25.0, 25.0 * span_days / 150.0)  # 5-month observed window
    score += 10.0 if before_peak > 0 else 0.0
    score += 10.0 if after_peak > 0 else 0.0
    score += min(15.0, 15.0 * max(0.0, min(100.0, valid_pct_median)) / 100.0)
    score = round(float(min(100.0, max(0.0, score))), 1)

    reasons: list[str] = []
    if count < 5:
        rating = "Low"
        reasons.append(f"only {count} usable scene(s)")
    elif count < 7:
        rating = "Medium"
        reasons.append(f"{count} usable scenes")
    else:
        rating = "High"
        reasons.append(f"{count} usable scenes")
    if span_days < 75:
        if rating == "High":
            rating = "Medium"
        reasons.append(f"observed window {span_days} days")
    if not bracketed:
        if rating == "High":
            rating = "Medium"
        elif rating == "Medium" and count < 7:
            rating = "Low"
        reasons.append("peak is not bracketed by scenes before and after")
    if valid_pct_median < 65:
        rating = "Low" if valid_pct_median < 50 else ("Medium" if rating == "High" else rating)
        reasons.append(f"median valid pixel coverage {valid_pct_median:.0f}%")
    if excluded_low_valid:
        reasons.append(f"{excluded_low_valid} low-valid scene(s) excluded")
    if rating == "Low" and count >= 5:
        # Sparse cadence or a missing post-peak scene must cap confidence.
        pass
    diagnostic = {
        "usable_scenes": count,
        "observed_span_days": span_days,
        "scenes_before_peak": before_peak,
        "scenes_after_peak": after_peak,
        "peak_bracketed": bool(bracketed),
        "median_valid_pct": round(float(valid_pct_median), 1),
        "low_valid_excluded": int(excluded_low_valid),
    }
    return rating, score, "; ".join(reasons), diagnostic


def summarize_target_year(scenes: pd.DataFrame, year: int) -> pd.DataFrame:
    """Summarize target-year canopy performance and observation confidence per field."""
    columns = [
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
    ]
    if scenes.empty:
        return pd.DataFrame(columns=columns)

    target = scenes.loc[scenes["year"] == year].copy()
    records: list[dict[str, Any]] = []
    for field_slug, group in target.groupby("field_slug", sort=True):
        usable = group.loc[group["usable"]].copy()
        if usable.empty:
            usable = group.copy()
        usable = usable.sort_values("date").reset_index(drop=True)
        in_season = usable.loc[
            usable["date"].dt.month.between(SEASON_START_MONTH, SEASON_END_MONTH)
        ]
        if in_season.empty:
            in_season = usable
        in_season = in_season.sort_values("date").reset_index(drop=True)
        peak_row = usable.loc[usable["mean_ndvi"].idxmax()]
        peak_date = pd.Timestamp(peak_row["date"])
        peak_ndvi = float(peak_row["mean_ndvi"])

        # Daily interpolation is confined to the observed first-to-last window.
        grid, interp = _interp_days(in_season)
        if len(grid) >= 2:
            integral = float(np.sum((interp[:-1] + interp[1:]) / 2.0))
        elif len(grid) == 1:
            integral = float(interp[0])
        else:
            integral = float("nan")

        post = in_season.loc[in_season["date"] > peak_date].copy()
        post_count = int(len(post))
        decline = float("nan")
        decline_30d = float("nan")
        post_days = 0
        if post_count > 0:
            last_row = post.iloc[-1]
            post_days = int((pd.Timestamp(last_row["date"]) - peak_date).days)
            decline = float(peak_ndvi - float(last_row["mean_ndvi"]))
            if post_days > 0:
                decline_30d = float(decline / post_days * 30.0)

        persistence_days = float("nan")
        persistence_censored = False
        if post_count > 0 and peak_ndvi > 0 and len(grid) >= 1:
            threshold = peak_ndvi * CANOPY_PERSISTENCE_FRACTION
            peak_ts = np.datetime64(peak_date)
            post_grid = grid[grid >= peak_ts]
            post_values = interp[grid >= peak_ts]
            below = np.where(post_values < threshold)[0]
            if len(below):
                crossing = int(below[0])
                if crossing > 0:
                    d0 = (post_grid[crossing - 1] - peak_ts) / np.timedelta64(1, "D")
                    d1 = (post_grid[crossing] - peak_ts) / np.timedelta64(1, "D")
                    v0 = float(post_values[crossing - 1])
                    v1 = float(post_values[crossing])
                    frac = 0.0 if v0 == v1 else (v0 - threshold) / (v0 - v1)
                    persistence_days = float(d0 + frac * (d1 - d0))
                else:
                    persistence_days = 0.0
            else:
                persistence_days = float((post_grid[-1] - peak_ts) / np.timedelta64(1, "D"))
                persistence_censored = True

        rating, conf_score, conf_reason, diagnostic = _observation_confidence(
            usable,
            in_season,
            peak_date,
            int((~group["usable"]).sum()),
        )
        if post_count >= 2:
            post_status = "sufficient_post_peak_observations"
        elif post_count == 1:
            post_status = "single_post_peak_observation"
        else:
            post_status = "no_post_peak_observation"

        flags: list[str] = []
        if rating == "Low":
            flags.append("low observation confidence")
        if post_count == 0:
            flags.append("post-peak decline and persistence suppressed (no post-peak scene)")
        elif post_count == 1:
            flags.append("post-peak decline flagged (single post-peak scene)")
        if usable["date"].dt.month.nunique() < 5:
            flags.append("narrow seasonal window")

        # Low-confidence fields retain peak/integral context but their derived
        # post-peak decline and persistence are suppressed so they cannot drive
        # production triggers or be read as comparable measurements.
        if rating == "Low":
            post_status = "suppressed_low_confidence"
            decline = float("nan")
            decline_30d = float("nan")
            persistence_days = float("nan")
            persistence_censored = False
            flags.append(
                "post-peak decline and persistence suppressed (low observation confidence)"
            )

        records.append(
            {
                "field_slug": field_slug,
                "ndvi_scene_count": int(len(group)),
                "ndvi_usable_scene_count": int(len(usable)),
                "ndvi_low_valid_excluded": int((~group["usable"]).sum()),
                "peak_ndvi": peak_ndvi,
                "peak_ndvi_date": peak_date,
                "peak_ndvi_p95": float(usable["p95_ndvi"].max())
                if "p95_ndvi" in usable.columns
                else np.nan,
                "season_mean_ndvi": float(in_season["mean_ndvi"].mean()),
                "seasonal_ndvi_integral": integral,
                "post_peak_ndvi_decline": decline,
                "post_peak_decline_per_30d": decline_30d,
                "post_peak_scene_count": post_count,
                "post_peak_days": post_days,
                "canopy_persistence_days": persistence_days,
                "canopy_persistence_censored": bool(persistence_censored),
                "ndvi_first_scene_date": pd.Timestamp(usable["date"].min()),
                "ndvi_last_scene_date": pd.Timestamp(usable["date"].max()),
                "ndvi_coverage_months": int(usable["date"].dt.month.nunique()),
                "observation_confidence": rating,
                "observation_confidence_score": conf_score,
                "observation_confidence_reason": conf_reason,
                "post_peak_metric_status": post_status,
                "canopy_metric_flags": "; ".join(flags),
                "ndvi_median_valid_pct": diagnostic["median_valid_pct"],
            }
        )
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(records).sort_values("field_slug").reset_index(drop=True)


def add_crop_relative_metrics(fields: pd.DataFrame) -> pd.DataFrame:
    """Attach within-crop benchmarks, ranks, and deviation metrics.

    Medians are computed across fields sharing the same dominant 2023 crop.
    Rankings are explicitly within crop; fields in one-field crops are marked
    descriptive-only rather than being compared with unrelated crops.
    """
    output = fields.copy()
    if output.empty:
        for column in (
            "crop_field_count",
            "crop_peak_median",
            "crop_season_mean_median",
            "crop_peak_ndvi_dev",
            "crop_season_mean_ndvi_dev",
            "crop_peak_rank",
            "crop_performance_label",
            "crop_benchmark_available",
        ):
            output[column] = pd.Series(dtype="float64" if column not in {"crop_performance_label"} else "object")
        return output

    crop = output.get("crop_name", pd.Series("Unknown", index=output.index)).fillna("Unknown").astype(str)
    output["crop_field_count"] = crop.map(crop.value_counts()).astype(int)
    peak_med = output.groupby(crop)["peak_ndvi"].transform("median")
    mean_med = output.groupby(crop)["season_mean_ndvi"].transform("median")
    output["crop_peak_median"] = peak_med
    output["crop_season_mean_median"] = mean_med
    output["crop_peak_ndvi_dev"] = output["peak_ndvi"] - peak_med
    output["crop_season_mean_ndvi_dev"] = output["season_mean_ndvi"] - mean_med
    output["crop_peak_rank"] = (
        output.groupby(crop)["peak_ndvi"].rank(ascending=False, method="min").astype(float)
    )
    output["crop_benchmark_available"] = output["crop_field_count"] >= 2
    labels: list[str] = []
    for _, row in output.iterrows():
        count = int(row["crop_field_count"])
        crop_name = str(row["crop_name"])
        dev = row.get("crop_peak_ndvi_dev")
        if not np.isfinite(pd.to_numeric(dev, errors="coerce")):
            labels.append("No canopy observation")
        elif crop_name.lower() == "corn" and count <= 3:
            labels.append("Descriptive only (small corn sample)")
        elif count < 3:
            labels.append("Descriptive only")
        elif dev >= 0.025:
            labels.append("Above crop median")
        elif dev <= -0.025:
            labels.append("Below crop median")
        else:
            labels.append("Near crop median")
    output["crop_performance_label"] = labels
    return output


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
