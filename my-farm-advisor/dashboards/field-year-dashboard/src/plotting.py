"""Render the aligned four-panel field-year dashboard."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.gridspec import GridSpec

from season import SeasonWindow

COLORS = {
    "ndvi": "#2e7d32",
    "ndvi_display": "#9e9e9e",
    "precip": "#1e88e5",
    "precip_7d": "#ef6c00",
    "temp_mean": "#6a1b9a",
    "temp_max": "#c62828",
    "temp_min": "#1565c0",
    "temp_band": "#ffcc80",
    "gdd": "#8d6e63",
    "season": "#e8f5e9",
    "outside": "#f7f7f7",
    "heat": "#ffcdd2",
    "frost": "#bbdefb",
    "grid": "#e0e0e0",
    "text": "#212121",
    "muted": "#616161",
    "heavy": "#c62828",
}

PANEL_NUMBERS = {
    "NDVI": "01",
    "Precipitation": "02",
    "Temperature": "03",
    "GDD": "04",
}

PANEL_COLORS = {
    "NDVI": COLORS["ndvi"],
    "Precipitation": COLORS["precip"],
    "Temperature": COLORS["temp_max"],
    "GDD": COLORS["gdd"],
}

STATUS_COLORS = {"PASS": "#2e7d32", "WARN": "#ef6c00", "FAIL": "#c62828"}


def _panel_color(panel: str) -> str:
    return PANEL_COLORS.get(panel, COLORS["muted"])


def _panel_number(panel: str) -> str:
    return PANEL_NUMBERS.get(panel, "—")


def _shade_season(ax, axis_start: pd.Timestamp, axis_end: pd.Timestamp, season: SeasonWindow) -> None:
    ax.axvspan(axis_start, season.start, color=COLORS["outside"], zorder=0)
    ax.axvspan(season.end, axis_end, color=COLORS["outside"], zorder=0)
    ax.axvspan(season.start, season.end, color=COLORS["season"], zorder=0)
    ax.axvline(season.start, color="#a5d6a7", lw=0.8, ls="--", zorder=1)
    ax.axvline(season.end, color="#a5d6a7", lw=0.8, ls="--", zorder=1)


def _style_panel(ax, title: str, ylabel: str, axis_start: pd.Timestamp, axis_end: pd.Timestamp) -> None:
    ax.set_title(title, fontsize=12, fontweight="bold", loc="left", pad=6)
    ax.set_ylabel(ylabel, fontsize=9.5)
    ax.set_xlim(axis_start, axis_end)
    ax.grid(axis="x", color=COLORS["grid"], lw=0.55, alpha=0.85)
    ax.grid(axis="y", color=COLORS["grid"], lw=0.55, alpha=0.45)
    ax.tick_params(axis="both", labelsize=8.5, colors=COLORS["muted"])
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonthday=1))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.tick_params(axis="x", labelbottom=True)


def _number_marker(ax, x: pd.Timestamp, y: float, number: int, color: str, size: int = 150) -> None:
    ax.scatter(
        [x],
        [y],
        s=size,
        color=color,
        edgecolor="white",
        linewidth=1.2,
        zorder=8,
        clip_on=True,
    )
    ax.text(
        x,
        y,
        str(number),
        ha="center",
        va="center",
        fontsize=7.5,
        color="white",
        fontweight="bold",
        zorder=9,
    )


def _box(color: str) -> dict[str, Any]:
    return {
        "boxstyle": "round,pad=0.28",
        "facecolor": "white",
        "edgecolor": color,
        "alpha": 0.92,
        "linewidth": 0.8,
    }


def _annotate(
    ax,
    text: str,
    xy: tuple[Any, Any],
    xytext: tuple[float, float],
    color: str,
    *,
    ha: str = "center",
    fontsize: float = 8.0,
) -> None:
    ax.annotate(
        text,
        xy=xy,
        xytext=xytext,
        textcoords="offset points",
        fontsize=fontsize,
        color=COLORS["text"],
        ha=ha,
        va="center",
        bbox=_box(color),
        arrowprops={"arrowstyle": "-", "color": COLORS["muted"], "lw": 0.7},
        zorder=7,
    )


def _draw_ndvi_panel(
    ax,
    aligned: pd.DataFrame,
    ndvi: pd.DataFrame,
    season: SeasonWindow,
    axis_start: pd.Timestamp,
    axis_end: pd.Timestamp,
    headline: list[dict[str, Any]],
) -> None:
    _shade_season(ax, axis_start, axis_end, season)
    ax.plot(
        aligned["date"],
        aligned["ndvi_display"],
        linestyle="--",
        color=COLORS["ndvi_display"],
        lw=1.4,
        label="Interpolated (display only)",
        zorder=2,
    )
    ax.plot(
        ndvi["date"],
        ndvi["ndvi"],
        color=COLORS["ndvi"],
        lw=1.0,
        alpha=0.35,
        zorder=3,
    )
    ax.scatter(
        ndvi["date"],
        ndvi["ndvi"],
        s=42,
        color=COLORS["ndvi"],
        edgecolor="white",
        linewidth=0.8,
        label="Observed scenes",
        zorder=5,
    )
    ax.set_ylim(0.0, 1.0)

    ndvi_events = [event for event in headline if event["panel"] == "NDVI"]
    for event in ndvi_events:
        number = int(event["headline_index"])
        event_type = event["event_type"]
        if event_type == "ndvi_peak":
            date = pd.Timestamp(event["end_date"])
            value = float(event["peak_ndvi"])
            _number_marker(ax, date, value, number, COLORS["ndvi"], size=190)
            _annotate(
                ax,
                f"Peak {value:.2f}\n{date:%b %d}",
                (date, value),
                (10, 22),
                COLORS["ndvi"],
                ha="left",
            )
        elif event_type in {"ndvi_greenup", "ndvi_senescence"}:
            start = pd.Timestamp(event["start_date"])
            end = pd.Timestamp(event["end_date"])
            mid = start + (end - start) / 2
            mid_value = (float(event["start_ndvi"]) + float(event["end_ndvi"])) / 2.0
            _number_marker(ax, mid, mid_value, number, COLORS["ndvi"])
            if event_type == "ndvi_greenup":
                text = f"+{float(event['delta_ndvi']):.2f} / {int(event['gap_days'])} d"
                offset = (0, 34)
            else:
                text = f"−{abs(float(event['delta_ndvi'])):.2f} / {int(event['gap_days'])} d"
                offset = (0, -38)
            _annotate(ax, text, (mid, mid_value), offset, COLORS["ndvi"])

    ax.set_ylabel("NDVI (unitless)", fontsize=9.5)
    ax.legend(loc="lower right", fontsize=7.6, frameon=True, framealpha=0.9)


def _draw_precip_panel(
    ax,
    aligned: pd.DataFrame,
    season: SeasonWindow,
    axis_start: pd.Timestamp,
    axis_end: pd.Timestamp,
    headline: list[dict[str, Any]],
    heavy_rain_mm: float,
) -> None:
    _shade_season(ax, axis_start, axis_end, season)
    ax.bar(
        aligned["date"],
        aligned["precip_daily"],
        width=1.0,
        color=COLORS["precip"],
        alpha=0.65,
        label="Daily total",
        zorder=2,
    )
    daily_top = max(40.0, float(aligned["precip_daily"].max()) * 1.35)
    ax.set_ylim(0.0, daily_top)
    ax.set_ylabel("Daily precipitation total (mm)", fontsize=9.5)

    ax2 = ax.twinx()
    ax2.plot(
        aligned["date"],
        aligned["precip_7d"],
        color=COLORS["precip_7d"],
        lw=1.7,
        label="7-day total",
        zorder=3,
    )
    ax2.set_ylim(0.0, max(100.0, float(aligned["precip_7d"].max()) * 1.15))
    ax2.set_ylabel("7-day total (mm)", fontsize=9.0, color=COLORS["precip_7d"])
    ax2.tick_params(axis="y", labelsize=8.0, colors=COLORS["precip_7d"])
    for spine in ("top", "left"):
        ax2.spines[spine].set_visible(False)

    heavy_days = aligned.loc[aligned["precip_daily"] >= heavy_rain_mm]
    if not heavy_days.empty:
        ax.scatter(
            heavy_days["date"],
            heavy_days["precip_daily"],
            marker="v",
            s=58,
            color=COLORS["heavy"],
            edgecolor="white",
            linewidth=0.6,
            label=f"≥{heavy_rain_mm:.0f} mm day",
            zorder=5,
        )

    precip_events = [
        event
        for event in headline
        if event["event_type"] in {"wet_spell", "heavy_rain", "dry_spell"}
    ]
    for event in precip_events:
        number = int(event["headline_index"])
        start = pd.Timestamp(event["start_date"])
        end = pd.Timestamp(event["end_date"])
        window = aligned.loc[(aligned["date"] >= start) & (aligned["date"] <= end)]
        if window.empty:
            continue
        peak_row = window.loc[window["precip_daily"].idxmax()]
        anchor_date = pd.Timestamp(peak_row["date"])
        anchor_value = float(peak_row["precip_daily"])
        _number_marker(ax, anchor_date, anchor_value, number, COLORS["precip"])
        if event["event_type"] == "wet_spell":
            text = f"{float(event['total_mm']):.1f} mm / {int(event['duration_days'])} d"
        elif event["event_type"] == "heavy_rain":
            text = f"{float(event['max_daily_mm']):.1f} mm"
        else:
            text = f"{int(event['duration_days'])} dry d"
        _annotate(ax, text, (anchor_date, anchor_value), (0, 16), COLORS["precip"])

    handles, labels = ax.get_legend_handles_labels()
    handles2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(
        handles + handles2,
        labels + labels2,
        loc="upper left",
        fontsize=7.6,
        frameon=True,
        framealpha=0.9,
    )


def _draw_temperature_panel(
    ax,
    aligned: pd.DataFrame,
    season: SeasonWindow,
    axis_start: pd.Timestamp,
    axis_end: pd.Timestamp,
    headline: list[dict[str, Any]],
    heat_c: float,
) -> None:
    _shade_season(ax, axis_start, axis_end, season)
    ax.fill_between(
        aligned["date"],
        aligned["T2M_MIN"],
        aligned["T2M_MAX"],
        color=COLORS["temp_band"],
        alpha=0.35,
        label="Daily min–max",
        zorder=1,
    )
    ax.plot(
        aligned["date"],
        aligned["T2M_MAX"],
        color=COLORS["temp_max"],
        lw=0.8,
        alpha=0.75,
        label="Daily max",
        zorder=2,
    )
    ax.plot(
        aligned["date"],
        aligned["T2M_MIN"],
        color=COLORS["temp_min"],
        lw=0.8,
        alpha=0.75,
        label="Daily min",
        zorder=2,
    )
    ax.plot(
        aligned["date"],
        aligned["T2M"],
        color=COLORS["temp_mean"],
        lw=1.4,
        label="Daily mean",
        zorder=3,
    )

    for level, color, style, label in (
        (0.0, COLORS["temp_min"], "--", "0 °C"),
        (30.0, COLORS["temp_max"], "--", "30 °C"),
        (35.0, "#8e0000", ":", "35 °C"),
    ):
        ax.axhline(level, color=color, lw=0.9, ls=style, alpha=0.75, zorder=1)
        ax.annotate(
            label,
            xy=(1.0, level),
            xycoords=("axes fraction", "data"),
            xytext=(2, 0),
            textcoords="offset points",
            fontsize=7.0,
            color=color,
            va="center",
            ha="left",
            annotation_clip=False,
        )

    for event in headline:
        if event["event_type"] != "heat_period":
            continue
        ax.axvspan(
            pd.Timestamp(event["start_date"]),
            pd.Timestamp(event["end_date"]),
            color=COLORS["heat"],
            alpha=0.35,
            zorder=0,
        )

    temperature_events = [
        event
        for event in headline
        if event["event_type"] in {"heat_period", "frost_bookends", "frost_period", "hard_freeze"}
    ]
    for event in temperature_events:
        number = int(event["headline_index"])
        if event["event_type"] == "heat_period":
            start = pd.Timestamp(event["start_date"])
            end = pd.Timestamp(event["end_date"])
            mid = start + (end - start) / 2
            value = float(event["severity_value"])
            _number_marker(ax, mid, value, number, COLORS["temp_max"])
            text = f"{int(event['duration_days'])} d ≥{heat_c:.0f} °C\nmax {value:.1f} °C"
            _annotate(ax, text, (mid, value), (0, 14), COLORS["temp_max"])
        elif event["event_type"] == "frost_bookends":
            spring = pd.Timestamp(event["spring_frost_date"])
            fall = pd.Timestamp(event["fall_frost_date"])
            spring_min = float(event["spring_frost_min_c"])
            fall_min = float(event["fall_frost_min_c"])
            _number_marker(ax, spring, spring_min, number, COLORS["temp_min"], size=110)
            _number_marker(ax, fall, fall_min, number, COLORS["temp_min"], size=110)
            _annotate(
                ax,
                f"Frost {spring:%b %d} / {fall:%b %d}",
                (spring, spring_min),
                (8, 22),
                COLORS["temp_min"],
                ha="left",
            )
        else:
            start = pd.Timestamp(event["start_date"])
            end = pd.Timestamp(event["end_date"])
            mid = start + (end - start) / 2
            value = float(event["severity_value"])
            _number_marker(ax, mid, value, number, COLORS["temp_min"])
            text = f"min {value:.1f} °C"
            _annotate(ax, text, (mid, value), (0, -20), COLORS["temp_min"])

    bottom = min(-5.0, float(aligned["T2M_MIN"].min()) - 2.0)
    top = max(44.0, float(aligned["T2M_MAX"].max()) + 4.0)
    ax.set_ylim(bottom, top)
    ax.set_ylabel("Temperature (°C)", fontsize=9.5)
    ax.legend(
        loc="upper left",
        fontsize=7.4,
        frameon=True,
        framealpha=0.9,
        ncol=2,
    )


def _draw_gdd_panel(
    ax,
    aligned: pd.DataFrame,
    season: SeasonWindow,
    axis_start: pd.Timestamp,
    axis_end: pd.Timestamp,
    headline: list[dict[str, Any]],
    totals: dict[str, Any],
    gdd_base_c: float,
    gdd_cap_c: float,
) -> None:
    _shade_season(ax, axis_start, axis_end, season)
    ax.plot(
        aligned["date"],
        aligned["gdd_cumulative"],
        color=COLORS["gdd"],
        lw=2.0,
        label="Cumulative GDD",
        zorder=3,
    )
    ax.fill_between(
        aligned["date"],
        0.0,
        aligned["gdd_cumulative"],
        color=COLORS["gdd"],
        alpha=0.18,
        zorder=2,
    )
    ax.axvline(season.start, color="#6d4c41", lw=0.9, ls="--", alpha=0.7, zorder=1)

    season_rows = aligned.loc[aligned["date"] <= season.end]
    if not season_rows.empty:
        end_row = season_rows.iloc[-1]
        ax.annotate(
            f"{float(end_row['gdd_cumulative']):,.0f} GDD\nby {season.end:%b %d}",
            xy=(end_row["date"], float(end_row["gdd_cumulative"])),
            xytext=(-8, -34),
            textcoords="offset points",
            fontsize=8.0,
            color=COLORS["text"],
            ha="right",
            va="center",
            bbox=_box(COLORS["gdd"]),
            zorder=7,
        )

    ndvi_events = [
        event
        for event in headline
        if event["event_type"] in {"ndvi_greenup", "ndvi_peak", "ndvi_senescence"}
    ]
    for event in ndvi_events:
        date = pd.Timestamp(event["end_date"])
        row = aligned.loc[aligned["date"] == date]
        if row.empty:
            continue
        value = float(row.iloc[0]["gdd_cumulative"])
        ax.scatter([date], [value], s=30, color=COLORS["ndvi"], zorder=5)
        ax.annotate(
            f"{value:,.0f}",
            xy=(date, value),
            xytext=(0, 8),
            textcoords="offset points",
            fontsize=7.2,
            color=COLORS["ndvi"],
            ha="center",
            va="bottom",
            zorder=6,
        )

    ax.set_ylim(0.0, max(2200.0, float(aligned["gdd_cumulative"].max()) * 1.08))
    ax.set_ylabel("Cumulative GDD (°C·day)", fontsize=9.5)
    ax.set_xlabel("Date (shared axis)", fontsize=9.0)
    ax.legend(loc="upper left", fontsize=7.6, frameon=True, framealpha=0.9)


def _draw_sidebar(
    sidebar,
    headline: list[dict[str, Any]],
    checks: list[dict[str, Any]],
    checks_summary: dict[str, Any],
    totals: dict[str, Any],
) -> None:
    sidebar.set_axis_off()
    sidebar.set_xlim(0.0, 1.0)
    sidebar.set_ylim(0.0, 1.0)

    y = 0.985
    sidebar.text(0.0, y, "Notable events", fontsize=13, fontweight="bold", color=COLORS["text"], va="top")
    y -= 0.032
    sidebar.text(
        0.0,
        y,
        "Numbers match the panel markers.",
        fontsize=7.4,
        color=COLORS["muted"],
        va="top",
    )
    y -= 0.028

    for event in headline:
        number = int(event["headline_index"])
        panel = event["panel"]
        color = _panel_color(panel)
        panel_number = _panel_number(panel)
        if y < 0.36:
            break
        sidebar.scatter([0.045], [y - 0.006], s=170, color=color, edgecolor="white", linewidth=1.0, clip_on=False)
        sidebar.text(
            0.045,
            y - 0.006,
            str(number),
            ha="center",
            va="center",
            fontsize=8.0,
            color="white",
            fontweight="bold",
        )
        sidebar.text(
            0.11,
            y,
            f"{event['short_label']}",
            fontsize=8.4,
            fontweight="bold",
            color=COLORS["text"],
            va="top",
        )
        y -= 0.017
        caption = f"Panel {panel_number} · {event['caption']}"
        for line in textwrap.wrap(caption, width=42):
            sidebar.text(
                0.11,
                y,
                line,
                fontsize=7.1,
                color=COLORS["muted"],
                va="top",
            )
            y -= 0.0138
        y -= 0.012

    # Data-check summary block.
    checks_top = max(y - 0.02, 0.14)
    sidebar.text(
        0.0,
        checks_top,
        "Data checks",
        fontsize=9.5,
        fontweight="bold",
        color=COLORS["text"],
        va="top",
    )
    checks_top -= 0.018
    summary_text = (
        f"{checks_summary['pass']} PASS · {checks_summary['warn']} WARN · "
        f"{checks_summary['fail']} FAIL"
    )
    sidebar.text(0.0, checks_top, summary_text, fontsize=7.2, color=COLORS["muted"], va="top")
    checks_top -= 0.018

    priority_checks = [
        "Weather daily coverage",
        "NDVI cadence",
        "NDVI month coverage",
        "CDL crop purity",
        "NDVI crop join",
        "Shared axis covers season",
    ]
    by_name = {check["check"]: check for check in checks}
    for name in priority_checks:
        check = by_name.get(name)
        if check is None:
            continue
        color = STATUS_COLORS.get(check["status"], COLORS["muted"])
        sidebar.text(
            0.0,
            checks_top,
            f"{check['status']}  {name}",
            fontsize=7.0,
            color=color,
            fontweight="bold",
            va="top",
        )
        checks_top -= 0.0145
        if check["status"] in {"WARN", "FAIL"} and checks_top > 0.08:
            for line in textwrap.wrap(check["detail"], width=48)[:2]:
                sidebar.text(0.0, checks_top, line, fontsize=6.6, color=COLORS["muted"], va="top")
                checks_top -= 0.0125

    # Reading guide.
    guide_top = 0.11
    sidebar.text(
        0.0,
        guide_top,
        "How to read",
        fontsize=8.6,
        fontweight="bold",
        color=COLORS["text"],
        va="top",
    )
    guide_top -= 0.016
    guide = (
        "All panels share the same date axis. The green band is the "
        "frost-free season. The dashed NDVI line is interpolated for display; "
        "change events use observed scenes only. The GDD dots mark GDD at "
        "NDVI event dates."
    )
    for line in textwrap.wrap(guide, width=46):
        sidebar.text(0.0, guide_top, line, fontsize=6.8, color=COLORS["muted"], va="top")
        guide_top -= 0.0125

    # Season totals, kept short.
    sidebar.text(
        0.0,
        0.035,
        f"Season totals: {totals['gdd_total']:,.0f} GDD · "
        f"{totals['precip_season_total_mm']:,.0f} mm",
        fontsize=7.0,
        color=COLORS["text"],
        va="top",
    )


def plot_dashboard(
    *,
    aligned: pd.DataFrame,
    ndvi: pd.DataFrame,
    season: SeasonWindow,
    crop: dict[str, Any],
    checks: list[dict[str, Any]],
    checks_summary: dict[str, Any],
    totals: dict[str, Any],
    sentinel_meta: dict[str, Any],
    headline: list[dict[str, Any]],
    output_path: Path,
    field_slug: str,
    grower_slug: str,
    farm_slug: str,
    year: int,
    dpi: int = 180,
    max_bytes: int = 1_000_000,
    gdd_base_c: float = 10.0,
    gdd_cap_c: float = 30.0,
    heat_c: float = 30.0,
    heavy_rain_mm: float = 25.0,
) -> Path:
    """Render the dashboard and shrink DPI if the PNG exceeds ``max_bytes``."""
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9,
            "axes.facecolor": "white",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )

    axis_start = pd.Timestamp(aligned["date"].min())
    axis_end = pd.Timestamp(aligned["date"].max())
    weather_days = int(aligned["T2M"].notna().sum())
    axis_days = int(len(aligned))

    fig = plt.figure(figsize=(13.5, 17.2))
    grid = GridSpec(
        4,
        2,
        figure=fig,
        width_ratios=[4.3, 1.35],
        height_ratios=[1, 1, 1, 1],
        wspace=0.06,
        hspace=0.16,
        left=0.065,
        right=0.985,
        top=0.895,
        bottom=0.075,
    )
    panels = [fig.add_subplot(grid[index, 0]) for index in range(4)]
    sidebar = fig.add_subplot(grid[:, 1])
    for panel in panels[1:]:
        panel.sharex(panels[0])

    title = f"Field-Year Dashboard · {field_slug} · {year}"
    subtitle = (
        f"{grower_slug} / {farm_slug}  |  "
        f"{crop['crop_name']} ({crop['purity_pct']:.1f}% CDL)  |  "
        f"Frost-free season {season.start:%b %d}–{season.end:%b %d}  |  "
        f"{int(sentinel_meta.get('scene_count', len(ndvi)))} NDVI scenes  |  "
        f"weather {weather_days}/{axis_days} axis days"
    )
    fig.text(0.065, 0.962, title, fontsize=20, fontweight="bold", color=COLORS["text"], va="top")
    fig.text(0.065, 0.932, subtitle, fontsize=9.6, color=COLORS["muted"], va="top")

    _draw_ndvi_panel(panels[0], aligned, ndvi, season, axis_start, axis_end, headline)
    _style_panel(
        panels[0],
        "01  NDVI — Sentinel-2 field mean",
        "NDVI (unitless)",
        axis_start,
        axis_end,
    )

    _draw_precip_panel(
        panels[1],
        aligned,
        season,
        axis_start,
        axis_end,
        headline,
        heavy_rain_mm,
    )
    _style_panel(
        panels[1],
        "02  Precipitation — daily totals and 7-day accumulation",
        "Daily precipitation total (mm)",
        axis_start,
        axis_end,
    )

    _draw_temperature_panel(
        panels[2],
        aligned,
        season,
        axis_start,
        axis_end,
        headline,
        heat_c,
    )
    _style_panel(
        panels[2],
        "03  Temperature — daily mean, min–max, and extremes",
        "Temperature (°C)",
        axis_start,
        axis_end,
    )

    _draw_gdd_panel(
        panels[3],
        aligned,
        season,
        axis_start,
        axis_end,
        headline,
        totals,
        gdd_base_c,
        gdd_cap_c,
    )
    _style_panel(
        panels[3],
        f"04  Cumulative GDD — base {gdd_base_c:.0f} °C, cap {gdd_cap_c:.0f} °C",
        "Cumulative GDD (°C·day)",
        axis_start,
        axis_end,
    )

    _draw_sidebar(sidebar, headline, checks, checks_summary, totals)

    summary_line = (
        f"Checks: {checks_summary['pass']} PASS · {checks_summary['warn']} WARN · "
        f"{checks_summary['fail']} FAIL   |   "
        f"Season totals: {totals['gdd_total']:,.0f} GDD · "
        f"{totals['precip_season_total_mm']:,.0f} mm precipitation   |   "
        f"Weather: {weather_days}/{axis_days} axis days"
    )
    caveat_line = (
        "NDVI display line is interpolated; event detection uses observed scenes only. "
        "Weather is a NASA POWER field-centroid grid cell, not an on-field sensor. "
        "GDD is air-temperature based, not crop-specific. Field-level CDL history ends in 2023."
    )
    source_line = "Sources: Sentinel-2 L2A NDVI; NASA POWER daily weather; USDA CDL."
    fig.text(0.065, 0.050, summary_line, fontsize=7.7, color=COLORS["text"], va="top")
    fig.text(0.065, 0.036, textwrap.fill(caveat_line, width=165), fontsize=7.0, color=COLORS["muted"], va="top")
    fig.text(0.065, 0.018, source_line, fontsize=6.8, color=COLORS["muted"], va="top")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    attempted_dpis: list[int] = []
    for attempt_dpi in sorted(
        {
            int(dpi),
            max(120, int(dpi * 0.9)),
            max(110, int(dpi * 0.8)),
            110,
        },
        reverse=True,
    ):
        attempted_dpis.append(attempt_dpi)
        fig.savefig(
            output_path,
            dpi=attempt_dpi,
            bbox_inches="tight",
            pad_inches=0.12,
            facecolor="white",
            pil_kwargs={"optimize": True},
        )
        if output_path.stat().st_size <= max_bytes:
            break
    plt.close(fig)
    return output_path
