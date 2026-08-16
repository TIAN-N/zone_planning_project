#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""按综区规划字段构造可复现的 CSV/JSON 测试数据。"""

import argparse
import csv
import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


def build_parser() -> argparse.ArgumentParser:
    """创建测试数据构造参数解析器。

    Returns:
        命令行参数解析器。
    """

    parser = argparse.ArgumentParser(description="构造选站收敛测试数据")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--sap-count", type=int, default=60)
    parser.add_argument("--co-count", type=int, default=8)
    parser.add_argument("--seed", type=int, default=7)
    return parser


def generate_dataset(
    output_dir: Path,
    sap_count: int,
    co_count: int,
    seed: int,
) -> None:
    """生成机房、业务点、成本关系和参数文件。

    Args:
        output_dir: 测试输入文件目录。
        sap_count: 业务点数量。
        co_count: 机房数量。
        seed: 随机种子。

    Raises:
        ValueError: 业务点或机房数量非法。
    """

    if sap_count <= 0 or co_count <= 0:
        raise ValueError("sap_count 和 co_count 必须为正整数")
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    zone_id = "test_zone_001"
    center_longitude = -70.0
    center_latitude = 18.5

    computer_rows: List[Dict[str, Any]] = []
    co_positions: List[tuple] = []
    for index in range(co_count):
        angle = 2.0 * math.pi * index / max(co_count, 1)
        radius = 0.025 + 0.008 * rng.random()
        longitude = center_longitude + radius * math.cos(angle)
        latitude = center_latitude + radius * math.sin(angle)
        co_positions.append((longitude, latitude))
        computer_rows.append(
            {
                "CUSTOMER_SITE_ID": "room_{:03d}".format(index),
                "ROOM_NAME": "测试机房{:03d}".format(index),
                "LONGITUDE": longitude,
                "LATITUDE": latitude,
                "WEIGHT": 100,
                "ZONE_ID": zone_id,
                "ZONE_NAME": "测试综区",
                "CRAN_ID": "",
                "BASE_CAPACITY": rng.randint(14, 28),
                "HOME_CAPACITY": rng.randint(180, 360),
                "ENTER_CAPACITY": rng.randint(18, 42),
                "MUST_KEEP": 1 if index == 0 else 0,
                "COST": rng.randint(350, 700),
                "LEVEL": "Common Agg" if index == 0 else "Service Agg",
                "PROPERTY_RIGHT": "self_owned" if index % 2 == 0 else "rented",
                "CAPACITY_2": rng.randint(12, 24),
                "CAPACITY_3": rng.randint(10, 20),
                "ROOM_SPACE": 100,
                "SITE_SERVICE_KEY": "test",
                "SERVICE_KEY": "test",
            }
        )

    site_rows: List[Dict[str, Any]] = []
    site_positions: List[tuple] = []
    type_cycle = ("base_station", "home", "enterprises")
    for index in range(sap_count):
        anchor = index % co_count
        anchor_longitude, anchor_latitude = co_positions[anchor]
        longitude = anchor_longitude + rng.uniform(-0.018, 0.018)
        latitude = anchor_latitude + rng.uniform(-0.018, 0.018)
        raw_type = type_cycle[index % len(type_cycle)]
        site_positions.append((longitude, latitude))
        row: Dict[str, Any] = {
            "CUSTOMER_SITE_ID": "sap_{:05d}".format(index),
            "SAP_NAME": "测试业务点{:05d}".format(index),
            "LONGITUDE": longitude,
            "LATITUDE": latitude,
            "ZONE_ID": zone_id,
            "TYPE": raw_type,
            "USER_NUMBER": 0,
            "CRAN_ID": "",
            "PUNISH_COST": rng.randint(800, 2400),
            "BASE_DEMAND": 0,
            "BASE_DEMAND_2": 0,
            "BASE_DEMAND_3": 0,
            "HOME_DEMAND": 0,
            "ENTER_DEMAND": 0,
        }
        if raw_type == "base_station":
            row["BASE_DEMAND"] = rng.randint(1, 4)
            row["BASE_DEMAND_2"] = rng.randint(0, 3)
            row["BASE_DEMAND_3"] = rng.randint(0, 2)
            row["USER_NUMBER"] = row["BASE_DEMAND"]
        elif raw_type == "home":
            row["HOME_DEMAND"] = rng.randint(12, 45)
            row["USER_NUMBER"] = row["HOME_DEMAND"]
        else:
            row["ENTER_DEMAND"] = rng.randint(2, 7)
            row["USER_NUMBER"] = row["ENTER_DEMAND"]
        site_rows.append(row)

    relation_rows: List[Dict[str, Any]] = []
    for sap_index, (sap_longitude, sap_latitude) in enumerate(site_positions):
        for co_index, (co_longitude, co_latitude) in enumerate(co_positions):
            distance = math.hypot(
                sap_longitude - co_longitude,
                sap_latitude - co_latitude,
            )
            cost = round(distance * 18000.0 + 20.0 + rng.uniform(0.0, 10.0), 6)
            relation_rows.append(
                {
                    "SOURCE_SITE_ID": "sap_{:05d}".format(sap_index),
                    "SINK_SITE_ID": "room_{:03d}".format(co_index),
                    "COST": cost,
                    "IS_REACHABLE": 1 if distance <= 0.065 else 0,
                }
            )

    _write_csv(output_dir / "computer_lab_data.csv", computer_rows)
    _write_csv(output_dir / "site_data.csv", site_rows)
    _write_csv(output_dir / "site_lab_rel_cost_predict.csv", relation_rows)
    params = {
        "convergence": {
            "top_k": 8,
            "near_max_k": 4,
            "near_gap_ratio": 0.5,
            "construction_variants": 3,
            "open_eval_top_b": 4,
            "open_gain_epsilon": 1e-6,
            "require_common_agg": True,
            "cbc_time_limit_seconds": 30,
            "potential_sap_benefit": {
                "base_station": 1800,
                "home": 1200,
                "enterprises": 1600,
            },
            "lab_exclusive_pairs": [],
        }
    }
    with (output_dir / "input_params.json").open("w", encoding="utf-8") as stream:
        json.dump(params, stream, ensure_ascii=False, indent=2)


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    """写出字段稳定的 UTF-8 CSV。

    Args:
        path: 目标 CSV 路径。
        rows: 非空行字典列表。
    """

    if not rows:
        raise ValueError("CSV 测试数据不得为空")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """命令行生成测试数据。

    Args:
        argv: 可选参数列表。

    Returns:
        成功时返回 0。
    """

    args = build_parser().parse_args(argv)
    generate_dataset(args.output_dir, args.sap_count, args.co_count, args.seed)
    print("测试数据已生成: {}".format(args.output_dir.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

