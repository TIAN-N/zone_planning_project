#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""校验实际测试集的地理、容量、成本和双求解器输出契约。"""

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from scripts.generate_test_data import DISTRICTS, _point_in_polygon


EXPECTED_FILES = {
    "rca_ls_convergence_result.csv",
    "rca_ls_result_statistics.csv",
    "cbc_convergence_result.csv",
    "cbc_result_statistics.csv",
    "solver_comparison.csv",
}


def build_parser() -> argparse.ArgumentParser:
    """创建数据集校验参数解析器。"""

    parser = argparse.ArgumentParser(description="校验广州测试数据集")
    parser.add_argument("--dataset-root", type=Path, default=Path("dataset"))
    return parser


def validate_all(dataset_root: Path) -> List[Dict[str, float]]:
    """校验根目录下的全部测试集。

    Args:
        dataset_root: 包含多个 ``test*_xx_yy_zz`` 目录的根目录。

    Returns:
        每套数据的容量倍率、最大距离误差和目标 gap 摘要。
    """

    summaries: List[Dict[str, float]] = []
    for dataset_dir in sorted(path for path in dataset_root.iterdir() if path.is_dir()):
        input_dir = dataset_dir / "input"
        output_dir = dataset_dir / "output"
        sites = _read_csv(input_dir / "site_data.csv")
        rooms = _read_csv(input_dir / "computer_lab_data.csv")
        relations = _read_csv(input_dir / "site_lab_rel_cost_predict.csv")
        params = json.loads((input_dir / "input_params.json").read_text(encoding="utf-8"))
        metadata = params["convergence"]["dataset_metadata"]
        profile = next(
            item for item in DISTRICTS.values()
            if item.code == str(metadata["district_code"])
        )
        geographic_rows = sites + rooms
        if any(
            not _point_in_polygon(
                (float(row["LONGITUDE"]), float(row["LATITUDE"])),
                profile.safe_polygon,
            )
            for row in geographic_rows
        ):
            raise ValueError("{} 存在行政区安全多边形外点位".format(dataset_dir.name))
        if any(row["TYPE"] != "home" for row in sites):
            raise ValueError("{} 不是全量 2H".format(dataset_dir.name))
        if any(float(row["PUNISH_COST"]) != 2500.0 for row in sites):
            raise ValueError("{} 的 2H 惩罚不是 2500".format(dataset_dir.name))
        if len(relations) != len(sites) * len(rooms):
            raise ValueError("{} 的关系矩阵不完整".format(dataset_dir.name))
        errors = [abs(float(row["COST"]) - float(row["DISTANCE_KM"]) * 10000.0) for row in relations]
        if max(errors, default=0.0) > 0.011:
            raise ValueError("{} 的距离成本换算错误".format(dataset_dir.name))
        if any(int(row["IS_REACHABLE"]) != int(float(row["DISTANCE_KM"]) <= 10.0) for row in relations):
            raise ValueError("{} 的 10km 可达标记错误".format(dataset_dir.name))
        demand = sum(float(row["HOME_DEMAND"]) for row in sites)
        capacity = sum(float(row["HOME_CAPACITY"]) for row in rooms)
        ratio = capacity / demand
        if not 1.0 <= ratio <= 1.5 or not math.isclose(ratio, float(metadata["total_2h_capacity_ratio"]), abs_tol=1e-9):
            raise ValueError("{} 的 2H 总容量倍率不合法".format(dataset_dir.name))
        actual_files = {path.name for path in output_dir.iterdir() if path.is_file()}
        if actual_files != EXPECTED_FILES:
            raise ValueError("{} 的输出文件不符合契约: {}".format(dataset_dir.name, sorted(actual_files)))
        comparison = _read_csv(output_dir / "solver_comparison.csv")[0]
        if comparison["comparison_basis"] != "CBC_120S_RESULT":
            raise ValueError("{} 未使用 CBC 120 秒基准".format(dataset_dir.name))
        summaries.append({
            "dataset": dataset_dir.name,
            "sap_count": float(len(sites)),
            "co_count": float(len(rooms)),
            "capacity_ratio": ratio,
            "objective_gap_pct": float(comparison["objective_gap_pct"]),
            "rca_ls_runtime_ms": float(comparison["rca_ls_runtime_ms"]),
            "cbc_runtime_ms": float(comparison["cbc_runtime_ms"]),
        })
    return summaries


def _read_csv(path: Path) -> List[Dict[str, str]]:
    """读取 UTF-8 CSV 为行字典。"""

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数、校验并打印紧凑摘要。"""

    args = build_parser().parse_args(argv)
    for summary in validate_all(args.dataset_root):
        print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
