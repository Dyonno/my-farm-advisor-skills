"""Plotly figure builders for the grower-level Row Crop Intelligence dashboard."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

import soil_metrics

FONT_FAMILY = "Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
INK = "#1f2a24"
MUTED = "#5d6b61"
GRID = "rgba(31, 42, 36, 0.08)"
WHITE = "#ffffff"
TARGET_GREEN = "#1f6f4a"
TARGET_AMBER = "#c47c2b"
CROP_COLORS = {
    "Corn": "#d99a2b",
    "Soybeans": "#4f8a5b",
    "Unknown": "#94a3b8",
    "Other": "#94a3b8",
}
FIELD_PALETTE = [
    "#2f6b3a",
    "#d99a2b",
    "#3f7fb0",
    "#a24f3f",
    "#7b5ea7",
    "#4c9a8a",
    "#b16a9c",
    "#8c7a3b",
    "#4b5563",
    "#c05a78",
]

PLOT_CONFIG = {
    "responsive": True,
    "displaylogo": False,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
    "toImageButtonOptions": {"format": "png", "scale": 2},
}


def base_layout(
    *,
    height: int = 420,
    margin: dict[str, int] | None = None,
    showlegend: bool = False,
) -> dict[str, Any]:
    return dict(
        height=height,
        margin=margin or dict(l=52, r=24, t=36, b=44),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT_FAMILY, color=INK, size=12),
        hoverlabel=dict(
            bgcolor=WHITE,
            bordercolor="#d6dfd8",
            font=dict(family=FONT_FAMILY, color=INK, size=12),
        ),
        showlegend=showlegend,
    )


def apply_axes(
    fig: go.Figure,
    *,
    x_title: str | None = None,
    y_title: str | None = None,
    x_grid: bool = False,
    y_grid: bool = True,
    x_tickformat: str | None = None,
    y_tickformat: str | None = None,
) -> go.Figure:
    fig.update_xaxes(
        title=dict(text=x_title, font=dict(size=12, color=MUTED)) if x_title else None,
        showgrid=x_grid,
        gridcolor=GRID,
        zeroline=False,
        tickfont=dict(size=11, color=MUTED),
        linecolor="rgba(31,42,36,0.15)",
        automargin=True,
        tickformat=x_tickformat,
    )
    fig.update_yaxes(
        title=dict(text=y_title, font=dict(size=12, color=MUTED)) if y_title else None,
        showgrid=y_grid,
        gridcolor=GRID,
        zeroline=False,
        tickfont=dict(size=11, color=MUTED),
        linecolor="rgba(31,42,36,0.15)",
        automargin=True,
        tickformat=y_tickformat,
    )
    return fig


def _crop_color(crop: Any) -> str:
    return CROP_COLORS.get(str(crop), CROP_COLORS["Other"])


def ndvi_curves_figure(
    scenes: pd.DataFrame,
    fields: pd.DataFrame,
    year: int,
) -> go.Figure:
    """2023 NDVI scene curves by field with a field-focus dropdown."""
    field_order = fields["field_slug"].astype(str).tolist()
    color_map = {
        slug: FIELD_PALETTE[index % len(FIELD_PALETTE)]
        for index, slug in enumerate(field_order)
    }
    target = scenes.loc[(scenes["year"] == year) & (scenes["usable"])].copy()
    crop_map = fields.set_index("field_slug")["crop_name"].to_dict()

    traces: list[go.Scatter] = []
    field_slugs_with_data: list[str] = []
    for slug in field_order:
        group = target.loc[target["field_slug"] == slug].sort_values("date")
        if group.empty:
            continue
        field_slugs_with_data.append(slug)
        traces.append(
            go.Scatter(
                x=group["date"],
                y=group["mean_ndvi"],
                mode="lines+markers",
                name=slug,
                line=dict(width=2, color=color_map[slug]),
                marker=dict(
                    size=6.5,
                    color=color_map[slug],
                    line=dict(width=1.2, color="#ffffff"),
                ),
                customdata=np.column_stack(
                    [
                        group["field_slug"].astype(str),
                        [str(crop_map.get(slug, ""))] * len(group),
                        group["cloud_cover"].astype(float),
                        group["valid_pct"].astype(float),
                    ]
                ),
                hovertemplate=(
                    "<b>%{customdata[0]}</b> · %{customdata[1]}<br>"
                    "%{x|%b %d, %Y} · NDVI %{y:.3f}<br>"
                    "Cloud cover %{customdata[2]:.1f}% · valid pixels %{customdata[3]:.1f}%"
                    "<extra></extra>"
                ),
            )
        )

    farm_curve = (
        target.groupby("date")
        .agg(farm_mean_ndvi=("mean_ndvi", "mean"), fields=("field_slug", "nunique"))
        .reset_index()
        .sort_values("date")
    )
    if not farm_curve.empty:
        traces.append(
            go.Scatter(
                x=farm_curve["date"],
                y=farm_curve["farm_mean_ndvi"],
                mode="lines+markers",
                name="Farm average",
                line=dict(width=2.6, color="#111827", dash="dash"),
                marker=dict(size=5, color="#111827", symbol="diamond"),
                hovertemplate=(
                    "Farm average · %{x|%b %d, %Y}<br>"
                    "NDVI %{y:.3f} · %{customdata} fields reporting<extra></extra>"
                ),
                customdata=farm_curve["fields"].tolist(),
            )
        )

    n_field_traces = len(field_slugs_with_data)
    buttons = [
        dict(
            label="All fields",
            method="update",
            args=[{"visible": [True] * len(traces)}],
        )
    ]
    for index, slug in enumerate(field_slugs_with_data):
        visibility = [False] * n_field_traces + [True]
        visibility[index] = True
        buttons.append(
            dict(
                label=f"Focus: {slug}",
                method="update",
                args=[{"visible": visibility}],
            )
        )

    fig = go.Figure(data=traces)
    max_y = float(target["mean_ndvi"].max()) if not target.empty else 0.8
    fig.update_layout(
        **base_layout(height=440, margin=dict(l=56, r=22, t=74, b=46), showlegend=True),
        legend=dict(
            orientation="v",
            x=1.01,
            y=1.0,
            xanchor="left",
            yanchor="top",
            font=dict(size=10, color=MUTED),
            bgcolor="rgba(255,255,255,0.0)",
            title=dict(text="Field", font=dict(size=10, color=MUTED)),
        ),
        updatemenus=[
            dict(
                type="dropdown",
                direction="down",
                x=1.0,
                y=1.16,
                xanchor="right",
                yanchor="top",
                showactive=True,
                active=0,
                bgcolor=WHITE,
                bordercolor="#d6dfd8",
                font=dict(size=11, color=INK),
                buttons=buttons,
            )
        ],
        hovermode="closest",
    )
    apply_axes(
        fig,
        x_title=None,
        y_title="NDVI (scene field mean)",
        x_grid=False,
        y_grid=True,
        x_tickformat="%b %d",
    )
    fig.update_yaxes(range=[0, max(0.82, max_y * 1.12)])
    return fig


def field_ranking_figure(fields: pd.DataFrame) -> go.Figure:
    """Horizontal 2023 peak NDVI ranking colored by dominant crop."""
    frame = fields.dropna(subset=["peak_ndvi"]).sort_values("peak_ndvi", ascending=True)
    traces: list[go.Bar] = []
    crops = list(dict.fromkeys(frame["crop_name"].fillna("Unknown").astype(str).tolist()))
    for crop in crops:
        group = frame.loc[frame["crop_name"].fillna("Unknown").astype(str) == crop]
        traces.append(
            go.Bar(
                x=group["peak_ndvi"],
                y=group["field_slug"],
                orientation="h",
                name=str(crop),
                marker=dict(color=_crop_color(crop), cornerradius=3),
                text=[f"{value:.2f}" for value in group["peak_ndvi"]],
                textposition="outside",
                cliponaxis=False,
                textfont=dict(size=10, color=INK),
                customdata=np.column_stack(
                    [
                        group["field_slug"].astype(str),
                        group["crop_name"].astype(str),
                        group["area_acres"].astype(float),
                        group["season_mean_ndvi"].astype(float),
                    ]
                ),
                hovertemplate=(
                    "<b>%{customdata[0]}</b> · %{customdata[1]}<br>"
                    "Peak NDVI %{x:.3f}<br>"
                    "%{customdata[2]:.0f} acres · season mean NDVI %{customdata[3]:.3f}"
                    "<extra></extra>"
                ),
            )
        )
    fig = go.Figure(data=traces)
    max_value = float(frame["peak_ndvi"].max()) if not frame.empty else 1.0
    fig.update_layout(
        **base_layout(height=440, margin=dict(l=62, r=36, t=38, b=44), showlegend=True),
        barmode="overlay",
        legend=dict(
            orientation="h",
            x=0.0,
            y=1.08,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=10, color=MUTED),
            title=None,
        ),
    )
    apply_axes(
        fig,
        x_title="Peak NDVI (2023 usable scenes)",
        y_title=None,
        x_grid=True,
        y_grid=False,
    )
    fig.update_xaxes(range=[0, max_value * 1.18])
    return fig


def ndvi_soil_scatter_figure(fields: pd.DataFrame) -> go.Figure:
    """NDVI vs Soil Health Score with bubble size scaled by acres."""
    frame = fields.dropna(subset=["peak_ndvi", "soil_health_score"]).copy()
    traces: list[go.Scatter] = []
    if not frame.empty:
        max_acres = max(float(frame["area_acres"].max()), 1.0)
        frame["bubble_size"] = 12.0 + 22.0 * (frame["area_acres"].fillna(max_acres / 2) / max_acres)
        for index, crop in enumerate(
            list(dict.fromkeys(frame["crop_name"].fillna("Unknown").astype(str).tolist()))
        ):
            group = frame.loc[frame["crop_name"].fillna("Unknown").astype(str) == crop]
            if index == 0:
                group = group
            traces.append(
                go.Scatter(
                    x=group["soil_health_score"],
                    y=group["peak_ndvi"],
                    mode="markers+text",
                    name=str(crop),
                    text=group["field_slug"].astype(str),
                    textposition="top center",
                    textfont=dict(size=10, color=INK),
                    cliponaxis=False,
                    marker=dict(
                        size=group["bubble_size"],
                        color=_crop_color(crop),
                        opacity=0.82,
                        line=dict(width=1.5, color="#ffffff"),
                    ),
                    customdata=np.column_stack(
                        [
                            group["field_slug"].astype(str),
                            group["crop_name"].astype(str),
                            group["area_acres"].astype(float),
                            group["soil_health_score"].astype(float),
                            group["peak_ndvi"].astype(float),
                        ]
                    ),
                    hovertemplate=(
                        "<b>%{customdata[0]}</b> · %{customdata[1]}<br>"
                        "%{customdata[2]:.0f} acres<br>"
                        "Soil Health Score %{customdata[3]:.1f} / 100<br>"
                        "Peak NDVI %{customdata[4]:.3f}<extra></extra>"
                    ),
                )
            )
    average_trace = go.Scatter(
        x=[float(frame["soil_health_score"].mean()) if not frame.empty else np.nan],
        y=[float(frame["peak_ndvi"].mean()) if not frame.empty else np.nan],
        mode="markers",
        name="Farm average",
        marker=dict(symbol="x", size=11, color="#111827", line=dict(width=1.5)),
        hoverinfo="skip",
        showlegend=False,
    )
    traces.append(average_trace)
    fig = go.Figure(data=traces)
    correlation_text = ""
    if len(frame) >= 3:
        corr = frame["soil_health_score"].corr(frame["peak_ndvi"])
        if pd.notna(corr):
            correlation_text = f"Pearson r = {corr:+.2f} (n = {len(frame)})"
    fig.update_layout(
        **base_layout(height=420, margin=dict(l=56, r=26, t=44, b=48), showlegend=True),
        legend=dict(
            orientation="h",
            x=0.0,
            y=1.10,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=10, color=MUTED),
            title=None,
        ),
    )
    apply_axes(
        fig,
        x_title="Soil Health Score (0–100)",
        y_title="Peak NDVI (2023)",
        x_grid=True,
        y_grid=True,
    )
    if correlation_text:
        fig.add_annotation(
            text=correlation_text,
            x=1.0,
            y=1.14,
            xref="paper",
            yref="paper",
            showarrow=False,
            xanchor="right",
            font=dict(size=10, color=MUTED),
        )
    return fig


def crop_history_figure(
    cdl: pd.DataFrame,
    field_order: list[str],
    end_year: int,
) -> go.Figure:
    """Dominant CDL crop heatmap across fields and available years."""
    if cdl.empty:
        return go.Figure(layout=base_layout(height=420))
    years = sorted(
        int(year)
        for year in pd.to_numeric(cdl["year"], errors="coerce").dropna().unique()
        if int(year) <= int(end_year)
    )
    if not years:
        years = [int(end_year)]
    frame = cdl.loc[cdl["year"].isin(years)].copy()
    frame["pixel_count"] = pd.to_numeric(frame["pixel_count"], errors="coerce").fillna(0.0)
    fields_with_data = [slug for slug in field_order if slug in set(frame["field_slug"].astype(str))]
    if not fields_with_data:
        return go.Figure(layout=base_layout(height=420))

    z: list[list[float]] = []
    text: list[list[str]] = []
    hover: list[list[str]] = []
    crops_seen: set[str] = set()
    for slug in fields_with_data:
        z_row: list[float] = []
        text_row: list[str] = []
        hover_row: list[str] = []
        for year in years:
            group = frame.loc[
                (frame["field_slug"].astype(str) == slug) & (frame["year"] == int(year))
            ].sort_values("pixel_count", ascending=False)
            if group.empty:
                z_row.append(0.5)
                text_row.append("n/a")
                hover_row.append("No CDL row")
                continue
            dominant = group.iloc[0]
            total = float(group["pixel_count"].sum())
            purity = 100.0 * float(dominant["pixel_count"]) / total if total else 0.0
            crop = str(dominant["crop_name"])
            crops_seen.add(crop)
            if crop == "Corn":
                value = 1.0
                short = "Corn"
            elif crop == "Soybeans":
                value = 0.0
                short = "Soy"
            else:
                value = 0.5
                short = crop[:8]
            z_row.append(value)
            text_row.append(f"{short}<br>{purity:.0f}%")
            hover_row.append(f"{crop} — {purity:.1f}% dominant CDL crop")
        z.append(z_row)
        text.append(text_row)
        hover.append(hover_row)

    if crops_seen <= {"Corn", "Soybeans"}:
        colorscale = [
            [0.0, "#4f8a5b"],
            [0.49, "#4f8a5b"],
            [0.51, "#d99a2b"],
            [1.0, "#d99a2b"],
        ]
        tickvals = [0, 1]
        ticktext = ["Soybeans", "Corn"]
    else:
        colorscale = [
            [0.0, "#4f8a5b"],
            [0.24, "#4f8a5b"],
            [0.26, "#cbd5e1"],
            [0.49, "#cbd5e1"],
            [0.51, "#d99a2b"],
            [1.0, "#d99a2b"],
        ]
        tickvals = [0, 0.5, 1]
        ticktext = ["Soybeans", "Other", "Corn"]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=[str(year) for year in years],
            y=fields_with_data,
            text=text,
            texttemplate="%{text}",
            textfont=dict(size=10, color="#ffffff"),
            customdata=hover,
            hovertemplate="<b>%{y}</b> · %{x}<br>%{customdata}<extra></extra>",
            colorscale=colorscale,
            zmin=0.0,
            zmax=1.0,
            xgap=4,
            ygap=4,
            showscale=True,
            colorbar=dict(
                title=dict(text="Dominant crop", font=dict(size=11, color=MUTED)),
                thickness=12,
                len=0.72,
                tickvals=tickvals,
                ticktext=ticktext,
                tickfont=dict(size=10, color=MUTED),
                outlinewidth=0,
            ),
            hoverongaps=False,
        )
    )
    fig.update_layout(
        **base_layout(height=410, margin=dict(l=64, r=24, t=30, b=44)),
    )
    apply_axes(
        fig,
        x_title="CDL crop year",
        y_title=None,
        x_grid=False,
        y_grid=False,
    )
    fig.update_yaxes(autorange="reversed", type="category")
    fig.update_xaxes(type="category")
    return fig


def weather_trends_figure(
    weather_yearly: pd.DataFrame,
    baseline: dict[str, Any],
    year: int,
) -> go.Figure:
    """Seasonal precipitation bars and GDD line across baseline years."""
    frame = weather_yearly.sort_values("year") if not weather_yearly.empty else weather_yearly
    if frame.empty:
        return go.Figure(layout=base_layout(height=420))
    years = frame["year"].astype(int).astype(str).tolist()
    bar_colors = [
        TARGET_GREEN if int(item) == int(year) else "#b9d0c3" for item in frame["year"]
    ]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=years,
            y=frame["precip_mm"],
            name="Season precip (mm)",
            marker=dict(color=bar_colors, cornerradius=4),
            text=[f"{value:,.0f}" for value in frame["precip_mm"]],
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=10, color=INK),
            customdata=np.column_stack(
                [
                    frame["precip_anomaly_mm"].astype(float),
                    frame["precip_anomaly_pct"].astype(float),
                    frame["fields_reporting"].astype(int),
                ]
            ),
            hovertemplate=(
                "<b>%{x}</b> season precipitation<br>"
                "%{y:,.0f} mm (%{customdata[0]:+.0f} mm / %{customdata[1]:+.1f}% vs baseline)<br>"
                "%{customdata[2]} fields reporting<extra></extra>"
            ),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=years,
            y=frame["gdd"],
            name="Season GDD",
            mode="lines+markers+text",
            yaxis="y2",
            line=dict(color=TARGET_AMBER, width=3),
            marker=dict(
                size=9,
                color=[TARGET_AMBER if int(item) == int(year) else "#ffffff" for item in frame["year"]],
                line=dict(width=2, color=TARGET_AMBER),
            ),
            text=[f"{value:,.0f}" for value in frame["gdd"]],
            textposition="top center",
            textfont=dict(size=10, color=TARGET_AMBER),
            cliponaxis=False,
            customdata=np.column_stack(
                [
                    frame["gdd_anomaly"].astype(float),
                    frame["gdd_anomaly_pct"].astype(float),
                    frame["heat_days"].astype(float),
                    frame["extreme_heat_days"].astype(float),
                ]
            ),
            hovertemplate=(
                "<b>%{x}</b> growing degree days<br>"
                "%{y:,.0f} GDD (%{customdata[0]:+.0f} / %{customdata[1]:+.1f}% vs baseline)<br>"
                "Heat days ≥30 °C: %{customdata[2]:.1f}; extreme ≥35 °C: %{customdata[3]:.1f}"
                "<extra></extra>"
            ),
        )
    )
    max_precip = float(frame["precip_mm"].max())
    max_gdd = float(frame["gdd"].max())
    base_precip = baseline.get("precip_mm_mean")
    base_gdd = baseline.get("gdd_mean")
    if isinstance(base_precip, (int, float)) and np.isfinite(base_precip):
        fig.add_shape(
            type="line",
            xref="paper",
            x0=0.0,
            x1=1.0,
            yref="y",
            y0=base_precip,
            y1=base_precip,
            line=dict(color=TARGET_GREEN, width=1.4, dash="dot"),
        )
        fig.add_annotation(
            x=0.0,
            y=base_precip,
            xref="paper",
            yref="y",
            text=f"Baseline precip {base_precip:,.0f} mm",
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=9.5, color=TARGET_GREEN),
        )
    if isinstance(base_gdd, (int, float)) and np.isfinite(base_gdd):
        fig.add_shape(
            type="line",
            xref="paper",
            x0=0.0,
            x1=1.0,
            yref="y2",
            y0=base_gdd,
            y1=base_gdd,
            line=dict(color=TARGET_AMBER, width=1.4, dash="dot"),
        )
        fig.add_annotation(
            x=1.0,
            y=base_gdd,
            xref="paper",
            yref="y2",
            text=f"Baseline GDD {base_gdd:,.0f}",
            showarrow=False,
            xanchor="right",
            yanchor="bottom",
            font=dict(size=9.5, color=TARGET_AMBER),
        )
    fig.update_layout(
        **base_layout(height=420, margin=dict(l=60, r=58, t=66, b=46), showlegend=True),
        legend=dict(
            orientation="h",
            x=0.0,
            y=1.12,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=10, color=MUTED),
            title=None,
        ),
        yaxis=dict(
            title=dict(text="Season precipitation (mm)", font=dict(size=12, color=MUTED)),
            range=[0, max_precip * 1.30 if max_precip else 1],
            gridcolor=GRID,
            zeroline=False,
            tickfont=dict(size=11, color=MUTED),
            automargin=True,
        ),
        yaxis2=dict(
            title=dict(text="Growing degree days (GDD)", font=dict(size=12, color=MUTED)),
            overlaying="y",
            side="right",
            range=[0, max_gdd * 1.30 if max_gdd else 1],
            showgrid=False,
            zeroline=False,
            tickfont=dict(size=11, color=MUTED),
            automargin=True,
        ),
        xaxis=dict(type="category", tickfont=dict(size=11, color=MUTED), automargin=True),
    )
    return fig


def precip_cumulative_figure(
    cumulative: pd.DataFrame,
    year: int,
) -> go.Figure:
    """Cumulative season precipitation for the target year vs baseline band."""
    if cumulative.empty:
        return go.Figure(layout=base_layout(height=420))
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=cumulative["date"],
            y=cumulative["baseline_min_cumulative_mm"],
            mode="lines",
            line=dict(width=0, color="rgba(196,124,43,0)"),
            name="2021–2025 min",
            hoverinfo="skip",
            showlegend=False,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=cumulative["date"],
            y=cumulative["baseline_max_cumulative_mm"],
            mode="lines",
            line=dict(width=0, color="rgba(196,124,43,0)"),
            fill="tonexty",
            fillcolor="rgba(196,124,43,0.14)",
            name="Baseline range (2021–2025)",
            hovertemplate=(
                "Baseline range · %{x|%b %d}<br>"
                "Upper bound %{y:,.0f} mm<extra></extra>"
            ),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=cumulative["date"],
            y=cumulative["baseline_mean_cumulative_mm"],
            mode="lines",
            line=dict(color=TARGET_AMBER, width=2.1, dash="dash"),
            name="Baseline mean (2021–2025)",
            hovertemplate=(
                "Baseline mean · %{x|%b %d}<br>%{y:,.0f} mm<extra></extra>"
            ),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=cumulative["date"],
            y=cumulative["target_cumulative_mm"],
            mode="lines",
            line=dict(color=TARGET_GREEN, width=3.4),
            name=f"{year} cumulative precip",
            hovertemplate=(
                f"<b>{year}</b> · %{{x|%b %d}}<br>"
                "Cumulative %{y:,.0f} mm<extra></extra>"
            ),
        )
    )
    max_value = float(
        max(
            cumulative["baseline_max_cumulative_mm"].max(),
            cumulative["target_cumulative_mm"].max(),
        )
    )
    fig.update_layout(
        **base_layout(height=420, margin=dict(l=60, r=24, t=66, b=46), showlegend=True),
        legend=dict(
            orientation="h",
            x=0.0,
            y=1.12,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=10, color=MUTED),
            title=None,
        ),
        hovermode="x unified",
    )
    apply_axes(
        fig,
        x_title=None,
        y_title="Cumulative precipitation (mm)",
        x_grid=False,
        y_grid=True,
        x_tickformat="%b",
    )
    fig.update_yaxes(range=[0, max_value * 1.14 if max_value else 1])
    return fig


def soil_health_figure(fields: pd.DataFrame) -> go.Figure:
    """Stacked weighted-component bar chart of the Soil Health Score."""
    frame = fields.dropna(subset=["soil_health_score"]).sort_values(
        "soil_health_score", ascending=True
    )
    fig = go.Figure()
    if frame.empty:
        return go.Figure(layout=base_layout(height=430))
    for spec in soil_metrics.COMPONENT_SPECS:
        points_column = f"{spec['key']}_points"
        score_column = spec["score_column"]
        if points_column not in frame.columns:
            continue
        fig.add_trace(
            go.Bar(
                x=frame[points_column],
                y=frame["field_slug"],
                orientation="h",
                name=f"{spec['label']} ({spec['weight'] * 100:.0f}%)",
                marker=dict(color=spec["color"], line=dict(width=0)),
                customdata=np.column_stack(
                    [
                        frame[score_column].astype(float),
                        frame[spec["raw_column"]].astype(str),
                    ]
                ),
                hovertemplate=(
                    "<b>%{y}</b> · %{fullData.name}<br>"
                    "Component score %{customdata[0]:.1f} / 100<br>"
                    "Raw input: %{customdata[1]}<br>"
                    "Weighted points %{x:.1f}<extra></extra>"
                ),
            )
        )
    for _, row in frame.iterrows():
        total = float(row["soil_health_score"])
        fig.add_annotation(
            x=total + 1.2,
            y=row["field_slug"],
            text=f"{total:.1f}",
            showarrow=False,
            xanchor="left",
            font=dict(size=11, color=INK, family=FONT_FAMILY),
        )
    fig.update_layout(
        **base_layout(height=450, margin=dict(l=62, r=42, t=30, b=86), showlegend=True),
        barmode="stack",
        legend=dict(
            orientation="h",
            x=0.0,
            y=-0.20,
            xanchor="left",
            yanchor="top",
            font=dict(size=9.5, color=MUTED),
            traceorder="normal",
        ),
    )
    apply_axes(
        fig,
        x_title="Weighted contribution to Soil Health Score (0–100)",
        y_title=None,
        x_grid=True,
        y_grid=False,
    )
    fig.update_xaxes(range=[0, 108])
    fig.update_yaxes(categoryorder="array", categoryarray=frame["field_slug"].tolist())
    return fig


def figure_to_div(fig: go.Figure, div_id: str) -> str:
    """Serialize a figure to an embeddable div without re-including plotly.js."""
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=div_id,
        config=PLOT_CONFIG,
        default_width="100%",
        default_height="100%",
    )
