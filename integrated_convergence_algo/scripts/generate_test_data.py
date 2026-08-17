#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""构造基于广州行政区人口密度与经纬度分布的测试数据。"""

import argparse
import csv
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


PENALTY_BY_TYPE: Dict[str, float] = {
    "home": 2500.0,
    "enterprises": 10000.0,
    "base_station": 100000.0,
}
FIBER_COST_PER_KM = 10000.0


@dataclass(frozen=True)
class DistrictProfile:
    """行政区空间采样配置。

    Attributes:
        code: 六位行政区划代码。
        name: 行政区中文名。
        area_km2: 2023 年土地面积。
        population_density: 2023 年常住人口密度，单位人/平方公里。
        safe_polygon: 位于行政区内部的 WGS84 安全采样多边形。
        hotspots: 人口与城镇热点中心及相对权重。
        spread_km: 业务点围绕机房的标准扩散半径。
    """

    code: str
    name: str
    area_km2: float
    population_density: float
    safe_polygon: Tuple[Tuple[float, float], ...]
    hotspots: Tuple[Tuple[float, float, float], ...]
    spread_km: float


DISTRICTS: Dict[str, DistrictProfile] = {
    "yuexiu": DistrictProfile(
        "440104", "越秀区", 33.80, 28402.0,
        ((113.243, 23.107), (113.305, 23.107), (113.309, 23.151),
         (113.270, 23.158), (113.243, 23.143)),
        ((113.271, 23.125, 1.4), (113.286, 23.137, 1.2),
         (113.295, 23.123, 1.1), (113.277, 23.143, 0.9)), 0.10,
    ),
    "tianhe": DistrictProfile(
        "440106", "天河区", 96.33, 23233.0,
        ((113.302, 23.105), (113.422, 23.105), (113.435, 23.205),
         (113.374, 23.220), (113.321, 23.183)),
        ((113.322, 23.118, 1.4), (113.348, 23.135, 1.3),
         (113.344, 23.175, 1.0), (113.392, 23.191, 0.7)), 0.13,
    ),
    "panyu": DistrictProfile(
        "440113", "番禺区", 529.94, 5327.0,
        ((113.245, 22.900), (113.535, 22.900), (113.545, 23.020),
         (113.455, 23.080), (113.300, 23.070), (113.245, 23.015)),
        ((113.360, 22.940, 1.3), (113.390, 23.010, 1.2),
         (113.320, 23.020, 1.0), (113.490, 22.940, 0.6)), 0.17,
    ),
    "conghua": DistrictProfile(
        "440117", "从化区", 1974.50, 371.0,
        ((113.360, 23.405), (113.660, 23.350), (114.000, 23.610),
         (113.920, 23.910), (113.530, 23.925), (113.345, 23.650)),
        ((113.586, 23.550, 1.5), (113.480, 23.430, 1.0),
         (113.650, 23.650, 0.8), (113.740, 23.780, 0.5)), 0.21,
    ),
}


def build_parser() -> argparse.ArgumentParser:
    """创建测试数据构造参数解析器。

    Returns:
        命令行参数解析器。
    """

    parser = argparse.ArgumentParser(description="构造广州行政区选站收敛测试数据")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--sap-count", type=int, default=60)
    parser.add_argument("--co-count", type=int, default=6)
    parser.add_argument("--district", choices=tuple(DISTRICTS), default="yuexiu")
    parser.add_argument("--feature", default="dense")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--ratio-2h", type=float, default=1.0)
    parser.add_argument("--ratio-2c", type=float, default=0.0)
    parser.add_argument("--ratio-2b", type=float, default=0.0)
    parser.add_argument("--max-convergence-km", type=float, default=10.0)
    parser.add_argument("--fiber-cost-per-km", type=float, default=FIBER_COST_PER_KM)
    parser.add_argument("--capacity-ratio-min", type=float, default=1.0)
    parser.add_argument("--capacity-ratio-max", type=float, default=1.5)
    return parser


def generate_dataset(
    output_dir: Path,
    sap_count: int,
    co_count: int,
    seed: int,
    district: str = "yuexiu",
    feature: str = "dense",
    ratio_2h: float = 1.0,
    ratio_2c: float = 0.0,
    ratio_2b: float = 0.0,
    max_convergence_km: float = 10.0,
    fiber_cost_per_km: float = FIBER_COST_PER_KM,
    capacity_ratio_min: float = 1.0,
    capacity_ratio_max: float = 1.5,
) -> None:
    """生成机房、业务点、成本关系和参数文件。

    Args:
        output_dir: 测试集 input 目录。
        sap_count: 业务点数量。
        co_count: 机房数量。
        seed: 随机种子。
        district: 广州行政区配置键。
        feature: 数据特征标签。
        ratio_2h: 2H 业务点占比。
        ratio_2c: 2C 业务点占比。
        ratio_2b: 2B 业务点占比。
        max_convergence_km: 最大物理收敛距离。
        fiber_cost_per_km: 每公里光缆成本。
        capacity_ratio_min: 总 2H 容量倍率下限。
        capacity_ratio_max: 总 2H 容量倍率上限。

    Raises:
        ValueError: 数量、比例或容量倍率配置非法。
    """

    if sap_count <= 0 or co_count <= 0:
        raise ValueError("sap_count 和 co_count 必须为正整数")
    if district not in DISTRICTS:
        raise ValueError("未知行政区: {}".format(district))
    ratios = (ratio_2h, ratio_2c, ratio_2b)
    if any(value < 0 for value in ratios) or not math.isclose(sum(ratios), 1.0, abs_tol=1e-9):
        raise ValueError("2H、2C、2B 占比必须非负且合计为 1")
    if not (1.0 <= capacity_ratio_min <= capacity_ratio_max <= 1.5):
        raise ValueError("2H 总容量倍率必须位于 [1.0, 1.5]")
    if max_convergence_km <= 0 or fiber_cost_per_km < 0:
        raise ValueError("距离阈值必须为正且光缆单价不得为负")

    output_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    profile = DISTRICTS[district]
    admin_strict = "广东省/广州市/{}".format(profile.name)
    zone_id = "GZ_{}".format(profile.code)
    type_counts = _allocate_counts(sap_count, ratios)
    sap_types = ["home"] * type_counts[0] + ["base_station"] * type_counts[1] + ["enterprises"] * type_counts[2]
    rng.shuffle(sap_types)

    co_positions = _generate_room_positions(profile, co_count, rng)
    site_positions = [_sample_near_room(profile, co_positions, rng) for _ in range(sap_count)]
    if not all(_point_in_polygon(point, profile.safe_polygon) for point in co_positions + site_positions):
        raise ValueError("生成点超出行政区安全采样多边形")
    site_rows = _build_site_rows(site_positions, sap_types, zone_id, admin_strict, profile, rng)
    home_demand = int(sum(float(row["HOME_DEMAND"]) for row in site_rows))
    capacity_ratio = rng.uniform(capacity_ratio_min, capacity_ratio_max)
    home_capacities = _distribute_integer_total(int(math.ceil(home_demand * capacity_ratio)), co_count, rng)
    computer_rows = _build_computer_rows(co_positions, home_capacities, zone_id, admin_strict, profile, rng)
    relation_rows = _build_relation_rows(site_positions, co_positions, max_convergence_km, fiber_cost_per_km)

    _write_csv(output_dir / "computer_lab_data.csv", computer_rows)
    _write_csv(output_dir / "site_data.csv", site_rows)
    _write_csv(output_dir / "site_lab_rel_cost_predict.csv", relation_rows)
    params = {
        "convergence": {
            "top_k": 8, "near_max_k": 4, "near_gap_ratio": 0.5,
            "construction_variants": 3, "open_eval_top_b": 4,
            "open_gain_epsilon": 1e-6, "require_common_agg": True,
            "cbc_time_limit_seconds": 120, "time_budget_ms": 500,
            "max_convergence_distance_km": max_convergence_km,
            "fiber_cost_per_km": fiber_cost_per_km,
            "potential_sap_benefit": PENALTY_BY_TYPE,
            "lab_exclusive_pairs": [],
            "dataset_metadata": {
                "district_code": profile.code, "district_name": profile.name,
                "Admin_strict": admin_strict, "coordinate_system": "WGS84",
                "feature": feature, "area_km2": profile.area_km2,
                "population_density_per_km2": profile.population_density,
                "business_type_counts": {"2H": type_counts[0], "2C": type_counts[1], "2B": type_counts[2]},
                "total_2h_demand": home_demand,
                "total_2h_capacity": int(sum(home_capacities)),
                "total_2h_capacity_ratio": (sum(home_capacities) / home_demand if home_demand else 0.0),
            },
        }
    }
    with (output_dir / "input_params.json").open("w", encoding="utf-8") as stream:
        json.dump(params, stream, ensure_ascii=False, indent=2)


def _allocate_counts(total: int, ratios: Tuple[float, float, float]) -> Tuple[int, int, int]:
    """按最大余数法分配业务类型数量。"""

    raw = [total * ratio for ratio in ratios]
    counts = [int(math.floor(value)) for value in raw]
    remainder = total - sum(counts)
    order = sorted(range(3), key=lambda item: raw[item] - counts[item], reverse=True)
    for index in order[:remainder]:
        counts[index] += 1
    return counts[0], counts[1], counts[2]


def _generate_room_positions(profile: DistrictProfile, count: int, rng: random.Random) -> List[Tuple[float, float]]:
    """围绕人口热点并加入少量边缘候选生成机房经纬度。"""

    positions: List[Tuple[float, float]] = []
    for index in range(count):
        hotspot = profile.hotspots[index % len(profile.hotspots)]
        spread = 0.10 if index < len(profile.hotspots) else 0.45
        positions.append(_offset_km(hotspot[0], hotspot[1], rng.gauss(0, spread), rng.gauss(0, spread)))
    return positions


def _sample_near_room(profile: DistrictProfile, rooms: Sequence[Tuple[float, float]], rng: random.Random) -> Tuple[float, float]:
    """按热点权重选择机房，并在经济可收敛尺度内生成业务点。"""

    weights = [profile.hotspots[index % len(profile.hotspots)][2] for index in range(len(rooms))]
    longitude, latitude = rng.choices(list(rooms), weights=weights, k=1)[0]
    return _offset_km(longitude, latitude, rng.gauss(0, profile.spread_km), rng.gauss(0, profile.spread_km))


def _offset_km(longitude: float, latitude: float, east_km: float, north_km: float) -> Tuple[float, float]:
    """在 WGS84 经纬度附近按公里偏移生成点。"""

    return (longitude + east_km / (111.320 * math.cos(math.radians(latitude))), latitude + north_km / 110.574)


def _point_in_polygon(point: Tuple[float, float], polygon: Sequence[Tuple[float, float]]) -> bool:
    """使用射线法判断经纬度点是否位于简单多边形内。"""

    longitude, latitude = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current
        intersects = ((y1 > latitude) != (y2 > latitude)) and (
            longitude < (x2 - x1) * (latitude - y1) / (y2 - y1) + x1
        )
        if intersects:
            inside = not inside
        previous = current
    return inside


def _build_site_rows(
    positions: Sequence[Tuple[float, float]], sap_types: Sequence[str],
    zone_id: str, admin_strict: str, profile: DistrictProfile, rng: random.Random,
) -> List[Dict[str, Any]]:
    """构造包含 GIS 字段和业务需求的 site_data 行。"""

    rows: List[Dict[str, Any]] = []
    for index, ((longitude, latitude), raw_type) in enumerate(zip(positions, sap_types)):
        demand = rng.randint(8, 32) if raw_type == "home" else rng.randint(1, 5)
        rows.append({
            "CUSTOMER_SITE_ID": "sap_{:05d}".format(index),
            "SAP_NAME": "{}业务点{:05d}".format(profile.name, index),
            "LONGITUDE": round(longitude, 7), "LATITUDE": round(latitude, 7),
            "Admin_strict": admin_strict, "ZONE_ID": zone_id, "TYPE": raw_type,
            "USER_NUMBER": demand, "CRAN_ID": "", "PUNISH_COST": PENALTY_BY_TYPE[raw_type],
            "BASE_DEMAND": demand if raw_type == "base_station" else 0,
            "BASE_DEMAND_2": demand if raw_type == "base_station" else 0,
            "BASE_DEMAND_3": demand if raw_type == "base_station" else 0,
            "HOME_DEMAND": demand if raw_type == "home" else 0,
            "ENTER_DEMAND": demand if raw_type == "enterprises" else 0,
        })
    return rows


def _build_computer_rows(
    positions: Sequence[Tuple[float, float]], home_capacities: Sequence[int],
    zone_id: str, admin_strict: str, profile: DistrictProfile, rng: random.Random,
) -> List[Dict[str, Any]]:
    """构造机房 GIS、开启成本和各类型隔离容量。"""

    rows: List[Dict[str, Any]] = []
    for index, ((longitude, latitude), home_capacity) in enumerate(zip(positions, home_capacities)):
        rows.append({
            "CUSTOMER_SITE_ID": "room_{:03d}".format(index),
            "ROOM_NAME": "{}机房{:03d}".format(profile.name, index),
            "LONGITUDE": round(longitude, 7), "LATITUDE": round(latitude, 7),
            "Admin_strict": admin_strict, "WEIGHT": 100, "ZONE_ID": zone_id,
            "ZONE_NAME": profile.name, "CRAN_ID": "", "BASE_CAPACITY": rng.randint(20, 50),
            "HOME_CAPACITY": home_capacity, "ENTER_CAPACITY": rng.randint(20, 50),
            "MUST_KEEP": 1 if index == 0 else 0, "COST": rng.randint(800, 1800),
            "LEVEL": "Common Agg" if index == 0 else "Service Agg",
            "PROPERTY_RIGHT": "self_owned" if index % 2 == 0 else "rented",
            "CAPACITY_2": rng.randint(20, 50), "CAPACITY_3": rng.randint(20, 50),
            "ROOM_SPACE": 100, "SITE_SERVICE_KEY": "test", "SERVICE_KEY": "test",
        })
    return rows


def _distribute_integer_total(total: int, count: int, rng: random.Random) -> List[int]:
    """按随机正权重把整数总容量精确分配到全部机房。"""

    weights = [rng.uniform(0.75, 1.25) for _ in range(count)]
    weight_sum = sum(weights)
    raw = [total * weight / weight_sum for weight in weights]
    values = [int(math.floor(value)) for value in raw]
    order = sorted(range(count), key=lambda item: raw[item] - values[item], reverse=True)
    for index in order[: total - sum(values)]:
        values[index] += 1
    return values


def _build_relation_rows(
    sites: Sequence[Tuple[float, float]], rooms: Sequence[Tuple[float, float]],
    max_distance_km: float, fiber_cost_per_km: float,
) -> List[Dict[str, Any]]:
    """使用 Haversine 距离生成全量业务点—机房成本关系。"""

    rows: List[Dict[str, Any]] = []
    for sap_index, site in enumerate(sites):
        for co_index, room in enumerate(rooms):
            distance_km = _haversine_km(site[0], site[1], room[0], room[1])
            rows.append({
                "SOURCE_SITE_ID": "sap_{:05d}".format(sap_index),
                "SINK_SITE_ID": "room_{:03d}".format(co_index),
                "DISTANCE_KM": round(distance_km, 6),
                "COST": round(distance_km * fiber_cost_per_km, 6),
                "IS_REACHABLE": int(distance_km <= max_distance_km),
            })
    return rows


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """计算两个 WGS84 点之间的大圆距离，单位公里。"""

    lat1_rad, lat2_rad = math.radians(lat1), math.radians(lat2)
    delta_lat = lat2_rad - lat1_rad
    delta_lon = math.radians(lon2 - lon1)
    value = math.sin(delta_lat / 2.0) ** 2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2.0) ** 2
    return 6371.0088 * 2.0 * math.asin(math.sqrt(value))


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    """写出字段稳定的 UTF-8 CSV。"""

    if not rows:
        raise ValueError("CSV 测试数据不得为空")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析命令行参数并生成测试数据。"""

    args = build_parser().parse_args(argv)
    generate_dataset(
        args.output_dir, args.sap_count, args.co_count, args.seed,
        args.district, args.feature, args.ratio_2h, args.ratio_2c, args.ratio_2b,
        args.max_convergence_km, args.fiber_cost_per_km,
        args.capacity_ratio_min, args.capacity_ratio_max,
    )
    print("测试数据已生成: {}".format(args.output_dir.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
