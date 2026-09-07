#!/usr/bin/env python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""生成符合综区规划输入输出约定的广州演示项目。"""

import argparse
import csv
import json
import math
import random
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


POPULATION_2024: Dict[str, Dict[str, float]] = {
    "荔湾区": {"area": 59.10, "population": 113.50, "density": 19205},
    "越秀区": {"area": 33.80, "population": 98.00, "density": 28994},
    "海珠区": {"area": 90.40, "population": 176.99, "density": 19579},
    "天河区": {"area": 96.33, "population": 224.31, "density": 23286},
    "白云区": {"area": 795.79, "population": 369.56, "density": 4644},
    "黄埔区": {"area": 484.17, "population": 123.52, "density": 2551},
    "番禺区": {"area": 529.94, "population": 284.53, "density": 5369},
    "花都区": {"area": 970.04, "population": 175.06, "density": 1805},
    "南沙区": {"area": 783.86, "population": 98.39, "density": 1255},
    "从化区": {"area": 1974.50, "population": 73.97, "density": 375},
    "增城区": {"area": 1616.47, "population": 159.97, "density": 990},
}

BEARING_RATE_FIELDS: Tuple[str, ...] = (
    "机房ID", "综区ID",
    "TOB当前承载量", "TOB潜在承载量", "TOB容量", "TOB当前承载率", "TOB潜在承载率",
    "TOH当前承载量", "TOH潜在承载量", "TOH容量", "TOH当前承载率", "TOH潜在承载率",
    "TOC当前承载量", "TOC潜在承载量", "TOC容量", "TOC当前承载率", "TOC潜在承载率",
    "机房当前承载率得分", "机房潜在承载率得分", "潜在收入",
)


def point_in_ring(point: Tuple[float, float], ring: Sequence[Sequence[float]]) -> bool:
    """判断点是否位于坐标环内。"""

    x_value, y_value = point
    inside = False
    previous = len(ring) - 1
    for index, current_point in enumerate(ring):
        current_x, current_y = current_point[:2]
        previous_x, previous_y = ring[previous][:2]
        intersects = (current_y > y_value) != (previous_y > y_value) and x_value < (
            (previous_x - current_x) * (y_value - current_y) / ((previous_y - current_y) or 1e-12) + current_x
        )
        if intersects:
            inside = not inside
        previous = index
    return inside


def geometry_polygons(geometry: Dict[str, Any]) -> List[List[List[List[float]]]]:
    """统一返回 MultiPolygon 风格坐标数组。"""

    coordinates = geometry["coordinates"]
    return [coordinates] if geometry["type"] == "Polygon" else coordinates


def sample_point(feature: Dict[str, Any], generator: random.Random) -> Tuple[float, float]:
    """在行政区几何内生成确定性随机点。"""

    polygons = geometry_polygons(feature["geometry"])
    weighted: List[Tuple[List[List[List[float]]], Tuple[float, float, float, float], float]] = []
    for polygon in polygons:
        ring = polygon[0]
        min_x = min(point[0] for point in ring)
        min_y = min(point[1] for point in ring)
        max_x = max(point[0] for point in ring)
        max_y = max(point[1] for point in ring)
        weighted.append((polygon, (min_x, min_y, max_x, max_y), max((max_x - min_x) * (max_y - min_y), 1e-9)))
    total = sum(item[2] for item in weighted)
    for _ in range(1000):
        choice = generator.random() * total
        selected = weighted[-1]
        for item in weighted:
            choice -= item[2]
            if choice <= 0:
                selected = item
                break
        polygon, bounds, _ = selected
        point = (generator.uniform(bounds[0], bounds[2]), generator.uniform(bounds[1], bounds[3]))
        if point_in_ring(point, polygon[0]) and not any(point_in_ring(point, hole) for hole in polygon[1:]):
            return point
    center = feature["properties"].get("center") or feature["properties"].get("centroid")
    return float(center[0]), float(center[1])


def coordinates_to_wkt(geometry: Dict[str, Any]) -> str:
    """将 Polygon/MultiPolygon GeoJSON 转为 WKT。"""

    def ring_text(ring: Sequence[Sequence[float]]) -> str:
        return "(" + ",".join(f"{point[0]:.8f} {point[1]:.8f}" for point in ring) + ")"

    polygons = geometry_polygons(geometry)
    polygon_texts = ["(" + ",".join(ring_text(ring) for ring in polygon) + ")" for polygon in polygons]
    if geometry["type"] == "Polygon":
        return "POLYGON" + polygon_texts[0]
    return "MULTIPOLYGON(" + ",".join(polygon_texts) + ")"


def haversine(first: Sequence[float], second: Sequence[float]) -> float:
    """计算两点球面距离，单位为米。"""

    radians = math.pi / 180
    latitude_delta = (second[1] - first[1]) * radians
    longitude_delta = (second[0] - first[0]) * radians
    first_latitude = first[1] * radians
    second_latitude = second[1] * radians
    value = math.sin(latitude_delta / 2) ** 2 + math.cos(first_latitude) * math.cos(second_latitude) * math.sin(longitude_delta / 2) ** 2
    return 6371000 * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def cluster_name(district: str, solution_index: int) -> str:
    """生成不同规划方案的 Cluster 归属。"""

    if solution_index == 1:
        if district in {"荔湾区", "越秀区", "海珠区", "天河区", "白云区"}:
            return "中心城区"
        if district in {"黄埔区", "增城区"}:
            return "东部增长极"
        if district in {"花都区", "从化区"}:
            return "北部生态带"
        return "南部湾区"
    if solution_index == 2 and district in {"荔湾区", "越秀区", "白云区"}:
        return "中心西片"
    if solution_index == 2 and district in {"海珠区", "天河区"}:
        return "中心东片"
    if solution_index == 2 and district in {"黄埔区", "增城区"}:
        return "东部产业带"
    if solution_index == 2 and district in {"花都区", "从化区"}:
        return "北部发展带"
    if solution_index == 2:
        return "南部创新带"
    if district in {"荔湾区", "越秀区", "海珠区"}:
        return "中心西片"
    if district in {"天河区", "黄埔区", "增城区"}:
        return "东部增长极"
    if district in {"白云区", "花都区", "从化区"}:
        return "北部发展带"
    return "南部湾区"


def solution_group(district: str, solution_index: int) -> int:
    """返回当前规划方案中行政区所属的综区分组编号。

    Args:
        district: 广州行政区名称。
        solution_index: 规划方案序号，从 1 开始。

    Returns:
        相邻行政区合并后的综区分组编号。
    """

    group_names = {
        1: ["中心城区", "东部增长极", "北部生态带", "南部湾区"],
        2: ["中心西片", "中心东片", "东部产业带", "北部发展带", "南部创新带"],
        3: ["中心西片", "东部增长极", "北部发展带", "南部湾区"],
    }
    return group_names.get(solution_index, group_names[3]).index(cluster_name(district, solution_index))


def write_csv(path: Path, fieldnames: Sequence[str], rows: Iterable[Dict[str, Any]]) -> None:
    """以 UTF-8 BOM 编码写入 CSV。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def build_sample(source_geojson: Path, target: Path, scale: float = 1.0) -> Dict[str, int]:
    """生成完整广州演示项目。

    Args:
        source_geojson: 广州行政区 GeoJSON。
        target: 目标项目目录。
        scale: 业务点数量缩放比例。

    Returns:
        生成的对象数量统计。
    """

    if target.exists():
        shutil.rmtree(target)
    input_root = target / "input"
    input_root.mkdir(parents=True)
    geojson = json.loads(source_geojson.read_text(encoding="utf-8"))
    generator = random.Random(20260816)
    polygon_rows: List[Dict[str, Any]] = []
    business_rows: List[Dict[str, Any]] = []
    room_rows: List[Dict[str, Any]] = []
    features_by_name: Dict[str, Dict[str, Any]] = {}
    for feature in geojson["features"]:
        name = feature["properties"]["name"]
        stats = POPULATION_2024[name]
        features_by_name[name] = feature
        polygon_rows.append({
            "id": str(feature["properties"]["adcode"]),
            "cluster_name": name,
            "boundary": coordinates_to_wkt(feature["geometry"]),
            "area": stats["area"],
            "category": "dense_urban" if stats["density"] > 15000 else "urban" if stats["density"] > 4000 else "suburban" if stats["density"] > 1200 else "rural",
            "service_key": "GUANGZHOU_DEMO",
            "population": stats["population"] * 10000,
            "population_density": stats["density"],
            "region_name": name,
        })
        business_count = max(4, round(stats["population"] * scale))
        for index in range(business_count):
            longitude, latitude = sample_point(feature, generator)
            roll = generator.random()
            business_type = "home" if roll < 0.72 else "enterprises" if roll < 0.94 else "base_station"
            user_number = round(6 + generator.random() * 280) if business_type == "home" else round(1 + generator.random() * 180) if business_type == "enterprises" else round(1 + generator.random() * 16)
            business_rows.append({
                "CUSTOMER_SITE_ID": f"SAP-{feature['properties']['adcode']}-{index + 1:05d}",
                "SAP_NAME": f"{name}{business_type}-{index + 1}",
                "LONGITUDE": f"{longitude:.8f}",
                "LATITUDE": f"{latitude:.8f}",
                "ZONE_ID": name,
                "TYPE": business_type,
                "USER_NUMBER": user_number,
                "CRAN_ID": "",
            })
        room_count = max(2, round(stats["population"] / 38 + math.sqrt(stats["density"]) / 55))
        for index in range(room_count):
            longitude, latitude = sample_point(feature, generator)
            room_rows.append({
                "CUSTOMER_SITE_ID": f"CO-{feature['properties']['adcode']}-{index + 1:03d}",
                "ROOM_NAME": f"{name}汇聚机房-{index + 1}",
                "LONGITUDE": f"{longitude:.8f}",
                "LATITUDE": f"{latitude:.8f}",
                "WEIGHT": 100,
                "ZONE_ID": name,
                "ZONE_NAME": name,
                "CRAN_ID": "",
                "BASE_CAPACITY": 108 + (index % 3) * 36,
                "HOME_CAPACITY": 25000 + (index % 3) * 7500,
                "ENTER_CAPACITY": 48 + (index % 2) * 48,
                "MUST_KEEP": 1 if index == 0 else 0,
                "COST": 105000,
                "LEVEL": "Common Agg" if index % 4 == 0 else "Service Agg",
                "PROPERTY_RIGHT": "self_owned" if generator.random() > 0.32 else "rented",
            })

    write_csv(input_root / "polygon.csv", list(polygon_rows[0].keys()), polygon_rows)
    write_csv(input_root / "site_data.csv", list(business_rows[0].keys()), business_rows)
    write_csv(input_root / "computer_lab_data.csv", list(room_rows[0].keys()), room_rows)
    (input_root / "input_params.json").write_text(json.dumps({"demo": True, "source": "Guangzhou 2024 population density"}, ensure_ascii=False, indent=2), encoding="utf-8")

    rooms_by_district: Dict[str, List[Dict[str, Any]]] = {}
    for room in room_rows:
        rooms_by_district.setdefault(str(room["ZONE_ID"]), []).append(room)
    businesses_by_district: Dict[str, List[Dict[str, Any]]] = {}
    for business in business_rows:
        businesses_by_district.setdefault(str(business["ZONE_ID"]), []).append(business)

    for snapshot_index, snapshot_name in enumerate(("output", "output2"), start=1):
        snapshot_root = target / snapshot_name
        result_list: List[Dict[str, Any]] = []
        for solution_index in range(1, 4):
            solution_root = snapshot_root / f"solution{solution_index}"
            solution_root.mkdir(parents=True)
            solution_generator = random.Random(20260816 + snapshot_index * 100 + solution_index)
            new_rooms: List[Dict[str, Any]] = []
            for district, feature in features_by_name.items():
                stats = POPULATION_2024[district]
                new_count = max(1, (2 if stats["density"] > 15000 or stats["population"] > 180 else 1) + (1 if solution_index == 1 else 0))
                for index in range(new_count):
                    longitude, latitude = sample_point(feature, solution_generator)
                    new_rooms.append({
                        "customerSiteId": f"NEW-CO-{feature['properties']['adcode']}-{solution_index}-{index + 1}",
                        "roomName": f"{district}新增综合机房-{solution_index}-{index + 1}",
                        "longitude": longitude,
                        "latitude": latitude,
                        "zoneId": district,
                        "serviceName": district,
                        "baseCapacity": 144,
                        "homeCapacity": 40000,
                        "enterCapacity": 96,
                        "mustKeep": 1,
                        "cost": 60000 if index % 2 == 0 else 105000,
                        "level": "Service Agg" if index % 2 == 0 else "Common Agg",
                        "propertyRight": "self_owned",
                    })
            all_rooms_by_district = {district: list(rooms) for district, rooms in rooms_by_district.items()}
            for room in new_rooms:
                all_rooms_by_district.setdefault(str(room["zoneId"]), []).append({
                    "CUSTOMER_SITE_ID": room["customerSiteId"], "ROOM_NAME": room["roomName"], "LONGITUDE": room["longitude"], "LATITUDE": room["latitude"], "ZONE_ID": room["zoneId"],
                    "BASE_CAPACITY": room["baseCapacity"], "HOME_CAPACITY": room["homeCapacity"], "ENTER_CAPACITY": room["enterCapacity"]
                })
            result_rows: List[Dict[str, Any]] = []
            loads: Dict[str, List[float]] = {}
            unconv_rate = max(0.018, 0.06 - solution_index * 0.009 - (0.006 if snapshot_name == "output2" else 0))
            for business in business_rows:
                district = str(business["ZONE_ID"])
                candidates = all_rooms_by_district[district]
                nearest = min(candidates, key=lambda room: haversine((float(business["LONGITUDE"]), float(business["LATITUDE"])), (float(room["LONGITUDE"]), float(room["LATITUDE"]))))
                distance = haversine((float(business["LONGITUDE"]), float(business["LATITUDE"])), (float(nearest["LONGITUDE"]), float(nearest["LATITUDE"])))
                if solution_generator.random() < unconv_rate:
                    result_rows.append({"SOURCE_SITE_ID": business["CUSTOMER_SITE_ID"], "SAP_NAME": business["SAP_NAME"], "SINK_SITE_ID": "", "ROOM_NAME": "", "CLUSTER_ID": cluster_name(district, solution_index), "NON_CONVERGENCE_REASON": "超过最大收敛距离", "NON_CONVERGENCE_CO": "", "COST_MISSING_CO": "", "DISTANCE": ""})
                else:
                    result_rows.append({"SOURCE_SITE_ID": business["CUSTOMER_SITE_ID"], "SAP_NAME": business["SAP_NAME"], "SINK_SITE_ID": nearest["CUSTOMER_SITE_ID"], "ROOM_NAME": nearest["ROOM_NAME"], "CLUSTER_ID": cluster_name(district, solution_index), "NON_CONVERGENCE_REASON": "", "NON_CONVERGENCE_CO": "", "COST_MISSING_CO": "", "DISTANCE": f"{distance:.3f}"})
                    loads.setdefault(str(nearest["CUSTOMER_SITE_ID"]), []).append(distance)
            write_csv(solution_root / "result.csv", list(result_rows[0].keys()), result_rows)
            (solution_root / "new_co_location.json").write_text(json.dumps(new_rooms, ensure_ascii=False, indent=2), encoding="utf-8")
            solution_rows = [{"polygon_id": row["id"], "cluster_name": cluster_name(row["region_name"], solution_index), "solution": solution_group(row["region_name"], solution_index)} for row in polygon_rows]
            write_csv(solution_root / "solution.csv", list(solution_rows[0].keys()), solution_rows)
            bearing_rows: List[Dict[str, Any]] = []
            for room in [item for group in all_rooms_by_district.values() for item in group]:
                count = len(loads.get(str(room["CUSTOMER_SITE_ID"]), []))
                base_rate = min(0.96, 0.18 + count / 70 + solution_generator.random() * 0.18)
                capacities = {"TOB": int(room["BASE_CAPACITY"]), "TOH": int(room["HOME_CAPACITY"]), "TOC": int(room["ENTER_CAPACITY"])}
                rates = {"TOB": base_rate, "TOH": min(1.0, base_rate * 0.9), "TOC": min(1.0, base_rate * 0.82)}
                current_loads = {dimension: round(capacities[dimension] * rates[dimension]) for dimension in capacities}
                current_rates = {dimension: current_loads[dimension] / capacities[dimension] for dimension in capacities}
                potential_increments = {"TOB": 0.12, "TOH": 0.08, "TOC": 0.05}
                potential_loads = {
                    dimension: round(capacities[dimension] * min(1.2, current_rates[dimension] + potential_increments[dimension]))
                    for dimension in capacities
                }
                potential_rates = {dimension: potential_loads[dimension] / capacities[dimension] for dimension in capacities}
                bearing_row: Dict[str, Any] = {"机房ID": room["CUSTOMER_SITE_ID"], "综区ID": room["ZONE_ID"]}
                for dimension in ("TOB", "TOH", "TOC"):
                    bearing_row.update({
                        f"{dimension}当前承载量": current_loads[dimension],
                        f"{dimension}潜在承载量": potential_loads[dimension],
                        f"{dimension}容量": capacities[dimension],
                        f"{dimension}当前承载率": f"{current_rates[dimension]:.4f}",
                        f"{dimension}潜在承载率": f"{potential_rates[dimension]:.4f}",
                    })
                bearing_row.update({
                    "机房当前承载率得分": f"{sum(current_rates.values()) / len(current_rates):.4f}",
                    "机房潜在承载率得分": f"{sum(potential_rates.values()) / len(potential_rates):.4f}",
                    "潜在收入": count * 2500,
                })
                bearing_rows.append(bearing_row)
            write_csv(solution_root / "equipment_room_bearing_rate.csv", BEARING_RATE_FIELDS, bearing_rows)
            total_distance = sum(float(row["DISTANCE"]) for row in result_rows if row["DISTANCE"])
            site_cost = round(sum(float(room["cost"]) for room in new_rooms) + total_distance * 4.8)
            algo_result = {"objectives": [1.0, site_cost, 0.72, 0.86, 0.81, 0.77, 0.01], "objective_name_list": ["zone_layout_completion_rate", "site_select_cost", "equipment_room_self_owned_rate", "agg_equipment_room_balance_load", "co_current_load_score", "co_potential_load_score", "cross_ratio"], "constraints": [0, 0, 0, 0], "constraint_name_list": ["ZONE_AREA", "CATEGORY_PURITY", "POLYGON_MAX", "CLUSTER_LINK"]}
            (solution_root / "algo_result.json").write_text(json.dumps(algo_result, ensure_ascii=False, indent=2), encoding="utf-8")
            result_list.append(algo_result)
        (snapshot_root / "algo_result_list.json").write_text(json.dumps({"algorithm_result_list": result_list}, ensure_ascii=False, indent=2), encoding="utf-8")
        (snapshot_root / "status.json").write_text(json.dumps({"status": "finished the task!!!", "code": "8003", "progress": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"polygons": len(polygon_rows), "businesses": len(business_rows), "rooms": len(room_rows), "snapshots": 2, "solutions": 6}


def build_argument_parser() -> argparse.ArgumentParser:
    """创建样例生成命令行参数。"""

    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="生成广州综区规划标准样例")
    parser.add_argument("--source", type=Path, default=project_root / "prototype" / "data" / "guangzhou-districts.geojson")
    parser.add_argument("--target", type=Path, default=project_root / "sample_data" / "guangzhou_demo")
    parser.add_argument("--scale", type=float, default=1.0)
    return parser


def main(arguments: Optional[Sequence[str]] = None) -> None:
    """生成样例并输出统计。"""

    options = build_argument_parser().parse_args(arguments)
    stats = build_sample(options.source.resolve(), options.target.resolve(), options.scale)
    print(json.dumps({"target": str(options.target.resolve()), "stats": stats}, ensure_ascii=False))


if __name__ == "__main__":
    main()
