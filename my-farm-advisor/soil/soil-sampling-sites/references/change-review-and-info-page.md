# Comparing selection runs and reporting the change

Use when a rerun adds/removes a feature (e.g. yield), changes a selection rule, or the user asks
"how did X change the proposed sites" / "provide an info page with images".

## Before the rerun

1. Copy the current outputs to a sibling directory (`out_no_yield/`, `out_prev/`) before the new
   run overwrites `--out`: `sites.*`, `paddock_summary.csv`, `k_selection_by_paddock.csv`,
   `report.md`, `map_sites.png`, `provenance.json`, `features.npz`. Do not copy `cache/`.
2. `--reuse-features` only reuses the existing feature stack; adding a feature group requires a
   non-reuse run so `features.npz` picks it up. A rule/weight change can reuse features.

## Metrics to compute

`python scripts/compare_runs.py --old out_prev --new out` writes `compare_sites_by_paddock.csv`:

- per paddock: old/new `n_sites`, delta, each previous site's distance to its nearest new site in
  the same paddock (median, max), same the other way, and whether the feature group applied
  (read from `provenance.selection.paddock_design[*].*_used`).
- split displacement by feature-present vs feature-absent paddocks. The feature-absent paddocks are
  the **control**: their movement is not caused by the new feature.
- yield-style coverage stat: per feature paddock, do the new sites bracket both sides of 0 on
  the relative feature (below and above the paddock median)? Compare with the previous run.
  (On the WA archive: 19/21 with yield, 12/21 before.)
- counts and area share: sites in feature paddocks, feature-paddock ha / in-scope ha.

## Confound rule

If the same run also changed standardisation (e.g. fixing a NaN-poisoned median that reactivated
BSI) or the dispersion target, state it prominently with before/after target values. Never
attribute movement in feature-absent paddocks to the new feature — report it as the control.

## Info page (user-preferred deliverable: self-contained HTML with images)

Ship a **single self-contained `index.html`**: inline CSS and every figure embedded as a
`data:image/png;base64,...` URI. Relative `images/*.png` paths do **not** render when the user
opens the file standalone or through the workspace viewer (the delivered-page failure mode).
Keep `images/*.png` on disk for iteration and an optional `index_linked.html` served copy, but
the default `index.html` must have zero `src="images/..."` references.

Embedding recipe (after regenerating figures, rewrite the page in place):

```python
import base64, re
html = open("index.html").read()
def repl(m):
    path = m.group(1)
    return f'src="data:image/png;base64,{base64.b64encode(open(path, "rb").read()).decode()}"'
open("index.html", "w").write(re.sub(r'src="(images/[^"]+\.png)"', repl, html))
```

Other files in the folder: `README.md`, `compare_sites_by_paddock.csv`, generator
`make_figures.py`; relative links to the run outputs (CSV/GeoTIFF) still only resolve with the
full tree — say so if the page is meant to be standalone.

Header + six headline cards: total sites; feature coverage (n/N paddocks, % area); paddocks
whose count changed; median move feature vs control; bracket/span stat; largest move.

Figures:

1. **Farm overview, 3 panels** — previous sites; new sites; arrows in feature paddocks from each
   previous site to its nearest new site, coloured by ≤100 / 100–300 / >300 m, with a feature
   colourbar, 2 km scale bar, counts box and local legend. The previous-sites panel keeps the
   feature raster only as faded context and says so in its title.
2. **Example paddocks 2×2** — the largest movers and the count-change paddocks, feature raster as
   background, hollow previous sites, filled new sites, white-halo arrows, new site IDs. Subtitle:
   a new stratum site with no previous counterpart has no arrow.
3. **Count changes** — grouped horizontal bars for paddocks whose `n_sites` changed.
4. **Movement distribution** — box + strip of previous-site displacement, feature vs control,
   medians annotated.

Tables: changed paddocks, top movers, link to the full comparison CSV. Sections: how the feature
was built, per-paddock weights, caveats (including that relative-yield index is not t/ha).

QA: the default `index.html` has no relative `src="images/..."` left and each data URI decodes
to a valid PNG (check magic bytes + dimensions); the optional linked copy's `src`/`href` resolve
on disk; titles and colorbars do not collide; markers stay readable over the raster (white edge
+ white-halo arrows); regenerate figures, then re-embed, after wording edits.

## Matplotlib pitfalls

- Do not reuse an `imshow` mappable from another figure for a colourbar — construct
  `ScalarMappable(cmap=..., norm=...)` for shared bars, or the bar lands on the wrong figure.
- `constrained_layout=True` conflicts with `fig.colorbar(..., ax=<all axes>)`; use
  `constrained_layout=False` and `subplots_adjust` for the multi-panel shared-bar layout.
- A literal `\\n` inside a plotted string renders as backslash-n and garbles glyphs — use a real
  newline or separate `ax.text` calls.
- `yield` is a Python keyword: read the column as `sites["yield"]`, never `sites.yield`.
- Keep `make_figures.py` beside the page so the figures can be regenerated after text edits.
