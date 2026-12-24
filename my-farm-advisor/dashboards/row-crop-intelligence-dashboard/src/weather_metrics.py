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

    excl = baseline.loc[baseline["year"] != int(target_year)]
    if excl.empty:
        excl = baseline
    excl_precip = float(excl["precip_mm"].mean())
    excl_gdd = float(excl["gdd"].mean())
    excl_heat = float(excl["heat_days"].mean())
    excl_extreme = float(excl["extreme_heat_days"].mean())
    yearly["precip_anomaly_mm_excl_target"] = yearly["precip_mm"] - excl_precip
    yearly["precip_anomaly_pct_excl_target"] = (
        100.0 * (yearly["precip_mm"] - excl_precip) / excl_precip if excl_precip else np.nan
    )
    yearly["gdd_anomaly_excl_target"] = yearly["gdd"] - excl_gdd
    yearly["gdd_anomaly_pct_excl_target"] = (
        100.0 * (yearly["gdd"] - excl_gdd) / excl_gdd if excl_gdd else np.nan
    )
    yearly["extreme_heat_days_anomaly_excl_target"] = (
        yearly["extreme_heat_days"] - excl_extreme
    )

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
        "reference_excluding_target": {
            "years": [int(year) for year in sorted(excl["year"].unique().tolist())],
            "precip_mm_mean": excl_precip,
            "gdd_mean": excl_gdd,
            "heat_days_mean": excl_heat,
            "extreme_heat_days_mean": excl_extreme,
            "heavy_rain_days_mean": float(excl["heavy_rain_days"].mean()),
            "mean_t2m_mean": float(excl["mean_t2m"].mean()),
            "precip_mm_std": float(excl["precip_mm"].std(ddof=0)),
            "gdd_std": float(excl["gdd"].std(ddof=0)),
        },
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
        "baseline_excl_target_mean_cumulative_mm",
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
    excl_matrix: list[np.ndarray] = []
    for year in sorted(set(int(y) for y in baseline_years)):
        dates = pd.date_range(season_start(year), season_end(year), freq="D")
        daily = farm_daily.set_index("date").reindex(dates)["farm_precip_mm"].fillna(0.0)
        cumulative = daily.cumsum().to_numpy(dtype=float)
        baseline_matrix.append(cumulative)
        if int(year) != int(target_year):
            excl_matrix.append(cumulative)
    if baseline_matrix:
        stack = np.vstack(baseline_matrix)
        base_mean = stack.mean(axis=0)
        base_min = stack.min(axis=0)
        base_max = stack.max(axis=0)
    else:
        base_mean = base_min = base_max = np.full(len(target_dates), np.nan)
    if excl_matrix:
        excl_mean = np.vstack(excl_matrix).mean(axis=0)
    else:
        excl_mean = base_mean

    return pd.DataFrame(
        {
            "date": target_dates,
            "day_of_season": np.arange(1, len(target_dates) + 1),
            "target_cumulative_mm": target_cum,
            "baseline_mean_cumulative_mm": base_mean,
            "baseline_min_cumulative_mm": base_min,
            "baseline_max_cumulative_mm": base_max,
            "baseline_excl_target_mean_cumulative_mm": excl_mean,
        }
    )


def _field_season_daily(
    weather: pd.DataFrame,
    field_slug: str,
    year: int,
) -> pd.DataFrame:
    """Return a complete daily Apr 1-Oct 31 weather frame for one field."""
    start = season_start(year)
    end = season_end(year)
    dates = pd.date_range(start, end, freq="D")
    columns = [
        "date",
        "precip_mm",
        "T2M_MAX",
        "T2M_MIN",
        "T2M",
        "heat_day",
        "extreme_heat_day",
        "dry_day",
        "weather_observed",
    ]
    if weather.empty or "field_slug" not in weather.columns:
        return pd.DataFrame({"date": dates, **{c: np.nan for c in columns[1:]}})
    group = weather.loc[
        (weather["field_slug"].astype(str) == str(field_slug))
        & (weather["date"] >= start)
        & (weather["date"] <= end)
    ].copy()
    if group.empty:
        return pd.DataFrame({"date": dates, **{c: np.nan for c in columns[1:]}})
    group = add_daily_weather_metrics(group)
    group = group.sort_values("date").drop_duplicates("date", keep="last")
    group["dry_day"] = group["precip_mm"] < 1.0
    group["weather_observed"] = True
    daily = (
        group.set_index("date")
        .reindex(dates)
        .rename_axis("date")
        .reset_index()
    )
    daily["weather_observed"] = daily["weather_observed"].fillna(False).astype(bool)
    # Missing weather days are left missing for temperature and marked 0 rain only
    # inside interval sums when observed coverage is sufficient; gap flags travel along.
    daily["precip_mm"] = pd.to_numeric(daily["precip_mm"], errors="coerce")
    daily["heat_day"] = daily["heat_day"].fillna(False).astype(bool)
    daily["extreme_heat_day"] = daily["extreme_heat_day"].fillna(False).astype(bool)
    daily["dry_day"] = daily["dry_day"].fillna(False).astype(bool)
    return daily


def _longest_run(mask: np.ndarray) -> int:
    longest = current = 0
    for value in mask:
        if bool(value):
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)


def compute_weather_event_metrics(
    weather: pd.DataFrame,
    fields: pd.DataFrame,
    scenes: pd.DataFrame,
    year: int,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Compute peak-relative stress metrics and scene-interval exposure rows.

    Returns ``(field_event_metrics, scene_intervals, warnings)``.  Interval
    exposure is used for temporal tests only: it preserves the observed date
    gap between consecutive usable NDVI scenes and does not interpolate daily
    NDVI values.
    """
    warnings: list[str] = []
    interval_columns = [
        "field_slug",
        "crop_name",
        "interval_start",
        "interval_end",
        "interval_days",
        "start_ndvi",
        "end_ndvi",
        "ndvi_change",
        "ndvi_change_per_30d",
        "phase",
        "precip_mm",
        "dry_days",
        "max_dry_run_days",
        "heat_days",
        "extreme_heat_days",
        "dry_stress",
        "heat_stress",
        "stressed",
    ]
    event_columns = [
        "field_slug",
        "peak_ndvi_date",
        "season_precip_mm_event",
        "precip_before_peak_mm",
        "precip_after_peak_mm",
        "pre_peak_precip_per_day_mm",
        "post_peak_precip_per_day_mm",
        "longest_dry_spell_days",
        "dry_spell_count",
        "dry_days_season",
        "heat_days_before_peak",
        "heat_days_near_peak_7d",
        "heat_days_after_peak",
        "extreme_heat_days_before_peak",
        "extreme_heat_days_near_peak_7d",
        "extreme_heat_days_after_peak",
        "post_peak_dry_days",
        "post_peak_extreme_heat_days",
        "weather_event_coverage_pct",
    ]
    if fields.empty:
        return (
            pd.DataFrame(columns=event_columns),
            pd.DataFrame(columns=interval_columns),
            warnings,
        )

    target = (
        scenes.loc[(scenes["year"] == int(year)) & (scenes["usable"].astype(bool))].copy()
        if not scenes.empty
        else pd.DataFrame()
    )
    event_rows: list[dict[str, Any]] = []
    interval_rows: list[dict[str, Any]] = []
    for _, field in fields.iterrows():
        slug = str(field["field_slug"])
        daily = _field_season_daily(weather, slug, year)
        peak_date = pd.to_datetime(field.get("peak_ndvi_date"), errors="coerce")
        has_weather = bool(daily["weather_observed"].any())
        if not has_weather:
            warnings.append(f"Daily event weather unavailable for {slug} in {year}.")

        observed = daily.loc[daily["weather_observed"]].copy()
        coverage = 100.0 * len(observed) / len(daily) if len(daily) else np.nan
        precip = observed["precip_mm"].fillna(0.0)
        dry_mask = precip < 1.0
        # Count contiguous dry runs across the observed season frame.
        runs: list[int] = []
        current = 0
        for flag in dry_mask.to_list():
            if flag:
                current += 1
            elif current:
                runs.append(current)
                current = 0
        if current:
            runs.append(current)
        dry_spells = [run for run in runs if run >= 7]

        row: dict[str, Any] = {
            "field_slug": slug,
            "peak_ndvi_date": peak_date if pd.notna(peak_date) else pd.NaT,
            "season_precip_mm_event": float(precip.sum()),
            "longest_dry_spell_days": int(max(runs) if runs else 0),
            "dry_spell_count": int(len(dry_spells)),
            "dry_days_season": int(dry_mask.sum()),
            "weather_event_coverage_pct": round(float(coverage), 1) if np.isfinite(coverage) else np.nan,
        }
        if pd.notna(peak_date):
            peak_ts = pd.Timestamp(peak_date).normalize()
            before = observed.loc[observed["date"] < peak_ts]
            after = observed.loc[observed["date"] > peak_ts]
            near = observed.loc[
                (observed["date"] >= peak_ts - pd.Timedelta(days=7))
                & (observed["date"] <= peak_ts + pd.Timedelta(days=7))
            ]
            before_days = max(1, len(before))
            after_days = max(1, len(after))
            row.update(
                {
                    "precip_before_peak_mm": float(before["precip_mm"].fillna(0.0).sum()),
                    "precip_after_peak_mm": float(after["precip_mm"].fillna(0.0).sum()),
                    "pre_peak_precip_per_day_mm": float(
                        before["precip_mm"].fillna(0.0).sum() / before_days
                    ),
                    "post_peak_precip_per_day_mm": float(
                        after["precip_mm"].fillna(0.0).sum() / after_days
                    ),
                    "heat_days_before_peak": int(before["heat_day"].sum()),
                    "heat_days_near_peak_7d": int(near["heat_day"].sum()),
                    "heat_days_after_peak": int(after["heat_day"].sum()),
                    "extreme_heat_days_before_peak": int(before["extreme_heat_day"].sum()),
                    "extreme_heat_days_near_peak_7d": int(near["extreme_heat_day"].sum()),
                    "extreme_heat_days_after_peak": int(after["extreme_heat_day"].sum()),
                    "post_peak_dry_days": int((after["precip_mm"].fillna(0.0) < 1.0).sum()),
                    "post_peak_extreme_heat_days": int(after["extreme_heat_day"].sum()),
                }
            )
        event_rows.append(row)

        usable = target.loc[target["field_slug"].astype(str) == slug].sort_values("date")
        if len(usable) >= 2:
            for index in range(len(usable) - 1):
                first = usable.iloc[index]
                second = usable.iloc[index + 1]
                start = pd.Timestamp(first["date"]).normalize()
                end = pd.Timestamp(second["date"]).normalize()
                days = int((end - start).days)
                if days <= 0:
                    continue
                span = daily.loc[(daily["date"] >= start) & (daily["date"] <= end)].copy()
                span_observed = span.loc[span["weather_observed"]]
                if len(span_observed) < max(1, int(0.8 * len(span))):
                    continue
                precip_sum = float(span_observed["precip_mm"].fillna(0.0).sum())
                dry_days = int((span_observed["precip_mm"].fillna(0.0) < 1.0).sum())
                dry_run = _longest_run(
                    (span_observed["precip_mm"].fillna(0.0) < 1.0).to_numpy()
                )
                heat_days = int(span_observed["heat_day"].sum())
                extreme_days = int(span_observed["extreme_heat_day"].sum())
                dry_stress = bool(
                    (dry_days >= 0.6 * len(span_observed) and precip_sum / max(1, len(span_observed)) < 1.0)
                    or dry_run >= 7
                )
                heat_stress = bool(extreme_days >= 1)
                change = float(second["mean_ndvi"]) - float(first["mean_ndvi"])
                if pd.notna(peak_date):
                    peak_ts = pd.Timestamp(peak_date).normalize()
                    if end <= peak_ts:
                        phase = "pre_peak"
                    elif start >= peak_ts:
                        phase = "post_peak"
                    else:
                        phase = "near_peak"
                else:
                    phase = "unknown"
                interval_rows.append(
                    {
                        "field_slug": slug,
                        "crop_name": str(field.get("crop_name", "Unknown")),
                        "interval_start": start,
                        "interval_end": end,
                        "interval_days": days,
                        "start_ndvi": float(first["mean_ndvi"]),
                        "end_ndvi": float(second["mean_ndvi"]),
                        "ndvi_change": change,
                        "ndvi_change_per_30d": change / days * 30.0,
                        "phase": phase,
                        "precip_mm": precip_sum,
                        "dry_days": dry_days,
                        "max_dry_run_days": dry_run,
                        "heat_days": heat_days,
                        "extreme_heat_days": extreme_days,
                        "dry_stress": dry_stress,
                        "heat_stress": heat_stress,
                        "stressed": bool(dry_stress or heat_stress),
                    }
                )

    return (
        pd.DataFrame(event_rows, columns=event_columns),
        pd.DataFrame(interval_rows, columns=interval_columns),
        warnings,
    )


def summarize_weather_profiles(fields: pd.DataFrame) -> dict[str, Any]:
    """Count distinct target-year seasonal weather profiles across fields."""
    columns = ["season_precip_mm", "season_gdd", "season_extreme_heat_days"]
    if fields.empty or any(column not in fields.columns for column in columns):
        return {
            "distinct_profiles": 0,
            "field_count": int(len(fields)),
            "largest_profile_fields": 0,
            "profiles": [],
            "cross_field_weather_inference": "unavailable",
        }
    work = fields[columns].apply(pd.to_numeric, errors="coerce").dropna()
    if work.empty:
        return {
            "distinct_profiles": 0,
            "field_count": int(len(fields)),
            "largest_profile_fields": 0,
            "profiles": [],
            "cross_field_weather_inference": "unavailable",
        }
    rounded = work.round(3)
    groups = (
        rounded.assign(_key=rounded.astype(str).agg("|".join, axis=1))
        .groupby("_key")
        .agg(
            fields=("_key", "size"),
            precip_mm=("season_precip_mm", "first"),
            gdd=("season_gdd", "first"),
            extreme_heat_days=("season_extreme_heat_days", "first"),
        )
        .reset_index(drop=True)
        .sort_values("fields", ascending=False)
    )
    profiles = groups.to_dict(orient="records")
    count = int(len(profiles))
    return {
        "distinct_profiles": count,
        "field_count": int(len(work)),
        "largest_profile_fields": int(groups.iloc[0]["fields"]),
        "profiles": profiles,
        "cross_field_weather_inference": "allowed" if count >= 6 else "suppressed_small_profile_count",
    }
