#!/usr/bin/env python3
"""Render the reusable field-year NDVI + weather + CDL dashboard.

Usage:
    DATA_PIPELINE_DATA_ROOT=/abs/path \\
        python data-pipeline/src/scripts/run_field_dashboard.py \\
        --field ia-r3 --year 2021

The command loads one field-year of Sentinel NDVI scenes, daily NASA POWER
weather, and USDA CDL composition, aligns them on one daily axis, and writes a
single four-panel PNG plus audit tables and a manifest.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bootstrap_runtime import ensure_runtime_environment

ensure_runtime_environment()

_SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPTS_DIR))
sys.path.insert(0, str(_SCRIPTS_DIR / "lib"))

from lib.paths import DATA_ROOT  # noqa: E402
from reporting_bootstrap import ensure_skill_path  # noqa: E402

DEFAULT_ARTIFACTS_DIR = DATA_ROOT / "dashboards" / "field-year-dashboard"
DEFAULT_GROWER = "ia-demo-grower"
DEFAULT_FARM = "ia-demo-farm"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render the aligned field-year NDVI + weather + CDL dashboard"
    )
    parser.add_argument(
        "--grower",
        default=DEFAULT_GROWER,
        help=f"Grower slug (default: {DEFAULT_GROWER})",
    )
    parser.add_argument(
        "--farm",
        default=DEFAULT_FARM,
        help=f"Farm slug (default: {DEFAULT_FARM})",
    )
    parser.add_argument("--field", required=True, help="Field slug, e.g. ia-r3")
    parser.add_argument("--year", type=int, required=True, help="Field year, e.g. 2021")

    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Dashboard PNG path (default: <artifacts-dir>/<field>_<year>_dashboard.png)",
    )
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=None,
        help=(
            "Directory for the aligned table, events, checks, and manifest "
            f"(default: {DEFAULT_ARTIFACTS_DIR}/<field>/<year>)"
        ),
    )

    parser.add_argument(
        "--season-mode",
        choices=("frost", "fixed"),
        default="frost",
        help="Season window strategy (default: frost-free window)",
    )
    parser.add_argument("--season-start", help="Explicit season start (YYYY-MM-DD)")
    parser.add_argument("--season-end", help="Explicit season end (YYYY-MM-DD)")
    parser.add_argument(
        "--frost-c",
        type=float,
        default=0.0,
        help="Frost threshold in °C (default: 0)",
    )
    parser.add_argument(
        "--frost-split-month",
        type=int,
        default=7,
        help="Month that separates spring and fall frost search (default: 7)",
    )

    parser.add_argument("--gdd-base-c", type=float, default=10.0, help="GDD base °C")
    parser.add_argument("--gdd-cap-c", type=float, default=30.0, help="GDD cap °C")

    parser.add_argument(
        "--heavy-rain-mm", type=float, default=25.0, help="Heavy-rain threshold (mm/day)"
    )
    parser.add_argument(
        "--wet-spell-mm", type=float, default=50.0, help="Wet-spell total threshold (mm)"
    )
    parser.add_argument(
        "--wet-spell-days", type=int, default=3, help="Wet-spell window (days)"
    )
    parser.add_argument("--heat-c", type=float, default=30.0, help="Heat threshold °C")
    parser.add_argument(
        "--heat-min-days", type=int, default=3, help="Minimum heat-period length (days)"
    )
    parser.add_argument(
        "--extreme-heat-c", type=float, default=35.0, help="Extreme-heat threshold °C"
    )
    parser.add_argument(
        "--frost-min-days",
        type=int,
        default=2,
        help="Minimum in-season frost-period length (days)",
    )
    parser.add_argument(
        "--hard-freeze-c", type=float, default=-5.0, help="Hard-freeze threshold °C"
    )
    parser.add_argument(
        "--dry-spell-days", type=int, default=14, help="Minimum dry-spell length (days)"
    )
    parser.add_argument(
        "--dry-day-mm", type=float, default=1.0, help="Dry-day threshold (mm/day)"
    )

    parser.add_argument(
        "--min-crop-purity",
        type=float,
        default=50.0,
        help="Minimum dominant-crop CDL purity percent (default: 50)",
    )
    parser.add_argument(
        "--ndvi-gap-warn-days",
        type=int,
        default=30,
        help="Warn when NDVI scene gaps exceed this many days (default: 30)",
    )
    parser.add_argument(
        "--ndvi-min-change",
        type=float,
        default=0.15,
        help="Minimum observed NDVI change to call an event (default: 0.15)",
    )
    parser.add_argument(
        "--max-events", type=int, default=6, help="Headline event cap (default: 6)"
    )
    parser.add_argument("--dpi", type=int, default=180, help="PNG resolution (default: 180)")
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=1_000_000,
        help="Shrink DPI until the PNG is under this size (default: 1000000)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved inputs and headline events without writing outputs",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ensure_skill_path("field-year-dashboard")

    import field_year_dashboard as dashboard

    params = dashboard.DashboardParams(
        data_root=DATA_ROOT,
        grower_slug=args.grower,
        farm_slug=args.farm,
        field_slug=args.field,
        year=args.year,
        output_path=args.output,
        artifacts_dir=args.artifacts_dir,
        season_mode=args.season_mode,
        season_start=args.season_start,
        season_end=args.season_end,
        frost_c=args.frost_c,
        frost_split_month=args.frost_split_month,
        gdd_base_c=args.gdd_base_c,
        gdd_cap_c=args.gdd_cap_c,
        heavy_rain_mm=args.heavy_rain_mm,
        wet_spell_mm=args.wet_spell_mm,
        wet_spell_days=args.wet_spell_days,
        heat_c=args.heat_c,
        heat_min_days=args.heat_min_days,
        extreme_heat_c=args.extreme_heat_c,
        frost_min_days=args.frost_min_days,
        hard_freeze_c=args.hard_freeze_c,
        dry_spell_days=args.dry_spell_days,
        dry_day_mm=args.dry_day_mm,
        min_crop_purity_pct=args.min_crop_purity,
        ndvi_gap_warn_days=args.ndvi_gap_warn_days,
        ndvi_min_change=args.ndvi_min_change,
        max_events=args.max_events,
        dpi=args.dpi,
        max_bytes=args.max_bytes,
        dry_run=args.dry_run,
    )

    if args.dry_run:
        print(dashboard.describe(params))
        print("Dry run: no outputs written.")
        return 0

    manifest = dashboard.write_outputs(dashboard.prepare(params), params)

    print(dashboard.describe(params))
    print("\nOutputs")
    for name, record in manifest["outputs"].items():
        if record:
            print(f"  {name:<26} {record['bytes']:>9,} bytes  {record['path']}")
    print(f"  manifest                   {manifest['manifest_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
