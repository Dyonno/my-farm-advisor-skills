#!/usr/bin/env python3
"""Compare two soil-sampling-sites output directories.

Usage:
    python scripts/compare_runs.py --old OUT_PREV --new OUT_NEW [--out compare.csv]

Writes a per-paddock comparison CSV (site counts, displacement of each previous site to its
nearest new site in the same paddock, and whether the new feature group applies) and prints
the summary lines used by a change-review info page.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

GRID_CRS = "EPSG:3577"


def load(out: Path):
    sites = gpd.read_file(out / "sites.geojson").to_crs(GRID_CRS)
    prov = {}
    p = out / "provenance.json"
    if p.exists():
        prov = json.loads(p.read_text())
    return sites, prov


def nearest_dist(gold: gpd.GeoDataFrame, gnew: gpd.GeoDataFrame) -> np.ndarray:
    if len(gnew) == 0 or len(gold) == 0:
        return np.array([])
    tree = cKDTree(np.c_[gnew.geometry.x, gnew.geometry.y])
    d, _ = tree.query(np.c_[gold.geometry.x, gold.geometry.y])
    return d


def feature_flags(prov: dict) -> dict[str, bool]:
    """Map field_id -> whether the optional feature group was used in the new run."""
    design = (prov.get("selection") or {}).get("paddock_design") or {}
    flags: dict[str, bool] = {}
    for fid, meta in design.items():
        used = [k for k in meta if k.endswith("_used")]
        if used:
            flags[str(fid)] = bool(meta[used[0]])
    return flags


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--old", required=True, help="previous run output dir")
    ap.add_argument("--new", required=True, help="new run output dir")
    ap.add_argument("--out", default="compare_sites_by_paddock.csv")
    args = ap.parse_args()

    old, old_prov = load(Path(args.old))
    new, new_prov = load(Path(args.new))
    flags = feature_flags(new_prov)

    rows = []
    for fid, gnew in new.groupby("field_id"):
        gold = old[old.field_id == fid]
        d_old = nearest_dist(gold, gnew)
        d_new = nearest_dist(gnew, gold)
        rows.append(
            {
                "field_id": fid,
                "field": gnew["field"].iloc[0],
                "old_sites": int(len(gold)),
                "new_sites": int(len(gnew)),
                "delta": int(len(gnew) - len(gold)),
                "old_move_median_m": float(np.median(d_old)) if len(d_old) else None,
                "old_move_max_m": float(np.max(d_old)) if len(d_old) else None,
                "new_move_median_m": float(np.median(d_new)) if len(d_new) else None,
                "feature_used": bool(flags.get(fid, False)),
            }
        )
    cmp = pd.DataFrame(rows).sort_values(["feature_used", "old_move_max_m"], ascending=[False, False])
    cmp.round({"old_move_median_m": 0, "old_move_max_m": 0, "new_move_median_m": 0}).to_csv(args.out, index=False)

    print(f"sites: {len(old)} -> {len(new)} across {cmp.field_id.nunique()} paddocks")
    changed = cmp[cmp.delta != 0]
    print(f"paddocks with count change: {len(changed)}")
    for _, r in changed.iterrows():
        print(f"  {r['field']}: {r['old_sites']} -> {r['new_sites']} ({r['delta']:+d})")
    if cmp.feature_used.any():
        for used, label in ((True, "feature paddocks"), (False, "no-feature paddocks (control)")):
            sub = cmp[cmp.feature_used == used]
            if len(sub) == 0:
                continue
            print(
                f"{label}: {len(sub)} paddocks; median move "
                f"{sub.old_move_median_m.median():.0f} m; max {sub.old_move_max_m.max():.0f} m"
            )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
