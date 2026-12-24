"""Within-field Sentinel NDVI spatial structure and persistence metrics.

Per-scene pixel distributions (median, p10, p90, IQR and share of area below a
crop-relative canopy benchmark) are calculated only when a field's usable
target-year scenes share the same raster grid.  Persistent low-performing area
is defined across canopy-developed observations and is reported separately
from low area that appears only after the observed peak (stress-induced).
"""

from __future__ import annotations

import warnings as warnings_module
from typing import Any

import numpy as np
import pandas as pd
import rasterio

CROP_BENCHMARK_FRACTION = 0.80
DEVELOPED_CANOPY_FRACTION = 0.65
PERSISTENT_LOW_THRESHOLD = 0.60
MIN_PERSISTENCE_OBS = 3
SURFACE_SIZE = 28


def _block_mean(array: np.ndarray, size: int = SURFACE_SIZE) -> list[list[float | None]]:
    """Downsample a 2-D array to a compact display grid, preserving NaNs."""
    height, width = array.shape
    rows = min(size, height)
    cols = min(size, width)
    output: list[list[float | None]] = []
    row_edges = np.linspace(0, height, rows + 1).astype(int)
    col_edges = np.linspace(0, width, cols + 1).astype(int)
    for r in range(rows):
        values_row: list[float | None] = []
        for c in range(cols):
            block = array[
                row_edges[r] : row_edges[r + 1],
                col_edges[c] : col_edges[c + 1],
            ]
            finite = block[np.isfinite(block)]
            values_row.append(float(finite.mean()) if finite.size else None)
        output.append(values_row)
    return output


def _grid_signature(source: rasterio.DatasetReader) -> tuple[Any, ...]:
    return (
        source.width,
        source.height,
        str(source.crs),
        tuple(round(float(value), 10) for value in source.transform[:6]),
    )


def compute_spatial_metrics(
    scenes: pd.DataFrame,
    fields: pd.DataFrame,
    year: int,
    *,
    benchmark_fraction: float = CROP_BENCHMARK_FRACTION,
    min_obs: int = MIN_PERSISTENCE_OBS,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, dict[str, Any]], list[str]]:
    """Compute per-scene and per-field spatial NDVI metrics from retained rasters."""
    warnings: list[str] = []
    scene_columns = [
        "field_slug",
        "date",
        "scene_id",
        "spatial_median_ndvi",
        "spatial_p10_ndvi",
        "spatial_p90_ndvi",
        "spatial_iqr_ndvi",
        "crop_benchmark_ndvi",
        "pct_below_crop_benchmark",
        "valid_pixels",
        "valid_pct",
        "developed_canopy_scene",
        "above_peak",
    ]
    field_columns = [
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
    ]
    if scenes.empty or fields.empty:
        return (
            pd.DataFrame(columns=scene_columns),
            pd.DataFrame(columns=field_columns),
            {},
            warnings,
        )

    target = scenes.loc[
        (scenes["year"] == int(year)) & (scenes["usable"].astype(bool))
    ].copy()
    field_lookup = fields.set_index("field_slug")
    scene_rows: list[dict[str, Any]] = []
    field_rows: list[dict[str, Any]] = []
    surfaces: dict[str, dict[str, Any]] = {}

    for slug, group in target.groupby("field_slug", sort=True):
        if slug not in field_lookup.index:
            continue
        row = field_lookup.loc[slug]
        crop_peak_median = pd.to_numeric(row.get("crop_peak_median"), errors="coerce")
        peak_ndvi = pd.to_numeric(row.get("peak_ndvi"), errors="coerce")
        benchmark = (
            float(crop_peak_median) * benchmark_fraction
            if np.isfinite(crop_peak_median)
            else float(peak_ndvi) * benchmark_fraction
            if np.isfinite(peak_ndvi)
            else np.nan
        )
        peak_date = pd.to_datetime(row.get("peak_ndvi_date"), errors="coerce")
        group = group.sort_values("date")
        arrays: list[np.ndarray] = []
        records: list[dict[str, Any]] = []
        aligned = True
        transform = None
        crs = None
        scene_transform = None
        scene_crs = None
        for _, scene in group.iterrows():
            path = str(scene.get("ndvi_path", "") or "")
            if not path:
                aligned = False
                break
            try:
                with rasterio.open(path) as source:
                    scene_transform = source.transform
                    scene_crs = str(source.crs)
                    data = source.read(1).astype("float32")
                    nodata = source.nodata
                    if nodata is not None and np.isfinite(nodata):
                        data = np.where(data == nodata, np.nan, data)
                    data = np.where(np.isfinite(data), data, np.nan)
                    # Sentinel NDVI nodata is often stored as a negative fill value.
                    data = np.where((data < -1.0) | (data > 1.0), np.nan, data)
            except Exception as exc:
                warnings.append(f"Spatial NDVI raster unreadable for {slug}: {exc}")
                aligned = False
                break
            if transform is None:
                transform = scene_transform
                crs = scene_crs
            elif (
                data.shape != arrays[0].shape
                or str(scene_crs) != str(crs)
                or any(
                    abs(float(a) - float(b)) > 1e-9
                    for a, b in zip(scene_transform[:6], transform[:6])
                )
            ):
                aligned = False
                break
            arrays.append(data)
            finite = data[np.isfinite(data)]
            if finite.size:
                p10, median, p90 = np.percentile(finite, [10, 50, 90])
                pct_below = (
                    100.0 * float((finite < benchmark).mean())
                    if np.isfinite(benchmark)
                    else np.nan
                )
            else:
                p10 = median = p90 = pct_below = np.nan
            developed = bool(
                np.isfinite(peak_ndvi)
                and np.isfinite(scene.get("mean_ndvi"))
                and float(scene["mean_ndvi"]) >= DEVELOPED_CANOPY_FRACTION * float(peak_ndvi)
                and bool(row.get("crop_benchmark_available", True))
            )
            above_peak = bool(
                pd.notna(peak_date)
                and pd.notna(scene.get("date"))
                and pd.Timestamp(scene["date"]) > pd.Timestamp(peak_date)
            )
            records.append(
                {
                    "field_slug": slug,
                    "date": pd.Timestamp(scene["date"]).normalize(),
                    "scene_id": scene.get("scene_id"),
                    "spatial_median_ndvi": float(median),
                    "spatial_p10_ndvi": float(p10),
                    "spatial_p90_ndvi": float(p90),
                    "spatial_iqr_ndvi": float(p90 - p10) if np.isfinite(p10) else np.nan,
                    "crop_benchmark_ndvi": float(benchmark) if np.isfinite(benchmark) else np.nan,
                    "pct_below_crop_benchmark": float(pct_below),
                    "valid_pixels": int(finite.size),
                    "valid_pct": 100.0 * finite.size / finite_data_size(data),
                    "developed_canopy_scene": developed,
                    "above_peak": above_peak,
                }
            )

        # Guard against misaligned grids before stacking.
        if aligned and len(arrays) >= 2:
            first = arrays[0]
            aligned = all(array.shape == first.shape for array in arrays)
        if not aligned or not arrays:
            warnings.append(
                f"Spatial NDVI persistence unavailable for {slug}: usable scenes do not share an aligned grid."
            )
            scene_rows.extend(records)
            field_rows.append(
                {
                    "field_slug": slug,
                    "spatial_available": False,
                    "spatial_scene_count": len(records),
                    "spatial_developed_scene_count": sum(
                        bool(item["developed_canopy_scene"]) for item in records
                    ),
                    "spatial_persistence_confidence": "Unavailable",
                    "spatial_confidence_reason": "usable scenes do not share a common raster grid",
                }
            )
            continue

        stack = np.stack(arrays, axis=0)  # time, rows, cols
        valid_any = np.any(np.isfinite(stack), axis=0)
        finite_stack = np.where(np.isfinite(stack), stack, np.nan)
        developed_mask = np.array(
            [bool(item["developed_canopy_scene"]) for item in records], dtype=bool
        )
        above_mask = np.array([bool(item["above_peak"]) for item in records], dtype=bool)
        pre_mask = ~above_mask

        # Canopy-developed observations are the comparable window for persistence.
        qualifying_idx = np.where(developed_mask)[0]
        if qualifying_idx.size == 0:
            qualifying_idx = np.arange(len(records))
        qualifying = finite_stack[qualifying_idx]
        with np.errstate(invalid="ignore"):
            low_stack = (qualifying < benchmark) & np.isfinite(qualifying)
        low_obs = np.sum(low_stack, axis=0)
        obs_count = np.sum(np.isfinite(qualifying), axis=0)
        low_freq = np.divide(
            low_obs,
            obs_count,
            out=np.full(low_obs.shape, np.nan, dtype=float),
            where=obs_count > 0,
        )
        enough_for_persistence = qualifying_idx.size >= min_obs
        persistent_pct = (
            100.0 * float(np.nanmean(low_freq >= PERSISTENT_LOW_THRESHOLD))
            if enough_for_persistence
            else np.nan
        )
        if np.isfinite(persistent_pct):
            persistent_mask = (
                (low_freq >= PERSISTENT_LOW_THRESHOLD) & np.isfinite(low_freq)
            )
        else:
            persistent_mask = np.zeros_like(valid_any, dtype=bool)

        # Stress-induced: low after the observed peak but not in the pre-peak window.
        pre_idx = np.where(pre_mask & developed_mask)[0]
        post_idx = np.where(above_mask & developed_mask)[0]
        pre_low_pct = np.nan
        post_low_pct = np.nan
        stress_pct = np.nan
        if pre_idx.size >= 1 and post_idx.size >= 1:
            pre_vals = finite_stack[pre_idx]
            post_vals = finite_stack[post_idx]
            with np.errstate(invalid="ignore"):
                pre_low_rate = np.nanmean((pre_vals < benchmark).astype(float), axis=0)
                post_low_rate = np.nanmean((post_vals < benchmark).astype(float), axis=0)
            pre_low_pct = 100.0 * float(np.nanmean(pre_low_rate))
            post_low_pct = 100.0 * float(np.nanmean(post_low_rate))
            stress_mask = (
                (post_low_rate >= 0.5)
                & (pre_low_rate < 0.3)
                & valid_any
            )
            stress_pct = 100.0 * float(stress_mask.sum() / max(1, valid_any.sum()))

        # Do not call a tiny sample persistent; surface still displays median canopy.
        developed_records = [item for item, keep in zip(records, developed_mask) if keep]
        if not developed_records:
            developed_records = records
        summary_median = float(np.nanmedian([item["spatial_median_ndvi"] for item in developed_records]))
        p10_vals = [item["spatial_p10_ndvi"] for item in developed_records]
        p90_vals = [item["spatial_p90_ndvi"] for item in developed_records]
        spatial_p10 = float(np.nanmedian(p10_vals))
        spatial_p90 = float(np.nanmedian(p90_vals))
        within_iqr = spatial_p90 - spatial_p10 if np.isfinite(spatial_p10) and np.isfinite(spatial_p90) else np.nan
        below_vals = [item["pct_below_crop_benchmark"] for item in developed_records]
        pct_below_mean = float(np.nanmean(below_vals)) if below_vals else np.nan

        if not enough_for_persistence:
            persistence_conf = "Low"
            persistence_reason = (
                f"{qualifying_idx.size} canopy-developed observation(s); "
                f"at least {min_obs} needed for persistence"
            )
        elif int(obs_count[valid_any].max()) < 3:
            persistence_conf = "Low"
            persistence_reason = "fewer than three repeated pixel observations"
        else:
            persistence_conf = "High" if qualifying_idx.size >= 5 else "Medium"
            persistence_reason = f"{qualifying_idx.size} canopy-developed observations on a common grid"

        median_stack = finite_stack[qualifying_idx]
        with warnings_module.catch_warnings():
            warnings_module.simplefilter("ignore", RuntimeWarning)
            median_surface = np.nanmedian(median_stack, axis=0)
        peak_surface = np.where(np.isfinite(median_surface), median_surface, np.nan)
        if np.isfinite(peak_ndvi):
            peak_surface = np.clip(peak_surface, 0.0, 1.0)
        # Display overlay: persistent low area is drawn on the median canopy surface.
        display_surface = peak_surface.copy()
        display_low = np.where(persistent_mask, 1.0, np.nan)
        # Encode persistent area by masking the surface to a high-contrast low value.
        bottoms = display_surface[np.isfinite(display_surface)]
        floor = float(np.nanpercentile(bottoms, 5)) if bottoms.size else 0.0
        display_surface = np.where(persistent_mask, floor, display_surface)

        surfaces[str(slug)] = {
            "rows": int(display_surface.shape[0]),
            "cols": int(display_surface.shape[1]),
            "surface": _block_mean(display_surface),
            "persistent_low_surface": _block_mean(display_low),
            "benchmark_ndvi": float(benchmark) if np.isfinite(benchmark) else None,
            "persistent_low_pct": float(persistent_pct) if np.isfinite(persistent_pct) else None,
            "qualifying_observations": int(qualifying_idx.size),
            "crs": str(crs),
            "bounds": bounds_from_geotransform(transform, display_surface.shape),
        }

        scene_rows.extend(records)
        field_rows.append(
            {
                "field_slug": slug,
                "spatial_available": True,
                "spatial_scene_count": int(len(records)),
                "spatial_developed_scene_count": int(qualifying_idx.size),
                "spatial_peak_window_median_ndvi": summary_median,
                "spatial_p10_ndvi": spatial_p10,
                "spatial_p90_ndvi": spatial_p90,
                "within_field_iqr_ndvi": within_iqr,
                "pct_below_crop_benchmark": pct_below_mean,
                "persistent_low_pct": persistent_pct,
                "stress_induced_low_pct": stress_pct,
                "pre_peak_low_pct": pre_low_pct,
                "post_peak_low_pct": post_low_pct,
                "spatial_persistence_confidence": persistence_conf,
                "spatial_confidence_reason": persistence_reason,
            }
        )

    # Ensure every field appears, including those with no usable scenes.
    present = {row["field_slug"] for row in field_rows}
    for slug in fields["field_slug"].astype(str):
        if slug not in present:
            field_rows.append(
                {
                    "field_slug": slug,
                    "spatial_available": False,
                    "spatial_scene_count": 0,
                    "spatial_developed_scene_count": 0,
                    "spatial_persistence_confidence": "Unavailable",
                    "spatial_confidence_reason": "no usable target-year scenes",
                }
            )

    return (
        pd.DataFrame(scene_rows, columns=scene_columns)
        if scene_rows
        else pd.DataFrame(columns=scene_columns),
        pd.DataFrame(field_rows, columns=field_columns),
        surfaces,
        warnings,
    )


def _grid_signature_from_values(signature: Any) -> Any:
    return signature


def finite_data_size(data: np.ndarray) -> int:
    return int(data.size)


def bounds_from_geotransform(transform: Any, shape: tuple[int, int]) -> list[float] | None:
    """Return WGS84-ish bounding box when the transform carries lon/lat degrees."""
    if transform is None:
        return None
    try:
        height, width = shape
        if abs(float(transform.a)) > 1.0 or abs(float(transform.e)) > 1.0:
            # Projected metre grid; browser display uses local index coordinates.
            return None
        xs: list[float] = []
        ys: list[float] = []
        for col, row in ((0, 0), (width, 0), (width, height), (0, height)):
            x = transform.c * col + transform.a
            y = transform.f * row + transform.e
            # Correct for geotransform ordering: x = a*col + b*row + c.
            x = transform.a * col + transform.b * row + transform.c
            y = transform.d * col + transform.e * row + transform.f
            xs.append(float(x))
            ys.append(float(y))
        return [min(xs), min(ys), max(xs), max(ys)]
    except Exception:
        return None
