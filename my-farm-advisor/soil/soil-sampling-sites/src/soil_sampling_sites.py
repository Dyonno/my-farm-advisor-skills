#!/usr/bin/env python3
"""Soil sampling site selection from fused satellite, soil, and yield evidence.

Given field boundaries, this module:

1. builds a field grid (EPSG:3577 Australian Albers, default 10 m);
2. derives per-pixel NDVI productivity/stability metrics from a Sentinel-2 L2A
   growing-season time series (Planetary Computer STAC, cloud-masked via SCL);
3. reads a bare-earth blue-band covariate — the DEA Sentinel-2 Barest Earth
   composite when its tile is resolvable, otherwise a per-pixel bare-soil
   composite from the same L2A stack — and a bare-soil index (BSI);
4. loads soil property rasters from SLGA/ASF (Australia, keyless CSIRO DAP
   mirror) or SoilGrids 250 m, depth-weighted to root-zone-style 0-10 cm;
5. optionally ingests harvest yield (raster or vector points/polygons);
6. standardises, weights, and k-means stratifies the within-farm feature space
   (k chosen from the data, capped at --max-sites, default 5);
7. repeats stratification per paddock (k sites = 1..max_sites, driven by that
   paddock's variability) and picks one representative, spatially feasible
   coring site per stratum inside the paddock, then writes
   GeoJSON/CSV/GeoTIFF/PNG/report outputs with provenance.

Each paddock is stratified independently: its own within-paddock variability
drives how many sites it receives (1..--max-sites), and the sites are chosen
inside that paddock.

The selection is a stratification aid, not a substitute for a soil test.
Run ``python soil_sampling_sites.py selftest`` for an offline algorithm test
(synthetic fixture, no external data).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.features
import rasterio.warp
from rasterio.enums import Resampling
from rasterio.transform import Affine, from_origin
from rasterio.windows import Window, from_bounds
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely.geometry import Point

GRID_CRS = "EPSG:3577"  # Australian Albers Equal Area, metres
PC_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
DEA_S3 = "https://dea-public-data.s3.ap-southeast-2.amazonaws.com/"
DEA_BAREST_PREFIX = "bare-earth/summary/s2_barest_earth/"
DEA_BAREST_INDEX_KEY = "soil-sampling-sites/barest_earth_tiles.json"

# Sentinel-2 L2A scene classification: 0 no-data, 1 saturated, 3 cloud shadow,
# 8/9 cloud, 10 cirrus, 11 snow are unusable. 2 dark, 4 veg, 5 bare, 6 water,
# 7 unclassified are usable.
SCL_BAD = frozenset({0, 1, 3, 8, 9, 10, 11})

# Feature groups and their internal (within-group) weights. Group weights are
# re-normalised over the groups that actually have data for a run.
FEATURE_GROUPS: dict[str, dict[str, float]] = {
    "ndvi": {"ndvi_median": 0.30, "ndvi_p10": 0.30, "ndvi_p90": 0.25, "ndvi_cv": 0.15},
    "barest": {"barest_blue": 0.65, "bare_bsi": 0.35},
    "soil": {"clay": 0.20, "sand": 0.20, "soc": 0.20, "ph": 0.20, "cec": 0.20},
    "yield": {"yield": 1.0},
    "terrain": {"elev_abs": 0.65, "slope_pct": 0.35},
}
DEFAULT_GROUP_WEIGHTS = {"ndvi": 0.30, "barest": 0.17, "soil": 0.21, "yield": 0.17, "terrain": 0.15}

SLGA_PROPS = {
    "CLAY": "clay",
    "SAND": "sand",
    "CARBON": "soc",
    "PHCALCIUMCHLORIDE": "ph",
    "CEC": "cec",
}
SOILGRIDS_BANDS = {
    "clay": ("clay", "0-5cm"),
    "sand": ("sand", "0-5cm"),
    "soc": ("soc", "0-5cm"),
    "ph": ("phh2o", "0-5cm"),
    "cec": ("cec", "0-5cm"),
}


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# Grid and raster helpers
# --------------------------------------------------------------------------- #
@dataclass
class Grid:
    transform: Affine
    width: int
    height: int
    crs: str = GRID_CRS
    res: float = 10.0

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        left = self.transform.c
        top = self.transform.f
        return (left, top - self.height * self.res, left + self.width * self.res, top)

    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    def xy(self, row: int, col: int) -> tuple[float, float]:
        x = self.transform.c + (col + 0.5) * self.res
        y = self.transform.f - (row + 0.5) * self.res
        return float(x), float(y)

    def rc(self, x: float, y: float) -> tuple[int, int]:
        col = int(math.floor((x - self.transform.c) / self.res))
        row = int(math.floor((self.transform.f - y) / self.res))
        return row, col


def make_grid(gdf: gpd.GeoDataFrame, res_m: float = 10.0, pad_m: float = 80.0) -> Grid:
    """Build a snapped grid over the boundaries in EPSG:3577."""
    g = gdf.to_crs(GRID_CRS)
    minx, miny, maxx, maxy = g.total_bounds
    minx -= pad_m
    maxy += pad_m
    maxx += pad_m
    miny -= pad_m
    left = math.floor(minx / res_m) * res_m
    bottom = math.floor(miny / res_m) * res_m
    right = math.ceil(maxx / res_m) * res_m
    top = math.ceil(maxy / res_m) * res_m
    width = int(round((right - left) / res_m))
    height = int(round((top - bottom) / res_m))
    return Grid(from_origin(left, top, res_m, res_m), width, height, GRID_CRS, res_m)


def grid_from_raster(path: str | Path) -> Grid:
    """Create a Grid from a saved analysis raster (authoritative saved geometry)."""
    import rasterio as _rio
    with _rio.open(path) as ds:
        if ds.crs is None:
            raise ValueError(f"saved raster has no CRS: {path}")
        res_x = float(abs(ds.transform.a))
        res_y = float(abs(ds.transform.e))
        if abs(res_x - res_y) > 1e-6 * max(res_x, res_y, 1e-9):
            raise ValueError(f"saved raster has non-square pixels: {path}")
        return Grid(ds.transform, int(ds.width), int(ds.height), ds.crs.to_string(), res_x)


def assert_grid_alignment(grid: Grid, features: dict[str, np.ndarray], zones: np.ndarray) -> None:
    """Fail if saved zone/feature inputs do not share the raster grid extent/shape."""
    shape = grid.shape()
    if tuple(zones.shape) != shape:
        raise ValueError(f"zones shape {zones.shape} does not match saved grid {shape}")
    for name, arr in (features or {}).items():
        if arr is not None and tuple(arr.shape) != shape:
            raise ValueError(f"feature {name} shape {arr.shape} does not match saved grid {shape}")


def _resampling(name: str) -> Resampling:
    return {"nearest": Resampling.nearest, "bilinear": Resampling.bilinear, "average": Resampling.average}.get(
        name, Resampling.bilinear
    )


def reproject_float(
    arr: np.ndarray,
    src_transform: Affine,
    src_crs: Any,
    grid: Grid,
    resampling: str = "bilinear",
    nodata: float = -9999.0,
) -> np.ndarray:
    """Reproject a float array into the grid, preserving nodata explicitly."""
    dst = np.full((grid.height, grid.width), nodata, dtype="float32")
    rasterio.warp.reproject(
        source=arr.astype("float32"),
        destination=dst,
        src_transform=src_transform,
        src_crs=src_crs,
        dst_transform=grid.transform,
        dst_crs=grid.crs,
        src_nodata=nodata,
        dst_nodata=nodata,
        resampling=_resampling(resampling),
        init_dest_nodata=True,
    )
    out = dst.astype("float32")
    out[out == nodata] = np.nan
    return out


def read_band_to_grid(
    url: str | Path,
    grid: Grid,
    band: int = 1,
    resampling: str = "bilinear",
    nodata: float = -9999.0,
) -> np.ndarray:
    """Read the window of a (possibly remote COG) raster covering the grid,
    reproject it into the grid, and return float32 with NaN nodata."""
    with rasterio.open(url) as src:
        if src.crs is None:
            raise ValueError(f"raster has no CRS: {url}")
        b = rasterio.warp.transform_bounds(grid.crs, src.crs, *grid.bounds, densify_pts=11)
        win = from_bounds(*b, transform=src.transform)
        col0 = max(0, int(math.floor(win.col_off)))
        row0 = max(0, int(math.floor(win.row_off)))
        col1 = min(src.width, int(math.ceil(win.col_off + win.width)))
        row1 = min(src.height, int(math.ceil(win.row_off + win.height)))
        if col1 <= col0 or row1 <= row0:
            raise ValueError(f"grid window does not overlap raster: {url}")
        win = Window(col0, row0, col1 - col0, row1 - row0)
        data = src.read(band, window=win, masked=True)
        arr = data.astype("float32").filled(np.nan)
        arr[~np.isfinite(arr)] = nodata
        src_transform = src.window_transform(win)
        src_crs = src.crs
    return reproject_float(arr, src_transform, src_crs, grid, resampling=resampling, nodata=nodata)


def rasterize_fields(gdf: gpd.GeoDataFrame, grid: Grid, name_col: str = "field") -> tuple[np.ndarray, list[str]]:
    shapes = [(geom, i + 1) for i, geom in enumerate(gdf.geometry)]
    idx = rasterio.features.rasterize(
        shapes,
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        fill=0,
        dtype="int32",
        all_touched=False,
    )
    names = [str(v) for v in gdf[name_col].tolist()] if name_col in gdf.columns else [f"field_{i+1}" for i in range(len(gdf))]
    return idx, names


def rasterize_eroded(gdf: gpd.GeoDataFrame, grid: Grid, erosion_m: float) -> np.ndarray:
    shapes = []
    for i, geom in enumerate(gdf.geometry):
        try:
            shrunk = geom.buffer(-abs(erosion_m))
        except Exception:
            shrunk = geom.buffer(0)
        if shrunk.is_empty:
            continue
        shapes.append((shrunk, i + 1))
    if not shapes:
        return np.zeros((grid.height, grid.width), dtype="int32")
    return rasterio.features.rasterize(
        shapes,
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        fill=0,
        dtype="int32",
        all_touched=False,
    )


def write_geotiff(path: Path, arr: np.ndarray, grid: Grid) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": grid.height,
        "width": grid.width,
        "count": 1,
        "dtype": "float32",
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": np.nan,
        "compress": "deflate",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr.astype("float32"), 1)


# --------------------------------------------------------------------------- #
# Sentinel-2 NDVI time series (Planetary Computer STAC)
# --------------------------------------------------------------------------- #
def _overlap_frac(item_bbox: list[float], bbox: list[float]) -> float:
    x0 = max(item_bbox[0], bbox[0])
    y0 = max(item_bbox[1], bbox[1])
    x1 = min(item_bbox[2], bbox[2])
    y1 = min(item_bbox[3], bbox[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    area = max(1e-12, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
    return inter / area


def _season_windows(start: str, end: str) -> list[tuple[str, str]]:
    """Split a multi-year season into one window per year.

    A query for "2021-05-01/2025-10-31" is one continuous range and therefore
    includes every winter in between; the growing-season request must be applied
    per year. Handles seasons that wrap across the calendar year (start month >
    end month), e.g. 2023-10-01/2024-03-31.
    """
    s = datetime.strptime(start[:10], "%Y-%m-%d")
    e = datetime.strptime(end[:10], "%Y-%m-%d")
    windows: list[tuple[str, str]] = []
    y = s.year
    while y <= e.year:
        ws = s.replace(year=y)
        if (s.month, s.day) <= (e.month, e.day):
            we = e.replace(year=y)
        else:
            we = e.replace(year=y + 1)
        if ws <= e and we >= s:
            windows.append((ws.strftime("%Y-%m-%d"), min(we, e).strftime("%Y-%m-%d")))
        y += 1
    return windows


def search_s2_items(
    bbox: list[float],
    start: str,
    end: str,
    max_cloud: float = 40.0,
    log_fn=log,
) -> list[Any]:
    import planetary_computer
    import pystac_client

    cat = pystac_client.Client.open(PC_STAC_URL, modifier=planetary_computer.sign_inplace)
    items: list[Any] = []
    for ws, we in _season_windows(start, end):
        search = cat.search(
            collections=["sentinel-2-l2a"],
            bbox=bbox,
            datetime=f"{ws}/{we}",
            query={"eo:cloud_cover": {"lt": max_cloud}},
            limit=500,
        )
        items.extend(search.items())
    # guard against duplicate items from overlapping per-year windows
    seen: set[str] = set()
    items = [it for it in items if not (it.id in seen or seen.add(it.id))]
    by_date: dict[str, list[Any]] = {}
    for it in items:
        day = it.datetime.strftime("%Y-%m-%d")
        by_date.setdefault(day, []).append(it)
    chosen = []
    for day in sorted(by_date):
        group = sorted(
            by_date[day],
            key=lambda it: (-_overlap_frac(list(it.bbox), bbox), it.properties.get("eo:cloud_cover", 100.0)),
        )
        chosen.append(group[0])
    log_fn(f"STAC: {len(items)} scenes, {len(chosen)} unique dates after per-date selection")
    return chosen


def _scene_ndvi_to_grid(item: Any, grid: Grid, cache_dir: Path) -> np.ndarray:
    """Read red/nir/SCL for one scene, mask clouds, return NDVI on the grid."""
    red = read_band_to_grid(item.assets["B04"].href, grid, 1, "bilinear")
    nir = read_band_to_grid(item.assets["B08"].href, grid, 1, "bilinear")
    scl = read_band_to_grid(item.assets["SCL"].href, grid, 1, "nearest")
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
    scl_round = np.rint(scl)
    good_scl = np.zeros_like(ndvi, dtype=bool)
    for k in range(0, 12):
        if k not in SCL_BAD:
            good_scl |= scl_round == k
    valid = good_scl & np.isfinite(ndvi) & (red > 0) & (nir > 0)
    ndvi = np.where(valid, ndvi, np.nan).astype("float32")
    return ndvi


def fetch_ndvi_metrics(
    grid: Grid,
    bbox_wgs84: list[float],
    start: str,
    end: str,
    cache_dir: Path,
    *,
    max_cloud: float = 40.0,
    max_scenes: int = 400,
    threads: int = 8,
    min_obs: int = 5,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Fetch a cloud-masked NDVI time series and compute per-pixel metrics."""
    ndvi_dir = cache_dir / "ndvi"
    ndvi_dir.mkdir(parents=True, exist_ok=True)
    items = search_s2_items(bbox_wgs84, start, end, max_cloud=max_cloud, log_fn=log_fn)[:max_scenes]
    if not items:
        raise RuntimeError("no Sentinel-2 scenes matched the query")

    manifest_path = ndvi_dir / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text())
        except Exception:
            manifest = {}

    def work(it: Any) -> dict[str, Any]:
        key = it.id
        npy = ndvi_dir / f"{key}.npy"
        entry = manifest.get(key)
        if npy.exists() and entry is not None:
            return entry
        try:
            arr = _scene_ndvi_to_grid(it, grid, cache_dir)
            np.save(npy, arr.astype("float16"))
            entry = {
                "id": key,
                "date": it.datetime.strftime("%Y-%m-%d"),
                "cloud": float(it.properties.get("eo:cloud_cover", np.nan)),
                "tile": it.properties.get("s2:mgrs_tile"),
                "valid_frac": float(np.isfinite(arr).mean()),
            }
        except Exception as exc:  # keep the run alive, record the failed scene
            entry = {"id": key, "date": it.datetime.strftime("%Y-%m-%d"), "error": str(exc)[:300]}
        return entry

    results: list[dict[str, Any]] = []
    done = 0
    with ThreadPoolExecutor(max_workers=threads) as pool:
        for entry in pool.map(work, items):
            results.append(entry)
            done += 1
            if done % 25 == 0 or done == len(items):
                log_fn(f"  NDVI scenes {done}/{len(items)}")
    for r in results:
        manifest[r["id"]] = r
    manifest_path.write_text(json.dumps(manifest, indent=1))

    ok = [r for r in results if "error" not in r and (ndvi_dir / f"{r['id']}.npy").exists()]
    if not ok:
        raise RuntimeError("all Sentinel-2 scenes failed to read")
    ok.sort(key=lambda r: r["date"])

    stack_path = ndvi_dir / "ndvi_stack.dat"
    mm = np.memmap(stack_path, dtype="float16", mode="w+", shape=(len(ok), grid.height, grid.width))
    for i, r in enumerate(ok):
        mm[i] = np.load(ndvi_dir / f"{r['id']}.npy")

    med = np.full(grid.shape(), np.nan, dtype="float32")
    p10 = np.full(grid.shape(), np.nan, dtype="float32")
    p90 = np.full(grid.shape(), np.nan, dtype="float32")
    cv = np.full(grid.shape(), np.nan, dtype="float32")
    cnt = np.zeros(grid.shape(), dtype="int16")
    chunk = 96
    for r0 in range(0, grid.height, chunk):
        r1 = min(grid.height, r0 + chunk)
        sub = np.asarray(mm[:, r0:r1, :], dtype="float32")
        n = np.isfinite(sub).sum(axis=0)
        srt = np.sort(sub, axis=0)  # NaN sorts to the end

        def _q(q: float) -> np.ndarray:
            idx = np.clip(np.rint(q * np.maximum(n - 1, 0)).astype(np.int64), 0, sub.shape[0] - 1)
            vals = np.take_along_axis(srt, idx[None, :, :], axis=0)[0]
            return np.where(n > 0, vals, np.nan).astype("float32")

        median = _q(0.5)
        p10c = _q(0.1)
        p90c = _q(0.9)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.nansum(sub, axis=0) / np.maximum(n, 1)
            var = np.nansum(sub * sub, axis=0) / np.maximum(n, 1) - mean * mean
            std = np.sqrt(np.maximum(var, 0))
            cvc = std / median
        med[r0:r1] = median
        p10[r0:r1] = p10c
        p90[r0:r1] = p90c
        cv[r0:r1] = cvc
        cnt[r0:r1] = n
    thin = cnt < min_obs
    for a in (med, p10, p90, cv):
        a[thin] = np.nan
    del mm

    features = {"ndvi_median": med, "ndvi_p10": p10, "ndvi_p90": p90, "ndvi_cv": cv}
    meta = {
        "source": "Sentinel-2 L2A via Microsoft Planetary Computer STAC",
        "stac_url": PC_STAC_URL,
        "start": start,
        "end": end,
        "max_cloud": max_cloud,
        "scene_count": len(ok),
        "failed_scene_count": len(results) - len(ok),
        "scene_ids": [r["id"] for r in ok],
        "scene_dates": [r["date"] for r in ok],
        "min_observations": min_obs,
        "mask": "SCL classes 0,1,3,8,9,10,11 excluded; red/nir must be > 0",
        "metrics": ["ndvi_median", "ndvi_p10", "ndvi_p90", "ndvi_cv"],
        "observation_count_min": int(cnt.min()),
        "observation_count_median": float(np.median(cnt)),
    }
    return features, meta


# --------------------------------------------------------------------------- #
# Barest Earth (DEA Sentinel-2 Barest Earth, 10 m)
# --------------------------------------------------------------------------- #
def _build_barest_index(cache_dir: Path, threads: int = 8, log_fn=log) -> list[dict[str, Any]]:
    """List every s2_barest_earth tile and index its real extent from YAML."""
    import urllib.parse
    import urllib.request

    def get(url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "mfa-soil-sampling/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", "replace")

    keys: list[str] = []
    token = None
    while True:
        url = DEA_S3 + "?list-type=2&prefix=" + DEA_BAREST_PREFIX + "&max-keys=1000"
        if token:
            url += "&continuation-token=" + urllib.parse.quote(token, safe="")
        xml = get(url)
        keys += re.findall(r"<Key>([^<]+)</Key>", xml)
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", xml)
        if not m:
            break
        token = m.group(1)
    ymls = [k for k in keys if k.endswith(".yaml")]
    log_fn(f"Barest Earth: indexing {len(ymls)} tiles (first run, cached afterwards)")

    def head(k: str) -> dict[str, Any] | None:
        for _ in range(3):
            try:
                t = get(DEA_S3 + k)
                tr = [float(v) for v in re.search(r"transform: \[([^\]]+)\]", t).group(1).split(",")]
                sh = [int(v) for v in re.search(r"shape: \[([^\]]+)\]", t).group(1).split(",")]
                return {
                    "key": k,
                    "x0": tr[2],
                    "y0": tr[5],
                    "w": sh[1] * abs(tr[0]),
                    "h": sh[0] * abs(tr[4]),
                }
            except Exception:
                continue
        return None

    out = []
    with ThreadPoolExecutor(max_workers=threads) as pool:
        for r in pool.map(head, ymls):
            if r:
                out.append(r)
    cache = cache_dir / "barest_earth_tiles.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out, indent=1))
    return out


def _load_barest_index(cache_dir: Path, log_fn=log) -> list[dict[str, Any]]:
    for p in [cache_dir / "barest_earth_tiles.json", Path.home() / ".cache" / "mfa" / "soil-sampling-sites" / "barest_earth_tiles.json"]:
        if p.exists():
            try:
                return json.loads(p.read_text())
            except Exception:
                pass
    return _build_barest_index(cache_dir, log_fn=log_fn)


def _barest_yaml_bands(cache_dir: Path, tile_yaml_key: str) -> dict[str, int]:
    """Map measurement name -> band index from a tile's odc-metadata YAML."""
    ydir = cache_dir / "barest_earth_yaml"
    ydir.mkdir(parents=True, exist_ok=True)
    p = ydir / Path(tile_yaml_key).name
    if not p.exists():
        import urllib.request

        req = urllib.request.Request(DEA_S3 + tile_yaml_key, headers={"User-Agent": "mfa-soil-sampling/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            p.write_text(r.read().decode("utf-8", "replace"))
    text = p.read_text()
    out: dict[str, int] = {}
    for name, band in re.findall(r"^\s*(s2be_[a-z0-9_]+):\s*\n\s+path:.*\n\s+band:\s*(\d+)", text, flags=re.M):
        out[name] = int(band)
    return out


def fetch_barest_earth(
    grid: Grid,
    cache_dir: Path,
    *,
    source: str = "auto",
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Fetch barest-earth blue (and BSI) on the grid.

    source: "auto" tries the DEA S2 Barest Earth composite then falls back to
    "none" (caller may build the S2 bare-soil composite). "dea" requires the
    DEA composite. "none" returns empty feature dict.
    """
    if source == "none":
        return {}, {"source": "none"}
    index = _load_barest_index(cache_dir, log_fn=log_fn)
    left, bottom, right, top = grid.bounds
    hits = [
        t
        for t in index
        if t["x0"] <= left
        and right <= t["x0"] + t["w"]
        and t["y0"] - t["h"] <= bottom
        and top <= t["y0"]
    ]
    if not hits:
        if source == "dea":
            raise RuntimeError("no single DEA barest-earth tile covers the grid; use --barest-earth auto")
        log_fn("Barest Earth: no tile fully covers the grid — falling back to Sentinel-2 bare-soil composite")
        return {}, {"source": "unavailable_no_tile_cover"}
    tile = sorted(hits, key=lambda t: t["w"] * t["h"])[0]
    yaml_key = tile["key"]
    bands = _barest_yaml_bands(cache_dir, yaml_key)
    needed = {
        "blue": "s2be_blue",
        "red": "s2be_red",
        "nir": "s2be_nir_1",
        "swir2": "s2be_swir_2",
        "green": "s2be_green",
    }
    missing = [v for v in needed.values() if v not in bands]
    if missing:
        if source == "dea":
            raise RuntimeError(f"barest-earth tile is missing measurements: {missing}")
        return {}, {"source": "unavailable_missing_bands", "missing": missing}
    tif = yaml_key.replace(".odc-metadata.yaml", ".tif")
    url = DEA_S3 + tif
    raw: dict[str, np.ndarray] = {}
    for name, meas in needed.items():
        raw[name] = read_band_to_grid(url, grid, bands[meas], "bilinear")
    # Auto-scale: DEA S2 bare-earth stores reflectance * 10000 as int16.
    sample = np.concatenate([a[np.isfinite(a)].ravel()[::200] for a in raw.values()])
    scale = 1.0 / 10000.0 if sample.size and np.nanmedian(sample) > 5 else 1.0
    for k in raw:
        raw[k] = raw[k] * scale
    blue, red, nir, swir2 = raw["blue"], raw["red"], raw["nir"], raw["swir2"]
    denom = (swir2 + red) + (nir + blue)
    with np.errstate(invalid="ignore", divide="ignore"):
        bsi = ((swir2 + red) - (nir + blue)) / denom
    bsi = np.where(np.isfinite(bsi) & (denom > 0), bsi, np.nan).astype("float32")
    features = {"barest_blue": blue.astype("float32"), "bare_bsi": bsi}
    meta = {
        "source": "DEA Sentinel-2 Barest Earth (bare-earth/summary/s2_barest_earth, CC-BY-4.0)",
        "tile": Path(tif).name,
        "tile_yaml": yaml_key,
        "url": url,
        "reflectance_scale": "raw int16 * 1e-4",
        "bands": {k: bands[v] for k, v in needed.items()},
        "features": ["barest_blue", "bare_bsi"],
        "note": "Barest Earth is a per-pixel bare-soil composite; blue reflectance carries soil colour / iron-oxide and organic-matter signal once vegetation is removed. BSI uses the same composite (swir_2, red, nir_1, blue).",
    }
    return features, meta


def fetch_s2_bare_blue(
    grid: Grid,
    bbox_wgs84: list[float],
    start: str,
    end: str,
    cache_dir: Path,
    *,
    max_cloud: float = 40.0,
    threads: int = 8,
    log_fn=log,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Sentinel-2 L2A bare-soil blue composite (gap filler / no-DEA fallback).

    For each pixel, takes the mean blue-band reflectance over the observations
    whose NDVI falls in that pixel's bottom quartile - a barest-earth analogue
    from the same 2021-2025 growing-season stack used for the NDVI metrics.
    """
    ndvi_dir = cache_dir / "ndvi"
    blue_dir = cache_dir / "blue"
    blue_dir.mkdir(parents=True, exist_ok=True)
    items = search_s2_items(bbox_wgs84, start, end, max_cloud=max_cloud, log_fn=lambda m: None)
    ids = [it for it in items if (ndvi_dir / f"{it.id}.npy").exists()]
    if not ids:
        raise RuntimeError("no cached NDVI scenes available for the Sentinel-2 bare-soil composite")

    def work(it: Any) -> None:
        p = blue_dir / f"{it.id}.npy"
        if p.exists():
            return
        try:
            b = read_band_to_grid(it.assets["B02"].href, grid, 1, "bilinear")
            b = np.where(np.isfinite(b) & (b > 0), b / 10000.0, np.nan).astype("float16")
            np.save(p, b)
        except Exception:
            pass

    done = 0
    with ThreadPoolExecutor(max_workers=threads) as pool:
        for _ in pool.map(work, ids):
            done += 1
            if done % 25 == 0 or done == len(ids):
                log_fn(f"  bare-soil blue scenes {done}/{len(ids)}")
    used = [it for it in ids if (blue_dir / f"{it.id}.npy").exists()]
    if not used:
        raise RuntimeError("blue band reads failed for every scene")
    n = len(used)
    nd = np.memmap(cache_dir / "ndvi" / "ndvi_stack_fill.dat", dtype="float16", mode="w+", shape=(n, grid.height, grid.width))
    bl = np.memmap(cache_dir / "ndvi" / "blue_stack_fill.dat", dtype="float16", mode="w+", shape=(n, grid.height, grid.width))
    for i, it in enumerate(used):
        nd[i] = np.load(ndvi_dir / f"{it.id}.npy")
        bl[i] = np.load(blue_dir / f"{it.id}.npy")
    out = np.full(grid.shape(), np.nan, dtype="float32")
    chunk = 64
    for r0 in range(0, grid.height, chunk):
        r1 = min(grid.height, r0 + chunk)
        nd_c = np.asarray(nd[:, r0:r1, :], dtype="float32")
        bl_c = np.asarray(bl[:, r0:r1, :], dtype="float32")
        valid = np.isfinite(nd_c) & np.isfinite(bl_c)
        nv = valid.sum(axis=0)
        ndv = np.where(valid, nd_c, np.nan)
        srt = np.sort(ndv, axis=0)  # NaN sorts to the end
        idx = np.clip(np.floor(0.25 * np.maximum(nv - 1, 0)).astype(np.int64), 0, nd_c.shape[0] - 1)
        thr = np.take_along_axis(srt, idx[None, :, :], axis=0)[0]
        sel = valid & (nd_c <= thr[None, :, :])
        cnt = sel.sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            res = np.where(sel, bl_c, 0.0).sum(axis=0) / np.maximum(cnt, 1)
        res[(nv < 3) | (cnt == 0)] = np.nan
        out[r0:r1] = res
    del nd, bl
    meta = {
        "source": "Sentinel-2 L2A bare-soil blue composite (bottom-quartile NDVI observations, 2021-2025)",
        "scenes": n,
        "min_observations": 3,
    }
    return out, meta


# --------------------------------------------------------------------------- #
# Soil (SLGA/ASF for AU, SoilGrids fallback)
# --------------------------------------------------------------------------- #
def _soil_module_path(subdir: str) -> Path:
    """Locate a fallback soil provider module: sibling tree first, then bundled skill copy."""
    here = Path(__file__).resolve()
    module = subdir.replace("-", "_") + ".py"
    candidates = [
        here.parents[2] / subdir / "src",
        here.parents[1] / "providers" / subdir / "src",
    ]
    for base in candidates:
        if (base / module).exists():
            return base
    return candidates[-1]


def _repo_soil_provider():
    """Use the repository's Australian soil-data workflow (farm_workflows.soil) when present."""
    here = Path(__file__).resolve()
    for root in (here.parents[4], here.parents[2]):
        if (root / "farm_workflows" / "soil.py").exists():
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            import farm_workflows.soil as fws
            return fws
    return None


SLGA_TO_REPO_SOIL = {"CLAY": "clay", "SAND": "sand", "CARBON": "carbon",
                     "PHCALCIUMCHLORIDE": "ph_cacl2", "CEC": "cec"}
SLGA_DEPTH_TO_REPO = {"0-5cm": "0-5", "5-15cm": "5-15"}


def fetch_slga(
    grid: Grid,
    bbox_wgs84: tuple[float, float, float, float],
    cache_dir: Path,
    *,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """SLGA/ASF 0-5 and 5-15 cm slabs, depth-weighted to 0-10 cm."""
    provider = _repo_soil_provider()
    aus = None
    if provider is None:
        import requests  # noqa: F401  (used by australia_soil)
        _aus_path = _soil_module_path("australia-soil")
        if not (_aus_path / "australia_soil.py").exists():
            raise RuntimeError(
                "SLGA provider unavailable: install the Australian soil-data workflow "
                "(farm_workflows.soil) or the sibling australia-soil module."
            )
        sys.path.insert(0, str(_aus_path))
        import australia_soil as aus

    out_dir = cache_dir / "slga"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {"source": "SLGA/ASF v2 (CSIRO DAP keyless mirror, CC-BY 4.0)", "properties": {}, "depth": "0-10cm weighted from 0-5 & 5-15 cm"}
    features: dict[str, np.ndarray] = {}
    for prop, name in SLGA_PROPS.items():
        slabs: list[tuple[np.ndarray, float]] = []
        prop_meta: dict[str, Any] = {"provider_property": prop}
        for depth, weight in (("0-5cm", 5.0), ("5-15cm", 5.0)):
            tif = out_dir / f"{prop}_{depth}.tif"
            prov_json = out_dir / f"{prop}_{depth}.json"
            if not tif.exists():
                if provider is not None:
                    prov = provider.clip_bbox(
                        bbox_wgs84, tif, SLGA_TO_REPO_SOIL[prop], SLGA_DEPTH_TO_REPO[depth]
                    )
                else:
                    prov = aus.clip_field(bbox_wgs84, tif, prop=prop, depth=depth, source="dap")
                prov_json.write_text(json.dumps(prov, indent=1, default=str))
                log_fn(f"  SLGA clip {prop} {depth} ok ({tif.stat().st_size} bytes)")
            else:
                prov = json.loads(prov_json.read_text()) if prov_json.exists() else {}
            arr = read_band_to_grid(tif, grid, 1, "bilinear")
            slabs.append((arr, weight))
            if depth == "0-5cm":
                prop_meta.update(
                    {
                        "url": prov.get("url"),
                        "doi": prov.get("doi"),
                        "license": prov.get("license"),
                        "units": prov.get("units"),
                        "source_kind": prov.get("source_kind", "dap"),
                    }
                )
        num = np.zeros(grid.shape(), dtype="float32")
        den = np.zeros(grid.shape(), dtype="float32")
        for arr, w in slabs:
            ok = np.isfinite(arr)
            num[ok] += arr[ok] * w
            den[ok] += w
        with np.errstate(invalid="ignore", divide="ignore"):
            features[name] = np.where(den > 0, num / den, np.nan).astype("float32")
        prop_meta["units_by_depth"] = {"0-5cm": "see url/ProductInfo", "5-15cm": "see url/ProductInfo"}
        meta["properties"][name] = prop_meta
    meta["features"] = list(SLGA_PROPS.values())
    return features, meta


def fetch_soilgrids(
    grid: Grid,
    bbox_wgs84: tuple[float, float, float, float],
    cache_dir: Path,
    *,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """SoilGrids 250 m 0-5 cm bands with the module's verified scale factors."""
    sys.path.insert(0, str(_soil_module_path("soilgrids-global")))
    import soilgrids_global as sg

    out_dir = cache_dir / "soilgrids"
    out_dir.mkdir(parents=True, exist_ok=True)
    features: dict[str, np.ndarray] = {}
    meta: dict[str, Any] = {"source": "ISRIC SoilGrids 250 m (CC-BY 4.0)", "depth": "0-5cm", "bands": {}}
    for name, (band, depth) in SOILGRIDS_BANDS.items():
        tif = out_dir / f"{band}_{depth}.tif"
        if not tif.exists():
            info = sg.clip_bbox(band, depth, bbox_wgs84, tif)
            log_fn(f"  SoilGrids clip {band} {depth} ok ({tif.stat().st_size} bytes)")
        else:
            info = {}
        raw = read_band_to_grid(tif, grid, 1, "bilinear")
        features[name] = np.asarray(sg.apply_scale(raw, band), dtype="float32")
        meta["bands"][name] = {"band": band, "depth": depth, "stats": info.get("stats") if isinstance(info, dict) else None}
    meta["features"] = list(SOILGRIDS_BANDS)
    return features, meta


def resolve_country(gdf: gpd.GeoDataFrame, requested: str | None) -> str:
    if requested:
        return requested.upper()
    if "country" in gdf.columns and gdf["country"].notna().any():
        vals = gdf["country"].dropna().astype(str).str.upper().unique().tolist()
        return vals[0] if len(vals) == 1 else vals[0]
    log("WARNING: boundary has no 'country' property and --country not given; using US routing per the soil-routing contract")
    return "US"


# --------------------------------------------------------------------------- #
# Yield (optional)
# --------------------------------------------------------------------------- #
def fetch_yield(
    path: str | Path,
    column: str | None,
    grid: Grid,
    cache_dir: Path,
    *,
    max_fill_m: float = 80.0,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    p = Path(path)
    if p.suffix.lower() in {".tif", ".tiff"}:
        arr = read_band_to_grid(p, grid, 1, "bilinear")
        meta = {"source": "yield raster", "path": str(p), "column": None}
    else:
        g = gpd.read_file(p)
        if g.crs is None:
            g = g.set_crs("EPSG:4326")
        g = g.to_crs(GRID_CRS)
        if column is None:
            numeric = [c for c in g.columns if c != "geometry" and np.issubdtype(g[c].dtype, np.number)]
            if not numeric:
                raise ValueError("yield file has no numeric attribute column; pass --yield-column")
            prefer = [c for c in numeric if any(t in c.lower() for t in ("yield", "mass", "wt", "weight", "t_ha", "bu"))]
            column = (prefer or numeric)[0]
        geoms = g.geometry
        pts = geoms if not g.geom_type.isin(["Polygon", "MultiPolygon"]).any() else geoms.representative_point()
        xs = pts.x.to_numpy()
        ys = pts.y.to_numpy()
        vals = g[column].to_numpy(dtype="float64")
        arr = np.full(grid.shape(), np.nan, dtype="float32")
        rows, cols = [], []
        for x, y in zip(xs, ys):
            r, c = grid.rc(x, y)
            if 0 <= r < grid.height and 0 <= c < grid.width:
                rows.append(r)
                cols.append(c)
        if not rows:
            raise ValueError("yield features do not fall inside the grid")
        cc: dict[tuple[int, int], list[float]] = {}
        for r, c, v in zip(rows, cols, vals):
            if np.isfinite(v):
                cc.setdefault((r, c), []).append(float(v))
        cells = [(r, c, float(np.mean(vs))) for (r, c), vs in cc.items()]
        rc = np.array([[c[0], c[1]] for c in cells])
        vv = np.array([c[2] for c in cells])
        arr[rc[:, 0], rc[:, 1]] = vv
        miss = ~np.isfinite(arr)
        if miss.any():
            tree = cKDTree(np.c_[rc[:, 1], rc[:, 0]] * grid.res)
            q = np.argwhere(miss)
            d, idx = tree.query(np.c_[q[:, 1], q[:, 0]] * grid.res, k=1)
            ok = d <= max_fill_m
            arr[q[ok, 0], q[ok, 1]] = vv[idx[ok]]
        meta = {"source": "yield vector", "path": str(p), "column": column, "n_points": int(len(xs)), "n_cells": int(len(cells))}
    # unit detection: kg/ha -> t/ha
    med = float(np.nanmedian(arr)) if np.isfinite(arr).any() else np.nan
    if np.isfinite(med) and med > 2500:
        arr = arr / 1000.0
        meta["unit_detected"] = "kg/ha converted to t/ha"
    else:
        meta["unit_detected"] = "assumed t/ha"
    meta["median_t_ha"] = float(np.nanmedian(arr)) if np.isfinite(arr).any() else None
    meta["features"] = ["yield"]
    return {"yield": arr.astype("float32")}, meta



def _fill_yield_gaps(vals: np.ndarray, have: np.ndarray, mask_f: np.ndarray,
                     grid: Grid, fill_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Nearest-fill missing yield cells within ``fill_m``; preserve NaN beyond it.

    Returns (vals_out, filled_mask). Cells inside ``mask_f`` with no observation and no
    nearby observed cell within ``fill_m`` remain NaN, so downstream masked clustering or
    per-paddock design treats them as missing rather than as observed zero values.
    """
    out = np.array(vals, dtype="float32", copy=True)
    out[~have & mask_f] = np.nan
    filled = np.zeros(mask_f.shape, dtype=bool)
    if fill_m and fill_m > 0:
        miss = mask_f & ~have
        if miss.any():
            rr, cc = np.nonzero(have & mask_f)
            if rr.size:
                tree = cKDTree(np.c_[cc, rr] * grid.res)
                q = np.argwhere(miss)
                dist, ind = tree.query(np.c_[q[:, 1], q[:, 0]] * grid.res, k=1)
                okf = dist <= fill_m
                if okf.any():
                    out[q[okf, 0], q[okf, 1]] = out[rr[ind[okf]], cc[ind[okf]]]
                    filled[q[okf, 0], q[okf, 1]] = True
    return out, filled


def fetch_yield_dir(
    yield_dir: str | Path,
    grid: Grid,
    gdf_fields: gpd.GeoDataFrame,
    field_idx: np.ndarray,
    interior: np.ndarray,
    *,
    max_t_ha: float = 15.0,
    fill_m: float = 30.0,
    min_coverage: float = 0.8,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Multi-year John Deere harvest directory -> multi-year relative yield index.

    Expects per-paddock ``.shp`` files with a sidecar Deere metadata JSON that
    carries ``FieldId`` (matches the boundary ``field_id``), ``CropSeason`` and
    ``CropName``. For each paddock and season (and crop, where a paddock-year
    has more than one crop):

      * keep points with 0 < VRYIELDMAS <= max_t_ha (drops header zeros and
        sensor-glitch spikes);
      * aggregate valid points to 10 m cells (mean);
      * z-score cells within that paddock-year-crop (median/IQR, clip ±3.5).

    The feature is the equal-weight mean z across available seasons: a relative
    within-paddock yield index (~0 mean), not t/ha. Paddocks with coverage below
    ``min_coverage`` of their interior get NaN (and are handled per-paddock in
    the feature design).
    """
    import pyogrio
    from pyproj import Transformer

    ydir = Path(yield_dir)
    files = sorted(ydir.rglob("*.shp"))
    if not files:
        raise RuntimeError(f"no .shp files under {ydir}")
    id_to_idx = {str(v): i + 1 for i, v in enumerate(gdf_fields["field_id"])}
    recs = []
    skipped = []
    for shp in files:
        js = sorted(shp.parent.glob(shp.stem + "*.json"))
        meta: dict[str, Any] = {}
        if js:
            try:
                meta = json.loads(js[0].read_text())
            except Exception:
                meta = {}
        fid = str(meta.get("FieldId", ""))
        season = meta.get("CropSeason")
        if fid not in id_to_idx or season is None:
            skipped.append(shp.name)
            continue
        recs.append({
            "shp": shp,
            "fid": id_to_idx[fid],
            "field_id": fid,
            "season": int(season),
            "crop": str(meta.get("CropName") or "unknown"),
        })
    if not recs:
        raise RuntimeError("no yield shapefiles matched the boundary field_ids")

    by_fid: dict[int, list[dict[str, Any]]] = {}
    for r in recs:
        by_fid.setdefault(r["fid"], []).append(r)

    feats = {"yield": np.full(grid.shape(), np.nan, dtype="float32")}
    stats: dict[str, Any] = {}
    tr = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    gx0, gy_bottom, gx1, gy_top = grid.bounds

    for fid, items in sorted(by_fid.items()):
        mask_f = interior & (field_idx == fid)
        npx = int(mask_f.sum())
        if npx == 0:
            continue
        name = str(gdf_fields["field"].iloc[fid - 1]) if "field" in gdf_fields.columns else f"field_{fid}"
        acc = np.zeros(grid.shape(), dtype="float32")
        acc_n = np.zeros(grid.shape(), dtype="int16")
        n_points_total = 0
        n_points_valid = 0
        seasons_info: dict[str, Any] = {}
        season_crops: dict[str, list[str]] = {}

        for season in sorted({it["season"] for it in items}):
            season_items = [it for it in items if it["season"] == season]
            crops = sorted({it["crop"] for it in season_items})
            season_crops[str(season)] = crops
            season_cells = []
            crops_info: dict[str, Any] = {}
            for crop in crops:
                parts = []
                for it in [i for i in season_items if i["crop"] == crop]:
                    df = pyogrio.read_dataframe(it["shp"], columns=["VRYIELDMAS"])
                    if len(df) == 0:
                        continue
                    y = df["VRYIELDMAS"].to_numpy(dtype="float64")
                    x = df.geometry.x.to_numpy(dtype="float64")
                    yy = df.geometry.y.to_numpy(dtype="float64")
                    n_points_total += int(len(y))
                    Xt, Yt = tr.transform(x, yy)
                    valid = (
                        np.isfinite(y) & (y > 0) & (y <= max_t_ha)
                        & (Xt >= gx0) & (Xt <= gx1) & (Yt >= gy_bottom) & (Yt <= gy_top)
                    )
                    if not valid.any():
                        continue
                    n_points_valid += int(valid.sum())
                    row = np.floor((grid.transform.f - Yt[valid]) / grid.res).astype(int)
                    col = np.floor((Xt[valid] - grid.transform.c) / grid.res).astype(int)
                    ok = (row >= 0) & (row < grid.height) & (col >= 0) & (col < grid.width)
                    parts.append(pd.DataFrame({"row": row[ok], "col": col[ok], "y": y[valid][ok]}))
                if not parts:
                    crops_info[crop] = {"cells": 0, "median_t_ha": None}
                    continue
                g = pd.concat(parts, ignore_index=True).groupby(["row", "col"], as_index=False)["y"].mean()
                g = g.loc[mask_f[g["row"].to_numpy(), g["col"].to_numpy()]]
                if len(g) < 4:
                    crops_info[crop] = {"cells": int(len(g)), "median_t_ha": None}
                    continue
                vals = g["y"].to_numpy()
                med = float(np.median(vals))
                q25, q75 = np.percentile(vals, [25, 75])
                iqr = float(q75 - q25) or (float(np.std(vals)) or 1.0)
                z = np.clip((vals - med) / iqr, -3.5, 3.5)
                g = g.assign(z=z)
                crops_info[crop] = {"cells": int(len(g)), "median_t_ha": round(med, 2)}
                season_cells.append(g[["row", "col", "z"]])
            if season_cells:
                sc = pd.concat(season_cells, ignore_index=True).groupby(["row", "col"], as_index=False)["z"].mean()
                rr = sc["row"].to_numpy()
                cc = sc["col"].to_numpy()
                acc[rr, cc] += sc["z"].to_numpy(dtype="float32")
                acc_n[rr, cc] += 1
                seasons_info[str(season)] = {"n_cells": int(len(sc)), "n_obs": int(acc_n[rr, cc].max()), "crops": crops_info}
            else:
                seasons_info[str(season)] = {"n_cells": 0, "n_obs": 0, "crops": crops_info}

        have = acc_n > 0
        cov = float((have & mask_f).sum()) / max(1, npx)
        used = cov >= min_coverage
        filled = 0
        if used:
            vals = acc / np.maximum(acc_n, 1)
            vals, filled_mask = _fill_yield_gaps(vals, have, mask_f, grid, fill_m)
            filled = int(filled_mask[mask_f].sum())
            feats["yield"][mask_f] = vals[mask_f]
        stats[str(gdf_fields["field_id"].iloc[fid - 1])] = {
            "field": name,
            "seasons": [int(s) for s in sorted(season_crops)],
            "crops": season_crops,
            "seasons_info": seasons_info,
            "coverage": round(cov, 3),
            "filled_cells": filled,
            "remaining_missing_cells": int((~np.isfinite(vals) & mask_f).sum()) if used else int(mask_f.sum()),
            "used": used,
            "n_points": n_points_total,
            "n_points_valid": n_points_valid,
        }
        log_fn(f"  yield {name}: seasons {stats[str(gdf_fields['field_id'].iloc[fid - 1])]['seasons']}, "
               f"coverage {cov:.0%}, points {n_points_valid}/{n_points_total}, used={used}")

    n_used = sum(1 for s in stats.values() if s["used"])
    meta = {
        "source": "John Deere harvest shapefiles (multi-year directory)",
        "path": str(ydir),
        "feature_kind": "relative_yield_index",
        "description": "mean within-paddock-year-crop z-score of 10 m cell yield across seasons (~0 mean, not t/ha)",
        "cleaning": {"min_t_ha_exclusive": 0.0, "max_t_ha_inclusive": max_t_ha},
        "aggregation": "10 m cell mean of valid VRYIELDMAS points",
        "normalisation": "per paddock-year-crop z (median/IQR, clip ±3.5), equal-weight mean across seasons",
        "min_coverage": min_coverage,
        "fill_m": fill_m,
        "paddocks_with_yield": n_used,
        "paddocks_in_boundaries": int(len(gdf_fields)),
        "skipped_files": skipped,
        "field_stats": stats,
        "features": ["yield"],
    }
    if n_used == 0:
        raise RuntimeError("yield directory had no paddock with sufficient interior coverage")
    log_fn(f"Yield: {n_used}/{len(gdf_fields)} paddocks used (relative index from {len(recs)} files)")
    return feats, meta



def fetch_yield_farm_feature(
    yield_dir: str | Path,
    grid: Grid,
    gdf_fields: gpd.GeoDataFrame,
    field_idx: np.ndarray,
    interior: np.ndarray,
    *,
    max_t_ha: float = 15.0,
    fill_m: float = 30.0,
    min_coverage: float = 0.8,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Farm-relative yield feature ``yield_farm`` for farm-wide zone definition.

    For each crop-season, valid 10 m cell yields from *all* paddocks are standardised to the
    farm crop-season median/IQR (not paddock-relative), so between- and within-paddock
    differences are retained. Crop z values are averaged within a paddock-season (multi-crop
    years), then seasons are averaged per cell. Paddocks without yield stay NaN and are handled
    by masked clustering (no imputation).
    """
    import pyogrio
    from pyproj import Transformer

    ydir = Path(yield_dir)
    files = sorted(ydir.rglob("*.shp"))
    if not files:
        return {}, {"available": False}
    id_to_idx = {str(v): i + 1 for i, v in enumerate(gdf_fields["field_id"])}
    recs = []
    for shp in files:
        js = sorted(shp.parent.glob(shp.stem + "*.json"))
        meta: dict[str, Any] = {}
        if js:
            try:
                meta = json.loads(js[0].read_text())
            except Exception:
                meta = {}
        fid = str(meta.get("FieldId", ""))
        season = meta.get("CropSeason")
        if fid not in id_to_idx or season is None:
            continue
        recs.append({"shp": shp, "fid": id_to_idx[fid], "season": int(season),
                     "crop": str(meta.get("CropName") or "unknown")})
    if not recs:
        return {}, {"available": False}

    tr = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    gx0, gy_bottom, gx1, gy_top = grid.bounds
    cells: dict[tuple[int, int, str], pd.DataFrame] = {}
    for rec in recs:
        fid = rec["fid"]
        mask_f = interior & (field_idx == fid)
        if mask_f.sum() == 0:
            continue
        df = pyogrio.read_dataframe(rec["shp"], columns=["VRYIELDMAS"])
        if len(df) == 0:
            continue
        y = df["VRYIELDMAS"].to_numpy(dtype="float64")
        X, Y = tr.transform(df.geometry.x.to_numpy(dtype="float64"), df.geometry.y.to_numpy(dtype="float64"))
        ok = np.isfinite(y) & (y > 0) & (y <= max_t_ha) & (X >= gx0) & (X <= gx1) & (Y >= gy_bottom) & (Y <= gy_top)
        if not ok.any():
            continue
        row = np.floor((grid.transform.f - Y[ok]) / grid.res).astype(int)
        col = np.floor((X[ok] - grid.transform.c) / grid.res).astype(int)
        ok2 = (row >= 0) & (row < grid.height) & (col >= 0) & (col < grid.width)
        if not ok2.any():
            continue
        g = (pd.DataFrame({"row": row[ok2], "col": col[ok2], "y": y[ok][ok2]})
             .groupby(["row", "col"], as_index=False)["y"].mean())
        g = g.loc[mask_f[g["row"].to_numpy(), g["col"].to_numpy()]]
        if len(g) >= 4:
            cells[(fid, rec["season"], rec["crop"])] = g

    if not cells:
        return {}, {"available": False}
    # farm crop-season distribution over all cell yields
    by_sc: dict[tuple[int, str], list[np.ndarray]] = {}
    for (fid, season, crop), g in cells.items():
        by_sc.setdefault((season, crop), []).append(g["y"].to_numpy(dtype="float64"))
    norm: dict[tuple[int, str], tuple[float, float]] = {}
    for key, arrs in by_sc.items():
        v = np.concatenate(arrs)
        v = v[np.isfinite(v)]
        if v.size < 10:
            continue
        med = float(np.median(v)); q25, q75 = np.percentile(v, [25, 75])
        iqr = float(q75 - q25) or float(np.std(v)) or 1.0
        norm[key] = (med, iqr)

    feats = {"yield_farm": np.full(grid.shape(), np.nan, dtype="float32")}
    stats: dict[str, Any] = {}
    by_fid: dict[int, list[tuple[int, str]]] = {}
    for (fid, season, crop) in cells:
        by_fid.setdefault(fid, []).append((season, crop))
    for fid, scs in sorted(by_fid.items()):
        mask_f = interior & (field_idx == fid)
        npx = int(mask_f.sum())
        if npx == 0:
            continue
        acc = np.zeros(grid.shape(), dtype="float32")
        acc_n = np.zeros(grid.shape(), dtype="int16")
        seasons = sorted({s for s, _ in scs})
        for season in seasons:
            parts = []
            for crop in sorted({c for s, c in scs if s == season}):
                g = cells.get((fid, season, crop))
                if g is None or (season, crop) not in norm:
                    continue
                med, iqr = norm[(season, crop)]
                z = np.clip((g["y"].to_numpy(dtype="float64") - med) / iqr, -3.5, 3.5)
                parts.append(pd.DataFrame({"row": g["row"].to_numpy(), "col": g["col"].to_numpy(), "z": z}))
            if parts:
                sc = pd.concat(parts, ignore_index=True).groupby(["row", "col"], as_index=False)["z"].mean()
                rr = sc["row"].to_numpy(); cc = sc["col"].to_numpy()
                acc[rr, cc] += sc["z"].to_numpy(dtype="float32")
                acc_n[rr, cc] += 1
        have = acc_n > 0
        cov = float((have & mask_f).sum()) / max(1, npx)
        used = cov >= min_coverage
        filled = 0
        remaining_missing = int(mask_f.sum())
        if used:
            vals = acc / np.maximum(acc_n, 1)
            vals, filled_mask = _fill_yield_gaps(vals, have, mask_f, grid, fill_m)
            filled = int(filled_mask[mask_f].sum())
            remaining_missing = int((~np.isfinite(vals) & mask_f).sum())
            feats["yield_farm"][mask_f] = vals[mask_f]
        stats[str(gdf_fields["field_id"].iloc[fid - 1])] = {
            "field": str(gdf_fields["field"].iloc[fid - 1]), "coverage": round(cov, 3),
            "filled_cells": filled, "remaining_missing_cells": remaining_missing,
            "used": used, "seasons": [int(v) for v in seasons],
        }
    meta = {
        "available": True,
        "source": "Deere harvest archive (farm-relative)",
        "feature_kind": "farm_relative_yield_index",
        "description": "mean across seasons of 10 m cell yield standardised to the FARM crop-season median/IQR (z); retains between- and within-paddock differences",
        "features": ["yield_farm"],
        "paddocks_with_yield": sum(1 for v in stats.values() if v["used"]),
        "paddocks_in_boundaries": int(len(gdf_fields)),
        "field_stats": stats,
    }
    log_fn(f"Farm-relative yield: {meta['paddocks_with_yield']}/{len(gdf_fields)} paddocks")
    return feats, meta


def fetch_dem_from_yield(
    yield_dir: str | Path,
    grid: Grid,
    gdf_fields: gpd.GeoDataFrame,
    field_idx: np.ndarray,
    interior: np.ndarray,
    *,
    smooth_sigma_m: float = 10.0,
    fill_m: float = 50.0,
    min_coverage: float = 0.8,
    fill_copernicus: bool = True,
    log_fn=log,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Harvest GPS ``Elevation`` -> 10 m DEM features (absolute elevation, slope).

    Per paddock (joined on ``FieldId`` = boundary ``field_id``): read the
    ``Elevation`` column (metres) from every harvest shapefile, aggregate points
    to 10 m cell medians per file, take the median across files per cell (the
    cross-season scatter is ~0.4 m), fill interior gaps up to ``fill_m`` by
    nearest cell, smooth with a Gaussian of sigma ``smooth_sigma_m`` (default
    10 m) to suppress GPS noise, then derive:

      * ``elev_abs``  = smoothed absolute elevation (m), Copernicus GLO-30 fill where harvest elevation is missing
      * ``slope_pct`` = 100 * gradient magnitude of the smoothed 10 m surface

    A paddock uses these features only if the embedded elevation covers at least
    ``min_coverage`` of its interior. Paddocks whose harvest files lack an
    ``Elevation`` field are skipped. Validation on the Burrandong archive: raw
    cell medians agree with Copernicus GLO-30 at r = 0.9997 (mean offset +5.4 m,
    0.48 m SD). Fields keep their original values; only derived features are
    written into the run.
    """
    import pyogrio
    from pyproj import Transformer

    ydir = Path(yield_dir)
    files = sorted(ydir.rglob("*.shp"))
    if not files:
        return {}, {"available": False, "source": "harvest Elevation", "reason": "no .shp files"}
    id_to_idx = {str(v): i + 1 for i, v in enumerate(gdf_fields["field_id"])}
    recs: list[dict[str, Any]] = []
    skipped: list[str] = []
    for shp in files:
        js = sorted(shp.parent.glob(shp.stem + "*.json"))
        meta: dict[str, Any] = {}
        if js:
            try:
                meta = json.loads(js[0].read_text())
            except Exception:
                meta = {}
        fid = str(meta.get("FieldId", ""))
        if fid not in id_to_idx:
            skipped.append(shp.name)
            continue
        try:
            fields = pyogrio.read_info(shp)["fields"]
        except Exception:
            skipped.append(shp.name)
            continue
        if "Elevation" not in fields:
            skipped.append(shp.name)
            continue
        recs.append({"shp": shp, "fid": id_to_idx[fid], "field_id": fid})
    if not recs:
        return {}, {"available": False, "source": "harvest Elevation", "reason": "no Elevation field"}

    by_fid: dict[int, list[dict[str, Any]]] = {}
    for r in recs:
        by_fid.setdefault(r["fid"], []).append(r)

    feats = {
        "elev_abs": np.full(grid.shape(), np.nan, dtype="float32"),
        "slope_pct": np.full(grid.shape(), np.nan, dtype="float32"),
    }
    stats: dict[str, Any] = {}
    tr = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    gx0, gy_bottom, gx1, gy_top = grid.bounds
    sigma_px = max(0.5, float(smooth_sigma_m) / grid.res)
    n_used = 0

    for fid, items in sorted(by_fid.items()):
        mask_f = interior & (field_idx == fid)
        mask_p = field_idx == fid
        npx = int(mask_f.sum())
        if npx == 0:
            continue
        per_cell = []
        for it in items:
            df = pyogrio.read_dataframe(it["shp"], columns=["Elevation"])
            if len(df) == 0:
                continue
            e = df["Elevation"].to_numpy(dtype="float64")
            x = df.geometry.x.to_numpy(dtype="float64")
            y = df.geometry.y.to_numpy(dtype="float64")
            Xt, Yt = tr.transform(x, y)
            ok = np.isfinite(e) & (Xt >= gx0) & (Xt <= gx1) & (Yt >= gy_bottom) & (Yt <= gy_top)
            if not ok.any():
                continue
            row = np.floor((grid.transform.f - Yt[ok]) / grid.res).astype(int)
            col = np.floor((Xt[ok] - grid.transform.c) / grid.res).astype(int)
            ok2 = (row >= 0) & (row < grid.height) & (col >= 0) & (col < grid.width)
            if not ok2.any():
                continue
            cell = (pd.DataFrame({"row": row[ok2], "col": col[ok2], "e": e[ok][ok2]})
                    .groupby(["row", "col"], as_index=False)["e"].median())
            cell = cell.loc[mask_p[cell["row"].to_numpy(), cell["col"].to_numpy()]]
            if len(cell) >= 4:
                per_cell.append(cell)
        if not per_cell:
            stats[str(gdf_fields["field_id"].iloc[fid - 1])] = {
                "field": str(gdf_fields["field"].iloc[fid - 1]), "used": False,
                "reason": "no elevation cells", "n_files_with_elevation": len(items),
            }
            log_fn(f"  terrain {gdf_fields['field'].iloc[fid - 1]}: no elevation cells — skipped")
            continue

        comb = (pd.concat(per_cell, ignore_index=True).groupby(["row", "col"])["e"]
                .agg(median="median", sd="std", cnt="count").reset_index())
        rr = comb["row"].to_numpy()
        cc = comb["col"].to_numpy()
        inside = mask_f[rr, cc]
        cov = float(inside.sum()) / max(1, npx)
        used = cov >= min_coverage
        rec_stat: dict[str, Any] = {
            "field": str(gdf_fields["field"].iloc[fid - 1]), "used": used,
            "coverage": round(cov, 3), "n_files_with_elevation": len(items),
            "n_cells": int(inside.sum()),
            "cross_file_cell_sd_median_m": round(float(comb["sd"].dropna().median()), 2) if comb["sd"].notna().any() else None,
        }
        stats[str(gdf_fields["field_id"].iloc[fid - 1])] = rec_stat
        if not used:
            log_fn(f"  terrain {rec_stat['field']}: coverage {cov:.0%} < {min_coverage:.0%} — skipped")
            continue

        # build a cropped surface for the paddock, fill gaps, smooth
        pr, pc = np.nonzero(mask_p)
        r0, r1, c0, c1 = int(pr.min()), int(pr.max()) + 1, int(pc.min()), int(pc.max()) + 1
        sub = np.full((r1 - r0, c1 - c0), np.nan, dtype="float32")
        sel = inside
        sub[rr[sel] - r0, cc[sel] - c0] = comb["median"].to_numpy(dtype="float32")[sel]
        m_sub = mask_p[r0:r1, c0:c1]
        have = np.isfinite(sub) & m_sub
        if have.sum() == 0:
            continue
        if (~have & m_sub).any():
            vrr, vcc = np.nonzero(have)
            q = np.argwhere(~have & m_sub)
            tree = cKDTree(np.c_[vcc, vrr] * grid.res)
            dist, ind = tree.query(np.c_[q[:, 1], q[:, 0]] * grid.res, k=1)
            okf = dist <= fill_m
            if okf.any():
                sub[q[okf, 0], q[okf, 1]] = sub[vrr[ind[okf]], vcc[ind[okf]]]
        # any remaining NaN in the crop (outside paddock or beyond fill) gets nearest value so the filter does not leak NaN
        if (~np.isfinite(sub)).any():
            vrr, vcc = np.nonzero(np.isfinite(sub))
            q = np.argwhere(~np.isfinite(sub))
            tree = cKDTree(np.c_[vcc, vrr] * grid.res)
            dist, ind = tree.query(np.c_[q[:, 1], q[:, 0]] * grid.res, k=1)
            sub[q[:, 0], q[:, 1]] = sub[vrr[ind], vcc[ind]]
        sm = ndimage.gaussian_filter(sub, sigma=sigma_px, mode="nearest")
        m_f_sub = mask_f[r0:r1, c0:c1]
        if m_f_sub.sum() == 0:
            continue
        gy, gx = np.gradient(sm, grid.res)
        slope = (100.0 * np.hypot(gx, gy)).astype("float32")
        feats["elev_abs"][r0:r1, c0:c1][m_f_sub] = sm[m_f_sub]
        feats["slope_pct"][r0:r1, c0:c1][m_f_sub] = slope[m_f_sub]
        rec_stat["elev_range_m"] = [round(float(np.nanmin(sm[m_f_sub])), 1), round(float(np.nanmax(sm[m_f_sub])), 1)]
        rec_stat["slope_p90_pct"] = round(float(np.nanpercentile(slope[m_f_sub], 90)), 2)
        n_used += 1
        log_fn(f"  terrain {rec_stat['field']}: coverage {cov:.0%}, files {len(items)}, "
               f"abs elevation {rec_stat['elev_range_m'][0]:.1f}..{rec_stat['elev_range_m'][1]:.1f} m, "
               f"slope p90 {rec_stat['slope_p90_pct']:.1f}%")

    # Fill paddocks without harvest elevation from Copernicus GLO-30 (offset-matched to the harvest datum)
    n_cop_filled = 0
    cop_info: dict[str, Any] = {}
    if fill_copernicus and n_used < len(gdf_fields):
        try:
            import pystac_client
            import planetary_computer
            from rasterio.warp import reproject, Resampling as _Rs

            bbox = gdf_fields.to_crs(4326).total_bounds.tolist()
            cat = pystac_client.Client.open(
                "https://planetarycomputer.microsoft.com/api/stac/v1",
                modifier=planetary_computer.sign_inplace,
            )
            items = list(cat.search(collections=["cop-dem-glo-30"], bbox=bbox, limit=5).items())
            if items:
                dst = np.full(grid.shape(), np.nan, dtype="float32")
                for it in items:
                    with rasterio.open(it.assets["data"].href) as ds:
                        tmp = np.full(grid.shape(), np.nan, dtype="float32")
                        reproject(source=rasterio.band(ds, 1), destination=tmp,
                                  src_transform=ds.transform, src_crs=ds.crs,
                                  dst_transform=grid.transform, dst_crs=grid.crs,
                                  resampling=_Rs.bilinear, dst_nodata=np.nan)
                        dst = np.where(np.isfinite(dst), dst, tmp)
                ov = np.isfinite(dst) & np.isfinite(feats["elev_abs"]) & interior
                if ov.sum() > 1000:
                    offset = float(np.nanmedian(feats["elev_abs"][ov] - dst[ov]))
                    cop = (dst + offset).astype("float32")
                    gy, gx = np.gradient(cop, grid.res)
                    cslope = (100.0 * np.hypot(gx, gy)).astype("float32")
                    for fid in sorted(int(v) for v in np.unique(field_idx[interior])):
                        mask_f = interior & (field_idx == fid)
                        if mask_f.sum() == 0:
                            continue
                        fid_s = str(gdf_fields["field_id"].iloc[fid - 1])
                        st = stats.get(fid_s, {})
                        if st.get("used"):
                            continue
                        ok = mask_f & np.isfinite(cop)
                        if ok.sum() < 16:
                            continue
                        feats["elev_abs"][ok] = cop[ok]
                        feats["slope_pct"][ok] = cslope[ok]
                        stats[fid_s] = {"field": str(gdf_fields["field"].iloc[fid - 1]), "used": True,
                                        "coverage": round(float(ok.sum()) / max(1, int(mask_f.sum())), 3),
                                        "source": "Copernicus GLO-30 (offset-matched)",
                                        "n_files_with_elevation": 0}
                        n_cop_filled += 1
                        n_used += 1
                    cop_info = {"reference": "Copernicus GLO-30 (cop-dem-glo-30)", "offset_m_applied": round(offset, 2),
                                "paddocks_filled": n_cop_filled,
                                "alignment": "median(harvest Elevation - CopDEM) on overlapping interior cells"}
                    log_fn(f"Terrain: filled {n_cop_filled} paddock(s) without harvest elevation from Copernicus GLO-30 "
                           f"(offset {offset:+.2f} m)")
        except Exception as exc:  # network/STAC failure must not fail the run
            cop_info = {"error": str(exc)}
            log_fn(f"Terrain CopDEM fill skipped: {exc}")

    meta = {
        "available": n_used > 0,
        "source": "harvest Elevation (Deere shapefiles) with Copernicus GLO-30 fill where missing" if n_cop_filled else "harvest Elevation (Deere shapefiles, same directory as yield)",
        "feature_kind": "absolute_elevation_and_slope",
        "features": ["elev_abs", "slope_pct"],
        "method": "median 10 m cell Elevation per file, median across files, nearest fill <= fill_m, Gaussian smooth",
        "smooth_sigma_m": float(smooth_sigma_m),
        "fill_m": float(fill_m),
        "min_coverage": float(min_coverage),
        "paddocks_with_terrain": n_used,
        "paddocks_in_boundaries": int(len(gdf_fields)),
        "field_stats": stats,
        "skipped_files": skipped,
        "validation": {"reference": "Copernicus GLO-30", "note": "validated on the Burrandong archive at r=0.9997; mean offset +5.4 m, 0.48 m SD; not re-run per run"},
        "copernicus_fill": cop_info or None,
    }
    log_fn(f"Terrain: {n_used}/{len(gdf_fields)} paddocks used (harvest Elevation)")
    return feats, meta


# --------------------------------------------------------------------------- #
# Feature design, k choice, site selection
# --------------------------------------------------------------------------- #
def assemble_design(
    features: dict[str, np.ndarray],
    mask: np.ndarray,
    group_weights: dict[str, float] | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Build the weighted, standardised design matrix for the masked pixels.

    Returns X with shape (n_mask, n_features) and metadata (feature order,
    effective weights, physical values, z arrays on the full grid). Feature
    statistics use only finite values inside ``mask`` (a feature with gaps must
    not turn its z-array into all-NaN -> all-zero).
    """
    weights = dict(DEFAULT_GROUP_WEIGHTS)
    if group_weights:
        weights.update(group_weights)
    present: dict[str, list[str]] = {}
    finite_frac: dict[str, float] = {}
    nmask = max(1, int(mask.sum()))
    for grp, feats in FEATURE_GROUPS.items():
        have = []
        for f in feats:
            arr = features.get(f)
            if arr is None:
                continue
            frac = float(np.isfinite(arr[mask]).mean())
            if frac * nmask > 10 and frac >= 0.5:
                have.append(f)
                finite_frac[f] = frac
        if have:
            present[grp] = have
    total_w = sum(weights.get(g, 0.0) for g in present) or 1.0
    z_arrays: dict[str, np.ndarray] = {}
    eff_weights: dict[str, float] = {}
    cols = []
    names = []
    scale: dict[str, dict[str, float]] = {}
    for grp, feats in present.items():
        gw = weights.get(grp, 0.0) / total_w
        if gw <= 0:
            continue
        sub_total = sum(FEATURE_GROUPS[grp][f] for f in feats)
        for f in feats:
            arr = features[f].astype("float32")
            vals = arr[mask]
            vals = vals[np.isfinite(vals)]
            med = float(np.median(vals))
            q25, q75 = np.percentile(vals, [25, 75])
            iqr = float(q75 - q25) or (float(np.std(vals)) or 1.0)
            z = np.clip((arr - med) / iqr, -3.5, 3.5)
            z = np.where(np.isfinite(z), z, 0.0).astype("float32")
            w = gw * (FEATURE_GROUPS[grp][f] / sub_total)
            z_arrays[f] = z
            eff_weights[f] = w
            names.append(f)
            cols.append((np.sqrt(w) * z)[mask])
            scale[f] = {"median": med, "iqr": iqr, "finite_fraction": round(finite_frac[f], 3)}
    X = np.column_stack(cols).astype("float32") if cols else np.zeros((int(mask.sum()), 0), dtype="float32")
    meta = {
        "feature_order": names,
        "effective_weights": eff_weights,
        "group_weights_used": {g: weights.get(g, 0.0) / total_w for g in present},
        "group_weights_input": {g: float(weights.get(g, 0.0)) for g in FEATURE_GROUPS},
        "group_features": present,
        "groups_present": list(present),
        "z_arrays": z_arrays,
        "scale": scale,
    }
    return X, meta


def paddock_design(
    design_meta: dict[str, Any],
    features: dict[str, np.ndarray],
    mask_f: np.ndarray,
    *,
    min_coverage: float = 0.8,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Design matrix for one paddock, re-normalising group weights over the
    groups actually available inside it.

    A paddock without yield (coverage < min_coverage) keeps the other groups at
    their original proportions (e.g. NDVI 0.44 / barest 0.25 / soil 0.31)
    instead of receiving a neutral yield vote that would dilute the strata.
    """
    z_arrays = design_meta["z_arrays"]
    gw_in = design_meta["group_weights_input"]
    available: dict[str, list[str]] = {}
    total = 0.0
    for grp, feats in design_meta["group_features"].items():
        if float(gw_in.get(grp, 0.0)) <= 0:
            continue
        ok = []
        for f in feats:
            arr = features.get(f)
            if arr is None or f not in z_arrays:
                continue
            if float(np.isfinite(arr[mask_f]).mean()) >= min_coverage:
                ok.append(f)
        if ok:
            available[grp] = ok
            total += gw_in.get(grp, 0.0)
    total = total or 1.0
    cols = []
    names = []
    eff: dict[str, float] = {}
    for grp, feats in available.items():
        sub_total = sum(FEATURE_GROUPS[grp][f] for f in feats)
        for f in feats:
            w = (gw_in.get(grp, 0.0) / total) * (FEATURE_GROUPS[grp][f] / sub_total)
            cols.append((np.sqrt(w) * z_arrays[f])[mask_f])
            names.append(f)
            eff[f] = w
    X = np.column_stack(cols).astype("float32") if cols else np.zeros((int(mask_f.sum()), 0), dtype="float32")
    meta = {
        "paddock_features": names,
        "paddock_effective_weights": eff,
        "paddock_group_weights_used": {g: gw_in.get(g, 0.0) / total for g in available},
    }
    return X, meta


def choose_k(
    X_sample: np.ndarray,
    max_sites: int = 5,
    min_silhouette: float = 0.18,
    min_var_explained: float = 0.45,
    tolerance: float = 0.03,
    seed: int = 42,
    *,
    rule: str = "silhouette",
    dispersion_target: float | None = None,
    area_ha: float | None = None,
    ha_per_site: float | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Fit k=1..max_sites on block-mean features and choose k.

    rule="silhouette" (legacy): among k with silhouette >= min_silhouette and
        variance explained >= min_var_explained, take the highest silhouette
        (ties -> smaller k); if none qualifies, smallest k within `tolerance`
        of the best silhouette; else k=1.

    rule="dispersion": smallest k whose within-stratum dispersion (RMS distance
        to the centroid in weighted z units) is <= dispersion_target; then apply
        an area floor: k = max(k_dispersion, ceil(area_ha / ha_per_site)),
        capped at max_sites.
    """
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    n = len(X_sample)
    rows: list[dict[str, Any]] = []
    total_ss = float(((X_sample - X_sample.mean(axis=0)) ** 2).sum())
    sil_sub = X_sample
    if len(sil_sub) > 6000:
        rng = np.random.default_rng(seed)
        sil_sub = X_sample[rng.choice(len(X_sample), size=6000, replace=False)]
    for k in range(1, max_sites + 1):
        km = KMeans(n_clusters=k, n_init=5, random_state=seed).fit(X_sample)
        inertia = float(km.inertia_)
        var_exp = 1.0 - inertia / total_ss if total_ss > 0 else float("nan")
        sil = float("nan")
        if k > 1:
            try:
                sil = float(silhouette_score(sil_sub, km.predict(sil_sub)))
            except Exception:
                sil = float("nan")
        rows.append({
            "k": k,
            "inertia": inertia,
            "variance_explained": var_exp,
            "silhouette": sil,
            "rms": float(math.sqrt(inertia / max(1, n))),
        })
    chosen = 1
    if rule == "dispersion":
        best_rms = float(rows[0]["rms"])
        k_var = 1 if dispersion_target is None or best_rms <= dispersion_target else max_sites
        if dispersion_target is not None and best_rms > dispersion_target:
            ok = [r["k"] for r in rows if r["rms"] <= dispersion_target]
            k_var = min(ok) if ok else max_sites
        k_area = 1
        if area_ha and ha_per_site and ha_per_site > 0:
            k_area = int(math.ceil(area_ha / ha_per_site))
        chosen = max(1, min(max(k_var, k_area), max_sites))
    else:
        best = max((r["silhouette"] for r in rows if r["k"] > 1 and np.isfinite(r["silhouette"])), default=float("nan"))
        if np.isfinite(best) and best >= min_silhouette:
            meeting = [
                r for r in rows
                if r["k"] > 1 and np.isfinite(r["silhouette"])
                and r["silhouette"] >= min_silhouette
                and r["variance_explained"] >= min_var_explained
            ]
            if meeting:
                best_sil = max(r["silhouette"] for r in meeting)
                chosen = min(r["k"] for r in meeting if r["silhouette"] >= best_sil - 1e-9)
            else:
                cands = [r for r in rows if r["k"] > 1 and np.isfinite(r["silhouette"]) and r["silhouette"] >= best - tolerance]
                chosen = min(r["k"] for r in cands)
    for r in rows:
        r["chosen"] = r["k"] == chosen
    return rows, chosen


def block_keys(mask: np.ndarray, grid: Grid, block_px: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Block id for each masked pixel (row-major) and the pixel row/col indices."""
    rows, cols = np.nonzero(mask)
    ncols = grid.width // block_px + 1
    keys = (rows // block_px).astype(np.int64) * ncols + (cols // block_px).astype(np.int64)
    return keys, rows, cols


def block_means(X: np.ndarray, keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean feature vector per block; returns (sorted block ids, block means)."""
    df = pd.DataFrame(X)
    df["_block"] = keys
    g = df.groupby("_block", sort=True).mean()
    return g.index.to_numpy(dtype=np.int64), g.to_numpy(dtype="float32")


def local_heterogeneity(z_arrays: dict[str, np.ndarray], grid: Grid) -> np.ndarray:
    """Mean |z - 3x3 mean(z)| across features: high on stratum transition edges."""
    h = np.zeros(grid.shape(), dtype="float32")
    for f, z in z_arrays.items():
        smooth = ndimage.uniform_filter(z, size=3, mode="nearest")
        h += np.abs(z - smooth)
    h /= max(1, len(z_arrays))
    return h


def pick_sites(
    features: dict[str, np.ndarray],
    z_arrays: dict[str, np.ndarray],
    X: np.ndarray,
    mask: np.ndarray,
    field_idx: np.ndarray,
    field_names: list[str],
    grid: Grid,
    *,
    k: int,
    separation_m: float = 250.0,
    min_field_area_ha: float = 5.0,
    one_per_field: bool = True,
    block_px: int = 4,
    heterogeneity: np.ndarray | None = None,
    seed: int = 42,
    log_fn=log,
) -> tuple[list[dict[str, Any]], np.ndarray]:
    """Cluster block-mean features and choose the most representative feasible pixel
    per stratum (strata are uniform within each block; sites are picked at pixel
    resolution). Pass a single-paddock mask for per-paddock selection."""
    from sklearn.cluster import KMeans

    yy, xx = np.nonzero(mask)
    Xm = X
    keys, _, _ = block_keys(mask, grid, block_px)
    if block_px > 1:
        bkeys, Xb = block_means(Xm, keys)
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(Xb)
        labels_m = km.labels_[np.searchsorted(bkeys, keys)]
    else:
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(Xm)
        labels_m = km.labels_
    centers = km.cluster_centers_
    # squared distance of every masked pixel to its cluster centre
    d2 = ((Xm - centers[labels_m]) ** 2).sum(axis=1)

    # local heterogeneity: mean |z - 3x3 mean(z)| across features (context window)
    h = heterogeneity if heterogeneity is not None else local_heterogeneity(z_arrays, grid)
    h_med = float(np.median(h[mask])) or 1.0
    hn = h / h_med

    labels_full = np.full(grid.shape(), -1, dtype="int16")
    labels_full[mask] = labels_m
    order = np.argsort(-np.bincount(labels_m, minlength=k))
    picked: list[dict[str, Any]] = []
    used_fields: set[int] = set()
    picked_xy: list[tuple[float, float]] = []
    picked_rc: set[tuple[int, int]] = set()

    def feasible_mask(cand: np.ndarray, allow_used_field: bool, sep: float) -> np.ndarray:
        f = cand.copy()
        for pr, pc in picked_rc:
            f[pr, pc] = False
        if one_per_field and not allow_used_field:
            for fid in used_fields:
                f &= field_idx != fid
        if picked_xy:
            tree = cKDTree(np.array(picked_xy))
            rr, cc = np.nonzero(f)
            if rr.size:
                xs = grid.transform.c + (cc + 0.5) * grid.res
                ys = grid.transform.f - (rr + 0.5) * grid.res
                dist, _ = tree.query(np.c_[xs, ys], k=1)
                ok = dist >= sep
                f[rr[~ok], cc[~ok]] = False
        return f

    for c in order:
        share = float((labels_m == c).sum()) / max(1, len(labels_m))
        base = np.zeros(grid.shape(), dtype=bool)
        sel = labels_full == c
        base[sel] = mask[sel]
        if not base.any():
            continue
        score = np.full(grid.shape(), np.inf, dtype="float32")
        score[yy[labels_m == c], xx[labels_m == c]] = d2[labels_m == c]
        score = score + 0.5 * hn
        relaxed: list[str] = []
        cand = feasible_mask(base, allow_used_field=False, sep=separation_m)
        if not cand.any() and one_per_field:
            relaxed.append("one_site_per_paddock")
            cand = feasible_mask(base, allow_used_field=True, sep=separation_m)
        if not cand.any():
            relaxed.append("separation_halved")
            cand = feasible_mask(base, allow_used_field=True, sep=separation_m / 2)
        if not cand.any():
            relaxed.append("separation_ignored")
            cand = feasible_mask(base, allow_used_field=True, sep=0.0)
        if not cand.any():
            log_fn(f"  cluster {c}: no feasible pixel left (share {share:.1%}) — stratum skipped")
            continue
        s = np.where(cand, score, np.inf)
        r, cc = np.unravel_index(int(np.argmin(s)), s.shape)
        x, y = grid.xy(int(r), int(cc))
        fid = int(field_idx[r, cc])
        picked.append(
            {
                "row": int(r),
                "col": int(cc),
                "x": x,
                "y": y,
                "cluster": int(c),
                "share_pct": round(share * 100.0, 1),
                "field_index": fid,
                "field": field_names[fid - 1] if 1 <= fid <= len(field_names) else "outside",
                "score": float(s[r, cc]),
                "constraints_relaxed": relaxed,
                "labels": labels_full,
            }
        )
        used_fields.add(fid)
        picked_xy.append((x, y))
        picked_rc.add((int(r), int(cc)))
    return picked, labels_full


# --------------------------------------------------------------------------- #
# Outputs
# --------------------------------------------------------------------------- #
def _fmt(v: Any, nd: int = 2) -> str:
    if v is None:
        return ""
    try:
        f = float(v)
    except Exception:
        return str(v)
    return "" if not np.isfinite(f) else f"{f:.{nd}f}"


def write_sites(
    chosen: list[dict[str, Any]],
    features: dict[str, np.ndarray],
    grid: Grid,
    gdf_fields: gpd.GeoDataFrame,
    field_names: list[str],
    out_dir: Path,
    plot_radius_m: float,
    farm: str,
) -> gpd.GeoDataFrame:
    """Assign site ids, write sites.geojson/csv and site plot buffers."""
    ordered = sorted(chosen, key=lambda d: (d["field_index"], d["cluster"]))
    records: list[dict[str, Any]] = []
    points: list[Point] = []
    for i, s in enumerate(ordered):
        sid = f"S{i + 1}"
        s["site_id"] = sid
        fid = int(s["field_index"])
        x, y = float(s["x"]), float(s["y"])
        dist = float(gdf_fields.geometry.iloc[fid - 1].boundary.distance(Point(x, y)))
        rec: dict[str, Any] = {
            "site_id": sid,
            "farm": farm,
            "field": s["field"],
            "field_id": str(gdf_fields["field_id"].iloc[fid - 1]) if "field_id" in gdf_fields.columns else f"F{fid}",
            "paddock_area_ha": round(float(s.get("paddock_area_ha", np.nan)), 1),
            "interior_ha": round(float(s.get("interior_ha", np.nan)), 1),
            "n_sites_in_paddock": int(s.get("n_sites_in_paddock", 1)),
            "site_in_paddock": int(s["cluster"]) + 1,
            "stratum_share_pct": round(float(s["share_pct"]), 1),
            "plot_radius_m": plot_radius_m,
            "dist_to_boundary_m": round(dist, 1),
            "score": round(float(s["score"]), 3),
            "constraints_relaxed": ";".join(s["constraints_relaxed"]),
            "zone_id": int(s.get("zone_id", 0)),
            "role": str(s.get("role", "")),
            "placement_preference": str(s.get("placement_preference", "")),
            "dominant_zone_id": int(s.get("dominant_zone_id", 0) or 0),
            "separation_used_m": float(s.get("separation_used_m", 0.0) or 0.0),
        }
        for f, arr in features.items():
            if arr is not None:
                rec[f] = float(arr[int(s["row"]), int(s["col"])])
        records.append(rec)
        points.append(Point(x, y))
    g = gpd.GeoDataFrame(records, geometry=points, crs=GRID_CRS).to_crs(4326)
    g["lon"] = g.geometry.x.round(6)
    g["lat"] = g.geometry.y.round(6)
    cols = [c for c in g.columns if c not in ("geometry", "lon", "lat")]
    idx = cols.index("constraints_relaxed") + 1
    g = g[cols[:idx] + ["lon", "lat"] + cols[idx:] + ["geometry"]]
    for c in g.columns:
        if c in ("geometry", "site_id", "farm", "field", "field_id", "lon", "lat", "constraints_relaxed"):
            continue
        if __import__("pandas").api.types.is_numeric_dtype(g[c]):
            g[c] = g[c].astype(float).round(3)
    g.to_file(out_dir / "sites.geojson", driver="GeoJSON")
    g.drop(columns="geometry").to_csv(out_dir / "sites.csv", index=False)
    gm = g.to_crs(GRID_CRS)
    plots = gpd.GeoDataFrame(
        {"site_id": g["site_id"].tolist(), "field": g["field"].tolist(), "plot_radius_m": plot_radius_m},
        geometry=[pt.buffer(plot_radius_m) for pt in gm.geometry],
        crs=GRID_CRS,
    ).to_crs(4326)
    plots.to_file(out_dir / "site_plots.geojson", driver="GeoJSON")
    return g


def write_paddock_tables(
    paddock_meta: list[dict[str, Any]],
    k_rows: list[dict[str, Any]],
    sites: gpd.GeoDataFrame,
    out_dir: Path,
) -> list[dict[str, Any]]:
    """Write paddock_summary.csv and k_selection_by_paddock.csv; return summary rows."""
    import csv

    mind = {}
    if len(sites):
        for fid, sub in sites.groupby("field_id"):
            mind[str(fid)] = float(sub["dist_to_boundary_m"].min())
    rows = []
    for m in paddock_meta:
        rows.append(
            {
                "field": m["field"],
                "field_id": m["field_id"],
                "area_ha": m["area_ha"],
                "interior_ha": m["interior_ha"],
                "n_sites": m["n_sites"],
                "anchors_requested": m.get("anchors_requested"),
                "anchors_placed": m.get("anchors_placed"),
                "rms1": m.get("rms1"),
                "rms_chosen": m.get("rms_chosen"),
                "k_dispersion": m.get("k_dispersion"),
                "k_area": m.get("k_area"),
                "variance_explained": None if m.get("variance_explained") is None else round(float(m["variance_explained"]), 3),
                "silhouette": None if m.get("silhouette") is None else round(float(m["silhouette"]), 3),
                "min_site_boundary_dist_m": None if m["field_id"] not in mind else round(mind[m["field_id"]], 1),
            }
        )
    if rows:
        with open(out_dir / "paddock_summary.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    if k_rows:
        keys = ["field", "field_id", "k", "inertia", "variance_explained", "silhouette", "rms", "chosen"]
        with open(out_dir / "k_selection_by_paddock.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerows(k_rows)
    return rows


def make_map(
    features: dict[str, np.ndarray],
    chosen: list[dict[str, Any]],
    gdf_fields: gpd.GeoDataFrame,
    grid: Grid,
    out_dir: Path,
    plot_radius_m: float,
    paddock_meta: list[dict[str, Any]],
    coverage: dict[str, float] | None = None,
    farm: str = "",
    has_yield: bool = False,
    yield_title: str = "Yield (t/ha)",
) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm

    panels: list[tuple[str, str, str]] = []
    for f, title, cmap in [
        ("ndvi_median", "Sentinel-2 median NDVI (May-Oct)", "RdYlGn"),
        ("ndvi_p10", "NDVI 10th percentile (poor-zone signal)", "RdYlGn"),
        ("ndvi_p90", "NDVI 90th percentile (peak biomass)", "RdYlGn"),
        ("ndvi_cv", "NDVI CV (higher = less stable)", "magma_r"),
        ("barest_blue", "Barest-earth blue reflectance", "cividis"),
        ("bare_bsi", "Bare Soil Index (barest earth)", "BrBG"),
        ("elev_abs", "Absolute elevation (m, harvest DEM + CopDEM fill)", "terrain"),
        ("slope_pct", "Slope (%) — harvest DEM + CopDEM fill", "YlOrBr"),
        ("clay", "SLGA clay, 0-10 cm (%)", "YlOrBr"),
        ("sand", "SLGA sand, 0-10 cm (%)", "YlOrBr_r"),
        ("soc", "SLGA organic carbon, 0-10 cm (%)", "Greens"),
        ("ph", "SLGA pH(CaCl2), 0-10 cm", "coolwarm"),
        ("cec", "SLGA CEC, 0-10 cm (meq/100g)", "PuBu"),
        ("yield", yield_title, "YlGn"),
    ]:
        if f in features and features[f] is not None and np.isfinite(features[f]).sum() > 100:
            if coverage is not None and coverage.get(f, 1.0) < 0.95:
                title = title + " (white = no data)"
            panels.append((f, title, cmap))
    n = len(panels) + 1
    ncols = 4
    nrows = int(math.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.6 * ncols, 4.1 * nrows), squeeze=False)
    extent = (grid.bounds[0], grid.bounds[2], grid.bounds[1], grid.bounds[3])
    ordered = sorted(chosen, key=lambda d: int(str(d.get("site_id", "S0"))[1:] or 0))
    for ax, (f, title, cmap) in zip(axes.flat, panels):
        arr = features[f].copy()
        arr[~np.isfinite(arr)] = np.nan
        comp = arr[np.isfinite(arr)]
        vmin, vmax = np.percentile(comp, [2, 98])
        im = ax.imshow(arr, extent=extent, origin="upper", cmap=cmap, vmin=vmin, vmax=vmax, interpolation="nearest")
        plt.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
        ax.set_title(title, fontsize=9)
        ax.tick_params(labelleft=False, labelbottom=False, left=False, bottom=False)
        gdf_fields.to_crs(GRID_CRS).boundary.plot(ax=ax, color="0.25", linewidth=0.35)
        for s in ordered:
            ax.plot(s["x"], s["y"], marker="o", ms=5, mfc="white", mec="black", mew=1.0, zorder=5)

    ax = axes.flat[len(panels)]
    gd = gdf_fields.to_crs(GRID_CRS).copy()
    meta_by_idx = {m["field_index"]: m for m in paddock_meta}
    gd["n_sites"] = [int(meta_by_idx.get(i + 1, {}).get("n_sites", 0)) for i in range(len(gd))]
    maxk = max(1, int(gd["n_sites"].max()))
    cmap2 = plt.get_cmap("YlOrRd", maxk)
    bounds = np.arange(0.5, maxk + 1.5, 1.0)
    norm2 = BoundaryNorm(bounds, cmap2.N)
    gd.plot(column="n_sites", ax=ax, cmap=cmap2, norm=norm2, edgecolor="0.3", linewidth=0.45, zorder=1)
    for s in ordered:
        ax.plot(s["x"], s["y"], marker="o", ms=5.5, mfc="white", mec="black", mew=1.1, zorder=5)
        ax.add_patch(plt.Circle((s["x"], s["y"]), plot_radius_m, color="red", fill=False, lw=0.9, zorder=4))
        if len(ordered) <= 60:
            ax.annotate(s.get("site_id", ""), (s["x"], s["y"]), xytext=(3, 3), textcoords="offset points",
                        fontsize=4.6, zorder=6, bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none", alpha=0.65))
    sm = plt.cm.ScalarMappable(cmap=cmap2, norm=norm2)
    sm.set_array([])
    cb = fig.colorbar(sm, ax=ax, fraction=0.035, pad=0.02, ticks=list(range(1, maxk + 1)))
    cb.set_label("sites per paddock", fontsize=7)
    ax.set_title(f"Sites per paddock (1-{maxk}) + selected sites", fontsize=9)
    ax.tick_params(labelleft=False, labelbottom=False, left=False, bottom=False)
    for ax in axes.flat[len(panels) + 1:]:
        ax.axis("off")
    yield_note = "yield included" if has_yield else "yield NOT supplied — NDVI productivity proxy only"
    title = f"Soil sampling site selection — {farm}" if farm else "Soil sampling site selection"
    fig.suptitle(title, fontsize=13, y=0.995)
    fig.text(0.5, 0.957, f"Sentinel-2 NDVI (May-Oct) + DEA barest-earth blue + SLGA soil; {yield_note}",
             ha="center", fontsize=8, color="0.3")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    path = out_dir / "map_sites.png"
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def make_zone_map(
    chosen: list[dict[str, Any]],
    gdf_fields: gpd.GeoDataFrame,
    grid: Grid,
    zone_labels: np.ndarray,
    zone_rows: list[dict[str, Any]],
    out_dir: Path,
    farm: str = "",
    plot_radius_m: float = 20.0,
) -> Path:
    """Map farm-wide zones (categorical) with selected sites and sites-per-zone bars."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    K = int(len(zone_rows))
    cmap = plt.get_cmap("tab20", max(K, 1))
    colors = [cmap(i % max(K, 1)) for i in range(K)]
    fig = plt.figure(figsize=(16.0, 8.2), constrained_layout=True)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.45, 1.0])
    ax = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])
    zarr = np.where(zone_labels >= 0, zone_labels, np.nan).astype("float32")
    ext = (grid.bounds[0], grid.bounds[2], grid.bounds[1], grid.bounds[3])
    from matplotlib.colors import BoundaryNorm, ListedColormap

    cmap_list = ListedColormap(colors)
    norm = BoundaryNorm(np.arange(-0.5, K + 0.5, 1.0), K)
    ax.imshow(zarr, origin="upper", extent=ext, cmap=cmap_list, norm=norm, interpolation="nearest")
    gdf_fields.to_crs(GRID_CRS).boundary.plot(ax=ax, color="0.25", linewidth=0.55)
    ordered = sorted(chosen, key=lambda d: int(d.get("zone_id", 0)))
    for s in ordered:
        ax.plot(s["x"], s["y"], marker="o", ms=5.5, mfc="white", mec="black", mew=1.1, zorder=5)
        ax.add_patch(plt.Circle((s["x"], s["y"]), plot_radius_m, color="black", fill=False, lw=0.45, zorder=4))
    # zone ids at the median pixel of each zone
    for z in range(K):
        rr, cc = np.nonzero(zone_labels == z)
        if rr.size == 0:
            continue
        # median of pixel centres
        x = grid.transform.c + (np.median(cc) + 0.5) * grid.res
        y = grid.transform.f - (np.median(rr) + 0.5) * grid.res
        ax.text(x, y, f"Z{z + 1}", ha="center", va="center", fontsize=9, weight="bold",
                bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="0.3", lw=0.5, alpha=0.85), zorder=6)
    ax.set_title(f"{farm} — {K} farm-wide zones and {len(chosen)} sites", fontsize=13)
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3])
    ax.tick_params(labelleft=False, labelbottom=False, left=False, bottom=False)
    # right: sites per zone
    ys = np.arange(K)
    counts = [int(r.get("total_sites", r.get("picked_sites", 0))) for r in zone_rows]
    ax2.barh(ys, counts, color=colors, edgecolor="0.3", linewidth=0.3)
    ax2.set_yticks(ys)
    ax2.set_yticklabels([f"Z{i + 1}" for i in range(K)], fontsize=7.5)
    ax2.invert_yaxis()
    ax2.set_xlabel("sites")
    ax2.set_title("Sites per zone", fontsize=11)
    ax2.set_xlim(0, max(counts + [1]) + 1)
    for i, c in enumerate(counts):
        ax2.text(c + 0.08, i, str(c), va="center", fontsize=7.5)
    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)
    fig.suptitle("Farm-wide absolute zones and selected soil sampling sites", fontsize=14)
    path = out_dir / "map_zones.png"
    fig.savefig(path, dpi=140)
    plt.close(fig)
    return path


def write_report(
    out_dir: Path,
    sites: gpd.GeoDataFrame,
    paddock_rows: list[dict[str, Any]],
    features: dict[str, np.ndarray],
    meta: dict[str, Any],
    design: dict[str, Any],
    gdf_fields: gpd.GeoDataFrame,
    plot_radius_m: float,
    headland_m: float,
    farm: str,
    site_buffer_m: float = 0.0,
) -> None:
    counts = [int(r["n_sites"]) for r in paddock_rows if r["n_sites"] > 0]
    lines: list[str] = []
    lines.append(f"# Soil sampling site selection — {farm}")
    lines.append("")
    lines.append(f"Generated: {utcnow()}")
    lines.append("")
    if counts:
        lines.append(f"Selected **{len(sites)} sites across {len(counts)} paddocks** "
                     f"({len(gdf_fields)} paddocks after filters, {gdf_fields.to_crs(GRID_CRS).area.sum() / 1e4:,.0f} ha): "
                     f"**{min(counts)}-{max(counts)} sites per paddock** (mean {np.mean(counts):.1f}, median {np.median(counts):.0f}); "
                     f"{sum(1 for c in counts if c == 1)} paddock(s) needed one site and "
                     f"{sum(1 for c in counts if c >= 3)} needed three or more.")
        lines.append("")
        if meta.get("selection", {}).get("design") in ("hybrid", "zones"):
            if meta.get("selection", {}).get("anchors", 0) == 0:
                lines.append("Design: **farm-wide zone design** — every site comes from the paddock interiors and is allocated "
                             "across farm-wide absolute zones (no paddock anchors); see 'How the number of sites per paddock was chosen'.")
            else:
                lines.append("Design: **hybrid farm-wide budget** — one anchor site per paddock, placed in the paddock's "
                             "dominant farm-wide zone (nearest that zone's centroid), plus extra sites allocated across "
                             "farm-wide absolute zones (see 'How the number of sites per paddock was chosen').")
        else:
            lines.append("Each paddock was stratified **independently**: its own within-paddock feature variability drives "
                         "how many sites it receives, capped at `--max-sites` (default 5).")
    lines.append("")
    selm_budget = (meta.get("selection", {}) or {}).get("budget") or {}
    if selm_budget:
        lines.append("## Sampling budget")
        lines.append("")
        lines.append(f"- Requested total: **{selm_budget.get('total_sites_requested')}** (hard upper limit); "
                     f"achieved: **{selm_budget.get('total_sites_achieved')}**.")
        lines.append(f"- In-scope paddocks: {selm_budget.get('in_scope_paddocks')} x "
                     f"--min-per-paddock {selm_budget.get('min_per_paddock')}; anchors requested "
                     f"{selm_budget.get('anchor_sites_requested')}, achieved {selm_budget.get('anchor_sites_achieved')}.")
        lines.append(f"- Farm-wide strata: {selm_budget.get('farm_zones')}; mandatory --min-zone-sites "
                     f"{selm_budget.get('min_zone_sites')} per stratum ({selm_budget.get('min_total_required')} minimum total). "
                     f"Zone sites requested {selm_budget.get('zone_sites_requested')}, achieved "
                     f"{selm_budget.get('zone_sites_achieved')}.")
        excluded_p = selm_budget.get("excluded_paddocks") or []
        if excluded_p:
            lines.append("- **Paddocks excluded from anchor budget (narrow/insufficient interior area):**")
            for ex_ in excluded_p:
                lines.append(f"  - {ex_.get('field')} ({ex_.get('field_id')}): {ex_.get('reason')}; "
                             f"interior {_fmt(ex_.get('interior_ha'), 2)} ha")
        shortfalls = selm_budget.get("unfulfilled_constraints") or []
        if shortfalls:
            lines.append("- **Unfulfilled constraints:**")
            for item in shortfalls:
                lines.append(f"  - {item}")
        else:
            lines.append("- All requested allocations were met.")
        zone_rows_rep = meta.get("selection", {}).get("zone_rows") or []
        if zone_rows_rep:
            lines.append("")
            lines.append("| stratum | area ha | min zone sites | requested zone sites | achieved zone sites | shortfall | anchors | total sites |")
            lines.append("|---|---|---|---|---|---|---|---|")
            for zr_ in zone_rows_rep:
                lines.append(f"| {zr_.get('zone')} | {_fmt(zr_.get('area_ha'), 1)} | {zr_.get('min_required_sites', 0)} | "
                             f"{zr_.get('target_sites')} | {zr_.get('picked_sites')} | {zr_.get('shortfall_sites', 0)} | "
                             f"{zr_.get('anchor_sites', 0)} | {zr_.get('total_sites', 0)} |")
        lines.append("")
    lines.append("## Sites per paddock")
    lines.append("")
    lines.append("| field | area ha | interior ha | anchors req/placed | sites | dispersion before | dispersion after | variance explained | silhouette | min site-boundary dist (m) |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in paddock_rows:
        if r["n_sites"] <= 0:
            continue
        ar_ = r.get("anchors_requested")
        ap_ = r.get("anchors_placed")
        anchor_txt = "" if ar_ is None else f"{ar_}/{ap_}"
        lines.append(f"| {r['field']} | {_fmt(r['area_ha'], 1)} | {_fmt(r['interior_ha'], 1)} | {anchor_txt} | {r['n_sites']} | "
                     f"{_fmt(r.get('rms1'), 2)} | {_fmt(r.get('rms_chosen'), 2)} | "
                     f"{_fmt(r['variance_explained'], 3)} | {_fmt(r['silhouette'], 3)} | {_fmt(r['min_site_boundary_dist_m'], 1)} |")
    lines.append("")
    lines.append("## Selected sites")
    lines.append("")
    show = ["site_id", "field", "site_in_paddock", "stratum_share_pct", "lon", "lat"]
    for f in ("ndvi_median", "ndvi_p10", "barest_blue", "clay", "soc", "ph", "yield", "elev_abs", "slope_pct"):
        if f in sites.columns:
            show.append(f)
    show += ["dist_to_boundary_m"]
    lines.append("| " + " | ".join(show) + " |")
    lines.append("|" + "|".join(["---"] * len(show)) + "|")
    for _, r in sites.iterrows():
        vals = []
        for c in show:
            if c in ("site_id", "field"):
                vals.append(str(r[c]))
            else:
                vals.append(_fmt(r[c], 3 if c in ("ndvi_median", "ndvi_p10", "barest_blue") else 1))
        lines.append("| " + " | ".join(vals) + " |")
    lines.append("")
    lines.append(f"Each site is a composite-sampling plot of radius {plot_radius_m} m (~{math.pi * plot_radius_m ** 2 / 10000:.2f} ha), "
                 f"with its centre at least {headland_m + site_buffer_m:.0f} m inside the paddock boundary "
                 f"(production headland {headland_m:.0f} m plus site buffer {site_buffer_m:.0f} m; plot radius {plot_radius_m:.0f} m is plot size). `stratum_share_pct` is the share of that paddock's interior "
                 f"in the site's stratum. `dist_to_boundary_m` is the measured distance from the site point to the paddock boundary.")
    if meta.get("selection", {}).get("design") in ("hybrid", "zones"):
        lines.append("")
        lines.append("`zone_id` is the farm-wide absolute zone of every site (anchors included); `role` is `anchor` (requested per paddock) or `zone`. `stratum_share_pct` is the "
                     "share of that paddock's interior in the site's farm-wide zone (for an anchor, the share in its dominant "
                     "zone). Dispersion and variance columns in the table above apply only to `--design per_paddock`.")
    if (meta.get("yield") or {}).get("feature_kind") == "relative_yield_index":
        lines.append("")
        lines.append("The `yield` column in this table is the multi-year relative yield index (z units), not t/ha; "
                     "raw t/ha medians by season are in `provenance.json` under `yield.field_stats`.")
    lines.append("")
    lines.append("## How the number of sites per paddock was chosen")
    lines.append("")
    selm = meta.get("selection", {})
    if selm.get("design") in ("hybrid", "zones"):
        if selm.get("anchors", 0) == 0:
            lines.append(f"**Farm-wide zone design (no anchors).** {selm.get('total_sites_target')} sites allocated across "
                         f"**{selm.get('farm_zones')} farm-wide absolute zones** in proportion to zone area (largest remainder, "
                         "minimum one per zone). Zones are k-means clusters of 40 m block means over the whole farm using the "
                         "complete **absolute** layers (" + ", ".join(selm.get("zone_features", [])) + "); "
                         + ("farm-relative yield (`yield_farm`, farm crop-season standardised) is included via masked k-means — "
                            "blocks without yield use the remaining features with weights re-normalised, no imputation. "
                            if selm.get("yield_farm_in_zones") else
                            "yield is not included in zone definition. ")
                         + f"Zone count: {selm.get('k_method') or 'n/a'}. "
                         "Zones may span paddocks; per-paddock counts are an outcome and "
                         "may be zero. Within a zone each site is a pixel nearest the zone centroid (plus a local-heterogeneity "
                         "penalty), keeping at least " + str(_fmt(selm.get("site_separation_m_cap"), 0)) + " m from every other "
                         "site, relaxing by half if needed. `zone_rows` in provenance.json lists each zone's area and sites.")
        else:
            lines.append(f"**Hybrid farm-wide budget.** Requested total {selm.get('total_sites_target')} sites (hard upper limit): "
                     f"{selm.get('anchor_sites_requested', selm.get('anchors'))} anchor(s) requested ({selm.get('anchors')} placed; "
                     f"{selm.get('min_per_paddock', 1)} per in-scope paddock) in each paddock's dominant farm-wide zone "
                         "(nearest that zone's centroid) plus "
                         f"{selm.get('zone_sites_requested', selm.get('extra_sites'))} zone sites requested "
                         f"({selm.get('extra_sites')} placed) across **{selm.get('farm_zones')} farm-wide zones**; "
                         f"mandatory minimum additional sites per stratum = {selm.get('min_zone_sites', 0)}. "
                         "Anchors are paddock-coverage sites (role=anchor) and are reported separately; zone_sites are the stratum sample, not the total including anchors. "
                         "Zones are k-means clusters of 40 m block means over the whole farm using the complete **absolute** layers ("
                         + ", ".join(selm.get("zone_features", [])) + "); "
                         + ("farm-relative yield (`yield_farm`, farm crop-season standardised) is included via masked k-means — "
                            "blocks without yield use the remaining features with weights re-normalised, no imputation. "
                            if selm.get("yield_farm_in_zones") else
                            "yield is not included in zone definition. ")
                         + f"Zone count: {selm.get('k_method') or 'n/a'}. Within each zone an extra site is the pixel nearest the zone "
                         "centroid (plus a local-heterogeneity penalty), keeping at least "
                         f"{_fmt(selm.get('site_separation_m_cap'), 0)} m from every other site, relaxing by half if needed. "
                         "See the Sampling budget section for requested vs achieved counts and any spatial shortfalls; `zone_rows` lists each zone's area, targets and achieved sites.")
    elif selm.get("k_rule", "dispersion") == "dispersion":
        lines.append("For every paddock separately, 40 m block means of the standardised, weighted features were clustered for "
                     "k = 1..`--max-sites` (capped at `floor(interior_ha / --min-ha-per-site)`). Within-stratum dispersion is the "
                     "RMS distance from the cluster centroid in weighted z units. The chosen k is the smallest k that brings "
                     f"dispersion down to the target of **{_fmt(selm.get('dispersion_target'), 2)}** "
                     f"({selm.get('dispersion_target_rule', '')}), i.e. at most the typical paddock's total variability; "
                     "then an area floor is applied: k = max(k_dispersion, ceil(area_ha / `--ha-per-site`)). "
                     "The full k table (dispersion, variance explained, silhouette) is in `k_selection_by_paddock.csv`.")
    else:
        lines.append("For every paddock separately, 40 m block means of the standardised, weighted features were clustered for "
                     "k = 1..`--max-sites` (capped by area: at least `--min-ha-per-site` ha of interior per site). "
                     "The chosen k is the highest-silhouette k with silhouette >= 0.18 and variance explained >= 0.45; "
                     "if none meets the variance target, the smallest k within 0.03 of the best silhouette; otherwise k = 1. "
                     "The full per-paddock table is in `k_selection_by_paddock.csv`.")
    lines.append("")
    if meta.get("effective_site_separation_m") and selm.get("design") not in ("hybrid", "zones"):
        lines.append(f"Site spacing inside a paddock is min(`--site-separation-m` cap, 0.7*sqrt(interior_ha*10000/k)); "
                     f"median across paddocks {float(meta['effective_site_separation_m']):.0f} m.")
        lines.append("")
    lines.append("## Data used")
    lines.append("")
    s2 = meta.get("s2", {})
    lines.append(f"- NDVI: {s2.get('scene_count', '?')} Sentinel-2 L2A scenes, May-Oct of {s2.get('start', '?')[:4]}-{s2.get('end', '?')[:4]}, "
                 f"cloud cover < {s2.get('max_cloud')}%, SCL-masked; metrics median / p10 / p90 / CV (min {s2.get('min_observations')} observations).")
    be = meta.get("barest", {})
    line = f"- Barest earth: {be.get('source', 'not used')}" + (f" — tile {be.get('tile')}" if be.get("tile") else "")
    gf = be.get("gap_fill")
    if gf:
        line += (f"; DEA coverage {gf.get('coverage_before', 1.0):.0%} of paddock interior, filled to "
                 f"{gf.get('coverage_after', 1.0):.0%} with the Sentinel-2 bare-soil blue composite"
                 f" (level-matched to DEA; see provenance.json)")
    lines.append(line)
    soil = meta.get("soil", {})
    lines.append(f"- Soil: {soil.get('source', 'not used')} ({soil.get('depth', '')}); properties: {', '.join(soil.get('features', []))}")
    yl = meta.get("yield")
    if yl and yl.get("feature_kind") == "relative_yield_index":
        cl = yl.get("cleaning", {})
        lines.append(
            f"- Yield: {yl.get('source')} — {yl.get('paddocks_with_yield')}/{yl.get('paddocks_in_boundaries')} paddocks with yield; "
            f"cleaned to 0 < yield <= {cl.get('max_t_ha_inclusive')} t/ha; {yl.get('aggregation')}; "
            f"{yl.get('normalisation')}. The `yield` feature is this **relative index (z)**, not t/ha. "
            "Paddocks without yield re-normalise the NDVI/barest/soil group weights instead of receiving a neutral yield value."
        )
    elif yl:
        lines.append(f"- Yield: {yl.get('source')} ({yl.get('path')}); column {yl.get('column')}; {yl.get('unit_detected')}")
    else:
        lines.append("- Yield: **not supplied** — yield weight redistributed over the other groups; NDVI peak (p90) is a productivity proxy only.")
    tl = meta.get("terrain")
    if tl and tl.get("available"):
        lines.append(
            f"- Terrain: {tl.get('source')} — {tl.get('paddocks_with_terrain')}/{tl.get('paddocks_in_boundaries')} paddocks; "
            f"{tl.get('method')} (Gaussian sigma {tl.get('smooth_sigma_m')} m); features `elev_abs` (m, absolute; Copernicus fill where harvest elevation is missing) "
            f"and `slope_pct` (%). Terrain is absolute (farm-wide), not paddock-centred; paddocks without any terrain re-normalise the other group weights."
        )
    lines.append("")
    lines.append("Weights used (groups, after re-normalising to available data): " + ", ".join(f"{k}={v:.2f}" for k, v in design["group_weights_used"].items()))
    lines.append("")
    lines.append("Effective feature weights: " + ", ".join(f"{k}={v:.3f}" for k, v in design["effective_weights"].items()))
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append("- Gridded soil layers (SLGA/ASF, SoilGrids) are model-derived estimates, not a soil survey; they stratify sampling, they do not replace lab results.")
    lines.append("- NDVI integrates crop/pasture history and management, not only soil; combine the strata with local knowledge (drainage, rock, old tracks, fertiliser history).")
    lines.append("- Barest-earth blue is a bare-soil reflectance composite (DEA Sentinel-2 Barest Earth, 2017-2020); atmospheric/illumination differences and residual stubble can affect it. Treat it as a relative within-paddock covariate.")
    be_rep = (meta.get("barest") or {}).get("replaced_fields")
    if be_rep:
        lines.append(f"- Barest earth was replaced by the recent Sentinel-2 bare-soil blue composite (level-matched to DEA) in "
                     + ", ".join(be_rep.get("fields", [])) + "; BSI was dropped there. These paddocks were under tree plantation "
                     "when the DEA composite was built, so its surface reflectance no longer represents the current cropped soil.")
    be_mask = (meta.get("barest") or {}).get("masked_fields")
    if be_mask:
        lines.append("- Barest layers (barest_blue and bare_bsi) are set missing in "
                     + ", ".join(be_mask.get("fields", [])) + " because even the recent Sentinel-2 blue composite still showed "
                     "plantation canopy. Masked k-means and per-paddock design re-normalise over the remaining features.")
    ylm = meta.get("yield")
    if ylm and ylm.get("feature_kind") == "relative_yield_index":
        lines.append(f"- Yield covers {ylm.get('paddocks_with_yield')} of {ylm.get('paddocks_in_boundaries')} paddocks; "
                     "paddocks without yield use the remaining features (masked k-means / re-normalised weights). The `yield` "
                     "feature is a relative within-paddock index, so it does not carry crop-level t/ha differences between paddocks; "
                     "`yield_farm` (farm-relative) is used for farm-wide zones where available.")
        lines.append("- Yield zero points and >15 t/ha spikes are removed; multi-crop paddock-years are normalised per crop; "
                     "single-season paddocks rely on one harvest.")
    elif ylm:
        lines.append("- Yield was supplied as a single layer; check its date/units against the paddocks.")
    else:
        lines.append("- If yield was not supplied, the selection cannot balance yield zones; supply yield monitor data to enable the yield stratum.")
    tlm = meta.get("terrain")
    if tlm and tlm.get("available"):
        lines.append("- Elevation is absolute (metres), 10 m cells, ~0.4 m cross-season scatter (99% of cells within 1 m), "
                     "validated against Copernicus GLO-30 at r = 0.9997 (mean offset +5.4 m). It resolves paddock-scale relief, "
                     "not centimetre-scale depressions; slope is a 10 m gradient of a 10 m-smoothed surface. Paddocks without "
                     "harvest Elevation are filled from Copernicus GLO-30 (offset-matched) so the layer is farm-wide.")
    lines.append("- Design scope: farm-wide covariate strata and/or per-paddock strata are defined from model/remote covariates; "
                 "they support stratum-mean sampling where replicated but are not measured soil units, and no interpolated soil map is implied.")
    lines.append("- Paddocks under `--min-area-ha` (default 5 ha; e.g. feedlots/holding paddocks) were not assigned sites.")
    lines.append("")
    lines.append("## Sampling protocol suggestion")
    lines.append("")
    lines.append(f"- At each site, collect 8-12 cores (0-10 cm) within the {plot_radius_m:.0f} m radius, composite and mix; subsample ~500 g.")
    lines.append("- Record GPS point, photograph the plot and any surface features; avoid dams, gates, tree lines, old stock camps and fertiliser dumps inside the plot.")
    lines.append("- Test for the analytes that matter to your decision (e.g. pH, OC, P, K, S, CEC, texture); keep the lab and depth protocol constant across sites and seasons.")
    lines.append("- Where a chosen site is impractical (rock, infrastructure), use the same paddock stratum's next-best pixel (re-run with a higher score rank or inspect the feature grids).")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")


# --------------------------------------------------------------------------- #
# Main workflow
# --------------------------------------------------------------------------- #


def kmeans_masked(X: np.ndarray, obs: np.ndarray, w: np.ndarray, k: int, *,
                  seed: int = 42, n_init: int = 4, max_iter: int = 100):
    """K-means with per-row missing features (never imputes; re-normalises weights).

    Distance for row i to centre c = sum_j obs_ij * w_j * (x_ij - c_cj)^2 / sum_j obs_ij * w_j
    i.e. the weighted mean squared difference over the features available for that block.
    Centroids update from observed entries only. Initialisation fills missing values with the
    observed column mean for sklearn KMeans, then EM-style refinement uses the masked distance.
    Returns (inertia, labels, centres, min_dist).
    """
    from sklearn.cluster import KMeans

    X = np.asarray(X, dtype="float64")
    obs = np.asarray(obs, dtype=bool)
    w = np.asarray(w, dtype="float64")
    w = w / (w.sum() or 1.0)
    n, F = X.shape
    positive_observed = np.any(np.asarray(obs, dtype=bool) & (np.asarray(w, dtype=float) > 0)[None, :], axis=1)
    if np.any(~positive_observed):
        raise ValueError("kmeans_masked received block(s) with no observed features of positive effective weight; filter/reject them before clustering")
    colmean = np.zeros(F)
    for j in range(F):
        m = obs[:, j]
        colmean[j] = float(X[m, j].mean()) if m.any() else 0.0
    Ximp = X.copy()
    for j in range(F):
        Ximp[~obs[:, j], j] = colmean[j]
    wsum = obs @ w
    best = None
    for it in range(max(1, n_init)):
        lab = KMeans(n_clusters=k, n_init=1, random_state=seed + it).fit_predict(Ximp)
        C = np.zeros((k, F))
        dist = np.zeros((n, k))
        for _ in range(max_iter):
            for j in range(F):
                m = obs[:, j]
                xj = X[:, j]
                for c in range(k):
                    sel = (lab == c) & m
                    C[c, j] = xj[sel].mean() if sel.any() else colmean[j]
            for c in range(k):
                dist[:, c] = np.where(obs, (X - C[c]) ** 2, 0.0) @ w / np.maximum(wsum, 1e-9)
            new = dist.argmin(axis=1)
            if np.array_equal(new, lab):
                break
            lab = new
        mind = dist.min(axis=1)
        inertia = float(mind.sum())
        if best is None or inertia < best[0]:
            best = (inertia, lab.copy(), C.copy(), mind.copy())
    return best



def _halton(i: int, base: int) -> float:
    f = 1.0
    r = 0.0
    while i > 0:
        f /= base
        r += f * (i % base)
        i //= base
    return r


def _halton_order(mask: np.ndarray, rng: np.random.Generator) -> list[tuple[int, int]]:
    """Return a spatially balanced candidate order for a boolean zone mask."""
    rr, cc = np.nonzero(mask)
    if len(rr) == 0:
        return []
    rmin, rmax = int(rr.min()), int(rr.max())
    cmin, cmax = int(cc.min()), int(cc.max())
    n_points = int(min(120000, max(4000, len(rr) * 8)))
    shift_u, shift_v = float(rng.random()), float(rng.random())
    seen: set[tuple[int, int]] = set()
    order: list[tuple[int, int]] = []
    for i in range(1, n_points + 1):
        u = (_halton(i, 2) + shift_u) % 1.0
        v = (_halton(i, 3) + shift_v) % 1.0
        r_ = min(rmax, rmin + int(u * (rmax - rmin + 1)))
        c_ = min(cmax, cmin + int(v * (cmax - cmin + 1)))
        if mask[r_, c_] and (r_, c_) not in seen:
            seen.add((r_, c_))
            order.append((r_, c_))
    rest = [(int(r), int(c)) for r, c in zip(rr, cc) if (int(r), int(c)) not in seen]
    if rest:
        idx = rng.permutation(len(rest))
        order.extend(rest[j] for j in idx)
    return order


def select_hybrid(
    args: argparse.Namespace,
    features: dict[str, np.ndarray],
    design: dict[str, Any],
    grid: Grid,
    gdf: gpd.GeoDataFrame,
    field_names: list[str],
    interior: np.ndarray,
    interior_idx: np.ndarray,
    h: np.ndarray,
    block_px: int,
    log_fn=log,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[float], dict[str, Any]]:
    """Farm-wide zones first, then paddock anchors in the paddock's dominant zone.

    Zone features: complete absolute groups (NDVI, barest, soil, elevation, slope) plus farm-relative
    yield (yield_farm) where present. Masked k-means (no imputation). K from inertia elbow unless
    --farm-zones. Anchors: --min-per-paddock per paddock, placed in the paddock's dominant zone
    (largest area share) at the pixel nearest that zone's centroid (+ heterogeneity penalty).
    --total-sites is a hard upper limit. Extras: allocated across zones by the chosen allocation
    with an optional mandatory --min-zone-sites floor, and picked with spacing to all sites.
    """
    z_arrays = design["z_arrays"]
    placement_mode = str(getattr(args, "site_placement", "centroid"))
    bal_orders: dict[int, list[tuple[int, int]]] = {}
    total = int(getattr(args, "total_sites", 90))
    design_mode = str(getattr(args, "design", "hybrid"))
    if total <= 0:
        raise SystemExit("--total-sites must be a positive integer")
    min_per = 0 if design_mode == "zones" else int(getattr(args, "min_per_paddock", 1))
    if min_per < 0:
        raise SystemExit("--min-per-paddock must be >= 0")
    min_zone_req = int(getattr(args, "min_zone_sites", 0) or 0)
    if min_zone_req < 0:
        raise SystemExit("--min-zone-sites must be >= 0")
    h_med = float(np.median(h[interior])) or 1.0
    hn = h / h_med
    rows_all, cols_all = np.nonzero(interior)
    fids = sorted(int(v) for v in np.unique(interior_idx[interior]))
    required_px = max(16, block_px * block_px)
    strata_res = float(getattr(args, "strata_res_m", 40.0))
    anchor_fids: list[int] = []
    narrow_paddocks: list[dict[str, Any]] = []
    for fi in range(1, len(field_names) + 1):
        mask_fi = interior & (interior_idx == fi)
        npx_fi = int(mask_fi.sum())
        fname = field_names[fi - 1]
        fid_str = str(gdf["field_id"].iloc[fi - 1]) if fi - 1 < len(gdf) and "field_id" in gdf.columns else f"F{fi}"
        area_ha = float(gdf.geometry.area.iloc[fi - 1] / 1e4) if fi - 1 < len(gdf) else 0.0
        if npx_fi >= required_px:
            anchor_fids.append(fi)
        else:
            reason = ("no interior pixels after headland/site-clearance mask" if npx_fi == 0
                      else f"interior area {npx_fi * args.res_m * args.res_m / 1e4:.2f} ha "
                           f"({npx_fi} px) is below the {required_px} px minimum for {strata_res:g} m block clustering")
            narrow_paddocks.append({
                "field_index": fi, "field": fname, "field_id": fid_str,
                "area_ha": round(area_ha, 1),
                "interior_ha": round(npx_fi * args.res_m * args.res_m / 1e4, 2),
                "interior_pixels": npx_fi, "required_min_pixels": required_px,
                "reason": reason,
            })
    all_chosen: list[dict[str, Any]] = []
    pad_meta: dict[int, dict[str, Any]] = {}
    seps: list[float] = []
    picked_xy: list[tuple[float, float]] = []
    picked_rc: set[tuple[int, int]] = set()
    zone_rows: list[dict[str, Any]] = []
    rng_place = np.random.default_rng(42)
    info: dict[str, Any] = {"anchors": 0, "extra_target": 0, "farm_zones": 0,
                            "zone_features": [], "total_target": total}

    # ---------------- zone feature matrix (absolute + yield_farm where present)
    gw = design["group_weights_input"]
    zone_groups: dict[str, list[str]] = {}
    for grp, feats in design["group_features"].items():
        if grp == "yield" or float(gw.get(grp, 0.0)) <= 0:
            continue
        ok = []
        for f in feats:
            arr = features.get(f)
            if arr is not None and f in z_arrays and float(np.isfinite(arr[interior]).mean()) >= 0.95:
                ok.append(f)
        if ok:
            zone_groups[grp] = ok
    zone_feats: list[str] = []
    zone_w: list[float] = []
    for grp, feats in zone_groups.items():
        sub = sum(FEATURE_GROUPS[grp][f] for f in feats)
        for f in feats:
            zone_feats.append(f)
            zone_w.append(float(gw.get(grp, 0.0)) * (FEATURE_GROUPS[grp][f] / sub))
    yf = features.get("yield_farm")
    has_yf = yf is not None and float(np.isfinite(yf[interior]).mean()) >= 0.30
    if has_yf:
        zone_feats.append("yield_farm")
        zone_w.append(float(gw.get("yield", 0.17)))
    zone_w_arr = np.asarray(zone_w, dtype=float)
    if not zone_feats:
        raise SystemExit("no zone features available")

    Zcols = []
    for f in zone_feats:
        if f == "yield_farm":
            arr = features["yield_farm"].astype("float32")
            fin = np.isfinite(arr[interior])
            vals = arr[interior][fin]
            med = float(np.median(vals)); q25, q75 = np.percentile(vals, [25, 75])
            iqr = float(q75 - q25) or float(np.std(vals)) or 1.0
            z = np.clip((arr - med) / iqr, -3.5, 3.5).astype("float32")
            z = np.where(np.isfinite(arr), z, np.nan)
        else:
            z = z_arrays[f]
            raw = features.get(f)
            if raw is not None:
                z = np.where(np.isfinite(raw), z, np.nan)
        Zcols.append(z[rows_all, cols_all])
    Zpix = np.column_stack(Zcols).astype("float32")
    keys, _, _ = block_keys(interior, grid, block_px)
    uniq, inv = np.unique(keys, return_inverse=True)
    nb = len(uniq); F = len(zone_feats)
    Xb = np.zeros((nb, F), dtype="float32")
    obs = np.zeros((nb, F), dtype=bool)
    for j in range(F):
        v = Zpix[:, j]
        fin = np.isfinite(v)
        sums = np.bincount(inv, weights=np.where(fin, v, 0).astype(float), minlength=nb)
        cnt = np.bincount(inv, weights=fin.astype(float), minlength=nb)
        tot_b = np.bincount(inv, minlength=nb)
        Xb[:, j] = sums / np.maximum(cnt, 1)
        obs[:, j] = (cnt / np.maximum(tot_b, 1)) >= 0.8

    valid_blocks = np.any(obs & (zone_w_arr > 0)[None, :], axis=1)
    n_blocks_rejected = int((~valid_blocks).sum())
    if not valid_blocks.any():
        raise SystemExit("no 40 m blocks have observed zone features after masking")
    Xbf = Xb[valid_blocks]
    obsf = obs[valid_blocks]

    # ---------------- zone count: statistical diagnostics unless user supplied
    k_diag: list[dict[str, Any]] = []
    if getattr(args, "farm_zones", None):
        K = int(args.farm_zones)
        kmethod = "user supplied"
    else:
        kmax = int(min(24, max(3, total // 3)))
        colmean = np.zeros(F)
        for j in range(F):
            m = obsf[:, j]
            colmean[j] = float(Xbf[m, j].mean()) if m.any() else 0.0
        wsum = obsf @ zone_w_arr
        total_ss = float((np.where(obsf, (Xbf - colmean) ** 2, 0.0) @ zone_w_arr / np.maximum(wsum, 1e-9)).sum()) or 1.0
        for kk in range(2, kmax + 1):
            inert_i, _lab, _C, _mind = kmeans_masked(Xbf, obsf, zone_w_arr, kk, seed=42, n_init=2, max_iter=60)
            k_diag.append({"k": kk, "inertia": round(float(inert_i), 4),
                           "var_explained": round(float(1 - inert_i / total_ss), 4)})
        ks_arr = np.array([d["k"] for d in k_diag], dtype=float)
        ys = np.array([d["inertia"] for d in k_diag], dtype=float)
        dx = ks_arr[-1] - ks_arr[0]; dy = ys[-1] - ys[0]
        xn = (ks_arr - ks_arr[0]) / (dx if abs(dx) > 1e-12 else 1.0)
        yn = (ys - ys[0]) / (dy if abs(dy) > 1e-12 else 1.0)
        dist_line = np.abs(yn - xn) / np.sqrt(2.0)
        K = int(ks_arr[int(np.argmax(dist_line))])
        kmethod = "inertia elbow (max distance to chord, Kneedle-style) over k=2..%d" % kmax
        log_fn("Zone count diagnostics: " + ", ".join(f"k={d['k']}: var={d['var_explained']:.2f}" for d in k_diag))
    K = int(min(max(2, K), max(2, len(Xbf) // 5)))
    anchor_required = len(anchor_fids) * min_per
    min_zone_total = K * min_zone_req
    min_budget = anchor_required + min_zone_total
    if total < min_budget:
        shortfall = min_budget - total
        parts = []
        if anchor_required:
            parts.append(f"{anchor_required} paddock anchors = {len(anchor_fids)} in-scope paddocks x --min-per-paddock {min_per}")
        if min_zone_total:
            parts.append(f"{min_zone_total} mandatory zone sites = {K} strata x --min-zone-sites {min_zone_req}")
        if not parts:
            parts.append("at least one requested site")
        raise SystemExit(
            f"Budget infeasible: --total-sites {total} is below the minimum required budget {min_budget} "
            f"(shortfall {shortfall}). Constraints: " + "; ".join(parts) + ". "
            f"Increase --total-sites to at least {min_budget} or reduce the mandatory allocations."
        )
    extra_budget = max(0, total - anchor_required)
    inert_f, labels_fit, centers, mind_block = kmeans_masked(Xbf, obsf, zone_w_arr, K, seed=42, n_init=6, max_iter=100)
    labels_block = np.full(len(Xb), -1, dtype=int)
    labels_block[valid_blocks] = labels_fit
    labels_px = labels_block[inv]
    labels_grid = np.full(grid.shape(), -1, dtype=np.int16)
    labels_grid[rows_all, cols_all] = labels_px.astype(np.int16)
    areas = np.bincount(labels_px[labels_px >= 0], minlength=K).astype(float)
    obs_pix = np.isfinite(Zpix)
    wsum_pix = obs_pix @ zone_w_arr
    d2_all = np.zeros(len(rows_all), dtype="float32")
    for z in range(K):
        idx = np.nonzero(labels_px == z)[0]
        d2_all[idx] = ((np.where(obs_pix[idx], (Zpix[idx] - centers[z]) ** 2, 0.0) @ zone_w_arr)
                       / np.maximum(wsum_pix[idx], 1e-9)).astype("float32")
    score_grid_base = np.full(grid.shape(), np.inf, dtype="float32")
    score_grid_base[rows_all, cols_all] = d2_all + 0.5 * hn[rows_all, cols_all]
    info.update({"farm_zones": K, "zone_features": zone_feats,
                 "zone_groups": list(zone_groups.keys()) + (["yield_farm"] if has_yf else []),
                 "zone_labels": labels_grid, "k_method": kmethod, "k_diagnostics": k_diag,
                 "zone_weights": {f: round(float(w), 3) for f, w in zip(zone_feats, zone_w_arr)},
                 "yield_farm_in_zones": has_yf,
                 "yield_farm_coverage": round(float(np.isfinite(yf[interior]).mean()), 3) if yf is not None else 0.0,
                 "zone_estimand": "paddock-coverage anchors are separate from the area-allocated zone-stratum sample; use zone_sites for zone estimates and report anchors separately",
                 "blocks_rejected_no_obs": n_blocks_rejected,
                 "unplaced_anchors": info.get("unplaced_anchors", []),
                 "unplaced_zone_sites": info.get("unplaced_zone_sites", [])})

    # ---------------- paddock metadata + anchors in each paddock's dominant zone
    for fid in anchor_fids:
        mask_f = interior & (interior_idx == fid)
        npx = int(mask_f.sum())
        _, pd_design = paddock_design(design, features, mask_f)
        pad_meta[fid] = {
            "field_index": fid, "field": field_names[fid - 1],
            "field_id": str(gdf["field_id"].iloc[fid - 1]),
            "area_ha": float(gdf.geometry.area.iloc[fid - 1] / 1e4),
            "interior_ha": npx * args.res_m * args.res_m / 1e4,
            "groups_used": list(pd_design["paddock_group_weights_used"].keys()),
            "yield_used": "yield" in pd_design["paddock_features"],
            "terrain_used": "terrain" in pd_design["paddock_group_weights_used"],
            "n_sites": 0, "anchors_requested": min_per, "anchors_placed": 0,
        }
        if min_per <= 0:
            continue
        zv = labels_grid[mask_f]
        zv = zv[zv >= 0]
        if zv.size == 0:
            for a_i in range(min_per):
                info.setdefault("unplaced_anchors", []).append({
                    "field": field_names[fid - 1], "anchor_index": a_i + 1,
                    "reason": "no assigned zone pixels in paddock"})
            continue
        counts = np.bincount(zv, minlength=K)
        zdom = int(np.argmax(counts))
        site_ok = getattr(args, "_site_allow", None)
        if site_ok is None:
            site_ok = interior
        for a_i in range(min_per):
            cand = mask_f & (labels_grid == zdom) & site_ok
            relaxed = []
            if not cand.any():
                # no buffer-cleared pixel in the dominant zone: use any cleared, assigned pixel in the paddock first
                cand = mask_f & site_ok & (labels_grid >= 0)
                if cand.any():
                    relaxed.append("dominant_zone")
                elif bool(getattr(args, "allow_buffer_relax", False)):
                    cand = mask_f & (labels_grid == zdom)
                    if cand.any():
                        relaxed.append("site_buffer")
            if not cand.any():
                info.setdefault("unplaced_anchors", []).append({
                    "field": field_names[fid - 1], "anchor_index": a_i + 1,
                    "reason": "no candidate pixel with required boundary clearance (pass --allow-buffer-relax to permit relaxing --site-buffer-m)"})
                continue
            sep = float(args.site_separation_m)
            tree = cKDTree(np.array(picked_xy)) if picked_xy else None
            chosen_rc = None
            for attempt in range(2):  # bounded: requested spacing or half only
                cur = cand.copy()
                for pr, pc in picked_rc:
                    cur[pr, pc] = False
                if tree is not None:
                    rr, cc = np.nonzero(cur)
                    if rr.size:
                        xs = grid.transform.c + (cc + 0.5) * grid.res
                        ys = grid.transform.f - (rr + 0.5) * grid.res
                        dist, _ = tree.query(np.c_[xs, ys], k=1)
                        cur[rr[dist < sep], cc[dist < sep]] = False
                if cur.any():
                    s_ = np.where(cur, score_grid_base, np.inf)
                    r_, c_ = np.unravel_index(int(np.argmin(s_)), s_.shape)
                    chosen_rc = (int(r_), int(c_))
                    if attempt > 0:
                        relaxed.append("separation_half")
                    break
                sep = sep / 2.0
            if chosen_rc is None:
                info.setdefault("unplaced_anchors", []).append({
                    "field": field_names[fid - 1], "anchor_index": a_i + 1,
                    "reason": "site spacing prevents placement at half requested separation"})
                continue
            r_, c_ = chosen_rc
            actual_zone = int(labels_grid[r_, c_])
            if actual_zone < 0:
                info.setdefault("unplaced_anchors", []).append({
                    "field": field_names[fid - 1], "anchor_index": a_i + 1,
                    "reason": "chosen pixel is unassigned"})
                continue
            if actual_zone != zdom and "dominant_zone" not in relaxed:
                relaxed.append("dominant_zone")
            x, y = grid.xy(r_, c_)
            all_chosen.append({
                "row": r_, "col": c_, "x": x, "y": y, "cluster": 0,
                "share_pct": round(float(counts[actual_zone]) / max(1, npx) * 100.0, 1),
                "field_index": fid, "field": field_names[fid - 1],
                "score": float(score_grid_base[r_, c_]), "constraints_relaxed": relaxed,
                "anchor": True, "anchor_index": a_i + 1,
                "zone_id": actual_zone + 1, "dominant_zone_id": zdom + 1, "role": "anchor",
                "separation_used_m": round(float(sep), 1),
            })
            pad_meta[fid]["n_sites"] += 1
            pad_meta[fid]["anchors_placed"] += 1
            picked_xy.append((x, y))
            picked_rc.add((int(r_), int(c_)))
            seps.append(float(sep))

    n_anchor = len(all_chosen)
    E = extra_budget

    # ---------------- extras: allocated across zones, spacing to all sites
    prefer_yield = bool(getattr(args, "prefer_yield_paddocks", False))
    yield_ok = None
    if prefer_yield:
        yfarr = features.get("yield_farm")
        yield_ok = np.zeros(labels_grid.shape, dtype=bool)
        if yfarr is not None:
            for fid_ in fids:
                mf = interior & (interior_idx == fid_)
                if mf.any() and float(np.isfinite(yfarr[mf]).mean()) >= 0.5:
                    yield_ok[mf] = True
    if E >= 0:  # always emit zone_rows for every stratum, even when no zone extras are requested
        allocation_mode = str(getattr(args, "zone_allocation", "area"))
        if allocation_mode == "equal":
            base = E // K
            tgt = np.full(K, base, dtype=int)
            rem = E - int(tgt.sum())
            if rem > 0:
                raw = rem * areas / areas.sum()
                for z in np.argsort(-raw)[:rem]:
                    tgt[z] += 1
        else:
            tgt = np.full(K, min_zone_req, dtype=int)
            rem_budget = E - int(tgt.sum())
            if rem_budget > 0:
                raw = rem_budget * areas / areas.sum()
                add = np.floor(raw).astype(int)
                tgt += add
                rem = E - int(tgt.sum())
                for z in np.argsort(-(raw - add))[:max(0, rem)]:
                    tgt[z] += 1
        if int(tgt.sum()) != E:
            raise SystemExit(f"internal budget allocation error: allocated {int(tgt.sum())} zones sites for {E} available")
        for z in range(K):
            area_ha = float(areas[z]) * args.res_m * args.res_m / 1e4
            site_ids = []
            if tgt[z] > 0:
                idx_in = np.nonzero(labels_px == z)[0]
                d2 = d2_all[idx_in]
                site_ok = getattr(args, "_site_allow", None)
                if site_ok is None:
                    site_ok = interior
                for _ in range(int(tgt[z])):
                    cand_base = (labels_grid == z) & site_ok
                    sc = np.full(grid.shape(), np.inf, dtype="float32")
                    sc[rows_all[idx_in], cols_all[idx_in]] = d2
                    sc = sc + 0.5 * hn
                    cand_opts = []
                    if prefer_yield and yield_ok is not None:
                        cy = cand_base & yield_ok
                        if cy.any():
                            cand_opts.append((cy, "yield_paddock"))
                    cand_opts.append((cand_base, "fallback" if prefer_yield else placement_mode))
                    chosen_rc = None
                    chosen_pref = cand_opts[-1][1]
                    chosen_relaxed = []
                    chosen_sep = float(args.site_separation_m)
                    for cand_, pref_ in cand_opts:
                        sep = float(args.site_separation_m)
                        tree = cKDTree(np.array(picked_xy)) if picked_xy else None
                        for attempt in range(2):  # requested spacing or half only
                            cur = cand_.copy()
                            for pr, pc in picked_rc:
                                cur[pr, pc] = False
                            if tree is not None:
                                rr, cc = np.nonzero(cur)
                                if rr.size:
                                    xs = grid.transform.c + (cc + 0.5) * grid.res
                                    ys = grid.transform.f - (rr + 0.5) * grid.res
                                    dist, _ = tree.query(np.c_[xs, ys], k=1)
                                    cur[rr[dist < sep], cc[dist < sep]] = False
                            if cur.any():
                                if placement_mode == "random":
                                    rr_, cc_ = np.nonzero(cur)
                                    ii_ = int(rng_place.integers(len(rr_)))
                                    r_, c_ = int(rr_[ii_]), int(cc_[ii_])
                                elif placement_mode == "spatial_balanced":
                                    if z not in bal_orders:
                                        bal_orders[z] = _halton_order(labels_grid == z, rng_place)
                                    hit_ = None
                                    for r_, c_ in bal_orders[z]:
                                        if cur[r_, c_]:
                                            hit_ = (r_, c_)
                                            break
                                    if hit_ is None:
                                        rr_, cc_ = np.nonzero(cur)
                                        ii_ = int(rng_place.integers(len(rr_)))
                                        hit_ = (int(rr_[ii_]), int(cc_[ii_]))
                                    r_, c_ = hit_
                                else:
                                    s_ = np.where(cur, sc, np.inf)
                                    r_, c_ = np.unravel_index(int(np.argmin(s_)), s_.shape)
                                chosen_rc = (int(r_), int(c_))
                                chosen_pref = pref_
                                chosen_sep = float(sep)
                                chosen_relaxed = ["separation_half"] if attempt > 0 else []
                                break
                            sep = sep / 2.0
                        if chosen_rc is not None:
                            break
                    if chosen_rc is None:
                        reason = ("no available stratum area after boundary clearance"
                                  if not cand_base.any() else
                                  "site spacing prevents placement at half requested separation")
                        info.setdefault("unplaced_zone_sites", []).append({"zone": z + 1, "reason": reason})
                        break
                    r_, c_ = chosen_rc
                    x, y = grid.xy(r_, c_)
                    fid = int(interior_idx[r_, c_])
                    npx_f = int((interior & (interior_idx == fid)).sum())
                    share = float(((labels_grid == z) & interior & (interior_idx == fid)).sum()) / max(1, npx_f) * 100.0
                    all_chosen.append({
                        "row": r_, "col": c_, "x": x, "y": y, "cluster": 0,
                        "share_pct": round(share, 1), "field_index": fid,
                        "field": field_names[fid - 1] if 1 <= fid <= len(field_names) else "outside",
                        "score": float(sc[r_, c_]), "constraints_relaxed": chosen_relaxed,
                        "separation_used_m": round(float(chosen_sep), 1),
                        "anchor": False, "zone_id": z + 1, "role": "zone",
                        "placement": str(getattr(args, "site_placement", "centroid")),
                        "placement_preference": chosen_pref,
                        "candidate_pixels": int(np.count_nonzero(labels_grid == z)),
                        "approx_inclusion_prob": round(float(tgt[z]) / max(1, int(np.count_nonzero(labels_grid == z))), 5),
                    })
                    picked_xy.append((x, y))
                    picked_rc.add((int(r_), int(c_)))
                    site_ids.append(f"{x:.0f},{y:.0f}")
            zone_rows.append({"zone": z + 1, "area_ha": round(area_ha, 1),
                              "min_required_sites": min_zone_req,
                              "target_sites": int(tgt[z]), "picked_sites": len(site_ids),
                              "shortfall_sites": max(0, int(tgt[z]) - len(site_ids)),
                              "unfulfilled_constraints": []})
        for zr_ in zone_rows:
            zid = int(zr_["zone"])
            zr_["anchor_sites"] = int(sum(1 for s_ in all_chosen if int(s_.get("zone_id", 0)) == zid and s_.get("anchor")))
            zr_["zone_sites"] = int(sum(1 for s_ in all_chosen if int(s_.get("zone_id", 0)) == zid and not s_.get("anchor")))
            zr_["total_sites"] = int(sum(1 for s_ in all_chosen if int(s_.get("zone_id", 0)) == zid))
            if zr_["picked_sites"] < zr_["target_sites"]:
                zr_["unfulfilled_constraints"].append(
                    f"zone {zr_['zone']}: {zr_['picked_sites']} of {zr_['target_sites']} requested zone sites placed; "
                    f"shortfall {zr_['shortfall_sites']} (site spacing, boundary clearance or available stratum area)")
            if zr_["picked_sites"] < zr_["min_required_sites"]:
                zr_["unfulfilled_constraints"].append(
                    f"zone {zr_['zone']}: mandatory --min-zone-sites {zr_['min_required_sites']} not met "
                    f"(placed {zr_['picked_sites']})")

    # ---------------- per-paddock bookkeeping and ordering
    by_field: dict[int, list[dict[str, Any]]] = {}
    for s_ in all_chosen:
        by_field.setdefault(int(s_["field_index"]), []).append(s_)
    for fid, items in by_field.items():
        items.sort(key=lambda d: (0 if d.get("anchor") else 1, d.get("zone_id", 0)))
        for j, s_ in enumerate(items):
            s_["cluster"] = j
        meta_f = pad_meta.get(fid, {})
        for s_ in items:
            s_.update({
                "paddock_area_ha": meta_f.get("area_ha"),
                "interior_ha": meta_f.get("interior_ha"),
                "n_sites_in_paddock": len(items),
            })
        if fid in pad_meta:
            pad_meta[fid]["n_sites"] = len(items)
    paddock_meta = []
    for fid, m in pad_meta.items():
        paddock_meta.append({
            "field_index": fid, "field": m["field"], "field_id": m["field_id"],
            "area_ha": m["area_ha"], "interior_ha": m["interior_ha"], "n_sites": m["n_sites"],
            "anchors_requested": int(m.get("anchors_requested", 0)),
            "anchors_placed": int(m.get("anchors_placed", 0)),
            "rms1": None, "rms_chosen": None, "k_dispersion": None, "k_area": None,
            "variance_explained": None, "silhouette": None, "area_capped": False,
            "groups_used": m["groups_used"], "yield_used": m["yield_used"],
            "terrain_used": m["terrain_used"],
        })
    n_zone_actual = len(all_chosen) - n_anchor
    unfulfilled: list[str] = []
    if n_anchor < anchor_required:
        unfulfilled.append(f"paddock anchors: {n_anchor} of {anchor_required} requested placed; "
                           f"shortfall {anchor_required - n_anchor} (site spacing, boundary clearance or available area)")
    if n_zone_actual < E:
        unfulfilled.append(f"zone sites: {n_zone_actual} of {E} requested placed; "
                           f"shortfall {E - n_zone_actual} (site spacing, boundary clearance or available stratum area)")
    for zr_ in zone_rows:
        if zr_.get("unfulfilled_constraints"):
            unfulfilled.extend(zr_["unfulfilled_constraints"])
    if len(all_chosen) < total:
        unfulfilled.append(f"total sites: {len(all_chosen)} of {total} requested; shortfall {total - len(all_chosen)}")
    assert len(all_chosen) <= total, f"internal error: placed {len(all_chosen)} sites above --total-sites {total}"
    budget_info = {
        "total_sites_requested": total,
        "total_sites_achieved": len(all_chosen),
        "in_scope_paddocks": len(anchor_fids),
        "min_per_paddock": min_per,
        "excluded_paddocks": narrow_paddocks,
        "anchor_sites_requested": anchor_required,
        "anchor_sites_achieved": n_anchor,
        "farm_zones": K,
        "min_zone_sites": min_zone_req,
        "min_total_required": min_budget,
        "zone_sites_requested": E,
        "zone_sites_achieved": n_zone_actual,
        "total_shortfall": max(0, total - len(all_chosen)),
        "unfulfilled_constraints": unfulfilled,
    }
    info["anchors"] = n_anchor
    info["anchor_target"] = anchor_required
    info["extra_target"] = E
    info["extra_sites"] = n_zone_actual
    info["min_zone_sites"] = min_zone_req
    info["site_count"] = len(all_chosen)
    info["budget"] = budget_info
    info["unplaced_anchors"] = info.get("unplaced_anchors", [])
    info["unplaced_zone_sites"] = info.get("unplaced_zone_sites", [])
    return all_chosen, paddock_meta, zone_rows, seps, info


def run(args: argparse.Namespace) -> int:
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    log_fn = (lambda m: log(m)) if not args.quiet else (lambda m: None)

    if args.boundaries is None:
        raise SystemExit("--boundaries is required for the select workflow")
    gdf = gpd.read_file(args.boundaries)
    name_col = args.name_column
    if name_col not in gdf.columns:
        if "field" in gdf.columns:
            name_col = "field"
        else:
            gdf["field"] = [f"field_{i + 1}" for i in range(len(gdf))]
            name_col = "field"
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    country = resolve_country(gdf, args.country)
    farm = args.farm or (str(gdf["farm"].iloc[0]) if "farm" in gdf.columns else Path(args.boundaries).stem)
    gdf = gdf.to_crs(GRID_CRS)
    areas = gdf.geometry.area / 1e4
    if args.min_area_ha > 0:
        keep = areas >= args.min_area_ha
        dropped = int((~keep).sum())
        if dropped:
            log_fn(f"Filtered {dropped} paddock(s) below {args.min_area_ha} ha (e.g. feedlots/small paddocks)")
        gdf = gdf[keep].reset_index(drop=True)
    if len(gdf) == 0:
        raise SystemExit("no paddocks left after --min-area-ha filter")
    gdf = gdf.copy()
    gdf[name_col] = gdf[name_col].astype(str)
    if "field_id" not in gdf.columns:
        gdf["field_id"] = [f"F{i + 1}" for i in range(len(gdf))]
    gdf["field_id"] = gdf["field_id"].astype(str)

    grid = make_grid(gdf, res_m=args.res_m, pad_m=max(80.0, args.headland_m + args.plot_radius_m + 20.0))
    field_idx, field_names = rasterize_fields(gdf, grid, name_col)
    inside_all = field_idx > 0
    interior_idx = rasterize_eroded(gdf, grid, args.headland_m)
    interior = interior_idx > 0
    site_buffer_m = float(getattr(args, "site_buffer_m", 0.0) or 0.0)
    if site_buffer_m > 0:
        site_allow = interior & (rasterize_eroded(gdf, grid, args.headland_m + site_buffer_m) > 0)
    else:
        site_allow = interior
    args._site_allow = site_allow
    log_fn(f"Grid {grid.width}x{grid.height} @ {grid.res} m; {len(gdf)} paddocks; "
           f"interior fraction {interior.sum() / max(1, inside_all.sum()):.2%}")

    features: dict[str, np.ndarray] = {}
    meta: dict[str, Any] = {"generated": utcnow(), "farm": farm, "boundaries": str(args.boundaries), "country": country,
                            "params": {k: v for k, v in vars(args).items() if k not in ("quiet",)}}

    feat_cache = out_dir / "features.npz"
    reuse = args.reuse_features and feat_cache.exists()
    if reuse:
        log_fn(f"Reusing cached features: {feat_cache}")
        z = np.load(feat_cache)
        for k in z.files:
            features[k] = z[k]
        meta_path = out_dir / "features_meta.json"
        if meta_path.exists():
            cached_meta = json.loads(meta_path.read_text())
            cached_params = cached_meta.get("params") or {}
            protected = {"generated", "farm", "boundaries", "country", "params"}
            geom_keys = ("res_m", "headland_m", "plot_radius_m", "min_area_ha")
            mismatches = []
            for key in geom_keys:
                if key in cached_params and key in meta["params"]:
                    old_v, new_v = cached_params.get(key), meta["params"].get(key)
                    if isinstance(old_v, (int, float)) and isinstance(new_v, (int, float)):
                        if abs(float(old_v) - float(new_v)) > 1e-9:
                            mismatches.append(f"{key}: cached {old_v} vs current {new_v}")
                    elif old_v != new_v:
                        mismatches.append(f"{key}: cached {old_v} vs current {new_v}")
            if mismatches:
                raise SystemExit(
                    "--reuse-features refused: cached feature geometry does not match the current run ("
                    + "; ".join(mismatches)
                    + "). Rerun without --reuse-features."
                )
            for k, v in cached_meta.items():
                if k not in protected:
                    meta[k] = v
            meta["feature_cache"] = {
                "used": True,
                "source": str(meta_path),
                "cached_generated": cached_meta.get("generated"),
                "cached_params": cached_params,
                "params_preserved_from_current_run": True,
            }
            # Validate cached feature arrays against the current run grid
            for fk, fv in features.items():
                if getattr(fv, "shape", None) != grid.shape():
                    raise SystemExit(
                        f"--reuse-features refused: cached feature {fk} shape {getattr(fv, 'shape', None)} "
                        f"does not match current grid {grid.shape()}. Rerun without --reuse-features."
                    )
        if args.skip_yield:
            features.pop("yield", None)
            features.pop("yield_farm", None)
            meta["yield"] = None
            meta["yield_farm"] = None
    else:
        bbox_wgs = gdf.to_crs(4326).total_bounds.tolist()
        log_fn("Fetching Sentinel-2 NDVI metrics ...")
        f_s2, m_s2 = fetch_ndvi_metrics(
            grid, bbox_wgs, args.start, args.end, cache_dir,
            max_cloud=args.max_cloud, threads=args.threads, min_obs=args.min_obs, log_fn=log_fn,
        )
        features.update(f_s2)
        meta["s2"] = m_s2
        log_fn("Fetching barest-earth blue ...")
        f_be, m_be = fetch_barest_earth(grid, cache_dir, source=args.barest_earth, log_fn=log_fn)
        features.update(f_be)
        meta["barest"] = m_be
        if args.barest_earth != "none":
            have_dea = features.get("barest_blue") is not None
            cov = float(np.isfinite(features["barest_blue"][interior]).mean()) if have_dea else 0.0
            if (not have_dea) or cov < 0.98:
                log_fn(f"Barest Earth blue covers {cov:.1%} of paddock interior — building Sentinel-2 bare-soil blue composite ...")
                s2_blue, m_s2b = fetch_s2_bare_blue(
                    grid, bbox_wgs, args.start, args.end, cache_dir,
                    max_cloud=args.max_cloud, threads=args.threads, log_fn=log_fn,
                )
                if have_dea:
                    old = features["barest_blue"]
                    ov = np.isfinite(old) & np.isfinite(s2_blue) & interior
                    gain, offset = 1.0, 0.0
                    if ov.sum() > 1000:
                        smed = float(np.median(s2_blue[ov]))
                        siqr = float(np.percentile(s2_blue[ov], 75) - np.percentile(s2_blue[ov], 25))
                        dmed = float(np.median(old[ov]))
                        diqr = float(np.percentile(old[ov], 75) - np.percentile(old[ov], 25))
                        if siqr > 1e-6 and diqr > 1e-6:
                            gain = diqr / siqr
                            offset = dmed - gain * smed
                    s2_adj = (s2_blue * gain + offset).astype("float32")
                    filled = np.where(np.isfinite(old), old, s2_adj).astype("float32")
                    nfill = int((~np.isfinite(old) & np.isfinite(s2_adj) & interior).sum())
                    features["barest_blue"] = filled
                    m_be["gap_fill"] = {**m_s2b, "filled_pixels_in_interior": nfill,
                                        "coverage_before": round(cov, 3),
                                        "coverage_after": round(float(np.isfinite(filled[interior]).mean()), 3),
                                        "level_match_to_dea": {"method": "robust median/IQR affine on overlapping pixels",
                                                               "gain": round(gain, 4), "offset": round(offset, 4)}}
                    log_fn(f"  barest blue coverage {cov:.1%} -> {m_be['gap_fill']['coverage_after']:.1%} after S2 gap fill (level-match gain={gain:.2f}, offset={offset:+.3f})")
                else:
                    features["barest_blue"] = s2_blue.astype("float32")
                    meta["barest"] = {**m_s2b, "gap_fill": {"coverage_after": round(float(np.isfinite(s2_blue[interior]).mean()), 3)}}
                    log_fn(f"  using Sentinel-2 bare-soil blue composite (coverage {meta['barest']['gap_fill']['coverage_after']:.1%})")
        if getattr(args, "barest_replace_fields", None):
            rep_names = [x.strip() for x in str(args.barest_replace_fields).split(",") if x.strip()]
            rep_fids = []
            for i in range(len(gdf)):
                if str(gdf["field_id"].iloc[i]) in rep_names or str(gdf["field"].iloc[i]) in rep_names:
                    rep_fids.append(i + 1)
            if rep_fids:
                log_fn(f"Replacing barest earth in {len(rep_fids)} paddock(s) with recent Sentinel-2 bare-soil composite ...")
                s2b, m_s2b = fetch_s2_bare_blue(grid, bbox_wgs, args.start, args.end, cache_dir,
                                                max_cloud=args.max_cloud, threads=args.threads, log_fn=log_fn)
                old = features.get("barest_blue")
                fld_mask = np.isin(field_idx, rep_fids)
                if old is not None and s2b is not None:
                    ov = np.isfinite(old) & np.isfinite(s2b) & interior & ~fld_mask
                    gain, offset = 1.0, 0.0
                    if ov.sum() > 1000:
                        smed = float(np.median(s2b[ov])); siqr = float(np.percentile(s2b[ov], 75) - np.percentile(s2b[ov], 25))
                        dmed = float(np.median(old[ov])); diqr = float(np.percentile(old[ov], 75) - np.percentile(old[ov], 25))
                        if siqr > 1e-6 and diqr > 1e-6:
                            gain = diqr / siqr; offset = dmed - gain * smed
                    s2_adj = (s2b * gain + offset).astype("float32")
                    features["barest_blue"] = np.where(fld_mask & np.isfinite(s2_adj), s2_adj, old).astype("float32")
                    if "bare_bsi" in features:
                        features["bare_bsi"] = np.where(fld_mask, np.nan, features["bare_bsi"]).astype("float32")
                    names_found = [str(gdf["field"].iloc[i]) for i in range(len(gdf)) if (i + 1) in rep_fids]
                    meta.setdefault("barest", {})["replaced_fields"] = {
                        "fields": names_found, "feature": "barest_blue",
                        "method": "recent Sentinel-2 bottom-quartile-NDVI blue composite, level-matched to DEA",
                        "gain": round(gain, 4), "offset": round(offset, 4), "bsi_dropped": True,
                    }
                    log_fn(f"  barest replaced in {names_found} (level-match gain={gain:.2f}, offset={offset:+.4f}; BSI dropped there)")
            else:
                log_fn(f"barest-replace-fields matched no paddock: {rep_names}")
        if getattr(args, "barest_mask_fields", None):
            mask_names = [x.strip() for x in str(args.barest_mask_fields).split(",") if x.strip()]
            mask_fids = []
            for i in range(len(gdf)):
                if str(gdf["field_id"].iloc[i]) in mask_names or str(gdf["field"].iloc[i]) in mask_names:
                    mask_fids.append(i + 1)
            if mask_fids:
                fld_mask = np.isin(field_idx, mask_fids)
                if "barest_blue" in features:
                    features["barest_blue"] = np.where(fld_mask, np.nan, features["barest_blue"]).astype("float32")
                if "bare_bsi" in features:
                    features["bare_bsi"] = np.where(fld_mask, np.nan, features["bare_bsi"]).astype("float32")
                names_masked = [str(gdf["field"].iloc[i]) for i in range(len(gdf)) if (i + 1) in mask_fids]
                meta.setdefault("barest", {})["masked_fields"] = {
                    "fields": names_masked, "features": ["barest_blue", "bare_bsi"],
                    "method": "set missing in these paddocks (tree-plantation contamination; no DEA or S2 substitute)"}
                log_fn(f"  barest masked (set missing) in {names_masked}")
            else:
                log_fn(f"barest-mask-fields matched no paddock: {mask_names}")
        log_fn("Fetching soil grids ...")
        if country == "AU" and args.soil_source in ("auto", "slga"):
            f_soil, m_soil = fetch_slga(grid, tuple(bbox_wgs), cache_dir, log_fn=log_fn)
        elif args.soil_source in ("auto", "soilgrids"):
            f_soil, m_soil = fetch_soilgrids(grid, tuple(bbox_wgs), cache_dir, log_fn=log_fn)
        else:
            f_soil, m_soil = {}, {"source": "none"}
        features.update(f_soil)
        meta["soil"] = m_soil
        if args.skip_yield:
            meta["yield"] = None
            features.pop("yield", None)
            log_fn("Yield skipped (--skip-yield): matched no-yield baseline")
        elif args.yield_dir:
            log_fn("Loading multi-year yield directory (Deere harvest shapefiles) ...")
            f_y, m_y = fetch_yield_dir(
                args.yield_dir, grid, gdf, field_idx, interior,
                max_t_ha=args.yield_max_t_ha, fill_m=args.yield_fill_m,
                min_coverage=args.yield_min_coverage, log_fn=log_fn,
            )
            features.update(f_y)
            meta["yield"] = m_y
            f_yf, m_yf = fetch_yield_farm_feature(
                args.yield_dir, grid, gdf, field_idx, interior,
                max_t_ha=args.yield_max_t_ha, fill_m=args.yield_fill_m,
                min_coverage=args.yield_min_coverage, log_fn=log_fn,
            )
            features.update(f_yf)
            meta["yield_farm"] = m_yf
        elif args.yield_file:
            log_fn("Loading yield layer ...")
            f_y, m_y = fetch_yield(args.yield_file, args.yield_column, grid, cache_dir, log_fn=log_fn)
            features.update(f_y)
            meta["yield"] = m_y
        else:
            meta["yield"] = None
        if args.yield_dir and not getattr(args, "no_yield_dem", False):
            log_fn("Building terrain features from harvest Elevation ...")
            f_t, m_t = fetch_dem_from_yield(args.yield_dir, grid, gdf, field_idx, interior,
                                            fill_copernicus=not getattr(args, "no_dem_fill", False), log_fn=log_fn)
            features.update(f_t)
            meta["terrain"] = m_t
        else:
            meta["terrain"] = None
        np.savez_compressed(feat_cache, **{k: v for k, v in features.items() if v is not None})
        (out_dir / "features_meta.json").write_text(json.dumps(meta, indent=1, default=str))

    for k, v in features.items():
        write_geotiff(out_dir / "features" / f"{k}.tif", v, grid)

    log_fn("Assembling feature space ...")
    X, design = assemble_design(features, interior, group_weights=json.loads(args.weights) if args.weights else None)
    z_arrays = design["z_arrays"]
    log_fn(f"Features: {design['feature_order']}; weights: " + ", ".join(f"{k}={v:.2f}" for k, v in design["group_weights_used"].items()))

    h = local_heterogeneity(z_arrays, grid)
    block_px = max(1, int(round(args.strata_res_m / args.res_m)))
    rows_all, cols_all = np.nonzero(interior)
    fids_all = interior_idx[rows_all, cols_all]

    all_chosen: list[dict[str, Any]] = []
    paddock_meta: list[dict[str, Any]] = []
    k_rows: list[dict[str, Any]] = []
    seps: list[float] = []
    hybrid_info = None
    zone_rows: list[dict[str, Any]] = []
    if str(getattr(args, "design", "zones")) in ("hybrid", "zones"):
        all_chosen, paddock_meta, zone_rows, seps, hybrid_info = select_hybrid(
            args, features, design, grid, gdf, field_names, interior, interior_idx, h, block_px, log_fn=log_fn
        )
        log_fn(f"Hybrid design: {hybrid_info['anchors']} anchors + {len(all_chosen) - hybrid_info['anchors']} zone sites "
               f"across {hybrid_info['farm_zones']} farm-wide zones (target {hybrid_info['total_target']})")
    else:
        log_fn(f"Per-paddock stratification (block {args.strata_res_m:.0f} m, max {args.max_sites} sites/paddock, k rule={args.k_rule}) ...")

        # Pass 1: geometry and total dispersion (k=1 RMS in weighted z units) per paddock.
        paddock_data: dict[int, dict[str, Any]] = {}
        for fid in sorted(int(v) for v in np.unique(fids_all)):
            mask_f = interior & (interior_idx == fid)
            npx = int(mask_f.sum())
            if npx < max(16, block_px * block_px):
                log_fn(f"  {field_names[fid - 1]}: interior too small ({npx} px) — skipped")
                continue
            X_f, pd_design = paddock_design(design, features, mask_f)
            bkeys, Xb = block_means(X_f, block_keys(mask_f, grid, block_px)[0])
            centered = Xb - Xb.mean(axis=0)
            rms1 = float(np.sqrt(np.mean(np.sum(centered * centered, axis=1))))
            paddock_data[fid] = {
                "mask": mask_f,
                "X": X_f,
                "Xb": Xb,
                "design_meta": pd_design,
                "npx": npx,
                "interior_ha": npx * args.res_m * args.res_m / 1e4,
                "name": field_names[fid - 1],
                "fid_str": str(gdf["field_id"].iloc[fid - 1]),
                "area_ha": float(gdf.geometry.area.iloc[fid - 1] / 1e4),
                "rms1": rms1,
            }
        if args.dispersion_target is not None:
            disp_target = float(args.dispersion_target)
        else:
            disp_target = float(np.median([p["rms1"] for p in paddock_data.values()])) if paddock_data else 0.5
        log_fn(f"Dispersion target (within-stratum RMS, weighted z): {disp_target:.3f}")

        # Pass 2: choose k per paddock and pick sites.
        for fid, pd in paddock_data.items():
            mask_f = pd["mask"]
            X_f = pd["X"]
            npx = pd["npx"]
            interior_ha = pd["interior_ha"]
            name = pd["name"]
            fid_str = pd["fid_str"]
            area_ha = pd["area_ha"]
            rms1 = pd["rms1"]
            k_rows_f: list[dict[str, Any]] = []
            k_area_cap = max(1, int(math.floor(interior_ha / max(args.min_ha_per_site, 0.01))))
            k_cap = min(args.max_sites, k_area_cap)
            area_capped = k_cap < args.max_sites
            k_var, k_area = 1, 1
            if str(args.n_sites) != "auto":
                k_f = min(int(args.n_sites), k_cap)
            else:
                Xb = pd["Xb"]
                if len(Xb) < 2:
                    k_f = 1
                else:
                    k_rows_f, k_f = choose_k(
                        Xb, max_sites=k_cap,
                        min_silhouette=args.min_silhouette, min_var_explained=args.min_var_explained,
                        rule=args.k_rule, dispersion_target=disp_target,
                        area_ha=area_ha, ha_per_site=args.ha_per_site,
                    )
                    if args.k_rule == "dispersion":
                        okr = [r["k"] for r in k_rows_f if r["rms"] <= disp_target]
                        k_var = min(okr) if okr else k_cap
                        k_area = int(math.ceil(area_ha / args.ha_per_site)) if args.ha_per_site else 1
                for r in k_rows_f:
                    rr = dict(r)
                    rr["field"] = name
                    rr["field_id"] = fid_str
                    k_rows.append(rr)
            k_f = max(1, min(k_f, k_cap))
            sep = min(args.site_separation_m, max(40.0, 0.7 * math.sqrt(interior_ha * 1e4 / max(1, k_f))))
            seps.append(sep)
            chosen_f, labels_f = pick_sites(
                features, z_arrays, X_f, mask_f, interior_idx, field_names, grid,
                k=k_f, separation_m=sep, one_per_field=False, block_px=block_px, heterogeneity=h,
                log_fn=lambda m: None,
            )
            kchosen = next((r for r in k_rows_f if r.get("chosen")), {})
            for s in chosen_f:
                s.update({
                    "paddock_area_ha": area_ha,
                    "interior_ha": interior_ha,
                    "n_sites_in_paddock": len(chosen_f),
                })
            all_chosen.extend(chosen_f)
            paddock_meta.append({
                "field_index": fid,
                "field": name,
                "field_id": fid_str,
                "area_ha": round(area_ha, 1),
                "interior_ha": round(interior_ha, 1),
                "n_sites": len(chosen_f),
                "rms1": round(rms1, 3),
                "rms_chosen": None if not kchosen else round(float(kchosen["rms"]), 3),
                "k_dispersion": k_var,
                "k_area": k_area,
                "variance_explained": kchosen.get("variance_explained"),
                "silhouette": kchosen.get("silhouette"),
                "area_capped": area_capped,
                "groups_used": list(pd["design_meta"]["paddock_group_weights_used"].keys()),
                "yield_used": "yield" in pd["design_meta"]["paddock_features"],
                "terrain_used": "terrain" in pd["design_meta"]["paddock_group_weights_used"],
            })
            log_fn(f"  {name}: {len(chosen_f)} site(s) — rms {rms1:.2f}->{_fmt(kchosen.get('rms'), 2)} (target {disp_target:.2f}), "
                   f"k_var={k_var}, k_area={k_area}, area {area_ha:.0f} ha, interior {interior_ha:.0f} ha, spacing {sep:.0f} m")
    if not all_chosen:
        raise SystemExit("no sites could be placed (check boundary size and headland/plot radius)")

    sites = write_sites(all_chosen, features, grid, gdf, field_names, out_dir, args.plot_radius_m, farm)
    paddock_rows = write_paddock_tables(paddock_meta, k_rows, sites, out_dir)

    coverage = {k: float(np.isfinite(v[interior]).mean()) for k, v in features.items() if v is not None}
    meta["feature_coverage_in_interior"] = {k: round(v, 3) for k, v in coverage.items()}
    yl_meta = meta.get("yield") or {}
    y_title = "Relative yield index (multi-year z)" if yl_meta.get("feature_kind") == "relative_yield_index" else "Yield (t/ha)"
    png = make_map(features, all_chosen, gdf, grid, out_dir, args.plot_radius_m, paddock_meta,
                   coverage=coverage, farm=farm, has_yield=meta.get("yield") is not None, yield_title=y_title)
    zone_png = None
    if hybrid_info is not None and hybrid_info.get("zone_labels") is not None:
        zl = hybrid_info["zone_labels"]
        write_geotiff(out_dir / "features" / "zones.tif", zl.astype("float32"), grid)
        zone_png = make_zone_map(all_chosen, gdf, grid, zl, zone_rows, out_dir, farm=farm, plot_radius_m=args.plot_radius_m)

    meta["design"] = {k: v for k, v in design.items() if k != "z_arrays"}
    if hybrid_info is not None:
        meta["selection"] = {
            "mode": "zones" if str(getattr(args, "design", "zones")) == "zones" else "hybrid",
            "design": str(getattr(args, "design", "zones")),
            "total_sites_target": hybrid_info["total_target"],
            "anchors": hybrid_info["anchors"],
            "anchor_sites_requested": hybrid_info.get("anchor_target", hybrid_info["anchors"]),
            "extra_sites": len(all_chosen) - hybrid_info["anchors"],
            "zone_sites_requested": hybrid_info.get("extra_target", len(all_chosen) - hybrid_info["anchors"]),
            "min_per_paddock": args.min_per_paddock,
            "min_zone_sites": hybrid_info.get("min_zone_sites", 0),
            "budget": hybrid_info.get("budget", {}),
            "farm_zones": hybrid_info["farm_zones"],
            "zone_features": hybrid_info.get("zone_features", []),
            "zone_groups": hybrid_info.get("zone_groups", []),
            "zone_weights": hybrid_info.get("zone_weights", {}),
            "k_method": hybrid_info.get("k_method"),
            "k_diagnostics": hybrid_info.get("k_diagnostics", []),
            "yield_farm_in_zones": hybrid_info.get("yield_farm_in_zones", False),
            "yield_farm_coverage": hybrid_info.get("yield_farm_coverage"),
            "site_placement": str(getattr(args, "site_placement", "centroid")),
            "prefer_yield_paddocks": bool(getattr(args, "prefer_yield_paddocks", False)),
            "zone_estimand": hybrid_info.get("zone_estimand"),
            "blocks_rejected_no_obs": hybrid_info.get("blocks_rejected_no_obs", 0),
            "unplaced_anchors": hybrid_info.get("unplaced_anchors", []),
            "unplaced_zone_sites": hybrid_info.get("unplaced_zone_sites", []),
            "site_separation_m_cap": args.site_separation_m,
            "zone_rows": zone_rows,
            "strata_res_m": args.strata_res_m,
            "paddock_summary": paddock_rows,
            "note": "Hybrid farm-wide budget: --total-sites is a hard upper limit; --min-per-paddock anchors per in-scope paddock (paddock coverage; role=anchor) plus zone sites (role=zone) allocated across farm-wide strata with optional --min-zone-sites. Anchors are a separate estimand and are not unbiased zone-mean replicates; zone_sites are the stratum sample. Strata are covariate classes, not contiguous management zones. Yield_farm is included where available via masked k-means; missing values are never zero-filled. Requested versus achieved counts and any spatial shortfalls are in selection.budget.",
            "paddock_design": {m["field_id"]: {"groups_used": m.get("groups_used"), "yield_used": m.get("yield_used"),
                                                "terrain_used": m.get("terrain_used")} for m in paddock_meta},
        }
    else:
        meta["selection"] = {
            "mode": "per_paddock",
            "k_rule": args.k_rule,
            "max_sites_per_paddock": args.max_sites,
            "min_ha_per_site": args.min_ha_per_site,
            "ha_per_site": args.ha_per_site,
            "dispersion_target": round(disp_target, 4),
            "dispersion_target_rule": "farm median of per-paddock k=1 RMS (weighted z)" if args.dispersion_target is None else "user supplied",
            "min_silhouette": args.min_silhouette,
            "min_var_explained": args.min_var_explained,
            "strata_res_m": args.strata_res_m,
            "site_separation_m_cap": args.site_separation_m,
            "k_selection_rows": k_rows,
            "paddock_summary": paddock_rows,
            "note": "Each paddock is clustered independently; k tracks that paddock's absolute dispersion and area; group weights renormalise per paddock when a group (yield, terrain) is absent.",
            "paddock_design": {m["field_id"]: {"groups_used": m.get("groups_used"), "yield_used": m.get("yield_used"),
                                                "terrain_used": m.get("terrain_used")} for m in paddock_meta},
        }
    meta["effective_site_separation_m"] = round(float(np.median(seps)), 1) if seps else None
    meta["sites"] = sites.drop(columns="geometry").to_dict(orient="records")
    meta["outputs"] = {
        "sites_geojson": "sites.geojson", "plots_geojson": "site_plots.geojson", "map_png": png.name,
        "zone_map_png": zone_png.name if zone_png is not None else None, "zones_tif": "features/zones.tif" if zone_png is not None else None,
        "report": "report.md", "paddock_summary": "paddock_summary.csv",
        "k_selection_by_paddock": "k_selection_by_paddock.csv", "features_npz": "features.npz",
    }
    (out_dir / "provenance.json").write_text(json.dumps(meta, indent=1, default=str))
    write_report(out_dir, sites, paddock_rows, features, meta, design, gdf, args.plot_radius_m, args.headland_m, farm, site_buffer_m=getattr(args, "site_buffer_m", 0.0))
    log_fn(f"Wrote {len(sites)} sites across {sum(1 for p in paddock_meta if p['n_sites'] > 0)} paddocks -> {out_dir}")
    return 0


# --------------------------------------------------------------------------- #
# Self-test (synthetic fixture; no network)
# --------------------------------------------------------------------------- #
def selftest() -> int:
    """Offline algorithm test on a synthetic 3-zone field (no external data)."""
    from shapely.geometry import box

    g = gpd.GeoDataFrame(
        {"field": ["test_field"], "farm": ["selftest"]},
        geometry=[box(0, 0, 1200, 1200)],
        crs=GRID_CRS,
    )
    grid = make_grid(g, res_m=10, pad_m=50)
    idx, names = rasterize_fields(g, grid, "field")
    interior = rasterize_eroded(g, grid, 40) > 0
    yy, xx = np.mgrid[0 : grid.height, 0 : grid.width]
    x = xx * 10.0
    y = (grid.height - yy) * 10.0
    zone = np.where(x < 400, 0, np.where(x < 800, 1, 2))
    base = np.where(zone == 0, 0.25, np.where(zone == 1, 0.50, 0.75)).astype("float32")
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.01, base.shape).astype("float32")
    features = {
        "ndvi_median": base + noise,
        "ndvi_p10": base - 0.08 + noise,
        "ndvi_p90": base + 0.08 + noise,
        "ndvi_cv": (1.0 - base) * 0.5 + noise,
        "barest_blue": (1.0 - base) * 0.2 + 0.05 + noise,
        "bare_bsi": (0.5 - base) * 0.5 + noise,
        "clay": (base * 30).astype("float32") + noise * 100,
        "sand": (90 - base * 30).astype("float32") + noise * 100,
        "soc": (base * 3).astype("float32") + noise,
        "ph": (6.5 - base * 1.0).astype("float32") + noise,
        "cec": (base * 15).astype("float32") + noise * 10,
    }
    X, design = assemble_design(features, interior)
    rows, k = choose_k(X[np.random.default_rng(0).choice(len(X), size=min(20000, len(X)), replace=False)], max_sites=5, min_silhouette=0.15)
    assert k == 3, f"expected 3 strata from a 3-zone field, chose {k}: {rows}"
    chosen, labels = pick_sites(features, design["z_arrays"], X, interior, idx, names, grid, k=k, separation_m=50)
    assert len(chosen) == 3, f"expected 3 sites, got {len(chosen)}"
    assert all(interior[s["row"], s["col"]] for s in chosen), "a site fell outside the interior mask"
    xs = [s["x"] for s in chosen]
    assert max(xs) - min(xs) > 500, "sites did not cover the three zones"

    # dispersion rule: a homogeneous paddock gets one site, a variable large one gets more
    zone_int = zone[interior]
    X_h = X[zone_int == 0]
    rows_h, k_h = choose_k(X_h, max_sites=5, rule="dispersion", dispersion_target=0.5, area_ha=8, ha_per_site=20)
    rows_v, k_v = choose_k(X, max_sites=5, rule="dispersion", dispersion_target=0.5, area_ha=120, ha_per_site=20)
    assert k_h == 1, f"homogeneous paddock should get 1 site, got {k_h}: {rows_h}"
    assert k_v >= 3 and k_v > k_h, f"variable large paddock should get more sites, got {k_v}: {rows_v}"
    # gap-fill regression: nearest fill only within radius; beyond it must remain NaN
    vals_t = np.zeros((10, 10), dtype="float32"); have_t = np.zeros((10, 10), dtype=bool); mask_t = np.ones((10, 10), dtype=bool)
    vals_t[5, 5] = 2.0; have_t[5, 5] = True
    grid_t = Grid(from_origin(0.0, 100.0, 10.0, 10.0), 10, 10)
    out_t, filled_t = _fill_yield_gaps(vals_t, have_t, mask_t, grid_t, 30.0)
    assert np.isclose(out_t[5, 7], 2.0), "within-radius yield gap was not filled"
    assert np.isnan(out_t[5, 9]), "yield gap beyond fill radius should remain NaN"
    assert bool(filled_t[5, 7]) and not bool(filled_t[5, 9]), "fill mask did not mark only the within-radius gap"
    try:
        kmeans_masked(np.array([[1.0, 2.0], [3.0, 4.0]]), np.array([[True, True], [False, False]]), np.array([0.5, 0.5]), 2)
    except ValueError:
        pass
    else:
        raise AssertionError("kmeans_masked accepted a block with no observed features")
    try:
        kmeans_masked(np.array([[1.0, 2.0], [3.0, 4.0]]), np.array([[True, False], [True, True]]), np.array([0.0, 1.0]), 2)
    except ValueError:
        pass
    else:
        raise AssertionError("kmeans_masked accepted a block observed only on a zero-weight feature")
    # hybrid farm-wide design regression: anchors, equal zone allocation, actual-zone labels, spacing fields
    g2 = gpd.GeoDataFrame(
        {"field": ["test_a", "test_b"], "farm": ["selftest", "selftest"],
         "field_id": ["selftest-a", "selftest-b"]},
        geometry=[box(0, 0, 1200, 1200), box(1300, 0, 2500, 1200)], crs=GRID_CRS,
    )
    grid2 = make_grid(g2, res_m=10, pad_m=50)
    idx2, names2 = rasterize_fields(g2, grid2, "field")
    interior2 = rasterize_eroded(g2, grid2, 40) > 0
    yy2, xx2 = np.mgrid[0:grid2.height, 0:grid2.width]
    x2 = xx2 * 10.0
    base2 = np.where(x2 < 800, 0.25, np.where(x2 < 1700, 0.50, 0.75)).astype("float32")
    noise2 = np.random.default_rng(7).normal(0, 0.01, base2.shape).astype("float32")
    features2 = {
        "ndvi_median": base2 + noise2, "ndvi_p10": base2 - 0.08 + noise2,
        "ndvi_p90": base2 + 0.08 + noise2, "ndvi_cv": (1.0 - base2) * 0.5 + noise2,
        "barest_blue": (1.0 - base2) * 0.2 + 0.05 + noise2, "bare_bsi": (0.5 - base2) * 0.5 + noise2,
        "clay": (base2 * 30).astype("float32") + noise2 * 100,
        "sand": (90 - base2 * 30).astype("float32") + noise2 * 100,
        "soc": (base2 * 3).astype("float32") + noise2,
        "ph": (6.5 - base2 * 1.0).astype("float32") + noise2,
        "cec": (base2 * 15).astype("float32") + noise2 * 10,
    }
    _, design2 = assemble_design(features2, interior2)
    args2 = argparse.Namespace(
        res_m=10.0, strata_res_m=40.0, site_separation_m=20.0, site_placement="centroid",
        prefer_yield_paddocks=False, design="hybrid", min_per_paddock=1, total_sites=8,
        farm_zones=2, zone_allocation="equal", min_zone_sites=3,
        allow_buffer_relax=False, _site_allow=interior2,
    )
    h2 = np.ones(grid2.shape(), dtype="float32")
    chosen2, pad_meta2, zone_rows2, seps2, info2 = select_hybrid(
        args2, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    assert info2["farm_zones"] == 2, f"hybrid expected 2 farm-wide strata, got {info2['farm_zones']}"
    assert len(chosen2) == 8, f"hybrid expected 8 sites (2 anchors + 6 zone), got {len(chosen2)}"
    roles2 = [s.get("role") for s in chosen2]
    assert roles2.count("anchor") == 2 and roles2.count("zone") == 6, f"unexpected hybrid roles: {roles2}"
    zr2 = {int(r["zone"]): r for r in zone_rows2}
    assert all(int(r["zone_sites"]) == 3 for r in zr2.values()), f"equal allocation failed: {zone_rows2}"
    zones2 = info2["zone_labels"]
    for s in chosen2:
        actual = int(zones2[s["row"], s["col"]]) + 1
        assert int(s["zone_id"]) == actual, f"site {s} zone_id {s['zone_id']} != actual stratum {actual}"
        assert float(s.get("separation_used_m", -1)) > 0, f"site missing separation_used_m: {s}"
        assert isinstance(s.get("constraints_relaxed", None), list), f"site missing constraints_relaxed: {s}"
        if s.get("anchor"):
            assert int(s.get("dominant_zone_id", 0)) >= 1, f"anchor missing dominant_zone_id: {s}"
            if int(s["zone_id"]) != int(s["dominant_zone_id"]):
                assert "dominant_zone" in s["constraints_relaxed"], f"anchor outside dominant without flag: {s}"

    # budget regression: insufficient anchor budget must fail before placement with a clear message
    import copy as _copy
    a_anchor = argparse.Namespace(**vars(args2)); a_anchor.total_sites = 1; a_anchor.min_zone_sites = 0
    try:
        select_hybrid(a_anchor, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
                      log_fn=lambda msg: None)
    except SystemExit as exc:
        msg = str(exc)
        assert "Budget infeasible" in msg and "shortfall 1" in msg and "paddock anchors" in msg, msg
    else:
        raise AssertionError("insufficient anchor budget was accepted")

    # budget regression: insufficient mandatory stratum minimum must fail with stratum constraint named
    a_zone = argparse.Namespace(**vars(args2)); a_zone.total_sites = 7; a_zone.min_zone_sites = 3
    try:
        select_hybrid(a_zone, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
                      log_fn=lambda msg: None)
    except SystemExit as exc:
        msg = str(exc)
        assert "Budget infeasible" in msg and "min-zone-sites" in msg and "shortfall 1" in msg, msg
    else:
        raise AssertionError("insufficient stratum budget was accepted")

    # multiple anchors per paddock
    a_multi = argparse.Namespace(**vars(args2)); a_multi.total_sites = 10; a_multi.min_per_paddock = 2
    a_multi.min_zone_sites = 0
    chosen_m, pad_meta_m, zone_rows_m, _seps_m, info_m = select_hybrid(
        a_multi, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    assert len(chosen_m) == 10, f"multiple-anchor budget expected 10 sites, got {len(chosen_m)}"
    assert sum(1 for s_ in chosen_m if s_.get("role") == "anchor") == 4, "expected 2 anchors x 2 paddocks"
    assert all(int(m.get("anchors_placed", 0)) == 2 for m in pad_meta_m), f"expected 2 anchors/paddock: {pad_meta_m}"
    assert all(int(s_.get("anchor_index", 0)) in (1, 2) for s_ in chosen_m if s_.get("role") == "anchor")

    # spatially infeasible placement must report shortfall, not silently relax mandatory requirements
    a_space = argparse.Namespace(**vars(args2)); a_space.site_separation_m = 1e9
    chosen_s, _pm_s, _zr_s, _seps_s, info_s = select_hybrid(
        a_space, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    assert len(chosen_s) <= a_space.total_sites, "hard total-site cap exceeded"
    assert len(chosen_s) < a_space.total_sites, "expected spatial shortfall with huge separation"
    assert info_s["budget"]["total_shortfall"] == a_space.total_sites - len(chosen_s)
    assert info_s["budget"]["unfulfilled_constraints"], "spatial shortfall not reported"

    # zero separation must still never select the same pixel twice
    a_zero = argparse.Namespace(**vars(args2)); a_zero.site_separation_m = 0.0
    chosen_z, _pm_z, _zr_z, _seps_z, info_z = select_hybrid(
        a_zero, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    zero_rc = [(int(s_["row"]), int(s_["col"])) for s_ in chosen_z]
    assert len(chosen_z) == 8, f"zero-spacing budget expected 8 sites, got {len(chosen_z)}"
    assert len(set(zero_rc)) == len(zero_rc), f"duplicate pixels selected with zero spacing: {zero_rc}"

    # buffer relaxation must be opt-in and explicitly recorded when allowed
    a_buf = argparse.Namespace(**vars(args2)); a_buf.min_zone_sites = 0
    a_buf._site_allow = np.zeros(grid2.shape(), dtype=bool)
    chosen_nb, _pm_nb, _zr_nb, _seps_nb, info_nb = select_hybrid(
        a_buf, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    assert len(chosen_nb) == 0 and len(info_nb["unplaced_anchors"]) == 2, (
        "buffer relaxation was not refused by default", chosen_nb, info_nb["unplaced_anchors"])
    a_buf_ok = argparse.Namespace(**vars(a_buf)); a_buf_ok.allow_buffer_relax = True
    chosen_br, _pm_br, _zr_br, _seps_br, info_br = select_hybrid(
        a_buf_ok, features2, design2, grid2, g2, names2, interior2, idx2, h2, block_px=4,
        log_fn=lambda msg: None,
    )
    assert sum(1 for s_ in chosen_br if s_.get("role") == "anchor") == 2, "allow-buffer-relax should place both anchors"
    assert all("site_buffer" in s_.get("constraints_relaxed", []) for s_ in chosen_br if s_.get("role") == "anchor"), "relaxed buffer not recorded"

    # narrow / zero-interior paddock must be explicitly identified, not silently omitted
    g3 = gpd.GeoDataFrame(
        {"field": ["test_a", "narrow"], "farm": ["selftest", "selftest"],
         "field_id": ["selftest-a", "selftest-narrow"]},
        geometry=[box(0, 0, 1200, 1200), box(1300, 0, 1320, 1200)], crs=GRID_CRS,
    )
    grid3 = make_grid(g3, res_m=10, pad_m=50)
    idx3, names3 = rasterize_fields(g3, grid3, "field")
    interior3 = rasterize_eroded(g3, grid3, 40) > 0
    yy3, xx3 = np.mgrid[0:grid3.height, 0:grid3.width]
    base3 = np.where(xx3 * 10.0 < 800, 0.25, 0.75).astype("float32")
    noise3 = np.random.default_rng(8).normal(0, 0.01, base3.shape).astype("float32")
    features3 = {
        "ndvi_median": base3 + noise3, "ndvi_p10": base3 - 0.08 + noise3,
        "ndvi_p90": base3 + 0.08 + noise3, "ndvi_cv": (1.0 - base3) * 0.5 + noise3,
        "barest_blue": (1.0 - base3) * 0.2 + 0.05 + noise3, "bare_bsi": (0.5 - base3) * 0.5 + noise3,
        "clay": (base3 * 30).astype("float32") + noise3 * 100,
        "sand": (90 - base3 * 30).astype("float32") + noise3 * 100,
        "soc": (base3 * 3).astype("float32") + noise3,
        "ph": (6.5 - base3 * 1.0).astype("float32") + noise3,
        "cec": (base3 * 15).astype("float32") + noise3 * 10,
    }
    _, design3 = assemble_design(features3, interior3)
    args3 = argparse.Namespace(
        res_m=10.0, strata_res_m=40.0, site_separation_m=20.0, site_placement="centroid",
        prefer_yield_paddocks=False, design="hybrid", min_per_paddock=1, total_sites=8,
        farm_zones=2, zone_allocation="equal", min_zone_sites=0,
        allow_buffer_relax=False, _site_allow=interior3,
    )
    h3 = np.ones(grid3.shape(), dtype="float32")
    _cz, _pm3, _zr3, _sz, info3 = select_hybrid(
        args3, features3, design3, grid3, g3, names3, interior3, idx3, h3, block_px=4,
        log_fn=lambda msg: None,
    )
    excl3 = [e.get("field") for e in info3["budget"]["excluded_paddocks"]]
    assert excl3 == ["narrow"], f"narrow paddock not identified in budget: {info3['budget']}"
    assert info3["budget"]["in_scope_paddocks"] == 1, info3["budget"]

    print(f"selftest OK: silhouette k={k}, dispersion homogeneous k={k_h} / variable k={k_v}, sites={len(chosen)}; hybrid K={info2['farm_zones']} anchors={roles2.count('anchor')} zone sites={roles2.count('zone')}; budget/multi-anchor/spatial/zero-spacing/buffer/narrow checks pass; yield gap fill preserves NaN")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Select soil sampling sites from NDVI, barest-earth blue, soil and yield data.")
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser("select", help="run the selection workflow")
    s.add_argument("--boundaries", required=True, help="field boundary file (GeoJSON/GPKG/shapefile)")
    s.add_argument("--out", required=True, help="output directory (outside git)")
    s.add_argument("--country", default=None, help="ISO country code override (default: boundary 'country' property, else US)")
    s.add_argument("--farm", default=None)
    s.add_argument("--name-column", default="field")
    s.add_argument("--start", default="2022-05-01", help="NDVI series start (align with yield years: harvest Y <-> May-Oct Y)")
    s.add_argument("--end", default="2026-10-31")
    s.add_argument("--max-cloud", type=float, default=40.0)
    s.add_argument("--min-obs", type=int, default=5)
    s.add_argument("--threads", type=int, default=8)
    s.add_argument("--res-m", type=float, default=10.0)
    s.add_argument("--strata-res-m", type=float, default=40.0, help="block size for clustering support (default 40 m)")
    s.add_argument("--min-area-ha", type=float, default=5.0, help="drop paddocks smaller than this (default 5 ha; feedlots)")
    s.add_argument("--headland-m", type=float, default=36.0, help="production headland width; interior erosion = headland (default 36 m)")
    s.add_argument("--plot-radius-m", type=float, default=20.0)
    s.add_argument("--prefer-yield-paddocks", action="store_true",
                   help="prefer zone-site candidates in paddocks with harvest yield data; fall back when a stratum lacks sufficient yield pixels")
    s.add_argument("--zone-allocation", choices=["area", "equal"], default="area",
                   help="hybrid extra-site allocation across zones: area (default, largest remainder) or equal (as even as possible)")
    s.add_argument("--site-buffer-m", type=float, default=0.0,
                   help="extra clearance from paddock boundary for site centres, added to headland (e.g. 20 m plot radius => 56 m total)")
    s.add_argument("--allow-buffer-relax", action="store_true",
                   help="permit anchor placement inside --site-buffer-m when no buffer-cleared candidate exists; default refuses and reports the unplaced anchor")
    s.add_argument("--site-separation-m", type=float, default=250.0, help="cap on site spacing inside a paddock (m)")
    s.add_argument("--design", choices=["hybrid", "zones", "per_paddock"], default="hybrid",
                   help="hybrid (default): 1 anchor per paddock + sites across farm-wide zones; zones: no paddock anchors; per_paddock: legacy k per paddock")
    s.add_argument("--total-sites", type=int, default=90, help="hybrid hard upper limit on total sites across the farm (never exceeded)")
    s.add_argument("--farm-zones", type=int, default=None, help="hybrid: number of farm-wide zones (default round(total/3))")
    s.add_argument("--site-placement", choices=["centroid", "random", "spatial_balanced"], default="centroid",
                   help="zone extra placement: centroid (purposive typical pixel, default), random (seeded random within zone with spacing), or spatial_balanced (seeded Halton/BAS-style balanced order within zone)")
    s.add_argument("--min-per-paddock", type=int, default=1, help="hybrid: anchor sites required per in-scope paddock (multiple anchors supported)")
    s.add_argument("--min-zone-sites", type=int, default=0, help="hybrid: mandatory minimum additional (non-anchor) sites per farm-wide zone; default 0")
    s.add_argument("--k-rule", choices=["dispersion", "silhouette"], default="dispersion",
                   help="dispersion: within-stratum RMS target + area floor (default); silhouette: legacy rule")
    s.add_argument("--dispersion-target", type=float, default=None,
                   help="within-stratum RMS target in weighted z units (default: farm median paddock dispersion)")
    s.add_argument("--ha-per-site", type=float, default=30.0, help="area floor: at least one site per this many paddock ha")
    s.add_argument("--min-silhouette", type=float, default=0.18)
    s.add_argument("--min-var-explained", type=float, default=0.45, help="variance-explained target for the legacy silhouette rule")
    s.add_argument("--max-sites", type=int, default=5, help="max sites per paddock")
    s.add_argument("--min-ha-per-site", type=float, default=2.0, help="cap sites per paddock at floor(interior_ha / this)")
    s.add_argument("--n-sites", default="auto", help="'auto' (per-paddock variability) or a fixed integer 1..max-sites per paddock")
    s.add_argument("--weights", default=None, help="JSON group weights, e.g. '{\"ndvi\":0.4,\"soil\":0.3}'")
    s.add_argument("--barest-earth", choices=["auto", "dea", "none"], default="auto")
    s.add_argument("--barest-mask-fields", default=None,
                   help="comma-separated paddock names/ids where barest_blue and bare_bsi are set missing (no DEA or S2 substitute)")
    s.add_argument("--barest-replace-fields", default=None,
                   help="comma-separated paddock names or field_ids whose barest-earth blue/BSI is replaced by the "
                        "recent Sentinel-2 bare-soil composite (e.g. former plantation paddocks); BSI is dropped there")
    s.add_argument("--soil-source", choices=["auto", "slga", "soilgrids", "none"], default="auto")
    s.add_argument("--yield-file", default=None, help="yield raster or vector (points/polygons with yield column)")
    s.add_argument("--yield-column", default=None)
    s.add_argument("--yield-dir", default=None,
                   help="directory of Deere harvest shapefiles (+ sidecar metadata JSON); builds a multi-year relative yield index")
    s.add_argument("--yield-max-t-ha", type=float, default=15.0, help="drop yield points above this (glitch filter)")
    s.add_argument("--yield-min-coverage", type=float, default=0.8, help="min fraction of paddock interior with yield to use it")
    s.add_argument("--yield-fill-m", type=float, default=30.0, help="fill yield cell gaps up to this distance inside the paddock")
    s.add_argument("--no-dem-fill", action="store_true",
                   help="do not fill paddocks without harvest Elevation from Copernicus GLO-30")
    s.add_argument("--no-yield-dem", action="store_true",
                   help="do not derive terrain (elev_abs, slope_pct) from harvest Elevation even when --yield-dir is given")
    s.add_argument("--skip-yield", action="store_true",
                   help="ignore yield inputs (also drops cached yield when reusing features) — for matched no-yield baselines")
    s.add_argument("--reuse-features", action="store_true", help="reuse features.npz from a previous run in --out")
    s.add_argument("--quiet", action="store_true")
    sub.add_parser("selftest", help="run the offline synthetic algorithm test")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "selftest":
        return selftest()
    if args.command in (None, "select"):
        if args.command is None:
            build_parser().print_help()
            return 2
        return run(args)
    raise SystemExit(2)


if __name__ == "__main__":
    raise SystemExit(main())
