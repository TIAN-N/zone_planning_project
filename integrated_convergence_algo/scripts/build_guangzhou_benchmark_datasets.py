#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""一键构建四套广州平台兼容数据并运行 RCA-LS/CBC 对比。"""

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from scripts.generate_test_data import generate_dataset
from scripts.run_solver_comparison import run_comparison


@dataclass(frozen=True)
class DatasetSpec:
    """单套广州基准数据的规模、空间尺度与容量紧张度。"""

    name: str
    district: str
    feature: str
    co_count: int
    sap_count: int
    seed: int
    compact_radius_km: float
    site_spread_km: float
    capacity_ratio: Optional[float]
    fixed_home_capacity: Optional[int]
    spatial_layout: str


DATASET_SPECS = (
    DatasetSpec(
        "test1_3_825_yuexiu_inner_outer_scatter", "yuexiu", "inner_outer_scatter",
        3, 825, 101, 0.70, 0.12, None, 5000, "inner_outer_scatter",
    ),
    DatasetSpec(
        "test2_5_1375_tianhe_inner_outer_scatter", "tianhe", "inner_outer_scatter",
        5, 1375, 202, 1.00, 0.16, None, 5000, "inner_outer_scatter",
    ),
    DatasetSpec(
        "test3_10_2750_panyu_inner_outer_scatter", "panyu", "inner_outer_scatter",
        10, 2750, 303, 1.40, 0.20, None, 5000, "inner_outer_scatter",
    ),
    DatasetSpec(
        "test4_15_4125_conghua_inner_outer_scatter", "conghua", "inner_outer_scatter",
        15, 4125, 404, 1.80, 0.24, None, 5000, "inner_outer_scatter",
    ),
)


def build_parser() -> argparse.ArgumentParser:
    """创建批量构建命令行解析器。"""

    parser = argparse.ArgumentParser(description="构建广州可视化平台基准数据")
    parser.add_argument("--dataset-root", type=Path, default=Path("dataset"))
    parser.add_argument(
        "--boundary-geojson",
        type=Path,
        default=Path("../zone_planning_visual/frontend/data/guangzhou-districts.geojson"),
    )
    return parser


def build_all(dataset_root: Path, boundary_geojson: Path) -> List[str]:
    """生成输入、运行双求解器并写出平台上传目录。

    Args:
        dataset_root: 四套测试集的根目录。
        boundary_geojson: 广州行政区边界 GeoJSON。

    Returns:
        已成功构建的数据集名称列表。
    """

    completed: List[str] = []
    for spec in DATASET_SPECS:
        dataset_dir = Path(dataset_root) / spec.name
        generate_dataset(
            output_dir=dataset_dir / "input",
            sap_count=spec.sap_count,
            co_count=spec.co_count,
            seed=spec.seed,
            district=spec.district,
            feature=spec.feature,
            ratio_2h=1.0,
            ratio_2c=0.0,
            ratio_2b=0.0,
            max_convergence_km=10.0,
            fiber_cost_per_km=10000.0,
            capacity_ratio_min=1.0,
            capacity_ratio_max=1.5,
            boundary_geojson=boundary_geojson,
            compact_radius_km=spec.compact_radius_km,
            site_spread_km=spec.site_spread_km,
            target_capacity_ratio=spec.capacity_ratio,
            fixed_home_capacity=spec.fixed_home_capacity,
            spatial_layout=spec.spatial_layout,
        )
        run_comparison(dataset_dir / "input", dataset_dir / "output")
        completed.append(spec.name)
    return completed


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数并执行四套数据的批量构建。"""

    args = build_parser().parse_args(argv)
    for dataset_name in build_all(args.dataset_root, args.boundary_geojson):
        print("已构建: {}".format(dataset_name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
