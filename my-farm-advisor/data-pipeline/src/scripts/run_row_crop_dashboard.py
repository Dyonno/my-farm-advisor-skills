#!/usr/bin/env python3
"""Render the reusable grower-level Row Crop Intelligence Plotly dashboard.

Usage:
    DATA_PIPELINE_DATA_ROOT=/abs/path \\
        python data-pipeline/src/scripts/run_row_crop_dashboard.py \\
        --grower ia-demo-grower --year 2023
    # Optional: --farm ia-demo-farm to restrict the run to one farm

With --farm omitted, the command discovers every farm under the grower and
analyzes all fields together. It computes target-year NDVI, 2021-2025
growing-season weather baseline metrics, CDL crop history, and the transparent
Soil Health Score, then writes one interactive Plotly HTML dashboard plus
supporting CSVs and manifest under:

    ${DATA_PIPELINE_DATA_ROOT}/dashboards/row-crop-intelligence/<grower>/<year>/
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

DEFAULT_ARTIFACTS_DIR = DATA_ROOT / "dashboards" / "row-crop-intelligence"
DEFAULT_GROWER = "ia-demo-grower"
DEFAULT_YEAR = 2023
DEFAULT_BASELINE_START = 2021
DEFAULT_BASELINE_END = 2025


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render the grower-level Row Crop Intelligence Plotly dashboard "
            "(NDVI + weather baseline + soil health + crop history)"
        )
    )
    parser.add_argument(
        "--grower",
        default=DEFAULT_GROWER,
        help=f"Grower slug (default: {DEFAULT_GROWER})",
    )
    parser.add_argument(
        "--farm",
        default=None,
        help=(
            "Optional farm slug; omit to analyze every farm discovered "
            "under the grower"
        ),
    )
    parser.add_argument(
        "--year",
        type=int,
        default=DEFAULT_YEAR,
        help=f"Analysis year (default: {DEFAULT_YEAR})",
    )
    parser.add_argument(
        "--baseline-start",
        type=int,
        default=DEFAULT_BASELINE_START,
        help=f"First climate baseline year (default: {DEFAULT_BASELINE_START})",
    )
    parser.add_argument(
        "--baseline-end",
        type=int,
        default=DEFAULT_BASELINE_END,
        help=f"Last climate baseline year (default: {DEFAULT_BASELINE_END})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "Dashboard HTML path (default: "
            "<artifacts-dir>/<grower>/<year>/<grower>_<year>_row_crop_intelligence_dashboard.html)"
        ),
    )
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=None,
        help=(
            "Directory for the HTML dashboard, supporting CSVs, and manifest "
            f"(default: {DEFAULT_ARTIFACTS_DIR}/<grower>/<year>)"
        ),
    )
    parser.add_argument(
        "--ndvi-min-valid-pct",
        type=float,
        default=10.0,
        help="Minimum valid-pixel percent for a Sentinel scene to be usable (default: 10)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved inputs and summary metrics without writing outputs",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ensure_skill_path("row-crop-intelligence-dashboard")

    import row_crop_dashboard as dashboard

    params = dashboard.DashboardParams(
        data_root=DATA_ROOT,
        grower_slug=args.grower,
        farm_slug=args.farm,
        year=args.year,
        baseline_start=args.baseline_start,
        baseline_end=args.baseline_end,
        output_path=args.output,
        artifacts_dir=args.artifacts_dir,
        ndvi_min_valid_pct=args.ndvi_min_valid_pct,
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
