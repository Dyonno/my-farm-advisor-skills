"""K choice and cluster-stability audit for the current Greater Burrandong strata."""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from sklearn.metrics import adjusted_rand_score

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))
import soil_sampling_sites as S

ap = argparse.ArgumentParser(description="Seed/bootstrap K stability audit for a soil-sampling run")
ap.add_argument("--run-dir", required=True); ap.add_argument("--boundaries", default=None); ap.add_argument("--k", type=int, default=None)
A = ap.parse_args(); OUT = Path(A.run_dir).resolve(); RUN_BOUND = A.boundaries


def assign_masked(X, obs, w, C):
    wsum = obs @ w
    d = np.zeros((len(X), len(C)), dtype="float32")
    for ci in range(len(C)):
        d[:, ci] = np.where(obs, (X - C[ci]) ** 2, 0.0) @ w / np.maximum(wsum, 1e-9)
    return d.argmin(axis=1)


def main() -> None:
    full = json.load(open(OUT / "provenance.json"))
    prov = full["selection"]
    params = full.get("params", {})
    zfeats = prov["zone_features"]
    zw = np.array([prov["zone_weights"][f] for f in zfeats], dtype=float)
    import rasterio as _rio
    with _rio.open(OUT / "features/zones.tif") as ds:
        grid = S.grid_from_raster(OUT / "features/zones.tif")
        zones = ds.read(1).astype(int)
    feats = dict(np.load(OUT / "features.npz"))
    S.assert_grid_alignment(grid, feats, zones)
    recorded_res = float(params.get("res_m", grid.res))
    if abs(grid.res - recorded_res) > 1e-6 * max(grid.res, recorded_res, 1e-9):
        raise ValueError(f"saved zones.tif resolution {grid.res} does not match provenance params.res_m {recorded_res}")
    interior = zones >= 0
    rows_all, cols_all = np.nonzero(interior)
    design = {"z_arrays": {}, "group_weights_input": S.DEFAULT_GROUP_WEIGHTS}
    X, meta = S.assemble_design(feats, interior, S.DEFAULT_GROUP_WEIGHTS)
    z_arrays = meta["z_arrays"]
    Zcols = []
    for f in zfeats:
        if f == "yield_farm":
            arr = feats[f].astype("float32")
            vals = arr[interior]; vals = vals[np.isfinite(vals)]
            med = float(np.median(vals)); q25, q75 = np.percentile(vals, [25, 75])
            iqr = float(q75 - q25) or float(np.std(vals)) or 1.0
            z = np.clip((arr - med) / iqr, -3.5, 3.5).astype("float32")
            z = np.where(np.isfinite(arr), z, np.nan)
        else:
            z = z_arrays[f]
            raw = feats.get(f)
            if raw is not None:
                z = np.where(np.isfinite(raw), z, np.nan)
        Zcols.append(z[rows_all, cols_all])
    Zpix = np.column_stack(Zcols).astype("float32")
    block_px = max(1, int(round(float(params.get("strata_res_m", 40.0)) / recorded_res)))
    keys, _, _ = S.block_keys(interior, grid, block_px)
    uniq, inv = np.unique(keys, return_inverse=True)
    nb = len(uniq); F = len(zfeats)
    Xb = np.zeros((nb, F), dtype="float32"); obs = np.zeros((nb, F), dtype=bool)
    for j in range(F):
        v = Zpix[:, j]; fin = np.isfinite(v)
        sums = np.bincount(inv, weights=np.where(fin, v, 0).astype(float), minlength=nb)
        cnt = np.bincount(inv, weights=fin.astype(float), minlength=nb)
        tot = np.bincount(inv, minlength=nb)
        Xb[:, j] = sums / np.maximum(cnt, 1)
        obs[:, j] = (cnt / np.maximum(tot, 1)) >= 0.8
    base_lab = zones[rows_all, cols_all]
    # Keep the original saved zone labels intact; never truncate them to a tested alternative K.
    original_K = int(zones.max()) + 1 if zones.size and int(zones.max()) >= 0 else int(prov.get("farm_zones", 2))
    K = int(A.k or original_K)
    if K < 2:
        raise SystemExit("--k must be >= 2")
    counts_base = np.zeros((nb, original_K), dtype=np.int32)
    valid_base = (base_lab >= 0) & (base_lab < original_K)
    if not valid_base.all():
        raise ValueError("saved zones.tif contains labels outside the original zone range")
    np.add.at(counts_base, (inv, base_lab), 1)
    base_block_lab = counts_base.argmax(axis=1)
    rng = np.random.default_rng(42)
    rows = []
    # seed stability and k diagnostics
    for k in range(2, max(13, K + 5)):
        labels = []
        inertias = []
        for seed in [1, 7, 13, 21, 42, 77, 101, 202, 303, 404]:
            inertia, lab, C, _ = S.kmeans_masked(Xb, obs, zw, k, seed=seed, n_init=2, max_iter=60)
            labels.append(lab); inertias.append(inertia)
        aris = [float(adjusted_rand_score(labels[4], lab)) for lab in labels if lab is not None]
        sizes = np.bincount(labels[4], minlength=k)
        rows.append({
            "k": k,
            "seed_median_ARI_vs_seed42": float(np.median([adjusted_rand_score(labels[4], labels[i]) for i in range(len(labels)) if i != 4])),
            "seed_min_ARI": float(min(adjusted_rand_score(labels[4], labels[i]) for i in range(len(labels)) if i != 4)),
            "inertia": float(np.mean(inertias)),
            "min_cluster_blocks": int(sizes.min()),
            "max_cluster_blocks": int(sizes.max()),
            "cluster_block_counts": [int(x) for x in sizes],
        })
    # bootstrap 80% of blocks, predict all blocks, ARI vs original saved zones
    boot_aris = []
    for r in range(20):
        idx = rng.choice(nb, size=int(0.8 * nb), replace=False)
        inertia, lab, C, _ = S.kmeans_masked(Xb[idx], obs[idx], zw, K, seed=100 + r, n_init=2, max_iter=50)
        pred = assign_masked(Xb, obs, zw, C)
        boot_aris.append(float(adjusted_rand_score(base_block_lab, pred)))
    summary = {
        "n_blocks": int(nb),
        "original_k": original_K,
        "tested_k": K,
        f"k{K}_seed_stability_median_ARI": float(next(r for r in rows if r["k"] == K)["seed_median_ARI_vs_seed42"]),
        f"k{K}_seed_min_ARI": float(next(r for r in rows if r["k"] == K)["seed_min_ARI"]),
        f"k{K}_bootstrap_80pct_median_ARI_vs_current": float(np.median(boot_aris)),
        f"k{K}_bootstrap_80pct_min_ARI_vs_current": float(np.min(boot_aris)),
        f"k{K}_bootstrap_80pct_p10_ARI_vs_current": float(np.percentile(boot_aris, 10)),
        "k_rows": rows,
    }
    pd.DataFrame(rows).to_csv(OUT / "zone_stability_summary.csv", index=False)
    (OUT / "zone_stability_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "k_rows"}, indent=2))
    print(pd.DataFrame(rows)[["k", "seed_median_ARI_vs_seed42", "seed_min_ARI", "min_cluster_blocks", "max_cluster_blocks"]].to_string(index=False))


if __name__ == "__main__":
    main()
