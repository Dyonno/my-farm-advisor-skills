import argparse, json, os, sys
from pathlib import Path
import numpy as np, pandas as pd, geopandas as gpd, rasterio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm, Normalize
from matplotlib.patches import Patch

ap = argparse.ArgumentParser(description="Write zone profiles and figures for a soil-sampling run")
ap.add_argument("--run-dir", required=True); ap.add_argument("--out-dir", required=True); ap.add_argument("--boundaries", default=None); ap.add_argument("--headland-m", type=float, default=None)
ARGS = ap.parse_args(); RUN = str(Path(ARGS.run_dir).resolve()); OUT = str(Path(ARGS.out_dir).resolve()); os.makedirs(f"{OUT}/images", exist_ok=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import soil_sampling_sites as S

bpath = ARGS.boundaries or f"{RUN}/boundaries.gpkg"
b = gpd.read_file(bpath)
b = b[b.area / 1e4 >= 5].reset_index(drop=True)
prov0 = json.load(open(f"{RUN}/provenance.json"))
params = prov0.get("params", {})
with rasterio.open(f"{RUN}/features/zones.tif") as ds:
    grid = S.grid_from_raster(f"{RUN}/features/zones.tif")
    zlab = ds.read(1)
feats = {k: v for k, v in np.load(f"{RUN}/features.npz").items()}
S.assert_grid_alignment(grid, feats, zlab)
recorded_res = float(params.get("res_m", grid.res))
if abs(grid.res - recorded_res) > 1e-6 * max(grid.res, recorded_res, 1e-9):
    raise ValueError(f"saved zones.tif resolution {grid.res} does not match provenance params.res_m {recorded_res}")
b = b.to_crs(grid.crs)
field_idx, field_names = S.rasterize_fields(b, grid)
interior = zlab >= 0
headland = float(ARGS.headland_m if ARGS.headland_m is not None else params.get("headland_m", 36.0))
K = int(np.nanmax(zlab)) + 1
zlab = np.where(np.isfinite(zlab), zlab, -1).astype(int)
sites = pd.read_csv(f"{RUN}/sites.csv")
sites_g = gpd.read_file(f"{RUN}/sites.geojson").to_crs(3577)
prov = prov0
zrows = pd.DataFrame(prov["selection"]["zone_rows"])

LABELS = {"ndvi_median": ("NDVI median", "NDVI median"), "ndvi_p10": ("NDVI p10", "NDVI p10"),
          "ndvi_p90": ("NDVI p90", "NDVI p90"), "ndvi_cv": ("NDVI CV", "NDVI CV"),
          "barest_blue": ("Barest blue", "barest blue"), "clay": ("Clay %", "clay"), "sand": ("Sand %", "sand"),
          "soc": ("SOC %", "organic carbon"), "ph": ("pH", "pH"), "cec": ("CEC", "CEC"),
          "elev_abs": ("Elevation m", "elevation"), "slope_pct": ("Slope %", "slope"),
          "yield_farm": ("Yield (farm rel.)", "farm-relative yield")}
model_feats = prov["selection"].get("zone_features") or [k for k in feats if k in LABELS]
CORE = [(f, LABELS.get(f, (f, f))[0], LABELS.get(f, (f, f))[1]) for f in model_feats if f in feats]
# SLGA attributes are context only; they are not part of the current model
SOIL = [
    ("clay", "Clay %"), ("sand", "Sand %"), ("soc", "SOC %"),
    ("ph", "pH"), ("cec", "CEC"),
]
rows = []
for z in range(K):
    m = interior & (zlab == z)
    r = {"zone": z + 1, "area_ha": m.sum() * 100 / 1e4, "pixels": int(m.sum())}
    for f, _, _ in CORE + [(x, "", "") for x, _ in SOIL]:
        a = feat = feats[f][m]
        a = a[np.isfinite(a)]
        r[f + "_med"] = float(np.median(a)) if a.size else np.nan
    a = feats["yield"][m]; a = a[np.isfinite(a)]
    r["yield_mean"] = float(a.mean()) if a.size else np.nan
    r["yield_cov_pct"] = float(a.size) / max(1, int(m.sum())) * 100
    # field shares
    fids, cnt = np.unique(field_idx[m], return_counts=True)
    order = np.argsort(-cnt)
    r["paddocks"] = "; ".join(f"{field_names[fids[i]-1]} {cnt[i]/max(1,int(m.sum()))*100:.0f}%" for i in order[:3])
    r["n_paddocks"] = len(fids)
    rows.append(r)
prof = pd.DataFrame(rows)

# farm medians/iqr for anomalies
for f, _, _ in CORE:
    a = feats[f][interior]; a = a[np.isfinite(a)]
    med = float(np.median(a)); q25, q75 = np.percentile(a, [25, 75]); iqr = float(q75 - q25) or float(np.std(a)) or 1.0
    prof[f + "_anom"] = (prof[f + "_med"] - med) / iqr
    prof[f + "_farm_med"] = med

# site info per zone
site_fmt = {}
for z in range(K):
    sub = sites[sites.zone_id == z + 1]
    site_fmt[z + 1] = {
        "ids": list(sub.site_id),
        "n": len(sub),
        "fields": list(sub.field.unique()),
    }
prof["site_ids"] = [", ".join(site_fmt[z]["ids"]) for z in prof.zone]
prof["n_sites"] = [site_fmt[z]["n"] for z in prof.zone]
if "zone_sites" in zrows.columns:
    zr = zrows.set_index("zone")
    prof["zone_sites"] = [int(zr.loc[z, "zone_sites"]) for z in prof.zone]
    prof["anchor_sites"] = [int(zr.loc[z, "anchor_sites"]) for z in prof.zone]
else:
    prof["zone_sites"] = prof["n_sites"]
    prof["anchor_sites"] = 0

# character phrase: top 3 anomalies
def phrase(row):
    vals = [(abs(row[f + "_anom"]), f, lab) for f, _, lab in CORE]
    vals.sort(reverse=True)
    out = []
    for _, f, lab in vals[:3]:
        a = row[f + "_anom"]
        if abs(a) < 0.25:
            continue
        out.append(("high " if a > 0 else "low ") + lab)
    return "; ".join(out[:3]) if out else "near farm median"
prof["character"] = prof.apply(phrase, axis=1)
prof.to_csv(f"{OUT}/zone_profiles.csv", index=False)

# ---------------- overview copy
import shutil
shutil.copy(f"{RUN}/map_zones.png", f"{OUT}/images/overview.png")

# ---------------- heatmap
fig, ax = plt.subplots(figsize=(13.2, 11.2))
M = prof[[f + "_anom" for f, _, _ in CORE]].to_numpy()
im = ax.imshow(M, aspect="auto", cmap="RdYlBu", vmin=-2.6, vmax=2.6)
ax.set_yticks(range(K)); ax.set_yticklabels([f"Z{i+1}" for i in range(K)], fontsize=9)
ax.set_xticks(range(len(CORE))); ax.set_xticklabels([lab for _, _, lab in CORE], rotation=35, ha="right", fontsize=9)
for i in range(K):
    for j in range(len(CORE)):
        vtxt = f"{M[i, j]:+.1f}"
        if vtxt in ("+0.0", "-0.0"):
            vtxt = "0.0"
        ax.text(j, i, vtxt, ha="center", va="center", fontsize=6.6,
                color="white" if abs(M[i, j]) > 1.6 else "black")
ax.set_xticks(np.arange(-.5, len(CORE), 1), minor=True)
ax.set_yticks(np.arange(-.5, K, 1), minor=True)
ax.grid(which="minor", color="white", linewidth=0.7)
ax.tick_params(which="minor", length=0)
cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
cb.set_label("Zone median relative to farm median (robust z = difference / farm IQR)")
ax.set_title("What each farm-wide zone represents — median anomaly vs whole farm", fontsize=14)
fig.tight_layout()
fig.savefig(f"{OUT}/images/zone_heatmap.png", dpi=150)
plt.close(fig)

# ---------------- zone thumbnails
ext = (grid.bounds[0], grid.bounds[2], grid.bounds[1], grid.bounds[3])
cmap = plt.get_cmap("tab20", max(K, 1))
colors = [cmap(i % max(K, 1)) for i in range(K)]
all_inside = interior
from scipy import ndimage as ndi
for z in range(K):
    m = (zlab == z)
    if not m.any():
        continue
    md = ndi.binary_dilation(m, iterations=3)
    rr, cc = np.nonzero(md)
    pad = 18
    r0, r1 = max(0, rr.min() - pad), min(grid.height, rr.max() + pad + 1)
    c0, c1 = max(0, cc.min() - pad), min(grid.width, cc.max() + pad + 1)
    sub_interior = interior[r0:r1, c0:c1]
    sub_zone = m[r0:r1, c0:c1]
    sub_dil = md[r0:r1, c0:c1]
    ex = (grid.transform.c + c0 * grid.res, grid.transform.c + c1 * grid.res,
          grid.transform.f - r1 * grid.res, grid.transform.f - r0 * grid.res)
    fig, ax = plt.subplots(figsize=(3.4, 2.75))
    base = np.where(sub_interior, 0.82, np.nan)
    ax.imshow(base, extent=ex, origin="upper", cmap="Greys", vmin=0, vmax=1, interpolation="nearest")
    # faint halo for visibility, then true zone pixels in colour
    halo = np.where(sub_dil, 1.0, np.nan)
    ax.imshow(halo, extent=ex, origin="upper", cmap=matplotlib.colors.ListedColormap(["0.25"]),
              alpha=0.35, interpolation="nearest")
    arr = np.where(sub_zone, 1.0, np.nan)
    ax.imshow(arr, extent=ex, origin="upper", cmap=matplotlib.colors.ListedColormap([colors[z]]),
              interpolation="nearest")
    b.boundary.plot(ax=ax, color="0.3", linewidth=0.3)
    sub = sites_g[sites_g.zone_id == z + 1]
    for _, sr in sub.iterrows():
        ax.plot(sr.geometry.x, sr.geometry.y, marker="o", ms=5.0, mfc="white", mec="black", mew=1.0, zorder=5)
    ax.set_xlim(ex[0], ex[1]); ax.set_ylim(ex[2], ex[3])
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(f"Z{z+1} · {len(sub)} site(s) · {prof.loc[z,'area_ha']:.0f} ha", fontsize=8.5)
    fig.tight_layout(pad=0.15)
    fig.savefig(f"{OUT}/images/zone_Z{z+1:02d}.png", dpi=120)
    plt.close(fig)

print("profiles + figures written")
print(prof[["zone", "area_ha", "n_sites", "character"]].to_string(index=False))
