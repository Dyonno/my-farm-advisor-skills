"""Data-quality checks for the aligned field-year dashboard."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pandas as pd

from season import SeasonWindow

STATUS_ORDER = {"PASS": 0, "WARN": 1, "FAIL": 2}


def _check(
    name: str,
    status: str,
    detail: str,
    *,
    value: float | int | None = None,
    unit: str = "",
) -> dict[str, Any]:
    if status not in STATUS_ORDER:
        raise ValueError(f"Unknown check status: {status}")
    return {
        "check": name,
        "status": status,
        "detail": detail,
        "value": value,
        "unit": unit,
    }


def check_axis(axis: pd.Series, season: SeasonWindow) -> list[dict[str, Any]]:
    """Confirm the shared axis covers the full season."""
    start = pd.Timestamp(axis.min())
    end = pd.Timestamp(axis.max())
    covers = start <= season.start and end >= season.end
    return [
        _check(
            "Shared axis covers season",
            "PASS" if covers else "FAIL",
            (
                f"Axis {start:%Y-%m-%d} to {end:%Y-%m-%d} "
                f"({len(axis)} daily rows); season {season.start:%Y-%m-%d} "
                f"to {season.end:%Y-%m-%d}."
            ),
            value=int(len(axis)),
            unit="days",
        )
    ]


def check_weather(
    weather: pd.DataFrame,
    axis: pd.Series,
) -> list[dict[str, Any]]:
    """Check daily weather coverage, duplicates, missing values, and precipitation."""
    expected = pd.date_range(pd.Timestamp(axis.min()), pd.Timestamp(axis.max()), freq="D")
    present = set(pd.to_datetime(weather["date"]).dt.normalize())
    missing_dates = [date for date in expected if date not in present]
    duplicates = int(pd.to_datetime(weather["date"]).duplicated().sum())

    value_columns = [
        column
        for column in ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR")
        if column in weather.columns
    ]
    nan_counts = {
        column: int(weather[column].isna().sum()) for column in value_columns
    }
    total_nan = int(sum(nan_counts.values()))
    negative_precip = int((weather["PRECTOTCORR"] < 0).sum()) if "PRECTOTCORR" in weather else 0

    if missing_dates or duplicates or total_nan or negative_precip:
        if len(missing_dates) > 7 or total_nan > 7:
            coverage_status = "FAIL"
        else:
            coverage_status = "WARN"
    else:
        coverage_status = "PASS"

    checks = [
        _check(
            "Weather daily coverage",
            coverage_status,
            (
                f"{len(present)}/{len(expected)} axis days present; "
                f"{len(missing_dates)} missing; {duplicates} duplicate row(s); "
                f"{total_nan} missing value(s) across {', '.join(value_columns)}."
            ),
            value=len(present),
            unit="days",
        )
    ]
    if missing_dates:
        preview = ", ".join(date.strftime("%Y-%m-%d") for date in missing_dates[:5])
        suffix = "" if len(missing_dates) <= 5 else f" (+{len(missing_dates) - 5} more)"
        checks.append(
            _check(
                "Weather missing dates",
                "WARN" if len(missing_dates) <= 7 else "FAIL",
                f"Missing dates: {preview}{suffix}.",
                value=len(missing_dates),
                unit="days",
            )
        )
    if duplicates:
        checks.append(
            _check(
                "Weather duplicate dates",
                "WARN",
                f"{duplicates} duplicate date row(s) were ignored after the first.",
                value=duplicates,
                unit="rows",
            )
        )
    max_nan_column = max(nan_counts, key=nan_counts.get) if nan_counts else None
    if total_nan:
        checks.append(
            _check(
                "Weather missing values",
                "WARN" if total_nan <= 7 else "FAIL",
                f"{total_nan} missing values; largest column: {max_nan_column} "
                f"({nan_counts.get(max_nan_column, 0)}).",
                value=total_nan,
                unit="values",
            )
        )
    if negative_precip:
        checks.append(
            _check(
                "Precipitation sanity",
                "WARN",
                f"{negative_precip} negative daily precipitation value(s) were clipped to zero.",
                value=negative_precip,
                unit="days",
            )
        )
    return checks


def check_ndvi(
    ndvi: pd.DataFrame,
    sentinel_meta: dict[str, Any],
    season: SeasonWindow,
    *,
    gap_warn_days: int = 30,
) -> list[dict[str, Any]]:
    """Check NDVI scene count, monthly coverage, cadence, and pixel validity."""
    frame = ndvi.sort_values("date").reset_index(drop=True)
    gaps = frame["date"].diff().dt.days.dropna()
    max_gap = int(gaps.max()) if len(gaps) else 0
    gaps_over = int((gaps > gap_warn_days).sum())
    valid_mean = float(frame["valid_pct"].mean())
    valid_min = float(frame["valid_pct"].min())
    cloud_mean = float(frame["cloud_cover"].mean())
    cloud_max = float(frame["cloud_cover"].max())

    expected_months = list(range(season.start.month, season.end.month + 1))
    coverage_months = {
        int(month) for month in sentinel_meta.get("coverage_months", [])
    }
    missing_months = [month for month in expected_months if month not in coverage_months]

    checks = [
        _check(
            "NDVI scene count",
            "PASS" if len(frame) >= 6 else "WARN",
            (
                f"{len(frame)} scene(s), {frame['date'].min():%Y-%m-%d} to "
                f"{frame['date'].max():%Y-%m-%d}; "
                f"{sentinel_meta.get('coverage_status', 'unknown')} coverage."
            ),
            value=int(len(frame)),
            unit="scenes",
        ),
        _check(
            "NDVI month coverage",
            "PASS" if not missing_months else "WARN",
            (
                f"Season months present: {sorted(coverage_months & set(expected_months))}; "
                f"missing: {missing_months or 'none'}."
            ),
            value=len(missing_months),
            unit="months",
        ),
        _check(
            "NDVI cadence",
            "WARN" if max_gap > gap_warn_days else "PASS",
            (
                f"Maximum gap {max_gap} days; {gaps_over} gap(s) over "
                f"{gap_warn_days} days. Sparse seasonal sampling is expected."
            ),
            value=max_gap,
            unit="days",
        ),
        _check(
            "NDVI valid pixels",
            "PASS" if valid_mean >= 30.0 else "WARN",
            (
                f"Mean {valid_mean:.1f}% valid pixels per scene "
                f"(minimum {valid_min:.1f}%)."
            ),
            value=valid_mean,
            unit="%",
        ),
        _check(
            "NDVI cloud cover",
            "PASS" if cloud_max < 20.0 else "WARN",
            f"Mean {cloud_mean:.2f}%; maximum {cloud_max:.2f}%.",
            value=cloud_max,
            unit="%",
        ),
    ]
    return checks


def check_crop(
    crop: dict[str, Any],
    crop_join: dict[str, Any] | None,
    min_purity_pct: float,
) -> list[dict[str, Any]]:
    """Check CDL crop purity and agreement with the NDVI crop join."""
    purity = float(crop["purity_pct"])
    agreement = bool(crop.get("join_agreement"))
    checks = [
        _check(
            "CDL crop purity",
            "PASS" if purity >= min_purity_pct else "WARN",
            (
                f"{crop['crop_name']} (code {crop['crop_code']}) is "
                f"{purity:.2f}% of {crop['total_pixels']:,} CDL pixels."
            ),
            value=purity,
            unit="%",
        )
    ]
    if crop_join is None:
        checks.append(
            _check(
                "NDVI crop join",
                "WARN",
                "NDVI crop join row is missing; the CDL dominant crop was used.",
            )
        )
    else:
        checks.append(
            _check(
                "NDVI crop join",
                "PASS" if agreement else "WARN",
                (
                    f"Join says {crop_join.get('crop_name')}; CDL says "
                    f"{crop['crop_name']}. "
                    + ("They agree." if agreement else "They disagree; verify the crop label.")
                ),
            )
        )
    return checks


def summarize_checks(checks: list[dict[str, Any]]) -> dict[str, Any]:
    counts = Counter(check["status"] for check in checks)
    return {
        "total": len(checks),
        "pass": int(counts.get("PASS", 0)),
        "warn": int(counts.get("WARN", 0)),
        "fail": int(counts.get("FAIL", 0)),
        "warnings": [
            check["check"] for check in checks if check["status"] in {"WARN", "FAIL"}
        ],
    }
