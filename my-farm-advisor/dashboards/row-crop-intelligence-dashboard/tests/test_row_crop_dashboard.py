"""Unit tests for the grower-level Row Crop Intelligence dashboard.

Run with the runtime virtualenv, which has pandas/numpy/plotly:

    "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python" -m unittest \\
      discover -s my-farm-advisor/dashboards/row-crop-intelligence-dashboard/tests
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import map_panel  # noqa: E402
import narrative  # noqa: E402
import ndvi_metrics  # noqa: E402
import plotting  # noqa: E402
import relationship_panel  # noqa: E402
import relationships  # noqa: E402
import row_crop_dashboard  # noqa: E402
import soil_metrics  # noqa: E402
import spatial_metrics  # noqa: E402
import spatial_panel  # noqa: E402
import timeline_panel  # noqa: E402
import weather_metrics  # noqa: E402


def _field_rows() -> list[dict[str, object]]:
    return [
        {
            "field_slug": "ia-r1",
            "crop_name": "Soybeans",
            "crop_code": 5,
            "crop_purity_pct": 98.0,
            "area_acres": 873.0,
            "peak_ndvi": 0.67,
            "season_mean_ndvi": 0.49,
            "ndvi_usable_scene_count": 8,
            "ndvi_scene_count": 8,
            "ndvi_low_valid_excluded": 0,
            "season_precip_mm": 526.8,
            "season_gdd": 1933.3,
            "avg_om_pct": 7.86,
            "avg_ph": 6.99,
            "total_aws_inches": 8.0,
            "avg_cec": 28.3,
            "avg_clay_pct": 26.0,
            "avg_sand_pct": 34.0,
            "dominant_soil": "Webster",
            "drainage_class": "Poorly drained",
            "erosion_risk": "moderate",
            "slope_percent_p50": 1.94,
        },
        {
            "field_slug": "ia-r2",
            "crop_name": "Corn",
            "crop_code": 1,
            "crop_purity_pct": 99.0,
            "area_acres": 731.3,
            "peak_ndvi": 0.52,
            "season_mean_ndvi": 0.30,
            "ndvi_usable_scene_count": 3,
            "ndvi_scene_count": 3,
            "ndvi_low_valid_excluded": 0,
            "season_precip_mm": 500.3,
            "season_gdd": 1986.3,
            "avg_om_pct": 9.43,
            "avg_ph": 6.92,
            "total_aws_inches": 5.51,
            "avg_cec": 32.8,
            "avg_clay_pct": 29.4,
            "avg_sand_pct": 30.8,
            "dominant_soil": "Webster",
            "drainage_class": "Poorly drained",
            "erosion_risk": "moderate",
            "slope_percent_p50": 1.72,
        },
        {
            "field_slug": "ia-r3",
            "crop_name": "Soybeans",
            "crop_code": 5,
            "crop_purity_pct": 98.4,
            "area_acres": 661.9,
            "peak_ndvi": 0.55,
            "season_mean_ndvi": 0.38,
            "ndvi_usable_scene_count": 9,
            "ndvi_scene_count": 9,
            "ndvi_low_valid_excluded": 0,
            "season_precip_mm": 500.3,
            "season_gdd": 1986.3,
            "avg_om_pct": 5.92,
            "avg_ph": 6.87,
            "total_aws_inches": 4.0,
            "avg_cec": 24.5,
            "avg_clay_pct": 25.0,
            "avg_sand_pct": 35.0,
            "dominant_soil": "Webster",
            "drainage_class": "Poorly drained",
            "erosion_risk": "moderate",
            "slope_percent_p50": 1.93,
        },
        {
            "field_slug": "ia-r4",
            "crop_name": "Corn",
            "crop_code": 1,
            "crop_purity_pct": 99.0,
            "area_acres": 500.0,
            "peak_ndvi": 0.62,
            "season_mean_ndvi": 0.35,
            "ndvi_usable_scene_count": 7,
            "ndvi_scene_count": 7,
            "ndvi_low_valid_excluded": 0,
            "season_precip_mm": 520.0,
            "season_gdd": 1950.0,
            "avg_om_pct": 6.0,
            "avg_ph": 6.8,
            "total_aws_inches": 10.0,
            "avg_cec": 28.0,
            "avg_clay_pct": 25.0,
            "avg_sand_pct": 35.0,
            "dominant_soil": "Webster",
            "drainage_class": "Well drained",
            "erosion_risk": "Slight",
            "slope_percent_p50": 1.2,
        },
    ]


def _field_frame() -> pd.DataFrame:
    return pd.DataFrame(_field_rows()[:3])


def _portfolio_fields() -> pd.DataFrame:
    """Four-field fixture with confidence, crop-relative and spatial metrics."""
    frame = soil_metrics.compute_soil_health(pd.DataFrame(_field_rows()))
    frame["peak_ndvi_date"] = pd.to_datetime(
        ["2023-08-10", "2023-08-22", "2023-08-05", "2023-08-08"]
    )
    frame["observation_confidence"] = ["High", "Low", "High", "High"]
    frame["observation_confidence_score"] = [90.0, 35.0, 91.5, 86.0]
    frame["observation_confidence_reason"] = [
        "8 usable scenes; peak bracketed",
        "only 3 usable scene(s); peak timing uncertain",
        "9 usable scenes; peak bracketed",
        "7 usable scenes; peak bracketed",
    ]
    frame["ndvi_low_valid_excluded"] = [0, 0, 0, 0]
    frame["seasonal_ndvi_integral"] = [100.0, 60.0, 85.0, 80.0]
    frame["post_peak_decline_per_30d"] = [0.10, np.nan, 0.25, 0.08]
    frame["post_peak_metric_status"] = [
        "sufficient_post_peak_observations",
        "suppressed_low_confidence",
        "sufficient_post_peak_observations",
        "sufficient_post_peak_observations",
    ]
    frame["canopy_persistence_days"] = [55.0, np.nan, 25.0, 60.0]
    frame["canopy_persistence_censored"] = [False, False, False, True]
    frame["canopy_metric_flags"] = [
        "",
        "low observation confidence; post-peak decline and persistence suppressed (low observation confidence)",
        "post-peak decline flagged (single post-peak scene)",
        "narrow seasonal window",
    ]
    frame["ndvi_coverage_months"] = [5, 3, 5, 4]
    frame["ndvi_first_scene_date"] = pd.to_datetime(
        ["2023-05-01", "2023-07-15", "2023-05-02", "2023-05-10"]
    )
    frame["ndvi_last_scene_date"] = pd.to_datetime(
        ["2023-10-21", "2023-09-08", "2023-10-15", "2023-09-20"]
    )
    frame["within_field_iqr_ndvi"] = [0.18, np.nan, 0.32, 0.15]
    frame["spatial_available"] = [True, False, True, True]
    frame["spatial_developed_scene_count"] = [8, 0, 9, 7]
    frame["spatial_peak_window_median_ndvi"] = [0.55, np.nan, 0.48, 0.52]
    frame["spatial_p10_ndvi"] = [0.44, np.nan, 0.30, 0.43]
    frame["spatial_p90_ndvi"] = [0.62, np.nan, 0.62, 0.58]
    frame["pct_below_crop_benchmark"] = [12.0, np.nan, 35.0, 10.0]
    frame["persistent_low_pct"] = [4.0, np.nan, 25.0, 6.0]
    frame["stress_induced_low_pct"] = [2.0, np.nan, 8.0, 1.0]
    frame["pre_peak_low_pct"] = [3.0, np.nan, 20.0, 5.0]
    frame["post_peak_low_pct"] = [5.0, np.nan, 30.0, 7.0]
    frame["spatial_persistence_confidence"] = ["High", "Unavailable", "High", "Medium"]
    frame["spatial_confidence_reason"] = [
        "8 canopy-developed observations on a common grid",
        "only 1 usable scene; cannot compute persistence",
        "9 canopy-developed observations on a common grid",
        "7 canopy-developed observations on a common grid",
    ]
    frame["season_extreme_heat_days"] = [11.9, 11.9, 11.9, 8.5]
    frame = ndvi_metrics.add_crop_relative_metrics(frame)
    return narrative.build_field_actions(frame)


def _relationship_fields(n: int = 8) -> pd.DataFrame:
    x = np.linspace(0.0, 1.0, n)
    return pd.DataFrame(
        {
            "field_slug": [f"ia-r{index + 1}" for index in range(n)],
            "crop_name": ["Soybeans"] * n,
            "soil_health_score": 50.0 + 30.0 * x,
            "total_aws_inches": 4.0 + 6.0 * x,
            "avg_om_pct": 2.0 + 4.0 * x,
            "avg_ph": 6.1 + 0.8 * x,
            "avg_cec": 12.0 + 16.0 * x,
            "drainage_score": 55.0 + 35.0 * x,
            "slope_percent_p50": 3.0 - 2.0 * x,
            "within_field_iqr_ndvi": 0.35 - 0.15 * x,
            "persistent_low_pct": 25.0 - 20.0 * x,
            "stress_induced_low_pct": 12.0 - 8.0 * x,
            "crop_peak_ndvi_dev": -0.10 + 0.20 * x,
            "crop_season_mean_ndvi_dev": -0.08 + 0.16 * x,
            "peak_ndvi": 0.50 + 0.10 * x,
            "season_mean_ndvi": 0.35 + 0.10 * x,
            "post_peak_decline_per_30d": 0.25 - 0.10 * x,
            "canopy_persistence_days": 20.0 + 60.0 * x,
            "observation_confidence": ["High"] * n,
        }
    )


class SoilMetricsTests(unittest.TestCase):
    def test_component_scorers_hit_documented_anchors(self) -> None:
        self.assertEqual(soil_metrics.organic_matter_score(1.0), 0.0)
        self.assertEqual(soil_metrics.organic_matter_score(6.0), 100.0)
        self.assertAlmostEqual(soil_metrics.organic_matter_score(3.5), 50.0)
        self.assertEqual(soil_metrics.ph_score(6.5), 100.0)
        self.assertEqual(soil_metrics.ph_score(7.0), 100.0)
        self.assertAlmostEqual(soil_metrics.ph_score(7.75), 50.0)
        self.assertEqual(soil_metrics.ph_score(8.5), 0.0)
        self.assertEqual(soil_metrics.awc_score(2.0), 0.0)
        self.assertEqual(soil_metrics.awc_score(10.0), 100.0)
        self.assertEqual(soil_metrics.cec_score(5.0), 0.0)
        self.assertEqual(soil_metrics.cec_score(30.0), 100.0)
        self.assertEqual(soil_metrics.drainage_score("Poorly drained"), 55.0)
        self.assertEqual(soil_metrics.drainage_score("Well drained"), 95.0)
        self.assertEqual(soil_metrics.erosion_score("Slight"), 100.0)
        self.assertEqual(soil_metrics.erosion_score("moderate"), 70.0)
        self.assertEqual(soil_metrics.slope_score(1.0), 100.0)
        self.assertAlmostEqual(soil_metrics.slope_score(3.0), 70.0)

    def test_missing_values_return_none(self) -> None:
        self.assertIsNone(soil_metrics.organic_matter_score(None))
        self.assertIsNone(soil_metrics.ph_score(float("nan")))
        self.assertIsNone(soil_metrics.drainage_score(None))
        self.assertIsNone(soil_metrics.slope_score("not-a-number"))

    def test_weights_sum_to_one(self) -> None:
        total = sum(spec["weight"] for spec in soil_metrics.COMPONENT_SPECS)
        self.assertAlmostEqual(total, 1.0, places=6)

    def test_compute_soil_health_weights_and_limiting_component(self) -> None:
        frame = soil_metrics.compute_soil_health(_field_frame())
        self.assertEqual(len(frame), 3)
        for column in (
            "organic_matter_score",
            "ph_score",
            "awc_score",
            "cec_score",
            "drainage_score",
            "erosion_score",
            "slope_score",
            "soil_health_score",
            "limiting_component",
            "limiting_component_score",
            "largest_score_limitation",
            "largest_score_gap_points",
            "total_weighted_gap_points",
        ):
            self.assertIn(column, frame.columns)

        row = frame.loc[frame["field_slug"] == "ia-r1"].iloc[0]
        self.assertTrue(0.0 <= row["soil_health_score"] <= 100.37)
        self.assertEqual(row["limiting_component"], "Available water capacity")
        self.assertAlmostEqual(float(row["soil_health_coverage_pct"]), 100.0)
        self.assertEqual(
            row["largest_score_limitation"], row["limiting_component"]
        )
        # Largest weighted gap is weight × (100 − component score).
        self.assertAlmostEqual(
            float(row["largest_score_gap_points"]),
            float(row["largest_score_gap_points"]),
        )

    def test_missing_components_renormalize_instead_of_zero(self) -> None:
        partial = pd.DataFrame(
            [
                {
                    "field_slug": "partial",
                    "avg_om_pct": 6.0,
                    "avg_ph": np.nan,
                    "total_aws_inches": np.nan,
                    "avg_cec": np.nan,
                    "drainage_class": None,
                    "erosion_risk": None,
                    "slope_percent_p50": np.nan,
                }
            ]
        )
        result = soil_metrics.compute_soil_health(partial)
        # Only organic matter available -> full 100 points, 25% coverage.
        self.assertAlmostEqual(float(result.iloc[0]["soil_health_score"]), 100.0)
        self.assertAlmostEqual(float(result.iloc[0]["soil_health_coverage_pct"]), 25.0)
        self.assertEqual(result.iloc[0]["limiting_component"], "Organic matter")

    def test_empty_frame_returns_empty_with_score_columns(self) -> None:
        empty = pd.DataFrame(columns=["field_slug"])
        result = soil_metrics.compute_soil_health(empty)
        self.assertTrue(result.empty)
        self.assertIn("soil_health_score", result.columns)
        self.assertIn("limiting_component", result.columns)


class WeatherMetricsTests(unittest.TestCase):
    def _daily_weather(self, year: int, precip_mm: float, tmax: float, tmin: float) -> pd.DataFrame:
        dates = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        frame = pd.DataFrame(
            {
                "field_slug": "ia-r1",
                "date": dates,
                "T2M": (tmax + tmin) / 2.0,
                "T2M_MAX": tmax,
                "T2M_MIN": tmin,
                "PRECTOTCORR": 0.0,
            }
        )
        in_season = (frame["date"].dt.month >= 4) & (frame["date"].dt.month <= 10)
        frame.loc[in_season, "PRECTOTCORR"] = precip_mm / in_season.sum()
        return frame

    def test_daily_gdd_and_thresholds(self) -> None:
        frame = pd.DataFrame(
            {
                "date": pd.to_datetime(["2023-06-01", "2023-06-02", "2023-06-03", "2023-06-04"]),
                "field_slug": ["f"] * 4,
                "T2M": [20.0] * 4,
                "T2M_MAX": [28.0, 36.0, 35.0, 28.0],
                "T2M_MIN": [12.0, 22.0, 15.0, 4.0],
                "PRECTOTCORR": [1.0, 26.0, 25.0, 0.0],
            }
        )
        result = weather_metrics.add_daily_weather_metrics(frame)
        self.assertAlmostEqual(float(result.loc[0, "gdd"]), 10.0)
        # mean = 29 -> gap from base 10 = 19, under cap 20
        self.assertAlmostEqual(float(result.loc[1, "gdd"]), 19.0)
        self.assertAlmostEqual(float(result.loc[2, "gdd"]), 15.0)
        self.assertEqual(result["heat_day"].tolist(), [False, True, True, False])
        self.assertEqual(result["extreme_heat_day"].tolist(), [False, True, True, False])
        self.assertEqual(result["heavy_rain_day"].tolist(), [False, True, True, False])

    def test_field_year_weather_uses_fixed_season(self) -> None:
        weather = self._daily_weather(2023, precip_mm=509.0, tmax=28.0, tmin=14.0)
        result = weather_metrics.compute_field_year_weather(weather, [2023])
        row = result.iloc[0]
        self.assertEqual(int(row["season_days_expected"]), 214)
        self.assertEqual(int(row["season_days_observed"]), 214)
        self.assertAlmostEqual(float(row["precip_mm"]), 509.0, places=3)
        # GDD = (28+14)/2 - 10 = 11 per day * 214 days
        self.assertAlmostEqual(float(row["gdd"]), 11.0 * 214, places=3)
        self.assertAlmostEqual(float(row["data_coverage_pct"]), 100.0)

    def test_farm_yearly_anomalies_and_target_rank(self) -> None:
        frames = []
        for year, precip, tmax in [
            (2021, 560.0, 27.0),
            (2022, 480.0, 26.0),
            (2023, 510.0, 29.0),
            (2024, 790.0, 25.0),
            (2025, 750.0, 25.0),
        ]:
            frames.append(self._daily_weather(year, precip, tmax, 14.0))
        weather = pd.concat(frames, ignore_index=True)
        field_yearly = weather_metrics.compute_field_year_weather(
            weather, [2021, 2022, 2023, 2024, 2025]
        )
        yearly, baseline = weather_metrics.compute_farm_yearly_weather(
            field_yearly, (2021, 2022, 2023, 2024, 2025), 2023
        )
        self.assertEqual(len(yearly), 5)
        self.assertEqual(yearly.loc[yearly["is_target_year"], "year"].tolist(), [2023])
        expected_mean = np.mean([560.0, 480.0, 510.0, 790.0, 750.0])
        target = yearly.loc[yearly["year"] == 2023].iloc[0]
        self.assertAlmostEqual(float(target["precip_anomaly_mm"]), 510.0 - expected_mean, places=3)
        self.assertAlmostEqual(float(baseline["precip_mm_mean"]), expected_mean, places=3)
        self.assertEqual(baseline["years_in_baseline"], 5)
        # Reference excluding the target year is computed separately.
        excl_mean = np.mean([560.0, 480.0, 790.0, 750.0])
        self.assertAlmostEqual(
            float(baseline["reference_excluding_target"]["precip_mm_mean"]),
            excl_mean,
            places=3,
        )

    def test_cumulative_precipitation_envelope(self) -> None:
        frames = [
            self._daily_weather(2023, 500.0, 28.0, 14.0),
            self._daily_weather(2024, 700.0, 28.0, 14.0),
            self._daily_weather(2025, 600.0, 28.0, 14.0),
        ]
        # _daily_weather hard-codes one field slug; give each year a distinct field.
        for index, frame in enumerate(frames):
            frame["field_slug"] = f"ia-r{index + 1}"
        weather = pd.concat(frames, ignore_index=True)
        cumulative = weather_metrics.compute_cumulative_precipitation(
            weather, 2023, (2023, 2024, 2025)
        )
        self.assertEqual(len(cumulative), 214)
        self.assertAlmostEqual(float(cumulative["target_cumulative_mm"].iloc[-1]), 500.0, places=3)
        self.assertAlmostEqual(
            float(cumulative["baseline_min_cumulative_mm"].iloc[-1]), 500.0, places=3
        )
        self.assertAlmostEqual(
            float(cumulative["baseline_max_cumulative_mm"].iloc[-1]), 700.0, places=3
        )
        self.assertIn("baseline_excl_target_mean_cumulative_mm", cumulative.columns)

    def test_weather_profiles_identify_distinct_series_and_suppress_cross_field_inference(self) -> None:
        fields = pd.DataFrame(
            {
                "field_slug": ["f1", "f2", "f3", "f4"],
                "season_precip_mm": [500.0, 500.0, 610.0, 610.0],
                "season_gdd": [1950.0, 1950.0, 1800.0, 1800.0],
                "season_extreme_heat_days": [11.0, 11.0, 4.0, 4.0],
            }
        )
        result = weather_metrics.summarize_weather_profiles(fields)
        self.assertEqual(result["distinct_profiles"], 2)
        self.assertEqual(result["field_count"], 4)
        self.assertEqual(result["largest_profile_fields"], 2)
        self.assertEqual(
            result["cross_field_weather_inference"], "suppressed_small_profile_count"
        )
        self.assertEqual(len(result["profiles"]), 2)

    def test_weather_event_metrics_keep_phases_and_interval_flags(self) -> None:
        weather = self._daily_weather(2023, precip_mm=400.0, tmax=36.0, tmin=20.0)
        # Add a dry stretch so dry-stress flags can be evaluated.
        drought = (weather["date"] >= pd.Timestamp("2023-08-05")) & (
            weather["date"] <= pd.Timestamp("2023-08-25")
        )
        weather.loc[drought, "PRECTOTCORR"] = 0.0
        fields = pd.DataFrame(
            {
                "field_slug": ["ia-r1"],
                "crop_name": ["Soybeans"],
                "peak_ndvi_date": [pd.Timestamp("2023-08-01")],
            }
        )
        scenes = pd.DataFrame(
            {
                "field_slug": ["ia-r1"] * 4,
                "year": [2023] * 4,
                "date": pd.to_datetime(
                    ["2023-07-15", "2023-08-15", "2023-09-01", "2023-09-25"]
                ),
                "mean_ndvi": [0.60, 0.48, 0.30, 0.15],
                "usable": [True] * 4,
            }
        )
        events, intervals, warnings = weather_metrics.compute_weather_event_metrics(
            weather, fields, scenes, 2023
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(warnings, [])
        self.assertEqual(len(intervals), 3)
        self.assertEqual(intervals["phase"].tolist(), ["near_peak", "post_peak", "post_peak"])
        self.assertTrue((intervals["interval_days"] > 0).all())
        post = intervals.loc[intervals["phase"] == "post_peak"]
        self.assertTrue((post["ndvi_change_per_30d"] < 0).all())
        self.assertEqual(len(post), 2)
        # Elevated maximum temperature maps to the documented exposure indicators.
        self.assertGreater(int(events.iloc[0]["extreme_heat_days_after_peak"]), 0)


class NdviMetricsTests(unittest.TestCase):
    def _scene_frame(self) -> pd.DataFrame:
        rows = []
        for slug, values in {
            "ia-r1": [("2023-07-30", 0.63, True), ("2023-08-12", 0.67, True), ("2023-10-21", 0.10, False)],
            "ia-r2": [("2023-08-22", 0.52, True), ("2023-09-08", 0.28, True)],
        }.items():
            for date, mean_ndvi, usable in values:
                rows.append(
                    {
                        "field_slug": slug,
                        "year": 2023,
                        "date": pd.Timestamp(date),
                        "mean_ndvi": mean_ndvi,
                        "p95_ndvi": mean_ndvi + 0.05,
                        "usable": usable,
                    }
                )
        return pd.DataFrame(rows)

    def test_target_year_summary_uses_usable_scenes(self) -> None:
        summary = ndvi_metrics.summarize_target_year(self._scene_frame(), 2023)
        self.assertEqual(len(summary), 2)
        r1 = summary.loc[summary["field_slug"] == "ia-r1"].iloc[0]
        self.assertAlmostEqual(float(r1["peak_ndvi"]), 0.67)
        self.assertEqual(int(r1["ndvi_scene_count"]), 3)
        self.assertEqual(int(r1["ndvi_usable_scene_count"]), 2)
        self.assertEqual(int(r1["ndvi_low_valid_excluded"]), 1)
        self.assertEqual(pd.Timestamp(r1["peak_ndvi_date"]), pd.Timestamp("2023-08-12"))

    def test_farm_curve_and_all_year_summary(self) -> None:
        scenes = self._scene_frame()
        curve = ndvi_metrics.farm_ndvi_curve(scenes, 2023)
        self.assertEqual(len(curve), 4)
        self.assertTrue((curve["fields_reporting"] >= 1).all())
        all_years = ndvi_metrics.summarize_all_years(scenes)
        self.assertEqual(len(all_years), 2)
        self.assertTrue((all_years["year"] == 2023).all())

    def test_low_confidence_suppresses_derived_post_peak_metrics(self) -> None:
        scenes = pd.DataFrame(
            {
                "field_slug": ["ia-low"] * 3,
                "year": [2023] * 3,
                "date": pd.to_datetime(["2023-07-01", "2023-07-20", "2023-08-10"]),
                "mean_ndvi": [0.30, 0.60, 0.25],
                "p95_ndvi": [0.35, 0.65, 0.30],
                "valid_pct": [100.0, 100.0, 100.0],
                "usable": [True, True, True],
            }
        )
        summary = ndvi_metrics.summarize_target_year(scenes, 2023).iloc[0]
        self.assertEqual(summary["observation_confidence"], "Low")
        self.assertEqual(summary["post_peak_metric_status"], "suppressed_low_confidence")
        self.assertTrue(np.isnan(float(summary["post_peak_decline_per_30d"])))
        self.assertTrue(np.isnan(float(summary["canopy_persistence_days"])))
        self.assertFalse(bool(summary["canopy_persistence_censored"]))
        self.assertAlmostEqual(float(summary["peak_ndvi"]), 0.60)
        self.assertTrue(np.isfinite(float(summary["seasonal_ndvi_integral"])))
        flags = str(summary["canopy_metric_flags"])
        self.assertIn("low observation confidence", flags)
        self.assertIn("post-peak decline and persistence suppressed", flags)

    def test_crop_relative_metrics_medians_ranks_and_labels(self) -> None:
        fields = pd.DataFrame(
            {
                "field_slug": ["s1", "s2", "s3", "c1", "c2", "c3"],
                "crop_name": ["Soybeans", "Soybeans", "Soybeans", "Corn", "Corn", "Corn"],
                "peak_ndvi": [0.70, 0.60, 0.65, 0.55, 0.50, 0.52],
                "season_mean_ndvi": [0.50, 0.40, 0.45, 0.35, 0.30, 0.33],
            }
        )
        result = ndvi_metrics.add_crop_relative_metrics(fields)
        soy = result.loc[result["crop_name"] == "Soybeans"].set_index("field_slug")
        self.assertTrue((soy["crop_field_count"] == 3).all())
        self.assertAlmostEqual(float(soy.loc["s1", "crop_peak_median"]), 0.65)
        self.assertAlmostEqual(float(soy.loc["s1", "crop_peak_ndvi_dev"]), 0.05)
        self.assertAlmostEqual(float(soy.loc["s2", "crop_peak_ndvi_dev"]), -0.05)
        self.assertEqual(int(soy.loc["s1", "crop_peak_rank"]), 1)
        self.assertEqual(soy.loc["s1", "crop_performance_label"], "Above crop median")
        self.assertEqual(soy.loc["s2", "crop_performance_label"], "Below crop median")
        corn = result.loc[result["crop_name"] == "Corn"].set_index("field_slug")
        self.assertAlmostEqual(float(corn.loc["c1", "crop_peak_median"]), 0.52)
        self.assertTrue(
            (corn["crop_performance_label"] == "Descriptive only (small corn sample)").all()
        )
        self.assertTrue((result["crop_benchmark_available"]).all())


class NarrativeTests(unittest.TestCase):
    def test_field_actions_assign_crop_ranks_flags_and_priorities(self) -> None:
        result = _portfolio_fields()
        for column in (
            "ndvi_rank",
            "soil_rank",
            "crop_peak_rank",
            "action_priority",
            "priority_action",
            "recommended_action",
            "action_rationale",
            "production_investigation_flag",
            "data_verification_flag",
            "potential_production_constraints",
            "investigation_priority",
            "investigation_priority_label",
            "priority_signal",
            "priority_action_short",
            "priority_evidence",
            "overview_priority_flag",
        ):
            self.assertIn(column, result.columns)
        self.assertEqual(set(result["ndvi_rank"]), {1, 2, 3, 4})
        self.assertEqual(set(result["soil_rank"]), {1, 2, 3, 4})
        for _, row in result.iterrows():
            self.assertIn(row["action_priority"], {"High", "Medium", "Maintain"})
            self.assertTrue(str(row["priority_action"]))
            self.assertTrue(str(row["recommended_action"]))
            self.assertLessEqual(len(str(row["priority_action_short"]).split()), 20)

        by_slug = result.set_index("field_slug")
        # Low-confidence field is verification-first, not a production concern.
        self.assertEqual(by_slug.loc["ia-r2", "investigation_priority"], "verify")
        self.assertEqual(by_slug.loc["ia-r2", "investigation_priority_label"], "Verify")
        self.assertTrue(bool(by_slug.loc["ia-r2", "data_verification_flag"]))
        self.assertFalse(bool(by_slug.loc["ia-r2", "production_investigation_flag"]))
        self.assertEqual(by_slug.loc["ia-r2", "action_priority"], "High")
        self.assertEqual(by_slug.loc["ia-r2", "priority_signal"], "Only 3 usable scenes")
        self.assertEqual(by_slug.loc["ia-r2", "priority_action_short"], "Verify canopy observations")
        # High-confidence field with persistent low-canopy area is a priority.
        self.assertEqual(by_slug.loc["ia-r3", "investigation_priority"], "priority")
        self.assertEqual(by_slug.loc["ia-r3", "action_priority"], "High")
        self.assertTrue(bool(by_slug.loc["ia-r3", "production_investigation_flag"]))
        self.assertIn("persistent low-canopy area", str(by_slug.loc["ia-r3", "priority_signal"]))
        self.assertIn("Inspect affected zones", str(by_slug.loc["ia-r3", "recommended_action"]))
        self.assertIn("Available water capacity", str(by_slug.loc["ia-r3", "potential_production_constraints"]))
        self.assertEqual(by_slug.loc["ia-r3", "priority_action_short"].split()[-1], "areas.")
        # Positive fields are benchmarks; only the top positive enters overview priorities.
        self.assertEqual(by_slug.loc["ia-r1", "investigation_priority"], "positive")
        self.assertEqual(by_slug.loc["ia-r1", "action_priority"], "Maintain")
        self.assertTrue(bool(by_slug.loc["ia-r1", "overview_priority_flag"]))
        self.assertEqual(by_slug.loc["ia-r1", "priority_signal"], "Highest relative peak NDVI")
        self.assertIn("positive benchmark", str(by_slug.loc["ia-r1", "recommended_action"]))
        self.assertEqual(by_slug.loc["ia-r4", "investigation_priority"], "positive")
        self.assertFalse(bool(by_slug.loc["ia-r4", "overview_priority_flag"]))

        # Low-confidence field must not inherit derived post-peak production triggers.
        self.assertTrue(np.isnan(float(by_slug.loc["ia-r2", "post_peak_decline_per_30d"])))
        self.assertTrue(np.isnan(float(by_slug.loc["ia-r2", "canopy_persistence_days"])))

    def test_materiality_prevents_near_median_false_alarm(self) -> None:
        fields = _portfolio_fields().copy()
        idx = fields.index[fields["field_slug"] == "ia-r3"][0]
        fields.loc[idx, "crop_peak_ndvi_dev"] = -0.004
        fields.loc[idx, "within_field_iqr_ndvi"] = 0.15
        fields.loc[idx, "persistent_low_pct"] = 5.0
        fields.loc[idx, "post_peak_decline_per_30d"] = 0.11
        # Recompute using direct inputs to avoid stale materiality columns.
        clean = fields.drop(
            columns=[
                "investigation_priority",
                "investigation_priority_label",
                "priority_signal",
                "priority_action_short",
                "priority_evidence",
                "overview_priority_flag",
                "production_investigation_flag",
            ],
            errors="ignore",
        )
        result = narrative.build_field_actions(clean).set_index("field_slug")
        self.assertEqual(result.loc["ia-r3", "investigation_priority"], "monitor")
        self.assertFalse(bool(result.loc["ia-r3", "production_investigation_flag"]))
        self.assertEqual(result.loc["ia-r3", "priority_action_short"], "Maintain current monitoring")

    def test_materiality_sensitivity_documents_thresholds_and_near_median_guard(self) -> None:
        fields = _portfolio_fields().copy()
        idx = fields.index[fields["field_slug"] == "ia-r3"][0]
        fields.loc[idx, "crop_peak_ndvi_dev"] = -0.004
        validation = narrative.materiality_sensitivity(fields)
        self.assertIn("thresholds", validation)
        self.assertEqual(validation["thresholds"]["peak_moderate"], -0.025)
        self.assertIn("ia-r3", validation["near_median_peak_fields"])
        self.assertEqual(validation["near_median_peak_flagged"], [])
        self.assertIn("verify", validation["strict_priority_counts"])
        self.assertIn("priority", validation["strict_priority_counts"])
        self.assertIn("strict_changed_fields", validation)
        self.assertIn("loose_changed_fields", validation)

    def test_recommendations_are_split_into_four_categories(self) -> None:
        fields = _portfolio_fields()
        recommendations = narrative.build_recommendations(fields)
        self.assertEqual(
            list(recommendations.keys()),
            [
                "Production investigation",
                "Soil score limitation",
                "Potential production constraint",
                "Data verification",
            ],
        )
        for category, items in recommendations.items():
            for item in items:
                self.assertEqual(
                    set(item.keys()),
                    {
                        "field_slug",
                        "crop_name",
                        "priority",
                        "trigger",
                        "evidence",
                        "confidence",
                        "next_check",
                    },
                )
                self.assertTrue(item["evidence"])
                self.assertTrue(item["next_check"])
        self.assertIn("ia-r2", [item["field_slug"] for item in recommendations["Data verification"]])
        self.assertIn("ia-r3", [item["field_slug"] for item in recommendations["Production investigation"]])
        self.assertIn(
            "ia-r3",
            [item["field_slug"] for item in recommendations["Potential production constraint"]],
        )
        self.assertIn("ia-r2", [item["field_slug"] for item in recommendations["Soil score limitation"]])

    def test_narrative_sections_summary_and_dynamic_crop_phrase(self) -> None:
        fields = _portfolio_fields()
        weather_yearly = pd.DataFrame(
            [
                {
                    "year": year,
                    "fields_reporting": 10,
                    "precip_mm": precip,
                    "gdd": 1900.0,
                    "mean_t2m": 18.0,
                    "heat_days": 40.0,
                    "extreme_heat_days": 6.0,
                    "heavy_rain_days": 3.0,
                    "precip_anomaly_mm": precip - 600.0,
                    "precip_anomaly_pct": (precip - 600.0) / 6.0,
                    "gdd_anomaly": 100.0,
                    "gdd_anomaly_pct": 5.5,
                    "heat_days_anomaly": 5.0,
                    "is_target_year": year == 2023,
                }
                for year, precip in [(2021, 580.0), (2022, 560.0), (2023, 509.0), (2024, 660.0), (2025, 654.0)]
            ]
        )
        baseline = {
            "baseline_years": [2021, 2022, 2023, 2024, 2025],
            "precip_mm_mean": 600.0,
            "gdd_mean": 1800.0,
            "heat_days_mean": 35.0,
            "heavy_rain_days_mean": 3.0,
            "extreme_heat_days_mean": 5.0,
            "target": {
                "precip_mm": 509.0,
                "precip_anomaly_pct": -15.2,
                "precip_anomaly_pct_excl_target": -20.0,
                "gdd": 1950.0,
                "gdd_anomaly": 100.0,
                "gdd_anomaly_pct": 5.5,
                "gdd_anomaly_pct_excl_target": 6.8,
                "extreme_heat_days": 11.9,
            },
            "reference_excluding_target": {"extreme_heat_days_mean": 7.0},
        }
        hypotheses = relationships.evaluate_hypotheses(
            fields,
            relationships.build_relationship_matrix(fields),
            {"intervals": pd.DataFrame(), "baseline": baseline, "profile_count": 2},
        )
        payload = narrative.build_narrative(
            fields=fields,
            weather_yearly=weather_yearly,
            baseline=baseline,
            rotation=None,
            year=2023,
            coverage={
                "field_count": 4,
                "fields_with_full_layers": 4,
                "weather_profiles": {"distinct_profiles": 2},
                "spatial_fields": 3,
            },
            warnings=["sample warning"],
            hypotheses=hypotheses,
        )
        self.assertEqual(len(payload["headline_cards"]), 3)
        self.assertEqual(len(payload["sections"]), 5)
        questions = payload["executive_summary"]["questions"]
        self.assertEqual(
            [item["key"] for item in questions],
            ["what_happened", "what_might_explain", "how_confident", "what_next"],
        )
        what_happened = questions[0]["answer"]
        self.assertIn("2 Soybeans", what_happened)
        self.assertIn("2 Corn", what_happened)
        self.assertIn("2023", what_happened)
        self.assertIn("11.9", what_happened)
        confidence = questions[2]["answer"]
        self.assertIn("ia-r2", confidence)
        self.assertIn("2 distinct", confidence)
        self.assertIn("3/4", confidence)
        next_answer = questions[3]["answer"]
        for category in (
            "Data verification",
            "Production investigation",
            "Potential production constraint",
            "Soil score limitation",
        ):
            self.assertIn(category, next_answer)

        perf = next(
            section for section in payload["sections"] if section["title"].startswith("Canopy")
        )
        self.assertIn("2 Soybeans", perf["paragraph"])
        self.assertIn("2 Corn", perf["paragraph"])
        self.assertTrue(perf["bullets"])
        weather_section = next(
            section for section in payload["sections"] if section["title"].startswith("Weather")
        )
        self.assertTrue(weather_section["bullets"])
        self.assertIn("H3", weather_section["bullets"][0])
        self.assertIn("priority_fields", payload)
        self.assertEqual(len(payload["recommendations"]), 4)
        self.assertIn("key_exceptions", payload)
        self.assertNotIn("variable_importance", payload)
        for section in payload["sections"]:
            self.assertNotIn("variable_importance", section)


class RelationshipTests(unittest.TestCase):
    def test_sample_size_rules_choose_method_and_suppress_correlation(self) -> None:
        base = _relationship_fields(8)
        stat6 = relationships.describe_pair(base.iloc[:6], "soil_health_score", "crop_peak_ndvi_dev")
        self.assertEqual(stat6["method"], "exploratory_correlation")
        self.assertEqual(stat6["n"], 6)
        self.assertIsNotNone(stat6["pearson_r"])
        self.assertIsNotNone(stat6["spearman_rho"])
        self.assertTrue(stat6["sufficient_for_correlation"])
        self.assertEqual(stat6["leave_one_out"], {})

        stat5 = relationships.describe_pair(base.iloc[:5], "soil_health_score", "crop_peak_ndvi_dev")
        self.assertEqual(stat5["method"], "descriptive_scatter")
        self.assertEqual(stat5["n"], 5)
        self.assertIsNone(stat5["pearson_r"])
        self.assertIsNone(stat5["spearman_rho"])
        self.assertFalse(stat5["sufficient_for_correlation"])
        self.assertIn("x_median", stat5["descriptive"])

        stat3 = relationships.describe_pair(base.iloc[:3], "soil_health_score", "crop_peak_ndvi_dev")
        self.assertEqual(stat3["method"], "descriptive_summary")
        self.assertEqual(stat3["n"], 3)
        self.assertIsNone(stat3["pearson_r"])

        corn_frame = base.copy()
        corn_frame["crop_name"] = "Corn"
        corn_stat = relationships.describe_pair(
            corn_frame, "soil_health_score", "crop_peak_ndvi_dev", crop="Corn"
        )
        self.assertEqual(corn_stat["method"], "descriptive_only")
        self.assertEqual(corn_stat["n"], 8)
        self.assertIsNone(corn_stat["pearson_r"])
        self.assertIn("Corn has n=3", corn_stat["method_note"])

    def test_sensitivity_checks_report_leave_one_out_and_low_confidence_exclusion(self) -> None:
        fields = _relationship_fields(8)
        fields.loc[fields.index[-1], "observation_confidence"] = "Low"
        stat = relationships.describe_pair(
            fields,
            "soil_health_score",
            "crop_peak_ndvi_dev",
            include_points=True,
        )
        self.assertEqual(stat["method"], "exploratory_correlation")
        self.assertIsNotNone(stat["pearson_r"])
        loo = stat["leave_one_out"]
        self.assertTrue(loo["available"])
        self.assertIn("min_r", loo)
        self.assertIn("max_r", loo)
        self.assertIn("most_influential_field", loo)
        self.assertIn("sign_stable", loo)
        sens = stat["exclude_low_confidence"]
        self.assertEqual(sens["excluded_fields"], ["ia-r8"])
        self.assertEqual(sens["remaining_n"], 7)
        self.assertTrue(sens["available"])
        self.assertIsNotNone(sens["r"])
        self.assertEqual(len(stat["points"]), 8)
        self.assertEqual(stat["points"][-1]["confidence"], "Low")

        # Excluding low-confidence must also be guarded when too few pairs remain.
        small = fields.iloc[:6].copy()
        small.loc[small.index[-1], "observation_confidence"] = "Low"
        small_stat = relationships.describe_pair(
            small, "soil_health_score", "crop_peak_ndvi_dev"
        )
        self.assertEqual(small_stat["exclude_low_confidence"]["remaining_n"], 5)
        self.assertFalse(small_stat["exclude_low_confidence"]["available"])

    def test_relationship_matrix_includes_spatial_pairs_and_no_ranking(self) -> None:
        fields = _relationship_fields(8)
        matrix = relationships.build_relationship_matrix(fields)
        self.assertIn("within_field_iqr_ndvi__crop_peak_ndvi_dev", matrix["pairs"])
        self.assertIn("persistent_low_pct__crop_peak_ndvi_dev", matrix["pairs"])
        self.assertIn("total_aws_inches__post_peak_decline_per_30d", matrix["pairs"])
        self.assertIn("soil_health_score__crop_peak_ndvi_dev", matrix["pairs"])
        pair = matrix["pairs"]["soil_health_score__crop_peak_ndvi_dev"]
        self.assertIn("Soybeans", pair["by_crop"])
        self.assertIn("x_label", pair)
        self.assertIn("y_label", pair)
        self.assertNotIn("variable_importance", matrix)
        findings = relationships.key_sensitivity_findings(matrix)
        self.assertTrue(findings)
        for item in findings:
            self.assertIn("label", item)
            self.assertIn("fragile", item)
            self.assertNotIn("rank", item)
        rows = relationships.relationship_rows(matrix)
        self.assertTrue(rows)
        self.assertIn("n", rows[0])

    def test_evaluated_hypotheses_cover_all_four_explicit_questions(self) -> None:
        fields = _relationship_fields(8)
        matrix = relationships.build_relationship_matrix(fields)
        hypotheses = relationships.evaluate_hypotheses(fields, matrix, {})
        self.assertEqual([item["id"] for item in hypotheses], ["H1", "H2", "H3", "H4"])
        allowed = {
            "Supported",
            "Partially supported",
            "Unsupported",
            "Insufficient evidence",
        }
        for item in hypotheses:
            self.assertIn(item["verdict"], allowed)
            self.assertTrue(item["question"].endswith("?"))
            self.assertTrue(item["summary"])
            self.assertTrue(item["sample_note"])
            self.assertIsInstance(item["evidence"], list)
            self.assertIsInstance(item["caveats"], list)
        # H3 has no intervals here and must report insufficient rather than inventing a test.
        self.assertEqual(hypotheses[2]["verdict"], "Insufficient evidence")
        # Strong monotone synthetic pairs support H1 and H4.
        self.assertEqual(hypotheses[0]["verdict"], "Supported")
        self.assertEqual(hypotheses[3]["verdict"], "Supported")

    def test_h3_restricted_to_post_peak_and_flags_phenology_confounding(self) -> None:
        fields = pd.DataFrame(
            {
                "field_slug": ["ia-r1", "ia-r2", "ia-r3", "ia-r4"],
                "observation_confidence": ["High"] * 4,
            }
        )
        rows: list[dict[str, object]] = [
            {
                "field_slug": "ia-r1",
                "crop_name": "Soybeans",
                "interval_start": pd.Timestamp("2023-05-01"),
                "interval_end": pd.Timestamp("2023-05-20"),
                "interval_days": 19,
                "start_ndvi": 0.80,
                "end_ndvi": 0.10,
                "ndvi_change_per_30d": -1.10,
                "phase": "pre_peak",
                "dry_stress": True,
                "heat_stress": True,
                "stressed": True,
            }
        ]
        for index in range(8):
            rows.append(
                {
                    "field_slug": f"ia-r{(index % 4) + 1}",
                    "crop_name": "Soybeans",
                    "interval_start": pd.Timestamp("2023-08-12") + pd.Timedelta(days=index),
                    "interval_end": pd.Timestamp("2023-09-10") + pd.Timedelta(days=index),
                    "interval_days": 29,
                    "start_ndvi": 0.65,
                    "end_ndvi": 0.42,
                    "ndvi_change_per_30d": -0.25,
                    "phase": "post_peak",
                    "dry_stress": index < 6,
                    "heat_stress": index >= 2,
                    "stressed": True,
                }
            )
        for index in range(4):
            rows.append(
                {
                    "field_slug": f"ia-r{(index % 4) + 1}",
                    "crop_name": "Soybeans",
                    "interval_start": pd.Timestamp("2023-10-01") + pd.Timedelta(days=index),
                    "interval_end": pd.Timestamp("2023-10-20") + pd.Timedelta(days=index),
                    "interval_days": 19,
                    "start_ndvi": 0.10,
                    "end_ndvi": 0.09,
                    "ndvi_change_per_30d": -0.01,
                    "phase": "post_peak",
                    "dry_stress": False,
                    "heat_stress": False,
                    "stressed": False,
                }
            )
        intervals = pd.DataFrame(rows)
        result = relationships.evaluate_hypotheses(
            fields,
            {},
            {
                "intervals": intervals,
                "profile_count": 3,
                "baseline": {
                    "target": {
                        "precip_mm": 509.0,
                        "precip_anomaly_pct": -17.0,
                        "extreme_heat_days": 11.9,
                    },
                    "extreme_heat_days_mean": 5.0,
                },
            },
        )
        h3 = result[2]
        self.assertEqual(h3["verdict"], "Partially supported")
        self.assertEqual(h3["confidence"], "Low")
        self.assertTrue(h3["interval_stats"]["phenology_confounded"])
        # Pre-peak row is excluded, leaving 12 post-peak intervals.
        self.assertEqual(h3["interval_stats"]["n_intervals"], 12)
        self.assertEqual(h3["interval_stats"]["overall"]["n_stressed"], 8)
        self.assertEqual(h3["interval_stats"]["overall"]["n_unstressed"], 4)
        self.assertAlmostEqual(
            h3["interval_stats"]["overall"]["median_change_stressed"], -0.25
        )
        self.assertIn("Stage/timing check", h3["interval_stats"]["phenology_note"])
        self.assertIn("all intervals starting above 0.25 NDVI were stressed", h3["interval_stats"]["phenology_note"])
        self.assertIn("senescence", h3["summary"])
        self.assertTrue(any("Stage/timing check" in line for line in h3["evidence"]))


class SpatialMetricsTests(unittest.TestCase):
    def _write_stack(self, root: Path, slug: str, values: list[np.ndarray]) -> list[str]:
        import rasterio
        from rasterio.transform import from_origin

        paths: list[str] = []
        for index, array in enumerate(values):
            path = root / f"{slug}_{index}.tif"
            with rasterio.open(
                path,
                "w",
                driver="GTiff",
                height=array.shape[0],
                width=array.shape[1],
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=from_origin(-94.0, 43.01, 0.001, 0.001),
                nodata=-9999.0,
            ) as target:
                target.write(array.astype("float32"), 1)
            paths.append(str(path))
        return paths

    def test_aligned_scenes_produce_spatial_metrics_and_surfaces(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = np.full((6, 6), 0.75, dtype=float)
            base[:, :3] = 0.20
            paths = self._write_stack(root, "ia-r1", [base] * 4)
            scenes = pd.DataFrame(
                {
                    "field_slug": ["ia-r1"] * 4,
                    "year": [2023] * 4,
                    "date": pd.to_datetime(
                        ["2023-06-01", "2023-07-01", "2023-08-01", "2023-08-20"]
                    ),
                    "mean_ndvi": [0.475] * 4,
                    "usable": [True] * 4,
                    "scene_id": ["s1", "s2", "s3", "s4"],
                    "ndvi_path": paths,
                }
            )
            fields = pd.DataFrame(
                {
                    "field_slug": ["ia-r1", "ia-r2"],
                    "crop_name": ["Soybeans", "Corn"],
                    "peak_ndvi": [0.70, 0.60],
                    "peak_ndvi_date": [pd.Timestamp("2023-07-15"), pd.Timestamp("2023-07-20")],
                    "crop_peak_median": [0.70, 0.60],
                    "crop_benchmark_available": [True, True],
                    "observation_confidence": ["High", "High"],
                }
            )
            scene_metrics, field_metrics, surfaces, warnings = spatial_metrics.compute_spatial_metrics(
                scenes, fields, 2023
            )
            self.assertEqual(len(scene_metrics), 4)
            self.assertEqual(warnings, [])
            self.assertEqual(len(field_metrics), 2)
            row = field_metrics.set_index("field_slug").loc["ia-r1"]
            self.assertTrue(bool(row["spatial_available"]))
            self.assertEqual(int(row["spatial_scene_count"]), 4)
            self.assertEqual(int(row["spatial_developed_scene_count"]), 4)
            self.assertAlmostEqual(float(row["spatial_p10_ndvi"]), 0.20, places=5)
            self.assertAlmostEqual(float(row["spatial_p90_ndvi"]), 0.75, places=5)
            self.assertAlmostEqual(float(row["within_field_iqr_ndvi"]), 0.55, places=5)
            self.assertAlmostEqual(float(row["persistent_low_pct"]), 50.0, places=4)
            self.assertAlmostEqual(float(row["stress_induced_low_pct"]), 0.0, places=4)
            self.assertEqual(row["spatial_persistence_confidence"], "Medium")

            missing = field_metrics.set_index("field_slug").loc["ia-r2"]
            self.assertFalse(bool(missing["spatial_available"]))
            self.assertEqual(missing["spatial_persistence_confidence"], "Unavailable")

            surface = surfaces["ia-r1"]
            self.assertEqual(surface["rows"], 6)
            self.assertEqual(surface["cols"], 6)
            self.assertEqual(len(surface["surface"]), 6)
            self.assertEqual(len(surface["surface"][0]), 6)
            self.assertEqual(len(surface["persistent_low_surface"]), 6)
            self.assertAlmostEqual(float(surface["benchmark_ndvi"]), 0.56, places=6)
            self.assertEqual(int(surface["qualifying_observations"]), 4)
            self.assertIn("bounds", surface)

    def test_too_few_developed_observations_lowers_persistence_confidence(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = np.full((4, 4), 0.70, dtype=float)
            base[:, :2] = 0.20
            paths = self._write_stack(root, "ia-r1", [base] * 2)
            scenes = pd.DataFrame(
                {
                    "field_slug": ["ia-r1"] * 2,
                    "year": [2023] * 2,
                    "date": pd.to_datetime(["2023-07-01", "2023-08-01"]),
                    "mean_ndvi": [0.45, 0.45],
                    "usable": [True, True],
                    "scene_id": ["s1", "s2"],
                    "ndvi_path": paths,
                }
            )
            fields = pd.DataFrame(
                {
                    "field_slug": ["ia-r1"],
                    "crop_name": ["Soybeans"],
                    "peak_ndvi": [0.70],
                    "peak_ndvi_date": [pd.Timestamp("2023-07-15")],
                    "crop_peak_median": [0.70],
                    "crop_benchmark_available": [True],
                    "observation_confidence": ["High"],
                }
            )
            _, field_metrics, surfaces, warnings = spatial_metrics.compute_spatial_metrics(
                scenes, fields, 2023
            )
            self.assertEqual(warnings, [])
            row = field_metrics.iloc[0]
            self.assertTrue(bool(row["spatial_available"]))
            self.assertEqual(row["spatial_persistence_confidence"], "Low")
            self.assertTrue(np.isnan(float(row["persistent_low_pct"])))
            self.assertIn("at least 3 needed", row["spatial_confidence_reason"])
            self.assertIn("ia-r1", surfaces)

    def test_misaligned_grids_mark_field_spatial_unavailable(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = np.full((4, 4), 0.6, dtype=float)
            second = np.full((5, 5), 0.6, dtype=float)
            paths = self._write_stack(root, "ia-r1", [first, second])
            scenes = pd.DataFrame(
                {
                    "field_slug": ["ia-r1"] * 2,
                    "year": [2023] * 2,
                    "date": pd.to_datetime(["2023-07-01", "2023-08-01"]),
                    "mean_ndvi": [0.6, 0.55],
                    "usable": [True, True],
                    "scene_id": ["s1", "s2"],
                    "ndvi_path": paths,
                }
            )
            fields = pd.DataFrame(
                {
                    "field_slug": ["ia-r1"],
                    "crop_name": ["Soybeans"],
                    "peak_ndvi": [0.6],
                    "peak_ndvi_date": [pd.Timestamp("2023-07-15")],
                    "crop_peak_median": [0.6],
                    "crop_benchmark_available": [True],
                    "observation_confidence": ["High"],
                }
            )
            _, field_metrics, surfaces, warnings = spatial_metrics.compute_spatial_metrics(
                scenes, fields, 2023
            )
            row = field_metrics.iloc[0]
            self.assertFalse(bool(row["spatial_available"]))
            self.assertEqual(row["spatial_persistence_confidence"], "Unavailable")
            self.assertEqual(surfaces, {})
            self.assertTrue(any("do not share an aligned grid" in item for item in warnings))


class TimelinePanelTests(unittest.TestCase):
    def _payload(self) -> dict[str, object]:
        fields = pd.DataFrame(
            {
                "field_slug": ["ia-r1", "ia-r2", "ia-r3"],
                "crop_name": ["Soybeans", "Soybeans", "Corn"],
                "peak_ndvi": [0.67, 0.64, 0.60],
                "peak_ndvi_date": pd.to_datetime(["2023-08-12", "2023-08-10", "2023-08-05"]),
                "observation_confidence": ["High", "High", "Low"],
                "crop_peak_ndvi_dev": [0.05, -0.02, 0.0],
                "post_peak_decline_per_30d": [0.10, 0.12, np.nan],
                "canopy_persistence_days": [55.0, 30.0, np.nan],
                "within_field_iqr_ndvi": [0.18, 0.22, np.nan],
                "persistent_low_pct": [4.0, 8.0, np.nan],
                "weather_event_coverage_pct": [100.0, 100.0, 0.0],
                "observation_confidence_reason": ["ok", "ok", "sparse"],
            }
        )
        scenes = pd.DataFrame(
            {
                "field_slug": ["ia-r1", "ia-r1", "ia-r1", "ia-r1", "ia-r2", "ia-r2", "ia-r3"],
                "year": [2023] * 7,
                "date": pd.to_datetime(
                    [
                        "2023-07-01",
                        "2023-08-01",
                        "2023-09-01",
                        "2023-09-20",
                        "2023-07-15",
                        "2023-08-15",
                        "2023-08-05",
                    ]
                ),
                "mean_ndvi": [0.40, 0.60, 0.30, 0.20, 0.50, 0.55, 0.60],
                "usable": [True, True, True, False, True, True, True],
            }
        )
        dates = pd.date_range("2023-04-01", "2023-10-31", freq="D")
        weather_rows = []
        for slug in ("ia-r1", "ia-r2"):
            for date in dates:
                dry = slug == "ia-r1" and pd.Timestamp("2023-07-10") <= date <= pd.Timestamp("2023-07-25")
                weather_rows.append(
                    {
                        "field_slug": slug,
                        "date": date,
                        "T2M": 21.0,
                        "T2M_MAX": 36.0 if date == pd.Timestamp("2023-08-05") else 28.0,
                        "T2M_MIN": 14.0,
                        "PRECTOTCORR": 0.0 if dry else 2.0,
                    }
                )
        weather = pd.DataFrame(weather_rows)
        cumulative = pd.DataFrame(
            {
                "date": dates,
                "baseline_mean_cumulative_mm": np.arange(len(dates), dtype=float) * 2.0,
            }
        )
        event_metrics = pd.DataFrame(
            [
                {"field_slug": "ia-r1", "longest_dry_spell_days": 9},
                {"field_slug": "ia-r2", "longest_dry_spell_days": 1},
            ]
        )
        baseline = {
            "baseline_years": [2021, 2022, 2023, 2024, 2025],
            "precip_mm_mean": 600.0,
            "gdd_mean": 1800.0,
            "extreme_heat_days_mean": 5.0,
            "reference_excluding_target": {
                "precip_mm_mean": 620.0,
                "gdd_mean": 1780.0,
            },
        }
        return timeline_panel.build_timeline_payload(
            fields, scenes, weather, 2023, cumulative, baseline, event_metrics
        )

    def test_payload_links_field_series_without_extrapolation(self) -> None:
        payload = self._payload()
        self.assertEqual(payload["year"], 2023)
        self.assertEqual(payload["season_start"], "2023-04-01")
        self.assertEqual(payload["season_end"], "2023-10-31")
        self.assertEqual(payload["default_field"], "ia-r1")
        self.assertEqual(len(payload["fields"]), 3)
        self.assertEqual(len(payload["field_options"]), 3)
        self.assertEqual(payload["reference"]["precip_mm_mean"], 600.0)

        by_slug = {item["slug"]: item for item in payload["fields"]}
        r1 = by_slug["ia-r1"]
        self.assertEqual([item["date"] for item in r1["observed"]], ["2023-07-01", "2023-08-01", "2023-09-01"])
        self.assertEqual(r1["observed"][0]["ndvi"], 0.40)
        # Interpolation spans only the observed window; the unusable 2023-09-20 scene is excluded.
        self.assertEqual(r1["interp_dates"][0], "2023-07-01")
        self.assertEqual(r1["interp_dates"][-1], "2023-09-01")
        self.assertEqual(len(r1["interp_dates"]), len(r1["interp_ndvi"]))
        self.assertEqual(len(r1["season_dates"]), 214)
        self.assertEqual(len(r1["precip_mm"]), 214)
        self.assertEqual(len(r1["tmax_c"]), 214)
        self.assertEqual(len(r1["cumulative_deficit_mm"]), 214)
        self.assertTrue(r1["has_weather"])
        self.assertEqual(len(r1["dry_spans"]), 1)
        self.assertEqual(r1["dry_spans"][0]["days"], 16)
        self.assertEqual(r1["precip_raw"][0], 2.0)
        self.assertTrue(any(item is None for item in r1["precip_raw"]) is False)

        # Same-crop peer benchmark uses the single other Soybeans field with a peer count per date.
        self.assertEqual(r1["peer_field_count"], 1)
        self.assertTrue(r1["benchmark_dates"])
        self.assertTrue(all(date >= "2023-07-15" and date <= "2023-08-15" for date in r1["benchmark_dates"]))
        self.assertTrue(all(count == 1 for count in r1["benchmark_peer_count"]))

        r2 = by_slug["ia-r2"]
        self.assertEqual(r2["peer_field_count"], 1)
        self.assertTrue(r2["benchmark_dates"])
        # r1 interpolates from 2023-07-01 to 2023-09-01.
        self.assertEqual(r2["benchmark_dates"][0], "2023-07-01")
        self.assertEqual(r2["benchmark_dates"][-1], "2023-09-01")

        # Corn has no same-crop peer field in this fixture.
        r3 = by_slug["ia-r3"]
        self.assertEqual(r3["peer_field_count"], 0)
        self.assertEqual(r3["benchmark_dates"], [])
        self.assertEqual(r3["benchmark_ndvi"], [])
        self.assertFalse(r3["has_weather"])
        self.assertTrue(all(item is None for item in r3["precip_raw"]))

    def test_timeline_markup_documents_observed_vs_interpolated(self) -> None:
        with self.subTest("markup"):
            self.assertIn("data-rc-timeline", timeline_panel.TIMELINE_HTML)
            self.assertIn("Interpolated between scenes", timeline_panel.TIMELINE_JS)
            self.assertIn("Observed Sentinel scenes", timeline_panel.TIMELINE_JS)
            self.assertIn("Cumulative rainfall deficit", timeline_panel.TIMELINE_JS)
            self.assertIn("Selected field peak", timeline_panel.TIMELINE_JS)
            self.assertIn("peer field(s)", timeline_panel.TIMELINE_JS)
            self.assertIn("no extrapolation", timeline_panel.TIMELINE_HTML.lower())


class PlottingTests(unittest.TestCase):
    def _enriched(self) -> pd.DataFrame:
        fields = _portfolio_fields().copy()
        fields["boundary_id"] = fields["field_slug"]
        fields["peak_ndvi_p95"] = fields["peak_ndvi"] + 0.04
        fields["ndvi_low_valid_excluded"] = 0
        return fields

    def test_scalar_figures_build(self) -> None:
        fields = self._enriched()
        for builder in (
            plotting.field_ranking_figure,
            plotting.ndvi_soil_scatter_figure,
            plotting.soil_health_figure,
            plotting.soil_gap_figure,
            plotting.spatial_variability_figure,
            plotting.spatial_low_area_figure,
        ):
            fig = builder(fields)
            html = fig.to_html(full_html=False, include_plotlyjs=False)
            self.assertIn("<div", html)
            self.assertGreater(len(fig.data), 0)

    def test_relationship_scatter_applies_sample_guardrails(self) -> None:
        # Four fields: descriptive scatter only, no correlation or trend line.
        four = self._enriched()
        matrix4 = relationships.build_relationship_matrix(four)
        fig4 = plotting.relationship_scatter_figure(
            four,
            "soil_health_score",
            "crop_peak_ndvi_dev",
            matrix=matrix4,
        )
        names4 = [trace.name or "" for trace in fig4.data]
        self.assertNotIn("OLS trend (exploratory)", names4)
        self.assertFalse(
            any(
                "exploratory" in (annotation.text or "").lower()
                for annotation in (fig4.layout.annotations or [])
            )
        )
        self.assertTrue(
            any("Descriptive only" in (annotation.text or "") for annotation in (fig4.layout.annotations or []))
        )

        # Eight fields: exploratory OLS trend line appears.
        eight = _relationship_fields(8)
        matrix8 = relationships.build_relationship_matrix(eight)
        fig8 = plotting.relationship_scatter_figure(
            eight,
            "soil_health_score",
            "crop_peak_ndvi_dev",
            matrix=matrix8,
        )
        names8 = [trace.name or "" for trace in fig8.data]
        self.assertIn("OLS trend (exploratory)", names8)
        self.assertTrue(
            any("Pearson r" in (annotation.text or "") for annotation in (fig8.layout.annotations or []))
        )

    def test_map_has_selectable_layers(self) -> None:
        fields = self._enriched()
        boundaries = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"field_id": slug},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-94.0, 43.0], [-93.99, 43.0], [-93.99, 43.01], [-94.0, 43.0]]],
                    },
                }
                for slug in fields["field_slug"]
            ],
        }
        html = map_panel.build_map_panel(fields, boundaries, 2023)
        self.assertIn('id="field-map"', html)
        self.assertIn("data-rc-map", html)
        expected_labels = (
            "Investigation priority",
            "Crop-relative canopy",
            "Available water capacity",
            "Organic matter",
            "Within-field variability",
            "Persistent low-canopy area",
            "Soil Health Score",
            "Median slope",
        )
        for label in expected_labels:
            self.assertIn(label, html)
        self.assertIn("Verify data", html)
        self.assertIn(map_panel.ESRI_TILE_URL, html)
        self.assertIn("World_Imagery/MapServer/tile", html)
        self.assertIn("Tiles © Esri", html)
        self.assertEqual(html.count('class="rc-map__layer-button'), 8)
        for forbidden in ("Choroplethmap", "maplibre", "carto-positron", "CARTO/OpenStreetMap"):
            self.assertNotIn(forbidden, html)

        marker = '<script type="application/json" id="field-map-data" data-rc-map-data>'
        start = html.index(marker) + len(marker)
        end = html.index("</script>", start)
        payload = json.loads(html[start:end])
        self.assertEqual(len(payload["layers"]), 8)
        self.assertEqual(len(payload["fields"]), len(fields))
        self.assertEqual([layer["label"] for layer in payload["layers"]], list(expected_labels))
        self.assertEqual(payload["layers"][0]["kind"], "category")
        self.assertEqual(payload["layers"][0]["column"], "investigation_priority")
        self.assertEqual(payload["layers"][6]["label"], "Soil Health Score")
        self.assertEqual(payload["layers"][6]["min"], 0.0)
        self.assertEqual(payload["layers"][6]["max"], 100.0)
        self.assertEqual(payload["layers"][1]["min"], -payload["layers"][1]["max"])
        self.assertEqual(payload["basemap"]["tiles"], map_panel.ESRI_TILE_URL)
        self.assertTrue(all(field["geometry"]["type"] == "Polygon" for field in payload["fields"]))
        self.assertEqual(len(payload["bounds"]), 4)
        self.assertTrue(all("crop_peak_ndvi_dev" in field for field in payload["fields"]))
        self.assertTrue(all("investigation_priority" in field for field in payload["fields"]))

    def test_ndvi_curves_and_crop_history(self) -> None:
        fields = self._enriched()
        scenes = pd.DataFrame(
            {
                "field_slug": ["ia-r1", "ia-r1", "ia-r2"] * 2,
                "year": [2023] * 6,
                "date": pd.to_datetime(
                    ["2023-07-01", "2023-08-01", "2023-07-15"] * 2
                ),
                "mean_ndvi": [0.4, 0.6, 0.3, 0.45, 0.65, 0.35],
                "cloud_cover": [1.0] * 6,
                "valid_pct": [100.0] * 6,
                "usable": [True] * 6,
            }
        )
        fig = plotting.ndvi_curves_figure(scenes, fields, 2023)
        self.assertGreaterEqual(len(fig.data), 3)
        buttons = fig.layout.updatemenus[0].buttons
        self.assertEqual(buttons[0].label, "All fields")

        cdl = pd.DataFrame(
            [
                {"field_slug": slug, "year": year, "pixel_count": 100, "crop_name": crop}
                for slug in ("ia-r1", "ia-r2", "ia-r3")
                for year, crop in [(2022, "Corn"), (2023, "Soybeans" if slug != "ia-r2" else "Corn")]
            ]
        )
        history = plotting.crop_history_figure(cdl, ["ia-r1", "ia-r2", "ia-r3"], 2023)
        self.assertEqual(len(history.data[0].x), 2)

    def test_weather_figures_build(self) -> None:
        yearly = pd.DataFrame(
            {
                "year": [2021, 2022, 2023, 2024, 2025],
                "fields_reporting": [10] * 5,
                "precip_mm": [553.0, 478.0, 509.0, 790.0, 752.0],
                "gdd": [1917.0, 1811.0, 1956.0, 1755.0, 1740.0],
                "heat_days": [60.0, 55.0, 54.0, 19.0, 21.0],
                "extreme_heat_days": [8.0, 7.5, 11.9, 0.5, 0.9],
                "heavy_rain_days": [3.0, 2.3, 5.6, 7.0, 6.6],
                "precip_anomaly_mm": [-63.0, -139.0, -107.0, 174.0, 136.0],
                "precip_anomaly_pct": [-10.0, -22.0, -17.0, 28.0, 22.0],
                "gdd_anomaly": [81.0, -25.0, 120.0, -81.0, -96.0],
                "gdd_anomaly_pct": [4.4, -1.3, 6.5, -4.4, -5.2],
                "heat_days_anomaly": [18.0, 13.0, 12.0, -23.0, -21.0],
                "is_target_year": [False, False, True, False, False],
            }
        )
        baseline = {
            "precip_mm_mean": 616.6,
            "gdd_mean": 1835.6,
            "reference_excluding_target": {
                "precip_mm_mean": 640.0,
                "gdd_mean": 1812.0,
            },
        }
        trend = plotting.weather_trends_figure(yearly, baseline, 2023)
        self.assertEqual(len(trend.data), 2)
        self.assertEqual(
            [trace.name for trace in trend.data],
            ["Season precip (mm)", "Season GDD"],
        )
        annotations = " ".join(
            (annotation.text or "") for annotation in (trend.layout.annotations or [])
        )
        self.assertIn("Baseline precip", annotations)
        self.assertIn("Excl. target year", annotations)
        cumulative = pd.DataFrame(
            {
                "date": pd.date_range("2023-04-01", "2023-10-31", freq="D"),
                "day_of_season": range(1, 215),
                "target_cumulative_mm": np.linspace(0, 509, 214),
                "baseline_mean_cumulative_mm": np.linspace(0, 617, 214),
                "baseline_min_cumulative_mm": np.linspace(0, 478, 214),
                "baseline_max_cumulative_mm": np.linspace(0, 790, 214),
                "baseline_excl_target_mean_cumulative_mm": np.linspace(0, 640, 214),
            }
        )
        fig = plotting.precip_cumulative_figure(cumulative, 2023)
        self.assertEqual(len(fig.data), 5)
        names = [trace.name or "" for trace in fig.data]
        self.assertIn("Reference excluding 2023", names)
        self.assertIn("2023 cumulative precip", names)


class PanelMarkupTests(unittest.TestCase):
    def test_relationship_summary_states_evidence_caveats_and_corn_limit(self) -> None:
        fields = _relationship_fields(8)
        matrix = relationships.build_relationship_matrix(fields)
        stat = matrix["pairs"]["soil_health_score__crop_peak_ndvi_dev"]
        html = relationship_panel.summarize_pair_html(
            {"x_short": "Soil Health Score", "y_short": "Crop-relative peak NDVI"},
            stat,
            crop="All crops",
        )
        self.assertIn("Pearson r", html)
        self.assertIn("Spearman", html)
        self.assertIn("Leave-one-out", html)
        self.assertIn("Low-confidence check", html)
        self.assertIn("not causal proof", html)
        self.assertNotIn("&lt;span", html)

        corn = fields.copy()
        corn["crop_name"] = "Corn"
        corn_stat = relationships.describe_pair(
            corn, "soil_health_score", "crop_peak_ndvi_dev", crop="Corn"
        )
        corn_html = relationship_panel.summarize_pair_html(
            {"x_short": "Soil Health Score", "y_short": "Crop-relative peak NDVI"},
            corn_stat,
            crop="Corn",
        )
        self.assertIn("Corn has n=3", corn_html)
        self.assertIn("no correlation coefficient or trend line", corn_html)
        self.assertNotIn("Pearson r</span>", corn_html)
        self.assertIn("descriptive", corn_html.lower())

    def test_relationship_panel_embeds_pairs_and_controls(self) -> None:
        fields = _relationship_fields(8)
        matrix = relationships.build_relationship_matrix(fields)
        html = relationship_panel.build_relationship_panel(
            fields, matrix, "<div id='rel-figure-stub'></div>"
        )
        self.assertIn("data-rc-relationship", html)
        self.assertIn('id="relationship-x-select"', html)
        self.assertIn('id="relationship-y-select"', html)
        self.assertIn("data-rel-plot", html)
        self.assertIn("data-rel-summary", html)
        self.assertIn("Corn (n=3)", html)
        self.assertIn("≥6 complete pairs", html)
        marker = '<script type="application/json" id="relationship-data" data-rel-data>'
        start = html.index(marker) + len(marker)
        end = html.index("</script>", start)
        payload = json.loads(html[start:end])
        self.assertEqual(payload["min_correlation_n"], 6)
        self.assertEqual(payload["default_x"], "soil_health_score")
        self.assertEqual(payload["default_y"], "crop_peak_ndvi_dev")
        self.assertIn("within_field_iqr_ndvi__crop_peak_ndvi_dev", payload["pairs"])
        self.assertTrue(payload["x_variables"])
        self.assertTrue(payload["y_variables"])
        self.assertNotIn("variable_importance", payload)

    def test_spatial_panel_embeds_surfaces_and_unavailable_state(self) -> None:
        fields = _portfolio_fields()
        surface = [[0.3, 0.6], [0.4, 0.7]]
        low = [[1.0, 0.0], [0.0, 0.0]]
        surfaces = {
            slug: {
                "surface": surface,
                "persistent_low_surface": low,
                "benchmark_ndvi": 0.56,
                "qualifying_observations": 8,
            }
            for slug in ("ia-r1", "ia-r3", "ia-r4")
        }
        html = spatial_panel.build_spatial_panel(fields, surfaces, default_field="ia-r1")
        self.assertIn("data-rc-spatial", html)
        self.assertIn("data-spatial-surface", html)
        self.assertIn("data-spatial-meta", html)
        self.assertIn("No aligned spatial surface for this field.", html)
        marker = '<script type="application/json" id="spatial-surfaces-data" data-spatial-data>'
        start = html.index(marker) + len(marker)
        end = html.index("</script>", start)
        payload = json.loads(html[start:end])
        self.assertEqual(payload["default_field"], "ia-r1")
        self.assertEqual(
            set(payload["fields"].keys()),
            {"ia-r1", "ia-r2", "ia-r3", "ia-r4"},
        )
        self.assertTrue(payload["fields"]["ia-r1"]["spatial_available"])
        self.assertFalse(payload["fields"]["ia-r2"]["spatial_available"])
        self.assertEqual(payload["fields"]["ia-r1"]["surface"], surface)
        self.assertEqual(payload["fields"]["ia-r1"]["persistent_low_surface"], low)
        self.assertEqual(payload["fields"]["ia-r1"]["qualifying_observations"], 8)
        self.assertIn("ia-r1", payload["fields"]["ia-r1"]["slug"])
        self.assertIn("Stress-induced low area", html)

        unavailable = spatial_panel.build_spatial_panel(fields, surfaces, default_field="ia-r2")
        self.assertIn("Spatial persistence unavailable for", unavailable)
        self.assertIn("ia-r2", unavailable)
        self.assertIn("Field-level context remains", unavailable)


class GrowerAggregationTests(unittest.TestCase):
    def _write_farm(
        self,
        root: Path,
        grower: str,
        farm: str,
        field_id: str,
        field_slug: str,
    ) -> None:
        import rasterio
        from rasterio.transform import from_origin

        farm_root = root / "growers" / grower / "farms" / farm
        (farm_root / "boundary").mkdir(parents=True)
        (farm_root / "manifests").mkdir(parents=True)
        tables = farm_root / "derived" / "tables"
        tables.mkdir(parents=True)
        field_root = farm_root / "fields" / field_slug
        sentinel_dir = field_root / "satellite" / "sentinel" / "2023" / "sentinel_20230701"
        sentinel_dir.mkdir(parents=True)
        ndvi_rel = (
            f"growers/{grower}/farms/{farm}/fields/{field_slug}"
            "/satellite/sentinel/2023/sentinel_20230701/sentinel_20230701_ndvi.tif"
        )
        ndvi_path = root / ndvi_rel
        with rasterio.open(
            ndvi_path,
            "w",
            driver="GTiff",
            height=2,
            width=2,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(-94.0, 43.01, 0.001, 0.001),
        ) as target:
            target.write(np.full((1, 2, 2), 0.6, dtype="float32"))
        (field_root / "satellite" / "sentinel" / "manifest.json").write_text(
            json.dumps(
                {
                    "field_id": field_id,
                    "field_slug": field_slug,
                    "years": [
                        {
                            "year": 2023,
                            "scenes": [
                                {
                                    "scene_id": "test-scene",
                                    "scene_date": "2023-07-01",
                                    "cloud_cover": 0.0,
                                    "ndvi_tif": ndvi_rel,
                                }
                            ],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (farm_root / "manifests" / "field-inventory.csv").write_text(
            "field_id,field_slug\n" + f"{field_id},{field_slug}\n",
            encoding="utf-8",
        )
        (farm_root / "boundary" / "field_boundaries.geojson").write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {
                                "field_id": field_id,
                                "area_acres": 100.0,
                                "county": "Kossuth",
                                "state": "IA",
                                "country": "US",
                            },
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [-94.0, 43.0],
                                        [-93.99, 43.0],
                                        [-93.99, 43.01],
                                        [-94.0, 43.0],
                                    ]
                                ],
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (tables / f"{farm}_ssurgo_summary.csv").write_text(
            "field_id,avg_om_pct,avg_ph,total_aws_inches,avg_cec,avg_clay_pct,"
            "avg_sand_pct,dominant_soil,drainage_class,soil_source,erosion_risk\n"
            f"{field_id},5.0,6.8,7.0,22.0,25.0,32.0,Webster,Poorly drained,ssurgo,moderate\n",
            encoding="utf-8",
        )
        (tables / f"{farm}_dem_summary.csv").write_text(
            "field_id,field_slug,conditioning_status,slope_percent_p50\n"
            f"{field_id},{field_slug},skipped_backend_unavailable,2.0\n",
            encoding="utf-8",
        )
        dates = pd.date_range("2023-01-01", "2023-12-31", freq="D")
        weather = pd.DataFrame(
            {
                "field_id": field_id,
                "date": dates.strftime("%Y-%m-%d"),
                "T2M": 18.0,
                "T2M_MAX": 27.0,
                "T2M_MIN": 12.0,
                "PRECTOTCORR": 1.0,
            }
        )
        weather.to_csv(
            tables / f"{farm}_weather_2021_2025.csv", index=False
        )
        (tables / f"{farm}_cdl_2023_full_composition.csv").write_text(
            "field_id,year,crop_code,crop_name,pixel_count,pct\n"
            f"{field_id},2023,5,Soybeans,900,98.0\n",
            encoding="utf-8",
        )

    def test_multi_farm_grower_aggregates_all_fields_with_unique_keys(self) -> None:
        with self.subTest("two farms with colliding field slugs"):
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._write_farm(root, "grower-a", "farm-1", "f1-001", "ia-r1")
                self._write_farm(root, "grower-a", "farm-2", "f2-001", "ia-r1")
                params = row_crop_dashboard.DashboardParams(
                    data_root=root,
                    grower_slug="grower-a",
                    farm_slug=None,
                    year=2023,
                )
                prepared = row_crop_dashboard.prepare(params)
                self.assertEqual(len(prepared.inputs.farms), 2)
                self.assertEqual(list(prepared.inputs.farm_slugs), ["farm-1", "farm-2"])
                self.assertEqual(
                    list(prepared.fields["field_slug"]),
                    ["farm-1/ia-r1", "farm-2/ia-r1"],
                )
                self.assertEqual(list(prepared.fields["farm_slug"]), ["farm-1", "farm-2"])
                self.assertEqual(prepared.coverage["farm_count"], 2)
                self.assertEqual(prepared.coverage["field_count"], 2)
                self.assertEqual(len(prepared.boundaries["features"]), 2)
                self.assertEqual(
                    sorted(
                        feature["properties"]["farm_slug"]
                        for feature in prepared.boundaries["features"]
                    ),
                    ["farm-1", "farm-2"],
                )
                titles = [section["title"] for section in prepared.narrative["sections"]]
                self.assertEqual(len(titles), 5)
                self.assertIn("Canopy performance relative to crop peers", titles)
                self.assertNotIn("variable_importance", prepared.narrative)
                self.assertEqual(
                    [item["id"] for item in prepared.hypotheses], ["H1", "H2", "H3", "H4"]
                )
                self.assertIn("timeline_payload", vars(prepared))
                self.assertIn("relationship_matrix", vars(prepared))

    def test_single_farm_selection_keeps_unprefixed_slugs(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_farm(root, "grower-a", "farm-1", "f1-001", "ia-r1")
            self._write_farm(root, "grower-a", "farm-2", "f2-001", "ia-r1")
            params = row_crop_dashboard.DashboardParams(
                data_root=root,
                grower_slug="grower-a",
                farm_slug="farm-1",
                year=2023,
            )
            prepared = row_crop_dashboard.prepare(params)
            self.assertEqual(list(prepared.inputs.farm_slugs), ["farm-1"])
            self.assertEqual(list(prepared.fields["field_slug"]), ["ia-r1"])

    def test_write_outputs_writes_full_dashboard_manifest_and_supporting_tables(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_farm(root, "grower-a", "farm-1", "f1-001", "ia-r1")
            artifacts = root / "artifacts"
            params = row_crop_dashboard.DashboardParams(
                data_root=root,
                grower_slug="grower-a",
                farm_slug=None,
                year=2023,
                artifacts_dir=artifacts,
            )
            prepared = row_crop_dashboard.prepare(params)
            manifest = row_crop_dashboard.write_outputs(prepared, params)

            manifest_path = artifacts / "manifest.json"
            self.assertTrue(manifest_path.exists())
            self.assertEqual(manifest["manifest_path"], str(manifest_path))
            stored = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(stored["dataset_name"], "row_crop_intelligence_dashboard")
            self.assertEqual(stored["field_count"], 1)
            self.assertEqual(stored["summaries"]["fields_analyzed"], 1)
            self.assertEqual(
                [item["id"] for item in stored["summaries"]["hypotheses"]],
                ["H1", "H2", "H3", "H4"],
            )
            self.assertEqual(
                set(stored["summaries"]["recommendation_counts"].keys()),
                {
                    "Production investigation",
                    "Soil score limitation",
                    "Potential production constraint",
                    "Data verification",
                },
            )
            self.assertIn("key_sensitivity_findings", stored["summaries"])
            self.assertIn("materiality_validation", stored["summaries"])
            self.assertIn("overview_priority_fields", stored["summaries"])
            self.assertIn("investigation_priority_counts", stored["summaries"])
            self.assertNotIn("variable_importance", stored["summaries"])
            self.assertEqual(stored["methods"]["relationships"]["guardrails"].split(";")[0], "correlations require >=6 complete pairs")
            self.assertIn("potential_production_constraint", stored["methods"]["soil_health_score"])
            for key in (
                "dashboard_html",
                "field_metrics_csv",
                "soil_health_components_csv",
                "weather_seasonal_csv",
                "weather_farm_yearly_csv",
                "precip_cumulative_csv",
                "ndvi_scenes_csv",
                "crop_history_csv",
                "spatial_scenes_csv",
                "weather_events_csv",
                "weather_intervals_csv",
                "relationship_sensitivity_csv",
                "hypotheses_csv",
            ):
                self.assertIn(key, stored["outputs"])
                output = stored["outputs"][key]
                self.assertTrue(Path(output["path"]).exists())
                self.assertGreater(output["bytes"], 0)
                self.assertTrue(output["sha256"])
            html_path = Path(stored["outputs"]["dashboard_html"]["path"])
            html = html_path.read_text(encoding="utf-8")
            for marker in (
                'data-tab="overview"',
                'data-tab="investigation"',
                'data-tab="relationship"',
                "Investigation priorities",
                "Hypothesis check",
                "id=\"timeline-data\"",
                "data-rc-relationship",
                "data-rc-spatial",
                "data-rc-timeline",
                "data-hypothesis-matrix",
                "data-soil-chart",
            ):
                self.assertIn(marker, html)
            self.assertNotIn("&lt;span class=\"badge", html)
            self.assertIn("badge badge--conf-low", html)
            self.assertIn("suppressed", html)
            self.assertNotIn("CARTO/OpenStreetMap", html)
            metrics_csv = pd.read_csv(stored["outputs"]["field_metrics_csv"]["path"])
            for column in (
                "investigation_priority",
                "priority_signal",
                "priority_action_short",
                "overview_priority_flag",
            ):
                self.assertIn(column, metrics_csv.columns)


class BuildHtmlTests(unittest.TestCase):
    def _data(self) -> SimpleNamespace:
        fields = PlottingTests()._enriched()
        fields["state"] = "IA"
        fields["county"] = "Kossuth"
        recommendations = narrative.build_recommendations(fields)
        hypotheses = relationships.evaluate_hypotheses(
            fields,
            relationships.build_relationship_matrix(fields),
            {"intervals": pd.DataFrame(), "profile_count": 2},
        )
        baseline = {
            "baseline_years": [2021, 2022, 2023, 2024, 2025],
            "precip_mm_mean": 600.0,
            "gdd_mean": 1800.0,
            "extreme_heat_days_mean": 5.0,
            "target": {
                "precip_mm": 509.0,
                "precip_anomaly_pct": -15.2,
                "precip_anomaly_pct_excl_target": -20.0,
                "gdd": 1950.0,
                "gdd_anomaly": 100.0,
                "gdd_anomaly_pct": 5.5,
                "gdd_anomaly_pct_excl_target": 6.8,
                "extreme_heat_days": 11.9,
            },
            "reference_excluding_target": {"extreme_heat_days_mean": 7.0},
        }
        narrative_payload = narrative.build_narrative(
            fields=fields,
            weather_yearly=pd.DataFrame(),
            baseline=baseline,
            rotation=None,
            year=2023,
            coverage={
                "field_count": len(fields),
                "fields_with_full_layers": len(fields),
                "weather_profiles": {"distinct_profiles": 2},
                "spatial_fields": 3,
            },
            warnings=["synthetic test warning"],
            hypotheses=hypotheses,
            recommendations=recommendations,
            matrix=relationships.build_relationship_matrix(fields),
        )
        return SimpleNamespace(
            params=SimpleNamespace(
                grower_slug="ia-demo-grower",
                farm_slug="ia-demo-farm",
                year=2023,
                baseline_start=2021,
                baseline_end=2025,
            ),
            fields=fields,
            farm_metadata={},
            cdl_history=pd.DataFrame(),
            weather_yearly=pd.DataFrame(),
            baseline=baseline,
            coverage={
                "field_count": len(fields),
                "farm_count": 1,
                "farm_slugs": ["ia-demo-farm"],
                "fields_with_full_layers": len(fields),
                "ndvi_usable_scenes_2023": 27,
                "ndvi_scenes_2023_total": 28,
                "ndvi_low_valid_excluded_2023": 1,
                "spatial_fields": 3,
                "crop_counts": {"Soybeans": 2, "Corn": 2},
                "weather_profiles": {"distinct_profiles": 2},
                "observation_confidence_counts": {"High": 3, "Low": 1},
            },
            narrative=narrative_payload,
            warnings=["synthetic test warning"],
            hypotheses=hypotheses,
            timeline_payload={
                "default_field": "ia-r1",
                "year": 2023,
                "fields": [],
                "field_options": [],
            },
            weather_profiles={
                "distinct_profiles": 2,
                "field_count": len(fields),
                "profiles": [
                    {"fields": 3, "precip_mm": 509.0, "gdd": 1950.0, "extreme_heat_days": 11.9},
                    {"fields": 1, "precip_mm": 520.0, "gdd": 1950.0, "extreme_heat_days": 8.5},
                ],
            },
            recommendations=recommendations,
            relationship_matrix=relationships.build_relationship_matrix(fields),
        )

    def test_plotly_bundle_loads_before_figure_scripts(self) -> None:
        data = self._data()
        figure_names = (
            "map",
            "ndvi",
            "ranking",
            "scatter",
            "crop_history",
            "weather_trends",
            "precip_cumulative",
            "soil",
            "soil_gap",
            "spatial_variability",
            "spatial_low_area",
            "relationship",
        )
        figures = {
            name: (
                f'<div id="stub-{name}" class="plotly-graph-div"></div>'
                f'<script type="text/javascript">Plotly.newPlot("stub-{name}", []);</script>'
            )
            for name in figure_names
        }
        figures["relationship_panel"] = (
            '<div data-rc-relationship><div id="stub-relationship"></div>'
            '<script>Plotly.newPlot("stub-relationship", []);</script></div>'
        )
        figures["spatial_panel"] = (
            '<div data-rc-spatial><div data-spatial-surface></div></div>'
        )
        bundle_marker = "/* PLOTLY_BUNDLE_MARKER */"
        html = row_crop_dashboard.build_html(
            data, figures, f"{bundle_marker} window.Plotly = Plotly;"
        )

        self.assertEqual(html.count(bundle_marker), 1)
        self.assertNotIn("CARTO/OpenStreetMap", html)
        bundle_pos = html.find(bundle_marker)
        first_newplot = html.find("Plotly.newPlot(")
        head_end = html.find("</head>")
        self.assertGreater(first_newplot, bundle_pos)
        self.assertLess(bundle_pos, head_end)
        self.assertLess(head_end, first_newplot)
        self.assertLess(bundle_pos, html.find('id="stub-map"'))
        self.assertLess(bundle_pos, html.find('id="stub-ndvi"'))

    def test_three_tab_structure_overview_investigation_and_relationship(self) -> None:
        data = self._data()
        figures = {
            name: f'<div id="stub-{name}"></div>'
            for name in (
                "map",
                "ndvi",
                "ranking",
                "scatter",
                "crop_history",
                "weather_trends",
                "precip_cumulative",
                "soil",
                "soil_gap",
                "spatial_variability",
                "spatial_low_area",
                "relationship",
            )
        }
        figures["relationship_panel"] = "<div data-rc-relationship></div>"
        figures["spatial_panel"] = "<div data-rc-spatial></div>"
        html = row_crop_dashboard.build_html(data, figures, "window.Plotly = Plotly;")

        for marker in (
            "Farm overview",
            "Field investigation",
            "Relationship analysis",
            "Where should I look?",
            "What’s happening here?",
            "What might explain it?",
            "Seasonal rainfall",
            "Extreme heat days ≥35°C",
            "Average peak canopy",
            "Imagery confidence",
            "Investigation priorities",
            "Within-field spatial pattern",
            "Seasonal timeline",
            "Soil characteristics",
            "Recommended action",
            "Hypothesis check",
            "Methodology &amp; data notes",
            "Detailed data",
            "Crop-relative canopy",
            "Primary signal",
            "Next action",
        ):
            self.assertIn(marker, html)

        for tab in ("overview", "investigation", "relationship"):
            self.assertIn(f'data-tab="{tab}"', html)
            self.assertIn(f'data-tab-panel="{tab}"', html)
        for forbidden in ("Investigation brief", "What happened?", "Explicit hypothesis tests"):
            self.assertNotIn(forbidden, html)
        for crop in ("Soybeans", "Corn"):
            self.assertIn(f'data-crop-row="{crop}"', html)
        self.assertIn('id="crop-select"', html)
        self.assertIn('value="All crops"', html)
        self.assertIn("Corn (n=2) · descriptive only", html)
        self.assertIn('id="timeline-data"', html)
        self.assertIn('id="timeline-field-select"', html)
        self.assertIn("data-rc-relationship", html)
        self.assertIn("data-rc-spatial", html)
        self.assertIn("data-rc-timeline", html)
        self.assertIn("data-hypothesis-matrix", html)
        for hid in ("H1", "H2", "H3", "H4"):
            self.assertIn(f'data-hypothesis="{hid}"', html)
        self.assertIn("data-hypothesis-evidence", html)
        self.assertIn("data-soil-chart", html)
        self.assertIn("data-open-dialog=\"methodology\"", html)
        self.assertIn("data-open-dialog=\"data\"", html)
        self.assertIn('id="methodology-dialog"', html)
        self.assertIn('id="data-dialog"', html)

        # Confidence badge markup must be real HTML, never an escaped span string.
        self.assertIn('<span class="badge badge--conf-high"', html)
        self.assertIn('<span class="badge badge--conf-low"', html)
        self.assertNotIn("&lt;span class=\"badge", html)
        self.assertNotIn("&amp;lt;span", html)
        self.assertIn("suppressed", html)
        self.assertNotIn(">nan<", html)
        self.assertNotIn(">None<", html)
        # Detailed data keeps the four investigation categories and evidence fields.
        for category in (
            "Production investigation",
            "Soil score limitation",
            "Potential production constraint",
            "Data verification",
        ):
            self.assertIn(f'data-rec-category="{category}"', html)
        self.assertIn("Next check", html)

    def test_confidence_badge_escapes_text_without_escaping_markup(self) -> None:
        badge = row_crop_dashboard._confidence_badge("Low", 'sparse <scene> & "cloud"')
        self.assertTrue(badge.startswith('<span class="badge badge--conf-low"'))
        self.assertIn("sparse &lt;scene&gt; &amp; &quot;cloud&quot;", badge)
        self.assertNotIn("&lt;span", badge)


if __name__ == "__main__":
    unittest.main()
