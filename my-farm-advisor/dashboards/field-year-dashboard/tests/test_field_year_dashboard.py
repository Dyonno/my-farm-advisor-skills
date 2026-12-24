"""Unit tests for the field-year dashboard metrics.

Run with the runtime virtualenv, which has pandas/numpy but not necessarily
pytest:

    "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \
      discover -s my-farm-advisor/dashboards/field-year-dashboard/tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import checks  # noqa: E402
import ndvi_metrics  # noqa: E402
import season as season_module  # noqa: E402
import weather_metrics  # noqa: E402


def _year_weather(year: int = 2021) -> pd.DataFrame:
    dates = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    frame = pd.DataFrame(
        {
            "date": dates,
            "T2M": 15.0,
            "T2M_MAX": 25.0,
            "T2M_MIN": 5.0,
            "PRECTOTCORR": 0.0,
            "ALLSKY_SFC_SW_DWN": 15.0,
            "RH2M": 65.0,
            "WS10M": 3.0,
        }
    )
    frame.loc[frame["date"] == pd.Timestamp(year, 4, 22), "T2M_MIN"] = -0.8
    frame.loc[frame["date"] == pd.Timestamp(year, 10, 23), "T2M_MIN"] = -1.4
    return frame


def _ndvi_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(["2021-05-01", "2021-07-01", "2021-09-01"]),
            "ndvi": [0.20, 0.80, 0.60],
            "cloud_cover": [1.0, 2.0, 3.0],
            "valid_pct": [99.0, 98.0, 97.0],
        }
    )


class SeasonTests(unittest.TestCase):
    def test_detects_frost_free_window(self) -> None:
        window = season_module.detect_frost_free_season(_year_weather(), 2021)
        self.assertEqual(window.mode, "frost")
        self.assertEqual(window.start, pd.Timestamp("2021-04-22"))
        self.assertEqual(window.end, pd.Timestamp("2021-10-23"))
        self.assertEqual(window.days, 185)

    def test_shared_axis_keeps_observed_and_display_separate(self) -> None:
        weather = _year_weather()
        ndvi = _ndvi_frame()
        window = season_module.detect_frost_free_season(weather, 2021)
        aligned = season_module.build_shared_axis(weather, ndvi, window)

        self.assertEqual(aligned["date"].min(), pd.Timestamp("2021-04-22"))
        self.assertEqual(aligned["date"].max(), pd.Timestamp("2021-10-23"))
        self.assertEqual(len(aligned), 185)

        observed = aligned.loc[aligned["ndvi_observed"].notna()]
        self.assertEqual(list(observed["date"]), list(ndvi["date"]))
        self.assertAlmostEqual(
            float(aligned.loc[aligned["date"] == pd.Timestamp("2021-07-01"), "ndvi_display"].iloc[0]),
            0.80,
        )
        self.assertTrue(
            np.isnan(
                aligned.loc[
                    aligned["date"] == pd.Timestamp("2021-04-25"), "ndvi_display"
                ].iloc[0]
            )
        )


class WeatherMetricTests(unittest.TestCase):
    def test_gdd_clips_and_resets_at_season_start(self) -> None:
        frame = pd.DataFrame(
            {
                "date": pd.to_datetime(["2021-04-01", "2021-04-02", "2021-04-03"]),
                "T2M_MAX": [20.0, 40.0, 5.0],
                "T2M_MIN": [0.0, 20.0, -5.0],
                "PRECTOTCORR": [0.0, 0.0, 0.0],
            }
        )
        result = weather_metrics.add_daily_metrics(
            frame, season_start=pd.Timestamp("2021-04-02")
        )
        self.assertEqual(result["gdd"].tolist(), [0.0, 20.0, 0.0])
        self.assertEqual(result["gdd_cumulative"].tolist(), [0.0, 20.0, 20.0])

    def test_detects_heat_wet_spell_and_frost_bookends(self) -> None:
        weather = _year_weather()
        window = season_module.detect_frost_free_season(weather, 2021)
        weather.loc[
            (weather["date"] >= "2021-06-03") & (weather["date"] <= "2021-06-05"),
            "T2M_MAX",
        ] = 31.0
        weather.loc[
            (weather["date"] >= "2021-08-27") & (weather["date"] <= "2021-08-29"),
            "PRECTOTCORR",
        ] = 20.0

        metrics = weather_metrics.add_daily_metrics(
            weather, season_start=window.start
        )
        events = weather_metrics.detect_weather_events(metrics, window)
        types = {event["event_type"] for event in events}

        self.assertIn("heat_period", types)
        self.assertIn("wet_spell", types)
        self.assertIn("frost_bookends", types)

        heat = next(event for event in events if event["event_type"] == "heat_period")
        self.assertEqual(heat["duration_days"], 3)
        self.assertAlmostEqual(heat["severity_value"], 31.0)

        wet = next(event for event in events if event["event_type"] == "wet_spell")
        self.assertAlmostEqual(wet["total_mm"], 60.0)

        frost = next(
            event for event in events if event["event_type"] == "frost_bookends"
        )
        self.assertEqual(frost["spring_frost_date"], pd.Timestamp("2021-04-22"))
        self.assertEqual(frost["fall_frost_date"], pd.Timestamp("2021-10-23"))


class NdviMetricTests(unittest.TestCase):
    def test_detects_greenup_peak_and_senescence_from_observed_scenes(self) -> None:
        events = ndvi_metrics.detect_ndvi_events(_ndvi_frame(), min_delta=0.15)
        by_type = {event["event_type"]: event for event in events}

        self.assertEqual(set(by_type), {"ndvi_greenup", "ndvi_peak", "ndvi_senescence"})
        self.assertAlmostEqual(by_type["ndvi_greenup"]["delta_ndvi"], 0.60)
        self.assertEqual(by_type["ndvi_peak"]["end_date"], pd.Timestamp("2021-07-01"))
        self.assertAlmostEqual(by_type["ndvi_senescence"]["delta_ndvi"], -0.20)

    def test_gap_summary_reports_sparse_cadence(self) -> None:
        summary = ndvi_metrics.ndvi_gap_summary(_ndvi_frame(), gap_warn_days=30)
        self.assertEqual(summary["scene_count"], 3)
        self.assertEqual(summary["max_gap_days"], 62)
        self.assertEqual(summary["gaps_over_threshold"], 2)


class CheckTests(unittest.TestCase):
    def test_axis_and_weather_checks(self) -> None:
        weather = _year_weather()
        window = season_module.detect_frost_free_season(weather, 2021)
        axis = pd.date_range(window.start, window.end, freq="D")

        axis_checks = checks.check_axis(pd.Series(axis), window)
        self.assertEqual(axis_checks[0]["status"], "PASS")

        weather_checks = checks.check_weather(weather, pd.Series(axis))
        self.assertEqual(weather_checks[0]["status"], "PASS")

        trimmed = weather.loc[weather["date"] != pd.Timestamp("2021-06-15")]
        trimmed_checks = checks.check_weather(trimmed, pd.Series(axis))
        self.assertEqual(trimmed_checks[0]["status"], "WARN")
        self.assertIn(
            "Weather missing dates", {check["check"] for check in trimmed_checks}
        )

    def test_summarize_counts(self) -> None:
        summary = checks.summarize_checks(
            [
                {"check": "a", "status": "PASS"},
                {"check": "b", "status": "WARN"},
                {"check": "c", "status": "FAIL"},
            ]
        )
        self.assertEqual(summary["pass"], 1)
        self.assertEqual(summary["warn"], 1)
        self.assertEqual(summary["fail"], 1)
        self.assertEqual(summary["warnings"], ["b", "c"])


if __name__ == "__main__":
    unittest.main()
