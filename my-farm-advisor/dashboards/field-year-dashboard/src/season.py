"""Growing-season window detection and the shared daily date axis."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class SeasonWindow:
    """A closed date interval for the selected growing season."""

    start: pd.Timestamp
    end: pd.Timestamp
    mode: str
    last_spring_frost: pd.Timestamp | None = None
    first_fall_frost: pd.Timestamp | None = None

    @property
    def span_days(self) -> int:
        return int((self.end - self.start).days)

    @property
    def days(self) -> int:
        return self.span_days + 1

    def contains(self, values: pd.Series) -> pd.Series:
        return (values >= self.start) & (values <= self.end)


def fixed_season(
    year: int,
    start_month: int = 4,
    start_day: int = 1,
    end_month: int = 9,
    end_day: int = 30,
) -> SeasonWindow:
    """Return a predictable fixed agronomic window."""
    return SeasonWindow(
        start=pd.Timestamp(year, start_month, start_day),
        end=pd.Timestamp(year, end_month, end_day),
        mode="fixed",
    )


def detect_frost_free_season(
    weather: pd.DataFrame,
    year: int,
    *,
    frost_c: float = 0.0,
    split_month: int = 7,
) -> SeasonWindow:
    """Detect a Northern-Hemisphere frost-free window from daily minima.

    The season starts after the last spring day at or below ``frost_c`` and ends
    at the first autumn day at or below ``frost_c``. If either boundary is
    missing, or the order is invalid, the workflow falls back to Apr 1-Sep 30.
    """
    frame = weather.copy()
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame = frame.loc[frame["date"].dt.year == year]
    if frame.empty:
        return fixed_season(year)

    split = pd.Timestamp(year, split_month, 1)
    spring = frame.loc[
        (frame["date"] < split) & (frame["T2M_MIN"] <= frost_c), "date"
    ]
    fall = frame.loc[
        (frame["date"] >= split) & (frame["T2M_MIN"] <= frost_c), "date"
    ]
    last_spring = spring.max().normalize() if not spring.empty else None
    first_fall = fall.min().normalize() if not fall.empty else None

    if (
        last_spring is not None
        and first_fall is not None
        and last_spring < first_fall
    ):
        return SeasonWindow(
            start=last_spring,
            end=first_fall,
            mode="frost",
            last_spring_frost=last_spring,
            first_fall_frost=first_fall,
        )

    fallback = fixed_season(year)
    return SeasonWindow(
        start=fallback.start,
        end=fallback.end,
        mode="frost-fallback",
        last_spring_frost=last_spring,
        first_fall_frost=first_fall,
    )


def build_shared_axis(
    weather: pd.DataFrame,
    ndvi: pd.DataFrame,
    season: SeasonWindow,
) -> pd.DataFrame:
    """Build one daily frame spanning the season and every observed NDVI date.

    Observed NDVI is kept on scene dates only. ``ndvi_display`` is a linear
    interpolation for plotting; callers must not use it for event detection or
    statistics.
    """
    weather = weather.copy()
    weather["date"] = pd.to_datetime(weather["date"]).dt.normalize()
    ndvi = ndvi.copy()
    ndvi["date"] = pd.to_datetime(ndvi["date"]).dt.normalize()

    axis_start = min(season.start, ndvi["date"].min())
    axis_end = max(season.end, ndvi["date"].max())
    axis = pd.date_range(axis_start, axis_end, freq="D")
    frame = pd.DataFrame({"date": axis})

    weather_columns = [column for column in weather.columns if column != "date"]
    frame = frame.merge(
        weather.drop_duplicates("date")[["date", *weather_columns]],
        on="date",
        how="left",
    )

    observed = ndvi[["date", "ndvi"]].rename(columns={"ndvi": "ndvi_observed"})
    frame = frame.merge(observed, on="date", how="left")

    x = ndvi["date"].map(lambda value: value.toordinal()).to_numpy(dtype=float)
    y = ndvi["ndvi"].to_numpy(dtype=float)
    xi = frame["date"].map(lambda value: value.toordinal()).to_numpy(dtype=float)
    display = np.interp(xi, x, y)
    outside = (frame["date"] < ndvi["date"].min()) | (frame["date"] > ndvi["date"].max())
    display[outside.to_numpy()] = np.nan
    frame["ndvi_display"] = display

    frame["in_season"] = season.contains(frame["date"])
    frame["month"] = frame["date"].dt.month
    frame["doy"] = frame["date"].dt.day_of_year
    frame["year"] = frame["date"].dt.year
    return frame
