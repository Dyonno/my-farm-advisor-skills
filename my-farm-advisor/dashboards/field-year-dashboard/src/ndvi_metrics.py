"""Observed NDVI change events and sparse-cadence diagnostics."""

from __future__ import annotations

from typing import Any

import pandas as pd


def _event(
    event_type: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    caption: str,
    *,
    short_label: str,
    priority: int,
    score: float,
    **extra: Any,
) -> dict[str, Any]:
    start = pd.Timestamp(start).normalize()
    end = pd.Timestamp(end).normalize()
    event_id = f"{event_type}:{start:%Y%m%d}:{end:%Y%m%d}"
    record: dict[str, Any] = {
        "event_id": event_id,
        "event_type": event_type,
        "category": "NDVI",
        "panel": "NDVI",
        "start_date": start,
        "end_date": end,
        "duration_days": int((end - start).days) + 1,
        "severity_value": None,
        "severity_unit": "NDVI",
        "caption": caption,
        "short_label": short_label,
        "priority": int(priority),
        "score": float(score),
    }
    record.update(extra)
    return record


def detect_ndvi_events(
    ndvi: pd.DataFrame,
    *,
    min_delta: float = 0.15,
) -> list[dict[str, Any]]:
    """Detect the largest observed green-up, seasonal peak, and senescence drop."""
    frame = ndvi.sort_values("date").reset_index(drop=True).copy()
    if len(frame) < 2:
        return []

    frame["delta"] = frame["ndvi"].diff()
    frame["days"] = frame["date"].diff().dt.days
    events: list[dict[str, Any]] = []

    green_index = int(frame["delta"].idxmax())
    green_delta = frame.loc[green_index, "delta"]
    if pd.notna(green_delta) and float(green_delta) >= min_delta:
        start = pd.Timestamp(frame.loc[green_index - 1, "date"])
        end = pd.Timestamp(frame.loc[green_index, "date"])
        start_value = float(frame.loc[green_index - 1, "ndvi"])
        end_value = float(frame.loc[green_index, "ndvi"])
        gap_days = int(frame.loc[green_index, "days"])
        events.append(
            _event(
                "ndvi_greenup",
                start,
                end,
                (
                    f"NDVI +{float(green_delta):.2f}: {start_value:.2f} → "
                    f"{end_value:.2f}, {start:%b %d} → {end:%b %d} "
                    f"({gap_days} d gap)."
                ),
                short_label="NDVI green-up",
                priority=10,
                score=float(green_delta),
                delta_ndvi=float(green_delta),
                start_ndvi=start_value,
                end_ndvi=end_value,
                gap_days=gap_days,
            )
        )

    senescence_index = int(frame["delta"].idxmin())
    senescence_delta = frame.loc[senescence_index, "delta"]
    if pd.notna(senescence_delta) and float(senescence_delta) <= -min_delta:
        start = pd.Timestamp(frame.loc[senescence_index - 1, "date"])
        end = pd.Timestamp(frame.loc[senescence_index, "date"])
        start_value = float(frame.loc[senescence_index - 1, "ndvi"])
        end_value = float(frame.loc[senescence_index, "ndvi"])
        gap_days = int(frame.loc[senescence_index, "days"])
        events.append(
            _event(
                "ndvi_senescence",
                start,
                end,
                (
                    f"NDVI −{abs(float(senescence_delta)):.2f}: "
                    f"{start_value:.2f} → {end_value:.2f}, "
                    f"{start:%b %d} → {end:%b %d} ({gap_days} d gap)."
                ),
                short_label="NDVI senescence",
                priority=12,
                score=abs(float(senescence_delta)),
                delta_ndvi=float(senescence_delta),
                start_ndvi=start_value,
                end_ndvi=end_value,
                gap_days=gap_days,
            )
        )

    peak_index = int(frame["ndvi"].idxmax())
    peak = frame.loc[peak_index]
    events.append(
        _event(
            "ndvi_peak",
            pd.Timestamp(peak["date"]),
            pd.Timestamp(peak["date"]),
            f"Peak NDVI {float(peak['ndvi']):.2f} on {pd.Timestamp(peak['date']):%b %d}.",
            short_label="NDVI peak",
            priority=11,
            score=float(peak["ndvi"]),
            peak_ndvi=float(peak["ndvi"]),
        )
    )

    return events


def ndvi_gap_summary(
    ndvi: pd.DataFrame,
    *,
    gap_warn_days: int = 30,
) -> dict[str, Any]:
    """Describe scene cadence and valid-pixel coverage."""
    frame = ndvi.sort_values("date").reset_index(drop=True)
    gaps = frame["date"].diff().dt.days.dropna()
    return {
        "scene_count": int(len(frame)),
        "first_scene": str(frame["date"].min().date()),
        "last_scene": str(frame["date"].max().date()),
        "span_days": int((frame["date"].max() - frame["date"].min()).days),
        "max_gap_days": int(gaps.max()) if len(gaps) else 0,
        "gaps_over_threshold": int((gaps > gap_warn_days).sum()),
        "gap_days": [int(value) for value in gaps.tolist()],
        "valid_pct_mean": float(frame["valid_pct"].mean()),
        "valid_pct_min": float(frame["valid_pct"].min()),
        "cloud_cover_mean_pct": float(frame["cloud_cover"].mean()),
        "cloud_cover_max_pct": float(frame["cloud_cover"].max()),
    }
