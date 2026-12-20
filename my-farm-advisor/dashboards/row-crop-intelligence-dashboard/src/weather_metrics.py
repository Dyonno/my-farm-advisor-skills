"""Growing-season weather metrics and 2021-2025 baseline comparisons.

The climate baseline uses a fixed April 1 - October 31 season for every year so
fields, years, and growers can be compared on the same 214-day window. GDD uses
the same base 10 C / cap 30 C convention as the field-year dashboard.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

SEASON_START_MONTH = 4
SEASON_START_DAY = 1
SEASON_END_MONTH = 10
SEASON_END_DAY = 31
GDD_BASE_C = 10.0
GDD_CAP_C = 30.0
HEAT_THRESHOLD_C = 30.0
EXTREME_HEAT_THRESHOLD_C = 35.0
HEAVY_RAIN_THRESHOLD_MM = 25.0


def season_start(year: int) -> pd.Timestamp:
    return pd.Timestamp(year=year, month=SEASON_START_MONTH, day=SEASON_START_DAY)


def season_end(year: int) -> pd.Timestamp:
    return pd.Timestamp(year=year, month=SEASON_END_MONTH, day=SEASON_END_DAY)


def season_days(year: int) -> int:
    return int((season_end(year) - season_start(year)).days + 1)


def add_daily_weather_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    """Add daily GDD, heat, extreme-heat, and heavy-rain indicator columns."""
    output = frame.copy()
    for column in ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR"):
        if column in output.columns:
            output[column] = pd.to_numeric(output[column], errors="coerce")
    output["precip_mm"] = output["PRECTOTCORR"].clip(lower=0.0)
    tmean = (output["T2M_MAX"] + output["T2M_MIN"]) / 2.0
    output["gdd"] = np.clip(tmean - GDD_BASE_C, 0.0, GDD_CAP_C - GDD_BASE_C).fillna(0.0)
    output["heat_day"] = output["T2M_MAX"] >= HEAT_THRESHOLD_C
    output["extreme_heat_day"] = output["T2M_MAX"] >= EXTREME_HEAT_THRESHOLD_C
    output["heavy_rain_day"] = output["precip_mm"] >= HEAVY_RAIN_THRESHOLD_MM
    return output


def compute_field_year_weather(
    weather: pd.DataFrame,
    years: list[int] | tuple[int, ...],
) -> pd.DataFrame:
    """Compute seasonal weather summaries for every field and year."""
    columns = [
        "field_slug",
        "year",
        "season_start",
        "season_end",
        "season_days_observed",
        "season_days_expected",
        "data_coverage_pct",
        "precip_mm",
        "gdd",
        "mean_t2m",
        "mean_t2m_max",
        "mean_t2m_min",
        "heat_days",
        "extreme_heat_days",
        "heavy_rain_days",
        "max_t2m_max",
        "min_t2m_min",
    ]
    if weather.empty:
        return pd.DataFrame(columns=columns)

    frame = add_daily_weather_metrics(weather)
    records: list[dict[str, Any]] = []
    for year in sorted(set(int(year) for year in years)):
        start = season_start(year)
        end = season_end(year)
        expected = season_days(year)
        in_year = frame.loc[
            (frame["date"] >= start) & (frame["date"] <= end)
        ]
        for field_slug, group in in_year.groupby("field_slug", sort=True):
            group = group.sort_values("date")
            observed = int(group["date"].nunique())
            records.append(
                {
                    "field_slug": field_slug,
                    "year": year,
                    "season_start": start,
                    "season_end": end,
                    "season_days_observed": observed,
                    "season_days_expected": expected,
                    "data_coverage_pct": 100.0 * observed / expected if expected else np.nan,
                    "precip_mm": float(group["precip_mm"].sum()),
                    "gdd": float(group["gdd"].sum()),
                    "mean_t2m": float(group["T2M"].mean()),
                    "mean_t2m_max": float(group["T2M_MAX"].mean()),
                    "mean_t2m_min": float(group["T2M_MIN"].mean()),
                    "heat_days": int(group["heat_day"].sum()),
                    "extreme_heat_days": int(group["extreme_heat_day"].sum()),
                    "heavy_rain_days": int(group["heavy_rain_day"].sum()),
                    "max_t2m_max": float(group["T2M_MAX"].max()),
                    "min_t2m_min": float(group["T2M_MIN"].min()),
                }
            )
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(records).sort_values(["year", "field_slug"]).reset_index(drop=True)


def compute_farm_yearly_weather(
    field_yearly: pd.DataFrame,
    baseline_years: tuple[int, ...] | list[int],
    target_year: int,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Average field summaries into a farm-year series and baseline anomalies."""
    columns = [
        "year",
        "fields_reporting",
        "precip_mm",
        "gdd",
        "mean_t2m",
        "heat_days",
        "extreme_heat_days",
        "heavy_rain_days",
        "precip_anomaly_mm",
        "precip_anomaly_pct",
        "gdd_anomaly",
        "gdd_anomaly_pct",
        "heat_days_anomaly",
        "is_target_year",
    ]
    if field_yearly.empty:
        return pd.DataFrame(columns=columns), {}

    yearly = (
        field_yearly.groupby("year")
        .agg(
            fields_reporting=("field_slug", "nunique"),
            precip_mm=("precip_mm", "mean"),
            gdd=("gdd", "mean"),
            mean_t2m=("mean_t2m", "mean"),
            heat_days=("heat_days", "mean"),
            extreme_heat_days=("extreme_heat_days", "mean"),
            heavy_rain_days=("heavy_rain_days", "mean"),
        )
        .reset_index()
        .sort_values("year")
    )

    baseline = yearly.loc[yearly["year"].isin(list(baseline_years))]
    if baseline.empty:
        baseline = yearly
    base_precip = float(baseline["precip_mm"].mean())
    base_gdd = float(baseline["gdd"].mean())
    base_heat = float(baseline["heat_days"].mean())

    yearly["precip_anomaly_mm"] = yearly["precip_mm"] - base_precip
    yearly["precip_anomaly_pct"] = 100.0 * yearly["precip_anomaly_mm"] / base_precip if base_precip else np.nan
    yearly["gdd_anomaly"] = yearly["gdd"] - base_gdd
    yearly["gdd_anomaly_pct"] = 100.0 * yearly["gdd_anomaly"] / base_gdd if base_gdd else np.nan
    yearly["heat_days_anomaly"] = yearly["heat_days"] - base_heat
    yearly["is_target_year"] = yearly["year"] == int(target_year)

    target_rows = yearly.loc[yearly["year"] == int(target_year)]
    target = target_rows.iloc[0].to_dict() if not target_rows.empty else {}
    baseline_summary = {
        "baseline_years": [int(year) for year in sorted(baseline["year"].unique().tolist())],
        "precip_mm_mean": base_precip,
        "gdd_mean": base_gdd,
        "heat_days_mean": base_heat,
        "mean_t2m_mean": float(baseline["mean_t2m"].mean()),
        "extreme_heat_days_mean": float(baseline["extreme_heat_days"].mean()),
        "heavy_rain_days_mean": float(baseline["heavy_rain_days"].mean()),
        "precip_mm_std": float(baseline["precip_mm"].std(ddof=0)),
        "gdd_std": float(baseline["gdd"].std(ddof=0)),
        "target_year": int(target_year),
        "target_precip_rank_wettest": (
            int(yearly["precip_mm"].rank(ascending=False, method="min").loc[target_rows.index[0]])
            if not target_rows.empty
            else None
        ),
        "years_in_baseline": int(len(baseline)),
        "target": target,
    }
    return yearly.reset_index(drop=True), baseline_summary


def compute_cumulative_precipitation(
    weather: pd.DataFrame,
    target_year: int,
    baseline_years: tuple[int, ...] | list[int],
) -> pd.DataFrame:
    """Build target-year cumulative precipitation against the baseline envelope."""
    columns = [
        "date",
        "day_of_season",
        "target_cumulative_mm",
        "baseline_mean_cumulative_mm",
        "baseline_min_cumulative_mm",
        "baseline_max_cumulative_mm",
    ]
    if weather.empty:
        return pd.DataFrame(columns=columns)

    frame = weather.copy()
    frame["precip_mm"] = pd.to_numeric(frame["PRECTOTCORR"], errors="coerce").clip(lower=0.0)
    farm_daily = (
        frame.groupby("date")["precip_mm"].mean().rename("farm_precip_mm").reset_index()
    )
    farm_daily["date"] = pd.to_datetime(farm_daily["date"]).dt.normalize()

    target_dates = pd.date_range(season_start(target_year), season_end(target_year), freq="D")
    target_daily = farm_daily.set_index("date").reindex(target_dates)["farm_precip_mm"].fillna(0.0)
    target_cum = target_daily.cumsum().to_numpy(dtype=float)

    baseline_matrix: list[np.ndarray] = []
    for year in sorted(set(int(y) for y in baseline_years)):
        dates = pd.date_range(season_start(year), season_end(year), freq="D")
        daily = farm_daily.set_index("date").reindex(dates)["farm_precip_mm"].fillna(0.0)
        baseline_matrix.append(daily.cumsum().to_numpy(dtype=float))
    if baseline_matrix:
        stack = np.vstack(baseline_matrix)
        base_mean = stack.mean(axis=0)
        base_min = stack.min(axis=0)
        base_max = stack.max(axis=0)
    else:
        base_mean = base_min = base_max = np.full(len(target_dates), np.nan)

    return pd.DataFrame(
        {
            "date": target_dates,
            "day_of_season": np.arange(1, len(target_dates) + 1),
            "target_cumulative_mm": target_cum,
            "baseline_mean_cumulative_mm": base_mean,
            "baseline_min_cumulative_mm": base_min,
            "baseline_max_cumulative_mm": base_max,
        }
    )
