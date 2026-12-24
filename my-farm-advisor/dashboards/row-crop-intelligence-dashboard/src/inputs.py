"""Resolve and load canonical runtime inputs for a grower-year dashboard.

All loaders are independent of the data-pipeline path helpers so the dashboard
workflow can be imported and tested with an explicit runtime root.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pandas as pd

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
    """Resolved runtime paths and field slugs for one grower-year run."""

    data_root: Path
    grower_slug: str
    farm_slug: str
    year: int
    baseline_start: int
    baseline_end: int
    farm_root: Path
    inventory_path: Path | None
    boundaries_path: Path
    weather_path: Path | None
    cdl_path: Path | None
    crop_rotation_path: Path | None
    soil_summary_path: Path | None
    soil_fields_path: Path | None
    terrain_farm_summary_path: Path | None
    field_slugs: tuple[str, ...]
    field_roots: dict[str, Path]
    field_id_to_slug: dict[str, str]

    @property
    def baseline_years(self) -> tuple[int, ...]:
        return tuple(range(self.baseline_start, self.baseline_end + 1))


@dataclass(frozen=True)
class GrowerInputs:
    """Resolved per-farm inputs for grower-level dashboard runs.

    Each entry in ``farms`` is a fully resolved :class:`DashboardInputs` whose
    field slugs are globally unique across the grower (prefixed with the farm
    slug when the grower has more than one farm). Single-farm growers keep
    their original field slugs unchanged.
    """

    data_root: Path
    grower_slug: str
    year: int
    baseline_start: int
    baseline_end: int
    farms: tuple[DashboardInputs, ...]
    requested_farm_slug: str | None = None

    @property
    def baseline_years(self) -> tuple[int, ...]:
        return tuple(range(self.baseline_start, self.baseline_end + 1))

    @property
    def farm_slugs(self) -> tuple[str, ...]:
        return tuple(farm.farm_slug for farm in self.farms)

    @property
    def field_slugs(self) -> tuple[str, ...]:
        return tuple(slug for farm in self.farms for slug in farm.field_slugs)

    @property
    def field_roots(self) -> dict[str, Path]:
        roots: dict[str, Path] = {}
        for farm in self.farms:
            roots.update(farm.field_roots)
        return roots


def _first_existing(paths: list[Path]) -> Path | None:
    for path in paths:
        if path.exists():
            return path
    return None


def _read_inventory(path: Path) -> list[tuple[str, str]]:
    frame = pd.read_csv(path)
    if not ({"field_id", "field_slug"} & set(frame.columns)):
        return []
    slug_column = "field_slug" if "field_slug" in frame.columns else "field_id"
    id_column = "field_id" if "field_id" in frame.columns else slug_column
    pairs: list[tuple[str, str]] = []
    for _, row in frame.iterrows():
        field_slug = str(row[slug_column]).strip()
        field_id = str(row[id_column]).strip() or field_slug
        if field_slug:
            pairs.append((field_id, field_slug))
    return pairs


def _discover_field_slugs(
    farm_root: Path, inventory_path: Path | None
) -> tuple[list[str], dict[str, str]]:
    pairs: list[tuple[str, str]] = []
    if inventory_path is not None and inventory_path.exists():
        try:
            pairs = _read_inventory(inventory_path)
        except Exception:
            pairs = []

    if not pairs:
        fields_dir = farm_root / "fields"
        if fields_dir.exists():
            pairs = [(p.name, p.name) for p in sorted(fields_dir.iterdir()) if p.is_dir()]

    slugs: list[str] = []
    id_to_slug: dict[str, str] = {}
    for field_id, field_slug in pairs:
        if field_slug not in slugs:
            slugs.append(field_slug)
        id_to_slug[field_slug] = field_slug
        id_to_slug[field_id] = field_slug
    return slugs, id_to_slug


def resolve_inputs(
    data_root: str | Path,
    grower_slug: str,
    farm_slug: str,
    year: int,
    baseline_start: int = 2021,
    baseline_end: int = 2025,
) -> DashboardInputs:
    """Resolve canonical runtime paths for a grower-year dashboard run."""
    data_root = Path(data_root).expanduser().resolve()
    farm_root = data_root / "growers" / grower_slug / "farms" / farm_slug
    if not farm_root.exists():
        raise FileNotFoundError(f"Farm runtime root not found: {farm_root}")
    if baseline_start > baseline_end:
        raise ValueError("baseline_start must be <= baseline_end")

    inventory_path = farm_root / "manifests" / "field-inventory.csv"
    inventory_path = inventory_path if inventory_path.exists() else None
    boundaries_path = farm_root / "boundary" / "field_boundaries.geojson"
    if not boundaries_path.exists():
        raise FileNotFoundError(f"Field boundaries GeoJSON not found: {boundaries_path}")

    field_slugs, id_to_slug = _discover_field_slugs(farm_root, inventory_path)
    if not field_slugs:
        raise ValueError(f"No field slugs found for {grower_slug}/{farm_slug}")

    tables = farm_root / "derived" / "tables"
    table_candidates = sorted(tables.glob("*.csv")) if tables.exists() else []

    weather_candidates = [p for p in table_candidates if "weather" in p.name.lower()]
    weather_path = weather_candidates[0] if weather_candidates else None

    cdl_candidates = sorted(
        tables.glob("*full_composition*.csv")
        if tables.exists()
        else []
    )
    if not cdl_candidates:
        cdl_candidates = [
            p for p in table_candidates if "cdl" in p.name.lower() and "rotation" not in p.name.lower()
        ]
    cdl_path = cdl_candidates[0] if cdl_candidates else None

    rotation_candidates = [
        p for p in table_candidates if "crop_rotation" in p.name.lower()
    ]
    crop_rotation_path = rotation_candidates[0] if rotation_candidates else None

    soil_candidates = [
        p for p in table_candidates if "ssurgo_summary" in p.name.lower()
    ]
    soil_summary_path = soil_candidates[0] if soil_candidates else None
    soil_fields_candidates = [
        p for p in table_candidates if "fields_soil" in p.name.lower()
    ]
    soil_fields_path = soil_fields_candidates[0] if soil_fields_candidates else None

    terrain_candidates = [
        p for p in table_candidates if "dem_summary" in p.name.lower()
    ]
    terrain_farm_summary_path = terrain_candidates[0] if terrain_candidates else None

    field_roots = {slug: farm_root / "fields" / slug for slug in field_slugs}

    return DashboardInputs(
        data_root=data_root,
        grower_slug=grower_slug,
        farm_slug=farm_slug,
        year=year,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        farm_root=farm_root,
        inventory_path=inventory_path,
        boundaries_path=boundaries_path,
        weather_path=weather_path,
        cdl_path=cdl_path,
        crop_rotation_path=crop_rotation_path,
        soil_summary_path=soil_summary_path,
        soil_fields_path=soil_fields_path,
        terrain_farm_summary_path=terrain_farm_summary_path,
        field_slugs=tuple(field_slugs),
        field_roots=field_roots,
        field_id_to_slug=id_to_slug,
    )


def discover_farm_slugs(data_root: str | Path, grower_slug: str) -> list[str]:
    """Return sorted farm slugs found under a grower in the runtime tree."""
    farms_dir = (
        Path(data_root).expanduser().resolve()
        / "growers"
        / grower_slug
        / "farms"
    )
    if not farms_dir.exists():
        raise FileNotFoundError(f"Grower farms directory not found: {farms_dir}")
    slugs = sorted(path.name for path in farms_dir.iterdir() if path.is_dir())
    if not slugs:
        raise ValueError(f"No farms found for grower {grower_slug} under {farms_dir}")
    return slugs


def _scope_farm_inputs(
    farm_inputs: DashboardInputs, farm_slug: str
) -> DashboardInputs:
    """Prefix field slugs with the farm slug so multi-farm keys stay unique."""
    def scoped(slug: str) -> str:
        return f"{farm_slug}/{slug}"

    mapping: dict[str, str] = {}
    for key, value in farm_inputs.field_id_to_slug.items():
        mapping[key] = scoped(value)
        mapping[value] = scoped(value)
    return replace(
        farm_inputs,
        field_slugs=tuple(scoped(slug) for slug in farm_inputs.field_slugs),
        field_roots={
            scoped(slug): root for slug, root in farm_inputs.field_roots.items()
        },
        field_id_to_slug=mapping,
    )


def resolve_grower_inputs(
    data_root: str | Path,
    grower_slug: str,
    year: int,
    farm_slug: str | None = None,
    baseline_start: int = 2021,
    baseline_end: int = 2025,
) -> GrowerInputs:
    """Resolve all farms (or one selected farm) for a grower-year run.

    With ``farm_slug`` omitted, every discovered farm under the grower is
    included so the dashboard covers all fields the grower operates.
    """
    data_root_path = Path(data_root).expanduser().resolve()
    if baseline_start > baseline_end:
        raise ValueError("baseline_start must be <= baseline_end")
    if farm_slug:
        farm_slugs = [farm_slug]
    else:
        farm_slugs = discover_farm_slugs(data_root_path, grower_slug)
    prefix = len(farm_slugs) > 1
    farms: list[DashboardInputs] = []
    for slug in farm_slugs:
        farm_inputs = resolve_inputs(
            data_root=data_root_path,
            grower_slug=grower_slug,
            farm_slug=slug,
            year=year,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
        )
        if prefix:
            farm_inputs = _scope_farm_inputs(farm_inputs, slug)
        farms.append(farm_inputs)
    return GrowerInputs(
        data_root=data_root_path,
        grower_slug=grower_slug,
        year=int(year),
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        farms=tuple(farms),
        requested_farm_slug=farm_slug,
    )


def _normalize_field_key(frame: pd.DataFrame, inputs: DashboardInputs) -> pd.DataFrame:
    """Ensure loaded tables carry a canonical `field_slug` column."""
    frame = frame.copy()
    if "field_slug" in frame.columns:
        column = "field_slug"
    elif "field_id" in frame.columns:
        column = "field_id"
    else:
        return frame
    mapped = frame[column].astype(str).map(inputs.field_id_to_slug)
    frame["field_slug"] = mapped.where(mapped.notna(), frame[column].astype(str))
    return frame


def load_boundaries(inputs: DashboardInputs) -> dict[str, Any]:
    """Load the farm field-boundary FeatureCollection."""
    return json.loads(inputs.boundaries_path.read_text(encoding="utf-8"))


def load_field_metadata(
    inputs: DashboardInputs, boundaries: dict[str, Any]
) -> pd.DataFrame:
    """Build one metadata row per field from boundaries and inventory."""
    features = boundaries.get("features", [])
    by_id: dict[str, dict[str, Any]] = {}
    for feature in features:
        props = feature.get("properties", {})
        for key in ("field_id", "field_slug"):
            value = props.get(key)
            if value is not None:
                by_id[str(value)] = feature

    rows: list[dict[str, Any]] = []
    for slug in inputs.field_slugs:
        feature = by_id.get(slug)
        if feature is None:
            # Try the inventory alias (field_id) when the slug is not the key.
            for alias, mapped in inputs.field_id_to_slug.items():
                if mapped == slug and alias in by_id:
                    feature = by_id[alias]
                    break
        props = feature.get("properties", {}) if feature else {}
        boundary_id = str(
            props.get("field_id", props.get("field_slug", slug))
        )
        rows.append(
            {
                "field_slug": slug,
                "field_id": str(props.get("field_id", slug)),
                "boundary_id": boundary_id,
                "area_acres": float(props.get("area_acres", float("nan"))),
                "area_ha_est": float(props.get("area_ha_est", float("nan"))),
                "county": props.get("county", ""),
                "state": props.get("state", ""),
                "country": props.get("country", ""),
                "boundary_crop": props.get("crop", ""),
                "boundary_year": props.get("year", ""),
                "has_boundary": feature is not None,
            }
        )
    frame = pd.DataFrame(rows)
    frame["area_acres"] = pd.to_numeric(frame["area_acres"], errors="coerce")
    return frame


def _derive_from_field_tables(
    inputs: DashboardInputs, relative_path: str
) -> pd.DataFrame | None:
    frames: list[pd.DataFrame] = []
    for slug, field_root in inputs.field_roots.items():
        path = field_root / relative_path
        if not path.exists():
            continue
        try:
            frame = pd.read_csv(path)
        except Exception:
            continue
        if frame.empty:
            continue
        if "field_slug" not in frame.columns:
            frame["field_slug"] = slug
        frames.append(frame)
    if not frames:
        return None
    combined = pd.concat(frames, ignore_index=True)
    return _normalize_field_key(combined, inputs)


def load_soil_summary(inputs: DashboardInputs) -> tuple[pd.DataFrame, list[str]]:
    """Load farm-level SSURGO summaries, filling any gaps from field tables."""
    warnings: list[str] = []
    frame: pd.DataFrame | None = None
    if inputs.soil_summary_path is not None:
        frame = pd.read_csv(inputs.soil_summary_path)
        frame = _normalize_field_key(frame, inputs)
    if frame is None or frame.empty:
        frame = _derive_from_field_tables(
            inputs, "soil/ssurgo_summary.csv"
        )
        if frame is not None and not frame.empty:
            warnings.append("Used per-field soil summaries; farm soil summary table unavailable.")
        else:
            warnings.append("SSURGO soil summary data not found.")
            return pd.DataFrame(columns=["field_slug"]), warnings

    present = set(frame["field_slug"].astype(str))
    missing = [slug for slug in inputs.field_slugs if slug not in present]
    if missing:
        fallback = _derive_from_field_tables(inputs, "soil/ssurgo_summary.csv")
        if fallback is not None:
            fill = fallback.loc[fallback["field_slug"].isin(missing)]
            if not fill.empty:
                frame = pd.concat([frame, fill], ignore_index=True)
                warnings.append(
                    "Filled soil summaries for missing farm rows: " + ", ".join(missing)
                )
    for slug in inputs.field_slugs:
        if slug not in set(frame["field_slug"].astype(str)):
            warnings.append(f"Soil summary missing for {slug}.")
    return frame.reset_index(drop=True), warnings


def _load_per_field_terrain(inputs: DashboardInputs) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for slug, field_root in inputs.field_roots.items():
        candidates = [
            field_root / "derived" / "tables" / "dem_terrain_summary.csv",
            field_root / "terrain" / "dem_terrain_summary.csv",
        ]
        path = _first_existing(candidates)
        if path is None:
            continue
        try:
            frame = pd.read_csv(path)
        except Exception:
            continue
        if frame.empty:
            continue
        frame = frame.iloc[[0]].copy()
        frame["field_slug"] = slug
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=["field_slug"])
    return pd.concat(frames, ignore_index=True)


def load_terrain_summary(inputs: DashboardInputs) -> tuple[pd.DataFrame, list[str]]:
    """Load per-field terrain summaries, falling back to the farm summary table."""
    warnings: list[str] = []
    per_field = _load_per_field_terrain(inputs)
    farm_frame = pd.DataFrame(columns=["field_slug"])
    if inputs.terrain_farm_summary_path is not None:
        farm_frame = pd.read_csv(inputs.terrain_farm_summary_path)
        farm_frame = _normalize_field_key(farm_frame, inputs)

    if per_field.empty and farm_frame.empty:
        warnings.append("DEM/terrain summary data not found.")
        return pd.DataFrame(columns=["field_slug"]), warnings

    if per_field.empty and not farm_frame.empty:
        frame = farm_frame
        warnings.append("Used farm DEM summary; per-field terrain summaries unavailable.")
    elif farm_frame.empty:
        frame = per_field
    else:
        # Prefer per-field summaries because they carry slope percentiles and
        # risk-proxy columns absent from the rolled-up farm table.
        preferred = set(per_field["field_slug"].astype(str))
        missing = farm_frame.loc[~farm_frame["field_slug"].astype(str).isin(preferred)].copy()
        frame = pd.concat([per_field, missing], ignore_index=True)

    for slug in inputs.field_slugs:
        if slug not in set(frame["field_slug"].astype(str)):
            warnings.append(f"Terrain summary missing for {slug}.")
    return frame.reset_index(drop=True), warnings


def load_weather(inputs: DashboardInputs) -> tuple[pd.DataFrame, list[str]]:
    """Load sparse daily weather and restrict to the baseline year window."""
    warnings: list[str] = []
    frame: pd.DataFrame | None = None
    if inputs.weather_path is not None:
        frame = pd.read_csv(inputs.weather_path, parse_dates=["date"])
        frame = _normalize_field_key(frame, inputs)
    else:
        derived = _derive_from_field_tables(inputs, "weather/daily_weather.csv")
        if derived is not None and not derived.empty:
            derived["date"] = pd.to_datetime(derived["date"], errors="coerce")
            frame = derived
            warnings.append("Used per-field daily weather; farm weather table unavailable.")
    if frame is None or frame.empty:
        warnings.append("Daily weather data not found.")
        return pd.DataFrame(columns=["field_slug", "date", *REQUIRED_WEATHER_COLUMNS[1:]]), warnings

    missing = [column for column in REQUIRED_WEATHER_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(
            f"Weather input is missing required column(s): {', '.join(missing)}"
        )
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    keep_years = set(range(inputs.baseline_start, inputs.baseline_end + 1)) | {inputs.year}
    frame = frame.loc[frame["date"].dt.year.isin(keep_years)].copy()
    for column in WEATHER_VALUE_COLUMNS:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.sort_values(["field_slug", "date"]).reset_index(drop=True)
    for slug in inputs.field_slugs:
        if slug not in set(frame["field_slug"].astype(str)):
            warnings.append(f"Weather data missing for {slug}.")
    return frame, warnings


def load_cdl(inputs: DashboardInputs) -> tuple[pd.DataFrame, list[str]]:
    """Load CDL crop-composition rows for the grower's fields."""
    warnings: list[str] = []
    if inputs.cdl_path is None:
        warnings.append("CDL crop composition table not found.")
        return pd.DataFrame(
            columns=["field_slug", "year", "crop_code", "crop_name", "pixel_count", "pct"]
        ), warnings
    frame = pd.read_csv(inputs.cdl_path)
    frame = _normalize_field_key(frame, inputs)
    required = {"field_slug", "year", "crop_code", "crop_name", "pixel_count"}
    missing = required - set(frame.columns)
    if missing:
        warnings.append(
            "CDL table missing required column(s): " + ", ".join(sorted(missing))
        )
        return pd.DataFrame(columns=sorted(required)), warnings

    # If a concatenated yearly file is supplied, keep only rows belonging to
    # the grower's fields and years covered by the baseline/target window.
    frame["year"] = pd.to_numeric(frame["year"], errors="coerce").astype("Int64")
    frame = frame.loc[frame["field_slug"].isin(inputs.field_slugs)].copy()
    if frame.empty:
        warnings.append("CDL table has no rows for discovered fields.")
    for slug in inputs.field_slugs:
        if slug not in set(frame["field_slug"].astype(str)):
            warnings.append(f"CDL crop composition missing for {slug}.")
    return frame.reset_index(drop=True), warnings


def load_crop_rotation(inputs: DashboardInputs) -> tuple[pd.DataFrame, list[str]]:
    """Load the heuristic rotation outlook table when available."""
    warnings: list[str] = []
    if inputs.crop_rotation_path is None:
        warnings.append("Crop rotation outlook table not found.")
        return pd.DataFrame(columns=["field_slug"]), warnings
    frame = pd.read_csv(inputs.crop_rotation_path)
    frame = _normalize_field_key(frame, inputs)
    return frame.reset_index(drop=True), warnings


def load_farm_metadata(inputs: DashboardInputs) -> dict[str, Any]:
    """Load optional grower/farm JSON metadata."""
    payload: dict[str, Any] = {}
    farm_json = inputs.farm_root / "farm.json"
    if farm_json.exists():
        try:
            payload["farm"] = json.loads(farm_json.read_text(encoding="utf-8"))
        except Exception:
            payload["farm"] = {}
    grower_json = inputs.farm_root.parent.parent / "grower.json"
    if grower_json.exists():
        try:
            payload["grower"] = json.loads(grower_json.read_text(encoding="utf-8"))
        except Exception:
            payload["grower"] = {}
    return payload
