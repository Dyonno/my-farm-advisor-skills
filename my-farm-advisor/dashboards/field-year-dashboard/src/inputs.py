"""Resolve and load Sentinel NDVI, daily weather, and CDL inputs.

The module is intentionally independent of the data-pipeline path helpers so the
dashboard workflow can be imported and tested with an explicit runtime root.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import rasterio

REQUIRED_WEATHER_COLUMNS = (
    "date",
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "PRECTOTCORR",
)
WEATHER_VALUE_COLUMNS = (
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "PRECTOTCORR",
    "ALLSKY_SFC_SW_DWN",
    "RH2M",
    "WS10M",
)


@dataclass(frozen=True)
class DashboardInputs:
    """Resolved paths for one field-year dashboard."""

    data_root: Path
    grower_slug: str
    farm_slug: str
    field_slug: str
    year: int
    manifest_path: Path
    sentinel_year_dir: Path
    weather_path: Path
    cdl_path: Path
    crop_join_path: Path
    farm_weather_path: Path | None

    @property
    def farm_root(self) -> Path:
        return (
            self.data_root
            / "growers"
            / self.grower_slug
            / "farms"
            / self.farm_slug
        )

    @property
    def field_root(self) -> Path:
        return self.farm_root / "fields" / self.field_slug


def _farm_prefix(farm_slug: str) -> str:
    prefix = farm_slug.replace("-", "_")
    if prefix.endswith("_farm"):
        prefix = prefix[: -len("_farm")]
    return prefix


def resolve_inputs(
    data_root: str | Path,
    grower_slug: str,
    farm_slug: str,
    field_slug: str,
    year: int,
) -> DashboardInputs:
    """Resolve the canonical runtime paths for one field-year."""
    data_root = Path(data_root).expanduser().resolve()
    farm_root = data_root / "growers" / grower_slug / "farms" / farm_slug
    field_root = farm_root / "fields" / field_slug

    manifest_path = field_root / "satellite" / "sentinel" / "manifest.json"
    sentinel_year_dir = field_root / "satellite" / "sentinel" / str(year)
    weather_path = field_root / "weather" / "daily_weather.csv"

    tables = farm_root / "derived" / "tables"
    cdl_candidates = sorted(tables.glob(f"*_{year}_cdl.csv")) if tables.exists() else []
    if not cdl_candidates:
        cdl_candidates = sorted(tables.glob(f"*{year}*cdl*.csv")) if tables.exists() else []
    cdl_path = (
        cdl_candidates[0]
        if cdl_candidates
        else tables / f"{_farm_prefix(farm_slug)}_{year}_cdl.csv"
    )

    crop_join_path = field_root / "derived" / "tables" / "ndvi_year_crop_join.csv"
    farm_weather_candidates = sorted(tables.glob("*_weather_*.csv")) if tables.exists() else []
    farm_weather_path = farm_weather_candidates[0] if farm_weather_candidates else None

    missing = [
        path
        for path in (manifest_path, weather_path, cdl_path)
        if not Path(path).exists()
    ]
    if missing:
        raise FileNotFoundError(
            "Missing required dashboard input(s): "
            + ", ".join(str(path) for path in missing)
        )
    if not sentinel_year_dir.exists():
        raise FileNotFoundError(
            f"Sentinel year directory not found for {field_slug} {year}: {sentinel_year_dir}"
        )

    return DashboardInputs(
        data_root=data_root,
        grower_slug=grower_slug,
        farm_slug=farm_slug,
        field_slug=field_slug,
        year=year,
        manifest_path=manifest_path,
        sentinel_year_dir=sentinel_year_dir,
        weather_path=weather_path,
        cdl_path=cdl_path,
        crop_join_path=crop_join_path,
        farm_weather_path=farm_weather_path,
    )


def load_sentinel_ndvi(inputs: DashboardInputs) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load the field-year NDVI scenes listed in the Sentinel manifest."""
    payload = json.loads(inputs.manifest_path.read_text(encoding="utf-8"))
    years = payload.get("years", [])
    entry = next(
        (item for item in years if int(item.get("year", -1)) == inputs.year),
        None,
    )
    if entry is None:
        available = sorted(item.get("year") for item in years if item.get("year"))
        raise ValueError(
            f"Sentinel manifest has no {inputs.year} entry for {inputs.field_slug}; "
            f"available years: {available}"
        )

    rows: list[dict[str, Any]] = []
    for scene in entry.get("scenes", []):
        date = pd.Timestamp(scene["scene_date"]).normalize()
        raw_path = scene.get("ndvi_tif", "")
        ndvi_path = inputs.data_root / raw_path if raw_path else None
        if ndvi_path is None or not ndvi_path.exists():
            candidates = sorted(
                (inputs.sentinel_year_dir / f"sentinel_{date:%Y%m%d}").glob("*_ndvi.tif")
            )
            if not candidates:
                raise FileNotFoundError(
                    f"NDVI raster not found for scene {date.date()} in {inputs.sentinel_year_dir}"
                )
            ndvi_path = candidates[0]

        with rasterio.open(ndvi_path) as source:
            band = source.read(1, masked=True)
            values = band.compressed()
            valid = int(values.size)
            total = int(band.size)
            rows.append(
                {
                    "date": date,
                    "scene_id": scene.get("scene_id"),
                    "cloud_cover": float(scene.get("cloud_cover", np.nan)),
                    "ndvi": float(values.mean()) if valid else float("nan"),
                    "ndvi_min": float(values.min()) if valid else float("nan"),
                    "ndvi_max": float(values.max()) if valid else float("nan"),
                    "valid_pixels": valid,
                    "total_pixels": total,
                    "valid_pct": 100.0 * valid / total if total else float("nan"),
                    "ndvi_path": str(ndvi_path),
                    "crs": str(source.crs),
                    "width": int(source.width),
                    "height": int(source.height),
                }
            )

    frame = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    if frame.empty:
        raise ValueError(f"No NDVI scenes loaded for {inputs.field_slug} {inputs.year}")

    meta = {
        "status": entry.get("status"),
        "coverage_status": entry.get("coverage_status"),
        "scene_count": int(entry.get("scene_count", len(frame))),
        "coverage_months": sorted(int(month) for month in entry.get("coverage_months", [])),
        "missing_months": sorted(int(month) for month in entry.get("missing_months", [])),
        "reused": entry.get("reused"),
    }
    return frame, meta


def load_weather(inputs: DashboardInputs) -> pd.DataFrame:
    """Load the field-scoped daily weather and filter to the selected year."""
    frame = pd.read_csv(inputs.weather_path, parse_dates=["date"])
    missing = [column for column in REQUIRED_WEATHER_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(
            f"Weather input is missing required column(s): {', '.join(missing)}"
        )
    if "field_id" in frame.columns:
        frame = frame.loc[frame["field_id"].astype(str) == inputs.field_slug]
    frame = frame.loc[frame["date"].dt.year == inputs.year].copy()
    if frame.empty:
        raise ValueError(
            f"No weather rows for {inputs.field_slug} in {inputs.year}: {inputs.weather_path}"
        )
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    return frame.sort_values("date").reset_index(drop=True)


def load_cdl(inputs: DashboardInputs) -> pd.DataFrame:
    """Load the CDL composition for the field-year and recompute pixel shares."""
    frame = pd.read_csv(inputs.cdl_path)
    required = {"field_id", "year", "crop_code", "crop_name", "pixel_count"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(
            f"CDL input is missing required column(s): {', '.join(sorted(missing))}"
        )
    field_rows = frame.loc[frame["field_id"].astype(str) == inputs.field_slug]
    available = sorted(field_rows["year"].dropna().astype(int).unique().tolist())
    frame = field_rows.loc[field_rows["year"].astype(int) == inputs.year].copy()
    if frame.empty:
        raise ValueError(
            f"No CDL rows for {inputs.field_slug} in {inputs.year}; available: {available}"
        )
    total = float(frame["pixel_count"].sum())
    frame["pixel_share_pct"] = (
        100.0 * frame["pixel_count"] / total if total else np.nan
    )
    frame = frame.sort_values(
        ["pixel_count", "crop_name"], ascending=[False, True]
    ).reset_index(drop=True)
    return frame


def load_crop_join(inputs: DashboardInputs) -> dict[str, Any] | None:
    """Return the field-year row from the NDVI crop join, if present."""
    if not inputs.crop_join_path.exists():
        return None
    frame = pd.read_csv(inputs.crop_join_path)
    if "year" not in frame.columns:
        return None
    row = frame.loc[frame["year"].astype(int) == inputs.year]
    if row.empty:
        return None
    record = row.iloc[0]
    return {
        "crop_name": str(record.get("crop_name")),
        "scene_count": record.get("scene_count"),
        "composite_tif": record.get("composite_tif"),
    }


def confirm_crop(
    cdl: pd.DataFrame,
    crop_join: dict[str, Any] | None,
    min_purity_pct: float,
) -> dict[str, Any]:
    """Confirm the dominant CDL crop and compare it with the NDVI crop join."""
    dominant = cdl.iloc[0]
    purity = float(dominant["pixel_share_pct"])
    join_crop = crop_join.get("crop_name") if crop_join else None
    agreement = bool(join_crop) and str(join_crop) == str(dominant["crop_name"])

    warnings: list[str] = []
    if purity < min_purity_pct:
        warnings.append(
            f"CDL crop purity {purity:.1f}% is below the {min_purity_pct:.0f}% threshold"
        )
    if crop_join is None:
        warnings.append("NDVI crop join is missing for this field-year")
    elif not agreement:
        warnings.append(
            f"CDL says {dominant['crop_name']} but the NDVI crop join says {join_crop}"
        )

    runner_up = cdl.iloc[1] if len(cdl) > 1 else None
    return {
        "crop_code": int(dominant["crop_code"]),
        "crop_name": str(dominant["crop_name"]),
        "purity_pct": purity,
        "pixel_count": int(dominant["pixel_count"]),
        "total_pixels": int(cdl["pixel_count"].sum()),
        "runner_up": (
            {
                "crop_name": str(runner_up["crop_name"]),
                "share_pct": float(runner_up["pixel_share_pct"]),
            }
            if runner_up is not None
            else None
        ),
        "ndvi_join_crop": join_crop,
        "ndvi_join_scene_count": crop_join.get("scene_count") if crop_join else None,
        "join_agreement": agreement,
        "warnings": warnings,
        "composition": [
            {
                "crop_code": int(row["crop_code"]),
                "crop_name": str(row["crop_name"]),
                "pixel_count": int(row["pixel_count"]),
                "share_pct": float(row["pixel_share_pct"]),
            }
            for _, row in cdl.iterrows()
        ],
    }
