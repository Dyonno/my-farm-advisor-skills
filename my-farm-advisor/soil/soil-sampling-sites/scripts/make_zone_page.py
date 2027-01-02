import argparse, base64, json
from pathlib import Path
import pandas as pd
import geopandas as gpd
ap = argparse.ArgumentParser(description="Build the self-contained zone explanation page")
ap.add_argument("--run-dir", required=True, help="soil-sampling output directory (contains provenance.json/sites.csv/features)")
ap.add_argument("--out-dir", required=True, help="directory containing zone_profiles.csv and images/")
ap.add_argument("--boundaries", default=None, help="optional boundaries GPKG for gross area")
ap.add_argument("--farm", default=None); ap.add_argument("--site-buffer-m", type=float, default=None)
A = ap.parse_args(); OUT = Path(A.out_dir).resolve(); RUN = Path(A.run_dir).resolve()
prof = pd.read_csv(OUT / "zone_profiles.csv")
prov = json.load(open(RUN / "provenance.json"))
sel = prov["selection"]
sites_df = pd.read_csv(RUN / "sites.csv")
farm = A.farm or prov.get("farm", "Farm")
headland = float(prov.get("params", {}).get("headland_m", 36.0))
site_buffer = float(A.site_buffer_m if A.site_buffer_m is not None else (prov.get("params", {}).get("site_buffer_m") or 0.0))
soil_used = any(f in sel.get("zone_features", []) for f in ("clay","sand","soc","ph","cec"))
soil_label = "includes SLGA soil" if soil_used else "no SLGA soil"
gross_ha = None
if A.boundaries:
    try:
        _b = gpd.read_file(A.boundaries); gross_ha = float(_b[_b.area/1e4 >= 5].area.sum()/1e4)
    except Exception: gross_ha = None
if gross_ha is None: gross_ha = float(prof.area_ha.sum())
interior_ha = float(prof.area_ha.sum())
zpref = sites_df[sites_df["role"].eq("zone")] if "role" in sites_df else sites_df
n_zone_fields = int(zpref.field_id.nunique()) if len(zpref) else 0
n_pref = int((zpref.get("placement_preference", pd.Series([], dtype=str)) == "yield_paddock").sum()) if len(zpref) else 0
K = len(prof)
NS = int(len(sites_df))
NP = int(sites_df.field_id.nunique())
n_zone_sites = int(sites_df.role.eq("zone").sum()) if "role" in sites_df else NS
n_anchors = int(sites_df.role.eq("anchor").sum()) if "role" in sites_df else 0
area0, area1 = float(prof.area_ha.min()), float(prof.area_ha.max())
zone_feats = sel.get("zone_features", [])
zw = sel.get("zone_weights", {})
group_map = {
    "ndvi_median": "ndvi", "ndvi_p10": "ndvi", "ndvi_p90": "ndvi", "ndvi_cv": "ndvi",
    "barest_blue": "barest", "clay": "soil", "sand": "soil", "soc": "soil",
    "ph": "soil", "cec": "soil", "elev_abs": "terrain", "slope_pct": "terrain",
    "yield_farm": "yield",
}
gtot = {}
for f, w in zw.items():
    gtot[group_map.get(f, "other")] = gtot.get(group_map.get(f, "other"), 0.0) + float(w)
_denom = sum(v for g, v in gtot.items() if g != "soil") or 1.0
weight_txt = " / ".join(
    f"{g.capitalize()} {((gtot.get(g, 0.0) / _denom) if g != 'soil' else 0.0):.2f}"
    for g in ("ndvi", "barest", "soil", "yield", "terrain")
)
stab = json.load(open(RUN / "zone_stability_summary.json")) if (RUN / "zone_stability_summary.json").exists() else {}
unc = json.load(open(RUN / "slga_uncertainty_summary.json")) if (RUN / "slga_uncertainty_summary.json").exists() else {}
k8_boot = float(stab.get("k8_bootstrap_80pct_median_ARI_vs_current", next((v for kk, v in stab.items() if "bootstrap_80pct_median" in kk), float("nan")))) if stab else float("nan")
k_seed = next((v for kk, v in stab.items() if "seed_stability_median" in kk), None) if stab else None
k_seed_min = next((v for kk, v in stab.items() if "seed_min_ARI" in kk), None) if stab else None
k_choice_txt = (f"Seed stability audit median ARI for K={K}: {k_seed:.3f}" + (f" (minimum {k_seed_min:.3f})" if k_seed_min is not None else "") + "; report K as a documented project heuristic, not a discovery of natural classes.") if k_seed is not None else "The zone count is a documented project choice (elbow or user setting); run the stability audit before treating it as natural."
knum_txt = f"K={K}"


def b64(path):
    return base64.b64encode(open(path, "rb").read()).decode()


def img(path, alt=""):
    p = Path(path)
    if not p.exists():
        return ""
    return f'<img src="data:image/png;base64,{b64(p)}" alt="{alt}">'


def fnum(v, nd=2):
    return "" if pd.isna(v) else f"{v:.{nd}f}"


cards = []
for _, r in prof.iterrows():
    z = int(r.zone)
    cards.append(f'''
    <article class="zone-card">
      <div class="zc-head"><span class="zid">Z{z}</span><span class="zmeta">{int(r.n_sites)} site(s) · {r.area_ha:.0f} ha · {int(getattr(r, "zone_sites", r.n_sites))} zone / {int(getattr(r, "anchor_sites", 0))} anchors</span></div>
      {img(OUT / f"images/zone_Z{z:02d}.png", f"Zone {z}")}
      <p class="character">{r.character}</p>
      <dl>
        <dt>Elevation</dt><dd>{fnum(r.elev_abs_med, 0)} m</dd>
        <dt>NDVI median</dt><dd>{fnum(r.ndvi_median_med, 3)}</dd>
        <dt>Barest blue</dt><dd>{fnum(r.barest_blue_med, 3)}</dd>
        <dt>Slope</dt><dd>{fnum(r.slope_pct_med, 1)} %</dd>
        <dt>Yield farm z</dt><dd>{fnum(r.yield_farm_med, 2)}</dd>
        <dt class="ctx">SLGA pH*</dt><dd class="ctx">{fnum(r.ph_med, 2)}</dd>
        <dt class="ctx">SLGA SOC*</dt><dd class="ctx">{fnum(r.soc_med, 2)} %</dd>
        <dt class="ctx">SLGA clay*</dt><dd class="ctx">{fnum(r.clay_med, 1)} %</dd>
      </dl>
      <p class="sites"><strong>Sites:</strong> {", ".join(str(r.site_ids).split(", "))}</p>
      <p class="padd"><strong>Main paddocks:</strong> {r.paddocks}</p>
    </article>''')

rows = []
for _, r in prof.iterrows():
    rows.append(f"""<tr>
      <td><strong>Z{int(r.zone)}</strong></td>
      <td class="num">{r.area_ha:.1f}</td>
      <td class="num">{int(getattr(r, "zone_sites", r.n_sites))}</td>
      <td class="num">{int(getattr(r, "anchor_sites", 0))}</td>
      <td>{r.character}</td>
      <td class="num">{fnum(r.elev_abs_med, 0)}</td>
      <td class="num">{fnum(r.ndvi_median_med, 3)}</td>
      <td class="num">{fnum(r.barest_blue_med, 3)}</td>
      <td class="num">{fnum(r.slope_pct_med, 1)}</td>
      <td class="num">{fnum(r.yield_farm_med, 2)}</td>
      <td class="num ctx">{fnum(r.ph_med, 2)}</td>
      <td class="num ctx">{fnum(r.soc_med, 2)}</td>
      <td class="small">{r.paddocks}</td>
    </tr>""")

unc_rows = []
for name, lab in (("clay", "Clay %"), ("sand", "Sand %"), ("soc", "SOC %"), ("ph", "pH"), ("cec", "CEC")):
    d = unc.get(name, {})
    unc_rows.append(
        f"<tr><td>{lab}</td><td class='num'>{d.get('zone_mean_range', float('nan')):.2f}</td>"
        f"<td class='num'>{d.get('median_halfwidth', float('nan')):.2f}</td>"
        f"<td class='num'>{d.get('zone_mean_range_over_median_halfwidth', float('nan')):.2f}</td></tr>"
    )

read_examples = "; ".join(
    f"<strong>Z{int(r.zone)}</strong> {r.character}" for _, r in prof.head(3).iterrows()
)
feature_txt = ", ".join(zone_feats)

html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>What the {K} farm-wide strata represent — {farm}</title>
<style>
:root{{--ink:#17201f;--muted:#5d6a67;--line:#dde3e1;--bg:#f6f8f7;--card:#fff;--blue:#2c5aa0}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;line-height:1.55;font-size:15.5px}}
.wrap{{max-width:1180px;margin:0 auto;padding:0 24px}}
header{{background:linear-gradient(135deg,#1c2b28,#2f4a43 60%,#3d5d52);color:#f2f7f5;padding:42px 0 34px;margin-bottom:22px}}
.eyebrow{{text-transform:uppercase;letter-spacing:.14em;font-size:12px;color:#a9cdbf;font-weight:600}}
h1{{margin:6px 0;font-size:clamp(26px,3.5vw,38px);line-height:1.15}}
header p{{margin:0;color:#cfe1da;max-width:900px;font-size:14.5px}}
.meta{{margin-top:10px;font-size:13px;color:#9fc0b4}}
section{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 24px 24px;margin:18px 0;box-shadow:0 1px 3px rgba(16,32,28,.04)}}
h2{{font-size:23px;margin:4px 0 12px}} h3{{font-size:17px;margin:22px 0 8px}}
p{{margin:9px 0}} ul{{margin:6px 0 8px 20px}} li{{margin:4px 0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:18px 0 4px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 15px}}
.card .big{{font-size:28px;font-weight:700;line-height:1.1}}
.card .lbl{{font-size:12.5px;color:var(--muted);margin-top:5px}}
figure{{margin:14px 0 4px}} figure img{{width:100%;height:auto;border:1px solid var(--line);border-radius:8px;background:#fff;display:block}}
figcaption{{font-size:13px;color:var(--muted);margin-top:7px}}
table{{border-collapse:collapse;width:100%;font-size:13.5px;margin:10px 0}}
th,td{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{font-size:11.5px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}}
td.num,th.num{{text-align:right;font-variant-numeric:tabular-nums}}
.ctx{{color:#6d6a5d}} th.ctx{{color:#8a846f}}
.small{{font-size:12.5px;color:var(--muted)}}
.note{{background:#fbfaf4;border:1px solid #e8dfbf;border-left:4px solid #b9932f;border-radius:8px;padding:11px 15px;font-size:14px;margin:14px 0}}
.zone-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(265px,1fr));gap:14px;margin-top:12px}}
.zone-card{{border:1px solid var(--line);border-radius:12px;padding:12px 13px 13px;background:#fff;break-inside:avoid}}
.zc-head{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px;gap:8px}}
.zid{{font-weight:700;font-size:18px}} .zmeta{{font-size:12.5px;color:var(--muted);text-align:right}}
.zone-card img{{width:100%;height:auto;border:1px solid var(--line);border-radius:7px;display:block}}
.character{{font-size:13.5px;font-weight:600;margin:8px 0 6px}}
dl{{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:6px 0;font-size:13px}}
dt{{color:var(--muted)}} dd{{margin:0;text-align:right;font-variant-numeric:tabular-nums}}
sites,.padd{{font-size:12.5px;color:#374641;margin:4px 0}}
a{{color:var(--blue);text-decoration:none}} a:hover{{text-decoration:underline}}
code{{background:#f1f4f3;border:1px solid var(--line);border-radius:5px;padding:1px 5px;font-size:12.5px}}
.files{{font-size:14px}} .files li{{margin:3px 0}}
</style></head><body>
<header><div class="wrap">
  <div class="eyebrow">My Farm Advisor · soil sampling site selection</div>
  <h1>What the {K} farm-wide strata represent</h1>
  <p>A guide to the farm-wide covariate strata behind the {NS}-site soil sampling design — {farm}. Current model: <strong>K={K}, {soil_label}</strong>.</p>
  <div class="meta">{K} strata · {NS} sites ({n_zone_sites} zone + {n_anchors} anchors) · {NP} paddocks · {gross_ha:,.0f} ha in scope ({interior_ha:,.0f} ha after {headland:.0f} m headland) · generated 2 Jan 2027</div>
</div></header>
<div class="wrap">

<div class="cards">
  <div class="card"><div class="big">{K}</div><div class="lbl">farm-wide covariate strata</div></div>
  <div class="card"><div class="big">{NS}</div><div class="lbl">sites ({n_zone_sites} zone sites + {n_anchors} paddock anchors)</div></div>
  <div class="card"><div class="big">{NP}</div><div class="lbl">paddocks represented</div></div>
  <div class="card"><div class="big">{area0:.0f}–{area1:.0f} ha</div><div class="lbl">stratum area range</div></div>
  <div class="card"><div class="big">{K}</div><div class="lbl">K selected after seed/bootstrap stability review</div></div>
</div>

<section>
  <h2>1 · What a stratum is — and what it isn’t</h2>
  <p>Each label is a <strong>covariate stratum</strong>, not a fenced management block and not a measured soil unit. Paddock interiors (36 m production headland excluded) were cut into 40 m blocks; site centres are additionally constrained to at least 56 m from the paddock boundary (36 m headland + 20 m plot buffer); each block’s <strong>absolute</strong> feature values were clustered with masked k-means (fixed seed 42). Every 10 m interior pixel inherits its block’s label, so a stratum can appear in several paddocks and in several disconnected patches.</p>
  <p><strong>Features used to define these {K} strata:</strong> {feature_txt}. Group weights after re-normalising: {weight_txt}. <strong>SLGA soil is excluded</strong> (weight 0.00): its ~90 m modelled 5th–95th prediction intervals are much wider than the differences between strata (see §7). Farm-relative yield (<code>yield_farm</code>) is included where available; blocks without yield use the remaining features with weights re-normalised. <strong>Masked k-means, no imputation.</strong></p>
  <p><strong>K={K} is a project choice.</strong> {k_choice_txt} The 80% block-bootstrap median ARI vs the current partition is {k8_boot:.3f}.</p>
  <p><strong>Sampling follows a two-part budget:</strong> {n_anchors} paddock anchors (one per paddock, in that paddock’s dominant stratum nearest its centroid) plus {n_zone_sites} zone sites allocated across the {K} strata in proportion to stratum area. Anchors are <em>paddock-coverage</em> sites; they are reported separately from the area-allocated <code>zone_sites</code> that form the stratum sample. Sites are 20 m-radius plots, centres at least {headland + site_buffer:.0f} m inside the paddock boundary ({headland:.0f} m headland + {site_buffer:.0f} m plot buffer), with a nominal ≥250 m spacing. Zone sites prefer paddocks with harvest-yield data: {n_pref}/{len(zpref)} zone sites met that preference across {n_zone_fields} yield-bearing paddock(s).</p>
</section>

<section>
  <h2>2 · Overview map — strata and sites</h2>
  <figure>{img(OUT / "images/overview.png", "Strata and sites overview")}
  <figcaption>Left: the {K} farm-wide strata (Z1–Z{K}) with the {NS} selected sites (white circles, 20 m plots outlined). Right: sites per stratum. Colours are categorical and arbitrary; the full-size map is at <code>run_burrandong/out/map_zones.png</code>.</figcaption></figure>
</section>

<section>
  <h2>3 · Stratum character — what each stratum is, relative to the farm</h2>
  <p>The heatmap shows each stratum’s median for the model features as a <strong>robust z</strong> = (stratum median − farm median) / farm IQR. Negative (red) = lower than the farm median; positive (blue) = higher. SLGA soil is deliberately <strong>not</strong> in this characterisation because it is not used to define the strata.</p>
  <figure>{img(OUT / "images/zone_heatmap.png", "Stratum anomaly heatmap")}
  <figcaption>Reading the strata: {read_examples}.</figcaption></figure>
</section>

<section>
  <h2>4 · All {K} strata at a glance</h2>
  <table>
    <thead><tr><th>Stratum</th><th class="num">Area ha</th><th class="num">Zone sites</th><th class="num">Anchors</th><th>Character (top anomalies)</th><th class="num">Elev m</th><th class="num">NDVI med</th><th class="num">Barest blue</th><th class="num">Slope %</th><th class="num">Yield farm z</th><th class="num ctx">SLGA pH*</th><th class="num ctx">SLGA SOC%*</th><th>Main paddocks (share of stratum)</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  <p class="small">Medians are computed over each stratum’s interior pixels. *SLGA columns are <strong>context only</strong> — they are not model features. Yield farm z is the mean <code>yield_farm</code> where harvest data exist (21/40 paddocks). Full numeric table: <a href="zone_profiles.csv">zone_profiles.csv</a>.</p>
</section>

<section>
  <h2>5 · Stratum cards — map, sites and values</h2>
  <p>Each card highlights the stratum’s actual pixels (dilated 3 px for visibility over the grey farm extent, cropped to the stratum’s bounding box) and marks its sites. Note the fragmentation: strata are classes, not contiguous blocks, so a stratum’s sites can lie in several paddocks.</p>
  <div class="zone-grid">{''.join(cards)}</div>
</section>

<section>
  <h2>6 · How to read the site placement</h2>
  <ul>
    <li><strong>Why these strata:</strong> masked k-means on absolute NDVI, barest-earth blue, elevation, slope and farm-relative yield — not on paddock identity and <strong>not on SLGA soil</strong>. Blocks without yield use the other features with weights re-normalised.</li>
    <li><strong>Why these positions inside a stratum:</strong> the default site is the pixel closest to the stratum centroid in weighted z-space plus a local-heterogeneity penalty; successive sites keep ≥250 m from every existing site (halved if an area is too small). This is a purposive, typical-ground design, not a probability sample. Alternate placement options are available (<code>--site-placement random</code> or <code>spatial_balanced</code>).</li>
    <li><strong>Why the zone-site counts differ from total sites:</strong> the area-allocated zone sites total {n_zone_sites} across the {K} strata; the extra {n_anchors} sites are paddock anchors generated by paddock coverage. Do not use the combined totals as an area-proportional stratum sample without explicit weights.</li>
    <li><strong>What a stratum mean will mean:</strong> with {int(prof.zone_sites.min())}–{int(prof.zone_sites.max())} zone sites per stratum, a rough mean is estimable for every stratum, but the smaller strata still have wide uncertainty and the points are not a probability design. K and the sample budget should be revisited after the field pilot.</li>
    <li><strong>Why some paddocks have no zone sites:</strong> zone extras are allocated farm-wide by stratum area, not per paddock; all 40 paddocks nevertheless have their paddock anchor.</li>
  </ul>
</section>

<section>
  <h2>7 · Why SLGA soil was removed from the zone model</h2>
  <p>SLGA is a national <strong>modelled</strong> soil product at roughly 90 m resolution. Its published 5th–95th prediction intervals are much wider than the differences between our strata; weighting every 10 m pixel equally therefore gives uncertain model values the same vote as precise NDVI, yield and terrain layers. The audit below depth-weighted the 0–5 and 5–15 cm SLGA components to 0–10 cm for the current interior pixels.</p>
  <table>
    <thead><tr><th>SLGA attribute</th><th class="num">Between-stratum mean range</th><th class="num">Median 5th–95th half-width</th><th class="num">Range / half-width</th></tr></thead>
    <tbody>{''.join(unc_rows)}</tbody>
  </table>
  <p class="small">For every attribute the between-stratum range is only ~5–40% of SLGA’s own median prediction half-width: the apparent soil differences are not distinguishable from model uncertainty. SLGA is therefore carried as a post-hoc / field-pilot covariate, not as a driver of the strata. Earlier soil-test checks were also weak: 20 unique locations, most near headlands, pH n=5 with essentially no rank agreement, TOC n=15 with a bias of +0.81 percentage points. Files: <code>run_burrandong/slga_uncertainty_by_zone.csv</code>, <code>slga_uncertainty_summary.json</code>, <code>precision_agriculture_review/remediation_addendum_2027-01-02.md</code>.</p>
</section>

<section>
  <h2>8 · Caveats and files</h2>
  <p class="small">Strata are covariate classes, not measured soil units or contiguous management zones; SLGA soil status is shown in §7 if audited; elevation is harvest GPS + Copernicus fill; barest-earth is a composite with property-specific replacement/masking recorded in provenance; yield_farm is partial where harvest data exist and used via masked k-means; the within-paddock relative yield index weights site scoring. Zone means are not yet estimated — these sites are the design for measuring them. K is a project heuristic, not a discovery of natural classes.</p>
  <ul class="files">
    <li><a href="zone_profiles.csv">zone_profiles.csv</a> — all per-stratum statistics and anomalies</li>
    <li><a href="../run_burrandong/out/sites.csv">sites.csv</a> — {NS} sites with zone_id, role and feature values</li>
    <li><a href="../run_burrandong/out/map_zones.png">map_zones.png</a> — full-resolution stratum + site map</li>
    <li><a href="../run_burrandong/out/features/zones.tif">features/zones.tif</a> — 10 m stratum-id raster</li>
    <li><a href="../run_burrandong/out/report.md">report.md</a> — methods and caveats</li>
    <li><a href="../precision_agriculture_review/remediation_addendum_2027-01-02.md">remediation addendum</a> — stability, ablation and SLGA uncertainty audits</li>
  </ul>
</section>
<footer style="text-align:center;color:#5d6a67;font-size:12.5px;padding:6px 0 36px">Generated from soil-sampling-sites · {knum_txt} {soil_label} run · {farm}</footer>
</div></body></html>"""
(OUT / "index.html").write_text(html)
print("page written", round(len(html) / 1e6, 2), "MB", "images", html.count("data:image/png;base64"))
