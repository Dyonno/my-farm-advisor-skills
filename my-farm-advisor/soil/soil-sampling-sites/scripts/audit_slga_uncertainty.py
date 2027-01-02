"""Audit SLGA 5th/95th percentile uncertainty for current Greater Burrandong zones.

Fetches the _05_ and _95_ component rasters from the same CSIRO DAP collections
used for the EV layers, depth-weights 0-5 and 5-15 cm to 0-10 cm, and reports
per-zone modelled values and half-widths against zone separation.
"""
from __future__ import annotations

import argparse, json, math, sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.vrt import WarpedVRT
from rasterio.windows import from_bounds

ROOT = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(ROOT))
import soil_sampling_sites as S

ap = argparse.ArgumentParser(description="Audit SLGA 5th/95th prediction intervals for a soil-sampling run")
ap.add_argument("--run-dir", required=True); ap.add_argument("--boundaries", default=None)
A = ap.parse_args(); OUT = Path(A.run_dir).resolve(); BOUND = A.boundaries
CACHE = OUT / "cache/slga_unc"
CACHE.mkdir(parents=True, exist_ok=True)

PROPS = {
    "CLAY": "clay",
    "SAND": "sand",
    "CARBON": "soc",
    "PHCALCIUMCHLORIDE": "ph",
    "CEC": "cec",
}
COLL = {"CLAY": 63379, "SAND": 63366, "CARBON": 58215, "PHCALCIUMCHLORIDE": 62186, "CEC": 63381}
ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_TIMEOUT": "90",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "GDAL_HTTP_UNSAFESSL": "YES",
}


def file_map(collection: int) -> dict[tuple[str, str], str]:
    j = requests.get(f"https://data.csiro.au/dap/ws/v2/collections/{collection}/data", timeout=60).json()
    out: dict[tuple[str, str], str] = {}
    for f in j.get("file", []):
        name = f.get("filename", "")
        fn = name.split("/")[-1]
        for comp in ("05", "95", "EV"):
            if f"_{comp}_" in fn:
                depth = None
                for folder, code in (("000-005cm", "000_005"), ("005-015cm", "005_015")):
                    if code in fn or name.startswith(folder):
                        depth = folder
                        break
                if depth is None:
                    break
                out[(depth, comp)] = f"https://data.csiro.au/dap/ws/v2/collections/{collection}/data/{f['id']}"
                break
    return out


def clip(url: str, tif: Path, bbox: tuple[float, float, float, float]) -> None:
    if tif.exists() and tif.stat().st_size > 0:
        return
    resolved = requests.get(url, timeout=60, stream=True).url
    with rasterio.Env(**ENV):
        with rasterio.open(f"/vsicurl/{resolved}") as raw:
            with WarpedVRT(raw, dst_crs="EPSG:4326", resampling=rasterio.enums.Resampling.bilinear) as src:
                w = from_bounds(*bbox, transform=src.transform)
                co = max(0, int(math.floor(w.col_off)))
                ro = max(0, int(math.floor(w.row_off)))
                wd = min(src.width - co, int(math.ceil(w.width)))
                ht = min(src.height - ro, int(math.ceil(w.height)))
                win = rasterio.windows.Window(co, ro, wd, ht)
                arr_m = src.read(1, window=win, masked=True).astype("float32")
                data = arr_m.filled(np.nan)
                scale = float(src.scales[0]) if src.scales and src.scales[0] else 1.0
                offset = float(src.offsets[0]) if src.offsets and src.offsets[0] else 0.0
                if scale != 1.0 or offset != 0.0:
                    data = data * scale + offset
                tr = rasterio.windows.transform(win, src.transform)
                with rasterio.open(
                    tif, "w", driver="GTiff", height=ht, width=wd, count=1,
                    dtype="float32", crs="EPSG:4326", transform=tr, nodata=np.nan,
                ) as dst:
                    dst.write(data, 1)
    tif.with_suffix(".json").write_text(json.dumps({"source_url": url, "component": tif.stem}, indent=1))


def main() -> None:
    full = json.load(open(OUT / "provenance.json"))
    params = full.get("params", {})
    with rasterio.open(OUT / "features/zones.tif") as zds:
        grid = S.grid_from_raster(OUT / "features/zones.tif")
        zones = zds.read(1).astype(int)
        crs = zds.crs.to_string()
    feats = dict(np.load(OUT / "features.npz"))
    S.assert_grid_alignment(grid, feats, zones)
    recorded_res = float(params.get("res_m", grid.res))
    if abs(grid.res - recorded_res) > 1e-6 * max(grid.res, recorded_res, 1e-9):
        raise ValueError(f"saved zones.tif resolution {grid.res} does not match provenance params.res_m {recorded_res}")
    # derive the Data-API clip bbox from the saved grid, not a reconstructed boundary grid
    bbox = tuple(float(x) for x in rasterio.warp.transform_bounds(grid.crs, "EPSG:4326", *grid.bounds))
    interior = zones >= 0
    rows = []
    summary: dict[str, dict] = {}
    for prop, name in PROPS.items():
        fm = file_map(COLL[prop])
        depths = {"0-5cm": "000-005cm", "5-15cm": "005-015cm"}
        comp_arrays: dict[str, list[np.ndarray]] = {"05": [], "95": []}
        for depth, folder in depths.items():
            for comp in ("05", "95"):
                url = fm.get((folder, comp))
                if url is None:
                    raise RuntimeError(f"missing DAP file {prop} {folder} {comp}")
                tif = CACHE / f"{prop}_{depth}_{comp}.tif"
                clip(url, tif, bbox)
                comp_arrays[comp].append(S.read_band_to_grid(tif, grid, 1, "bilinear"))
        lo = np.nanmean(np.stack(comp_arrays["05"]), axis=0).astype("float32")
        hi = np.nanmean(np.stack(comp_arrays["95"]), axis=0).astype("float32")
        ev = feats[name].astype("float32")
        unc = (hi - lo) / 2.0
        rel = unc / np.maximum(np.abs(ev), 1e-6)
        ok = interior & np.isfinite(ev) & np.isfinite(unc)
        zone_stats = []
        for z in sorted(int(v) for v in np.unique(zones[zones >= 0])):
            m = ok & (zones == z)
            zone_stats.append(
                {
                    "zone": z,
                    "n_pixels": int(m.sum()),
                    "mean_value": float(np.mean(ev[m])) if m.any() else np.nan,
                    "mean_halfwidth": float(np.mean(unc[m])) if m.any() else np.nan,
                    "median_relative_halfwidth": float(np.median(rel[m])) if m.any() else np.nan,
                }
            )
        df = pd.DataFrame(zone_stats)
        df.insert(0, "feature", name)
        rows.append(df)
        means = df["mean_value"].dropna()
        summary[name] = {
            "median_halfwidth": float(np.median(unc[ok])),
            "median_relative_halfwidth": float(np.median(rel[ok])),
            "p10_relative": float(np.percentile(rel[ok], 10)),
            "p90_relative": float(np.percentile(rel[ok], 90)),
            "zone_mean_range": float(means.max() - means.min()) if len(means) else None,
            "zone_mean_range_over_median_halfwidth": float((means.max() - means.min()) / np.median(unc[ok])) if len(means) and np.median(unc[ok]) > 0 else None,
            "n_pixels": int(ok.sum()),
        }
    out_csv = OUT / "slga_uncertainty_by_zone.csv"
    pd.concat(rows, ignore_index=True).to_csv(out_csv, index=False)
    (OUT / "slga_uncertainty_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    print(f"wrote {out_csv}")


if __name__ == "__main__":
    main()
