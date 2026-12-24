"""Daily weather metrics and notable weather-period detection."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from season import SeasonWindow


def add_daily_metrics(
    frame: pd.DataFrame,
    *,
    gdd_base_c: float = 10.0,
    gdd_cap_c: float = 30.0,
    season_start: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Add GDD, precipitation, and threshold-day columns to the daily frame."""
    if gdd_cap_c <= gdd_base_c:
        raise ValueError("gdd_cap_c must be greater than gdd_base_c")

    out = frame.copy()
    out["date"] = pd.to_datetime(out["date"]).dt.normalize()
    mean_temp = (out["T2M_MAX"] + out["T2M_MIN"]) / 2.0
    out["gdd"] = np.clip(mean_temp - gdd_base_c, 0.0, gdd_cap_c - gdd_base_c)

    if season_start is not None:
        season_start = pd.Timestamp(season_start).normalize()
        out["gdd_season"] = np.where(out["date"] >= season_start, out["gdd"], 0.0)
        out["precip_season"] = np.where(
            out["date"] >= season_start, out["PRECTOTCORR"].clip(lower=0.0), 0.0
        )
    else:
        out["gdd_season"] = out["gdd"]
        out["precip_season"] = out["PRECTOTCORR"].clip(lower=0.0)

    out["gdd_cumulative"] = out["gdd_season"].cumsum()
    out["precip_daily"] = out["PRECTOTCORR"].clip(lower=0.0)
    out["precip_7d"] = out["precip_daily"].rolling(7, min_periods=1).sum()
    out["precip_cumulative"] = out["precip_daily"].cumsum()
    out["precip_season_cumulative"] = out["precip_season"].cumsum()

    out["heat_day_30"] = out["T2M_MAX"] >= 30.0
    out["heat_day_35"] = out["T2M_MAX"] >= 35.0
    out["frost_day"] = out["T2M_MIN"] <= 0.0
    out["hard_freeze_day"] = out["T2M_MIN"] <= -5.0
    out["dry_day"] = out["precip_daily"] < 1.0
    out["temp_range"] = out["T2M_MAX"] - out["T2M_MIN"]
    return out


def season_totals(frame: pd.DataFrame, season: SeasonWindow) -> dict[str, Any]:
    """Summarize the selected season for the manifest and dashboard footer."""
    season_frame = frame.loc[season.contains(frame["date"])]
    if season_frame.empty:
        season_frame = frame

    return {
        "season_start": str(season.start.date()),
        "season_end": str(season.end.date()),
        "season_days": int(len(season_frame)),
        "gdd_total": float(season_frame["gdd_season"].sum()),
        "precip_season_total_mm": float(season_frame["precip_daily"].sum()),
        "precip_axis_total_mm": float(frame["precip_daily"].sum()),
        "heat_days_30": int(season_frame["heat_day_30"].sum()),
        "heat_days_35": int(season_frame["heat_day_35"].sum()),
        "frost_days": int(season_frame["frost_day"].sum()),
        "hard_freeze_days": int(season_frame["hard_freeze_day"].sum()),
        "dry_days": int(season_frame["dry_day"].sum()),
        "mean_temp_c": float(season_frame["T2M"].mean()),
        "max_temp_c": float(season_frame["T2M_MAX"].max()),
        "min_temp_c": float(season_frame["T2M_MIN"].min()),
        "max_7day_precip_mm": float(season_frame["precip_7d"].max()),
    }


def _runs(mask: pd.Series | np.ndarray) -> list[tuple[int, int]]:
    values = pd.Series(mask).fillna(False).astype(bool).to_numpy()
    result: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate(values):
        if value and start is None:
            start = index
        elif not value and start is not None:
            result.append((start, index - 1))
            start = None
    if start is not None:
        result.append((start, len(values) - 1))
    return result


def _event(
    event_type: str,
    category: str,
    panel: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    caption: str,
    *,
    short_label: str,
    priority: int,
    score: float,
    severity_value: float | None = None,
    severity_unit: str = "",
    **extra: Any,
) -> dict[str, Any]:
    start = pd.Timestamp(start).normalize()
    end = pd.Timestamp(end).normalize()
    event_id = f"{event_type}:{start:%Y%m%d}:{end:%Y%m%d}"
    record: dict[str, Any] = {
        "event_id": event_id,
        "event_type": event_type,
        "category": category,
        "panel": panel,
        "start_date": start,
        "end_date": end,
        "duration_days": int((end - start).days) + 1,
        "severity_value": severity_value,
        "severity_unit": severity_unit,
        "caption": caption,
        "short_label": short_label,
        "priority": int(priority),
        "score": float(score),
    }
    record.update(extra)
    return record


def detect_weather_events(
    frame: pd.DataFrame,
    season: SeasonWindow,
    *,
    heavy_rain_mm: float = 25.0,
    wet_spell_mm: float = 50.0,
    wet_spell_days: int = 3,
    heat_c: float = 30.0,
    heat_min_days: int = 3,
    extreme_heat_c: float = 35.0,
    frost_c: float = 0.0,
    frost_min_days: int = 2,
    hard_freeze_c: float = -5.0,
    dry_spell_days: int = 14,
    dry_day_mm: float = 1.0,
) -> list[dict[str, Any]]:
    """Detect heavy rain, wet spells, heat, frost, hard freeze, and dry spells."""
    events: list[dict[str, Any]] = []

    # Heavy-rain days.
    for _, row in frame.loc[frame["precip_daily"] >= heavy_rain_mm].iterrows():
        events.append(
            _event(
                "heavy_rain",
                "Precipitation",
                "Precipitation",
                row["date"],
                row["date"],
                f"Heavy rain {row['precip_daily']:.1f} mm on {row['date']:%b %d}.",
                short_label="Heavy rain",
                priority=31,
                score=float(row["precip_daily"]),
                severity_value=float(row["precip_daily"]),
                severity_unit="mm",
                max_daily_mm=float(row["precip_daily"]),
            )
        )

    # The single strongest wet spell in the window.
    rolling = frame["precip_daily"].rolling(wet_spell_days, min_periods=wet_spell_days).sum()
    if rolling.notna().any():
        end_index = int(rolling.idxmax())
        total = float(rolling.loc[end_index])
        if total >= wet_spell_mm:
            end = pd.Timestamp(frame.loc[end_index, "date"])
            start = end - pd.Timedelta(days=wet_spell_days - 1)
            events.append(
                _event(
                    "wet_spell",
                    "Precipitation",
                    "Precipitation",
                    start,
                    end,
                    (
                        f"Wet spell {total:.1f} mm over {wet_spell_days} days "
                        f"ending {end:%b %d}."
                    ),
                    short_label="Wet spell",
                    priority=30,
                    score=total,
                    severity_value=total,
                    severity_unit="mm",
                    total_mm=total,
                )
            )

    # Heat periods.
    heat_mask = frame["T2M_MAX"] >= heat_c
    for start_index, end_index in _runs(heat_mask):
        duration = end_index - start_index + 1
        if duration < heat_min_days:
            continue
        subset = frame.iloc[start_index : end_index + 1]
        start = pd.Timestamp(subset["date"].iloc[0])
        end = pd.Timestamp(subset["date"].iloc[-1])
        max_temp = float(subset["T2M_MAX"].max())
        extreme_days = int((subset["T2M_MAX"] >= extreme_heat_c).sum())
        caption = (
            f"{duration} consecutive days ≥{heat_c:.0f} °C, "
            f"{start:%b %d}–{end:%b %d}; max {max_temp:.1f} °C"
        )
        if extreme_days:
            caption += f" ({extreme_days} d ≥{extreme_heat_c:.0f} °C)"
        events.append(
            _event(
                "heat_period",
                "Temperature",
                "Temperature",
                start,
                end,
                caption + ".",
                short_label="Heat period",
                priority=20,
                score=duration * 10.0 + max_temp,
                severity_value=max_temp,
                severity_unit="°C",
                extreme_days=extreme_days,
            )
        )

    # Frost bookends: last spring frost and first autumn frost.
    spring = frame.loc[
        (frame["date"] < pd.Timestamp(season.start.year, 7, 1))
        & (frame["T2M_MIN"] <= frost_c)
    ]
    fall = frame.loc[
        (frame["date"] >= pd.Timestamp(season.start.year, 7, 1))
        & (frame["T2M_MIN"] <= frost_c)
    ]
    if not spring.empty and not fall.empty:
        spring_date = pd.Timestamp(spring["date"].max())
        fall_date = pd.Timestamp(fall["date"].min())
        spring_min = float(spring.loc[spring["date"] == spring_date, "T2M_MIN"].min())
        fall_min = float(fall.loc[fall["date"] == fall_date, "T2M_MIN"].min())
        events.append(
            _event(
                "frost_bookends",
                "Temperature",
                "Temperature",
                spring_date,
                fall_date,
                (
                    f"Frost bookends: last spring {spring_date:%b %d} "
                    f"({spring_min:.1f} °C); first fall {fall_date:%b %d} "
                    f"({fall_min:.1f} °C)."
                ),
                short_label="Frost bookends",
                priority=40,
                score=1.0,
                severity_value=min(spring_min, fall_min),
                severity_unit="°C",
                spring_frost_date=spring_date,
                fall_frost_date=fall_date,
                spring_frost_min_c=spring_min,
                fall_frost_min_c=fall_min,
            )
        )

    # Cold snaps of at least two days inside the season.
    frost_mask = (frame["T2M_MIN"] <= frost_c) & season.contains(frame["date"])
    for start_index, end_index in _runs(frost_mask):
        duration = end_index - start_index + 1
        if duration < frost_min_days:
            continue
        subset = frame.iloc[start_index : end_index + 1]
        start = pd.Timestamp(subset["date"].iloc[0])
        end = pd.Timestamp(subset["date"].iloc[-1])
        min_temp = float(subset["T2M_MIN"].min())
        events.append(
            _event(
                "frost_period",
                "Temperature",
                "Temperature",
                start,
                end,
                (
                    f"Frost period {duration} d ≤{frost_c:.0f} °C, "
                    f"{start:%b %d}–{end:%b %d}; min {min_temp:.1f} °C."
                ),
                short_label="Frost period",
                priority=40,
                score=duration * 5.0 + abs(min_temp),
                severity_value=min_temp,
                severity_unit="°C",
            )
        )

    # Hard freezes inside the season.
    hard_mask = (frame["T2M_MIN"] <= hard_freeze_c) & season.contains(frame["date"])
    for start_index, end_index in _runs(hard_mask):
        subset = frame.iloc[start_index : end_index + 1]
        start = pd.Timestamp(subset["date"].iloc[0])
        end = pd.Timestamp(subset["date"].iloc[-1])
        min_temp = float(subset["T2M_MIN"].min())
        events.append(
            _event(
                "hard_freeze",
                "Temperature",
                "Temperature",
                start,
                end,
                (
                    f"Hard freeze {start:%b %d}–{end:%b %d}; min {min_temp:.1f} °C."
                ),
                short_label="Hard freeze",
                priority=42,
                score=abs(min_temp),
                severity_value=min_temp,
                severity_unit="°C",
            )
        )

    # Dry spells.
    dry_mask = frame["precip_daily"] < dry_day_mm
    for start_index, end_index in _runs(dry_mask):
        duration = end_index - start_index + 1
        if duration < dry_spell_days:
            continue
        subset = frame.iloc[start_index : end_index + 1]
        start = pd.Timestamp(subset["date"].iloc[0])
        end = pd.Timestamp(subset["date"].iloc[-1])
        events.append(
            _event(
                "dry_spell",
                "Precipitation",
                "Precipitation",
                start,
                end,
                (
                    f"Dry spell {duration} d (<{dry_day_mm:.0f} mm/day), "
                    f"{start:%b %d}–{end:%b %d}."
                ),
                short_label="Dry spell",
                priority=41,
                score=float(duration),
                severity_value=float(duration),
                severity_unit="days",
            )
        )

    return events
