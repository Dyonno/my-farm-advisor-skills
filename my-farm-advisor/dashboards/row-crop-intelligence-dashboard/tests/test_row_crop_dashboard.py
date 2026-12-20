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
import row_crop_dashboard  # noqa: E402
import soil_metrics  # noqa: E402
import weather_metrics  # noqa: E402


def _field_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "field_slug": "ia-r1",
                "crop_name": "Soybeans",
                "crop_code": 5,
                "crop_purity_pct": 98.0,
                "area_acres": 873.0,
                "peak_ndvi": 0.67,
                "season_mean_ndvi": 0.49,
                "ndvi_usable_scene_count": 5,
                "ndvi_scene_count": 5,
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
                "ndvi_usable_scene_count": 4,
                "ndvi_scene_count": 4,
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
                "peak_ndvi": 0.64,
                "season_mean_ndvi": 0.30,
                "ndvi_usable_scene_count": 9,
                "ndvi_scene_count": 9,
                "ndvi_low_valid_excluded": 0,
                "season_precip_mm": 500.3,
                "season_gdd": 1986.3,
                "avg_om_pct": 5.92,
                "avg_ph": 6.87,
                "total_aws_inches": 11.65,
                "avg_cec": 24.5,
                "avg_clay_pct": 25.0,
                "avg_sand_pct": 35.0,
                "dominant_soil": "Webster",
                "drainage_class": "Poorly drained",
                "erosion_risk": "moderate",
                "slope_percent_p50": 1.93,
            },
        ]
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
        ):
            self.assertIn(column, frame.columns)

        row = frame.loc[frame["field_slug"] == "ia-r1"].iloc[0]
        self.assertTrue(0.0 <= row["soil_health_score"] <= 100.37)
        self.assertEqual(row["limiting_component"], "Available water capacity")
        self.assertAlmostEqual(float(row["soil_health_coverage_pct"]), 100.0)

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

    def test_cumulative_precipitation_envelope(self) -> None:
        frames = [
            self._daily_weather(2023, 500.0, 28.0, 14.0),
            self._daily_weather(2024, 700.0, 28.0, 14.0),
            self._daily_weather(2025, 600.0, 28.0, 14.0),
        ]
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


class NarrativeTests(unittest.TestCase):
    def test_field_actions_assign_ranks_and_priority(self) -> None:
        frame = soil_metrics.compute_soil_health(_field_frame())
        result = narrative.build_field_actions(frame)
        self.assertEqual(set(result["ndvi_rank"]), {1, 2, 3})
        self.assertEqual(set(result["soil_rank"]), {1, 2, 3})
        for _, row in result.iterrows():
            self.assertIn(row["action_priority"], {"High", "Medium", "Maintain"})
            self.assertTrue(str(row["priority_action"]))
            self.assertTrue(str(row["recommended_action"]))
        # Lowest NDVI + low soil ranking field gets High priority.
        r2 = result.loc[result["field_slug"] == "ia-r2"].iloc[0]
        self.assertEqual(r2["action_priority"], "High")

    def test_narrative_sections_and_dynamic_crop_phrase(self) -> None:
        frame = soil_metrics.compute_soil_health(_field_frame())
        fields = narrative.build_field_actions(frame)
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
        }
        payload = narrative.build_narrative(
            fields=fields,
            weather_yearly=weather_yearly,
            baseline=baseline,
            rotation=None,
            year=2023,
            coverage={"field_count": 3, "fields_with_full_layers": 3},
            warnings=[],
        )
        self.assertEqual(len(payload["headline_cards"]), 3)
        self.assertGreaterEqual(len(payload["sections"]), 5)
        perf = next(
            section for section in payload["sections"] if section["title"].startswith("Canopy")
        )
        self.assertIn("2 Soybeans", perf["paragraph"])
        self.assertIn("1 Corn", perf["paragraph"])
        self.assertIn("2023", perf["paragraph"])
        self.assertIn("priority_fields", payload)
        importance = next(
            section
            for section in payload["sections"]
            if section["title"].startswith("What mattered most")
        )
        self.assertTrue(importance["bullets"])
        self.assertIn("variable_importance", payload)
        self.assertIn("associations_with_peak_ndvi", payload["variable_importance"])


class PlottingTests(unittest.TestCase):
    def _enriched(self) -> pd.DataFrame:
        frame = soil_metrics.compute_soil_health(_field_frame())
        frame["boundary_id"] = frame["field_slug"]
        frame["peak_ndvi_date"] = pd.Timestamp("2023-08-12")
        frame["peak_ndvi_p95"] = frame["peak_ndvi"] + 0.04
        frame["ndvi_low_valid_excluded"] = 0
        frame["ndvi_coverage_months"] = 5
        return narrative.build_field_actions(frame)

    def test_scalar_figures_build(self) -> None:
        fields = self._enriched()
        for builder in (
            plotting.field_ranking_figure,
            plotting.ndvi_soil_scatter_figure,
            plotting.soil_health_figure,
        ):
            fig = builder(fields)
            html = fig.to_html(full_html=False, include_plotlyjs=False)
            self.assertIn("<div", html)
            self.assertGreater(len(fig.data), 0)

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
        for label in (
            "Peak NDVI",
            "Soil Health Score",
            "Season precip (mm)",
            "Median slope (%)",
            "Acreage",
        ):
            self.assertIn(label, html)
        self.assertIn(map_panel.ESRI_TILE_URL, html)
        self.assertIn("World_Imagery/MapServer/tile", html)
        self.assertIn("Tiles © Esri", html)
        self.assertEqual(html.count('class="rc-map__layer-button'), 5)
        for forbidden in ("Choroplethmap", "maplibre", "carto-positron", "CARTO/OpenStreetMap"):
            self.assertNotIn(forbidden, html)

        marker = '<script type="application/json" id="field-map-data" data-rc-map-data>'
        start = html.index(marker) + len(marker)
        end = html.index("</script>", start)
        payload = json.loads(html[start:end])
        self.assertEqual(len(payload["layers"]), 5)
        self.assertEqual(len(payload["fields"]), len(fields))
        self.assertEqual(payload["layers"][0]["label"], "Peak NDVI")
        self.assertEqual(payload["layers"][1]["min"], 0.0)
        self.assertEqual(payload["layers"][1]["max"], 100.0)
        self.assertEqual(payload["basemap"]["tiles"], map_panel.ESRI_TILE_URL)
        self.assertTrue(all(field["geometry"]["type"] == "Polygon" for field in payload["fields"]))
        self.assertEqual(len(payload["bounds"]), 4)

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
        baseline = {"precip_mm_mean": 616.6, "gdd_mean": 1835.6}
        trend = plotting.weather_trends_figure(yearly, baseline, 2023)
        self.assertEqual(len(trend.data), 2)
        cumulative = pd.DataFrame(
            {
                "date": pd.date_range("2023-04-01", "2023-10-31", freq="D"),
                "day_of_season": range(1, 215),
                "target_cumulative_mm": np.linspace(0, 509, 214),
                "baseline_mean_cumulative_mm": np.linspace(0, 617, 214),
                "baseline_min_cumulative_mm": np.linspace(0, 478, 214),
                "baseline_max_cumulative_mm": np.linspace(0, 790, 214),
            }
        )
        fig = plotting.precip_cumulative_figure(cumulative, 2023)
        self.assertEqual(len(fig.data), 4)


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
                self.assertIn("What mattered most in 2023", titles)
                self.assertIn("variable_importance", prepared.narrative)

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


class BuildHtmlTests(unittest.TestCase):
    def test_plotly_bundle_loads_before_figure_scripts(self) -> None:
        fields = PlottingTests()._enriched()
        fields["state"] = "IA"
        fields["county"] = "Kossuth"
        fields["peak_ndvi_date"] = pd.Timestamp("2023-08-12")
        figures = {
            name: (
                f'<div id="stub-{name}" class="plotly-graph-div"></div>'
                f'<script type="text/javascript">Plotly.newPlot("stub-{name}", []);</script>'
            )
            for name in (
                "map",
                "ndvi",
                "ranking",
                "scatter",
                "crop_history",
                "weather_trends",
                "precip_cumulative",
                "soil",
            )
        }
        data = SimpleNamespace(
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
            baseline={"target": {}},
            coverage={"field_count": len(fields), "fields_with_full_layers": len(fields)},
            narrative={"headline_cards": [], "sections": [], "priority_fields": []},
        )
        bundle_marker = "/* PLOTLY_BUNDLE_MARKER */"
        html = row_crop_dashboard.build_html(
            data, figures, f"{bundle_marker} window.Plotly = Plotly;"
        )

        self.assertEqual(html.count(bundle_marker), 1)
        self.assertNotIn("CARTO/OpenStreetMap", html)
        self.assertIn("Field boundaries are drawn locally", html)
        bundle_pos = html.find(bundle_marker)
        first_newplot = html.find("Plotly.newPlot(")
        head_end = html.find("</head>")
        self.assertGreater(first_newplot, bundle_pos)
        self.assertLess(bundle_pos, head_end)
        self.assertLess(head_end, first_newplot)
        self.assertLess(bundle_pos, html.find('id="stub-map"'))
        self.assertLess(bundle_pos, html.find('id="stub-ndvi"'))


if __name__ == "__main__":
    unittest.main()
