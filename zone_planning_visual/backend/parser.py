#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""综区规划输入输出文件解析与地图缓存生成。"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.config import MAX_CSV_FIELD_CHARS
from backend.storage import DatasetStorage, StorageError, atomic_write_json


_SNAPSHOT_PATTERN = re.compile(r"^output\d*$")
_SOLUTION_PATTERN = re.compile(r"^solution\d+$")
_NUMBER_PATTERN = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_CACHE_SCHEMA_VERSION = 3
_PARSE_LOCK = RLock()


class ParseError(ValueError):
    """表示核心数据无法解析或不满足最低要求。"""


def read_text_with_fallback(path: Path) -> str:
    """按常见 CSV/JSON 编码读取文本。"""

    last_error: Optional[UnicodeDecodeError] = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as error:
            last_error = error
    raise ParseError(f"文件编码不受支持：{path.name}：{last_error}")


def read_csv_rows(path: Path) -> List[Dict[str, str]]:
    """流式读取 CSV、兼容超长字段和字段内换行，并规范化表头空白。

    Args:
        path: 待读取的 CSV 文件。

    Returns:
        以表头为键的行数据。

    Raises:
        ParseError: 编码、CSV 格式或单字段长度不满足要求。
    """

    csv.field_size_limit(MAX_CSV_FIELD_CHARS)
    last_encoding_error: Optional[UnicodeDecodeError] = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        reader: Optional[csv.DictReader] = None
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                sample = stream.read(4096)
                if not sample.strip():
                    return []
                stream.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
                except csv.Error:
                    dialect = csv.excel
                reader = csv.DictReader(stream, dialect=dialect)
                if not reader.fieldnames:
                    raise ParseError(f"CSV 缺少表头：{path.name}")
                rows: List[Dict[str, str]] = []
                for row in reader:
                    rows.append({str(key).strip(): (value.strip() if isinstance(value, str) else "") for key, value in row.items() if key is not None})
                return rows
        except UnicodeDecodeError as error:
            last_encoding_error = error
        except csv.Error as error:
            line_number = reader.line_num if reader is not None else 1
            if "field larger than field limit" in str(error).lower():
                line_number += 1
                limit_mib = MAX_CSV_FIELD_CHARS / (1024 * 1024)
                raise ParseError(
                    f"CSV 单字段超过 {limit_mib:g} MiB（{MAX_CSV_FIELD_CHARS:,} 字符）限制："
                    f"{path.name}，约第 {line_number} 行。请简化超长 WKT/文本字段，或通过 "
                    "ZONE_PLANNING_MAX_CSV_FIELD_CHARS 调整服务上限。"
                ) from error
            raise ParseError(f"CSV 格式错误：{path.name}，约第 {line_number} 行：{error}") from error
    raise ParseError(f"文件编码不受支持：{path.name}：{last_encoding_error}")


def first_value(row: Dict[str, Any], names: Sequence[str], default: Any = "") -> Any:
    """从多个候选字段名中读取第一个非空值。"""

    upper_map = {str(key).upper(): value for key, value in row.items()}
    for name in names:
        value = upper_map.get(name.upper())
        if value not in (None, ""):
            return value
    return default


def parse_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """安全解析浮点数和百分比。"""

    if value in (None, ""):
        return default
    try:
        text = str(value).strip().replace(",", "")
        if text.endswith("%"):
            return float(text[:-1]) / 100
        return float(text)
    except (TypeError, ValueError):
        return default


def parse_int(value: Any, default: int = 0) -> int:
    """安全解析整数。"""

    parsed = parse_float(value)
    return int(parsed) if parsed is not None else default


def split_top_level(text: str) -> List[str]:
    """按括号顶层逗号切分 WKT 内容。"""

    parts: List[str] = []
    depth = 0
    start = 0
    for index, character in enumerate(text):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def strip_outer_parentheses(text: str) -> str:
    """移除一层完整包裹的圆括号。"""

    stripped = text.strip()
    if not (stripped.startswith("(") and stripped.endswith(")")):
        raise ParseError("WKT 括号结构不合法")
    depth = 0
    for index, character in enumerate(stripped):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0 and index != len(stripped) - 1:
                raise ParseError("WKT 外层包含多个结构")
    if depth != 0:
        raise ParseError("WKT 括号不匹配")
    return stripped[1:-1].strip()


def parse_coordinate_ring(text: str) -> List[List[float]]:
    """解析 WKT 坐标环。"""

    content = strip_outer_parentheses(text) if text.strip().startswith("(") else text.strip()
    coordinates: List[List[float]] = []
    for point_text in content.split(","):
        numbers = _NUMBER_PATTERN.findall(point_text)
        if len(numbers) < 2:
            raise ParseError("WKT 坐标点缺少经纬度")
        coordinates.append([float(numbers[0]), float(numbers[1])])
    if len(coordinates) < 3:
        raise ParseError("Polygon 坐标点不足")
    if coordinates[0] != coordinates[-1]:
        coordinates.append(list(coordinates[0]))
    return coordinates


def parse_wkt_geometry(wkt: str) -> Dict[str, Any]:
    """将 POLYGON/MULTIPOLYGON WKT 转为 GeoJSON 几何。"""

    normalized = wkt.strip()
    upper = normalized.upper()
    if upper.startswith("POLYGON"):
        body = normalized[normalized.find("("):]
        rings_text = split_top_level(strip_outer_parentheses(body))
        return {"type": "Polygon", "coordinates": [parse_coordinate_ring(item) for item in rings_text]}
    if upper.startswith("MULTIPOLYGON"):
        body = normalized[normalized.find("("):]
        polygons_text = split_top_level(strip_outer_parentheses(body))
        polygons: List[List[List[List[float]]]] = []
        for polygon_text in polygons_text:
            rings_text = split_top_level(strip_outer_parentheses(polygon_text))
            polygons.append([parse_coordinate_ring(item) for item in rings_text])
        return {"type": "MultiPolygon", "coordinates": polygons}
    raise ParseError("仅支持 POLYGON 和 MULTIPOLYGON WKT")


def iter_geometry_points(geometry: Dict[str, Any]) -> Iterable[List[float]]:
    """遍历 GeoJSON Polygon 几何的全部坐标点。"""

    coordinates = geometry.get("coordinates", [])
    polygons = [coordinates] if geometry.get("type") == "Polygon" else coordinates
    for polygon in polygons:
        for ring in polygon:
            for point in ring:
                yield point


def geometry_center(geometry: Dict[str, Any]) -> List[float]:
    """以包围盒中心生成稳定的标签位置。"""

    points = list(iter_geometry_points(geometry))
    if not points:
        return [0.0, 0.0]
    return [(min(point[0] for point in points) + max(point[0] for point in points)) / 2, (min(point[1] for point in points) + max(point[1] for point in points)) / 2]


def valid_coordinate(longitude: Optional[float], latitude: Optional[float]) -> bool:
    """判断经纬度是否位于合法范围。"""

    return longitude is not None and latitude is not None and -180 <= longitude <= 180 and -90 <= latitude <= 90


class VersionParser:
    """解析一个完整数据版本并生成方案地图缓存。"""

    def __init__(self, storage: DatasetStorage) -> None:
        """保存数据存储依赖。"""

        self.storage = storage

    def parse(self, version_id: str) -> Dict[str, Any]:
        """解析数据版本并更新版本索引。

        Args:
            version_id: 待解析数据版本 ID。

        Returns:
            解析报告与版本摘要。
        """

        with _PARSE_LOCK:
            return self._parse_version(version_id)

    def _parse_version(self, version_id: str) -> Dict[str, Any]:
        """在排他锁内解析数据版本并刷新缓存。"""

        files_root = self.storage.version_files_path(version_id)
        cache_root = self.storage.version_cache_path(version_id)
        report = self._parse_files_root(files_root, cache_root)
        source_state = self.storage.source_state(version_id)
        self.storage.update_version(version_id, {
            "status": report["status"],
            "errors": len(report["errors"]),
            "warnings": len(report["warnings"]),
            "snapshots": report["snapshots"],
            "stats": report["stats"],
            "sizeBytes": source_state["sourceSizeBytes"],
            "parseReport": report,
            "cacheSchemaVersion": _CACHE_SCHEMA_VERSION,
            **source_state,
        })
        return report

    def validate_files_root(self, files_root: Path) -> Dict[str, Any]:
        """校验待替换的完整数据集，但不修改版本文件、缓存或索引。

        Args:
            files_root: 已规范化到包含 input/outputX 的数据集根目录。

        Returns:
            与正式解析结构一致的校验报告。
        """

        return self._parse_files_root(files_root, None)

    def _parse_files_root(self, files_root: Path, cache_root: Optional[Path]) -> Dict[str, Any]:
        """解析任意数据集根目录，并按需生成地图缓存。"""

        input_root = files_root / "input"
        required_inputs = {
            "polygon": input_root / "polygon.csv",
            "sites": input_root / "site_data.csv",
            "rooms": input_root / "computer_lab_data.csv",
        }
        errors: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        for key, path in required_inputs.items():
            if not path.is_file():
                errors.append({"level": "error", "code": "MISSING_CORE_FILE", "file": str(path.relative_to(files_root)), "message": f"缺少核心输入文件：{key}"})
        snapshots = sorted((path for path in files_root.iterdir() if path.is_dir() and _SNAPSHOT_PATTERN.fullmatch(path.name)), key=lambda path: path.name) if files_root.exists() else []
        if not snapshots:
            errors.append({"level": "error", "code": "MISSING_OUTPUT", "file": "", "message": "未发现 output 或 outputX 目录"})
        if errors:
            return {"status": "failed", "errors": errors, "warnings": warnings, "snapshots": [], "stats": {}}

        try:
            polygons, polygon_by_zone = self._parse_polygons(required_inputs["polygon"], warnings)
            businesses, business_by_id = self._parse_businesses(required_inputs["sites"], warnings)
            rooms, room_by_id = self._parse_existing_rooms(required_inputs["rooms"], warnings)
        except ParseError as error:
            errors.append({"level": "error", "code": "CORE_PARSE_FAILED", "file": "input", "message": str(error)})
            return {"status": "failed", "errors": errors, "warnings": warnings, "snapshots": [], "stats": {}}

        if cache_root is not None and cache_root.exists():
            for old_cache in cache_root.glob("*.json.gz"):
                old_cache.unlink()
        if cache_root is not None:
            cache_root.mkdir(parents=True, exist_ok=True)
        snapshot_summaries: List[Dict[str, Any]] = []
        total_solutions = 0
        for snapshot_path in snapshots:
            solution_summaries: List[Dict[str, Any]] = []
            solution_paths = sorted((path for path in snapshot_path.iterdir() if path.is_dir() and _SOLUTION_PATTERN.fullmatch(path.name)), key=lambda path: path.name)
            if not solution_paths:
                warnings.append({"level": "warning", "code": "NO_SOLUTION", "file": snapshot_path.name, "message": "输出快照中没有 solutionX"})
            for solution_path in solution_paths:
                try:
                    payload, summary, solution_warnings = self._parse_solution(
                        snapshot_path.name, solution_path, polygons, polygon_by_zone, businesses, business_by_id, rooms, room_by_id
                    )
                    warnings.extend(solution_warnings)
                    if cache_root is not None:
                        cache_path = cache_root / f"{snapshot_path.name}__{solution_path.name}.json.gz"
                        with gzip.open(cache_path, "wt", encoding="utf-8", compresslevel=5) as stream:
                            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
                    solution_summaries.append(summary)
                    total_solutions += 1
                except ParseError as error:
                    issue = {"file": f"{snapshot_path.name}/{solution_path.name}", "message": str(error)}
                    if str(error).startswith("result.csv 与 input/site_data.csv 不一致"):
                        errors.append({"level": "error", "code": "RESULT_COVERAGE_MISMATCH", **issue})
                    else:
                        warnings.append({"level": "warning", "code": "SOLUTION_PARSE_FAILED", **issue})
            snapshot_summaries.append({"name": snapshot_path.name, "solutions": solution_summaries})

        status = "ready" if total_solutions and not errors else "failed"
        if total_solutions == 0:
            errors.append({"level": "error", "code": "NO_VALID_SOLUTION", "file": "output", "message": "没有可用的规划方案"})
        stats = {
            "polygons": len(polygons),
            "businesses": len(businesses),
            "existingRooms": len(rooms),
            "snapshots": len(snapshot_summaries),
            "solutions": total_solutions,
        }
        report = {"status": status, "errors": errors, "warnings": warnings, "snapshots": snapshot_summaries, "stats": stats, "cacheSchemaVersion": _CACHE_SCHEMA_VERSION}
        if cache_root is not None:
            atomic_write_json(cache_root / "report.json", report)
        return report

    def cache_path(self, version_id: str, snapshot: str, solution: str) -> Path:
        """返回指定方案的压缩地图缓存。"""

        if not _SNAPSHOT_PATTERN.fullmatch(snapshot) or not _SOLUTION_PATTERN.fullmatch(solution):
            raise StorageError("输出快照或方案名称不合法")
        path = self.storage.version_cache_path(version_id) / f"{snapshot}__{solution}.json.gz"
        version = self.storage.get_version(version_id)
        if version.get("cacheSchemaVersion") != _CACHE_SCHEMA_VERSION or not path.is_file():
            self.parse(version_id)
        if not path.is_file():
            raise StorageError("方案地图缓存不存在，请重新解析")
        return path

    def _parse_polygons(self, path: Path, warnings: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        rows = read_csv_rows(path)
        if not rows:
            raise ParseError("polygon.csv 没有数据")
        polygons: List[Dict[str, Any]] = []
        polygon_by_zone: Dict[str, str] = {}
        seen: set[str] = set()
        for index, row in enumerate(rows, start=2):
            polygon_id = str(first_value(row, ("id", "polygon_id"))).strip()
            name = str(first_value(row, ("region_name", "cluster_name"), polygon_id)).strip()
            wkt = str(first_value(row, ("boundary", "wkt"))).strip()
            if not polygon_id or not wkt or polygon_id in seen:
                warnings.append({"level": "warning", "code": "INVALID_POLYGON", "file": "input/polygon.csv", "line": index, "message": "Polygon ID/WKT 缺失或重复，已跳过"})
                continue
            try:
                geometry = parse_wkt_geometry(wkt)
            except ParseError as error:
                warnings.append({"level": "warning", "code": "INVALID_WKT", "file": "input/polygon.csv", "line": index, "message": str(error)})
                continue
            cluster = str(first_value(row, ("cluster_name", "zone_id"), name)).strip()
            properties = dict(row)
            properties.update({"name": name, "center": geometry_center(geometry)})
            polygons.append({
                "id": polygon_id,
                "type": "polygon",
                "name": name,
                "cluster": cluster,
                "clusterName": cluster,
                "solutionGroup": "",
                "area": parse_float(first_value(row, ("area",)), 0.0),
                "population": parse_float(first_value(row, ("population",)), 0.0),
                "density": parse_float(first_value(row, ("population_density", "density")), 0.0),
                "category": str(first_value(row, ("category",), "unknown")),
                "feature": {"type": "Feature", "properties": properties, "geometry": geometry},
                "properties": row,
            })
            polygon_by_zone[cluster] = polygon_id
            seen.add(polygon_id)
        if not polygons:
            raise ParseError("polygon.csv 没有可用 Polygon")
        return polygons, polygon_by_zone

    def _parse_businesses(self, path: Path, warnings: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        rows = read_csv_rows(path)
        businesses: List[Dict[str, Any]] = []
        by_id: Dict[str, Dict[str, Any]] = {}
        for index, row in enumerate(rows, start=2):
            site_id = str(first_value(row, ("CUSTOMER_SITE_ID", "SOURCE_SITE_ID", "SITE_ID"))).strip()
            longitude = parse_float(first_value(row, ("LONGITUDE", "LON")))
            latitude = parse_float(first_value(row, ("LATITUDE", "LAT")))
            if not site_id or site_id in by_id or not valid_coordinate(longitude, latitude):
                warnings.append({"level": "warning", "code": "INVALID_BUSINESS", "file": "input/site_data.csv", "line": index, "message": "业务点 ID 重复或坐标非法，已跳过"})
                continue
            business = {
                "id": site_id,
                "type": "business",
                "name": str(first_value(row, ("SAP_NAME", "NAME"), site_id)),
                "coord": [longitude, latitude],
                "district": str(first_value(row, ("ZONE_NAME", "ZONE_ID"), "")),
                "cluster": str(first_value(row, ("ZONE_ID",), "")),
                "businessType": str(first_value(row, ("TYPE",), "unknown")),
                "users": parse_int(first_value(row, ("USER_NUMBER",)), 0),
                "zoneId": str(first_value(row, ("ZONE_ID",), "")),
                "status": "unconverged",
                "reason": "当前方案没有分配记录",
                "properties": row,
            }
            businesses.append(business)
            by_id[site_id] = business
        if not businesses:
            raise ParseError("site_data.csv 没有可用业务点")
        return businesses, by_id

    def _parse_existing_rooms(self, path: Path, warnings: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        return self._parse_rooms(read_csv_rows(path), "existing", "input/computer_lab_data.csv", warnings)

    def _parse_rooms(self, rows: List[Dict[str, Any]], room_kind: str, file_name: str, warnings: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        rooms: List[Dict[str, Any]] = []
        by_id: Dict[str, Dict[str, Any]] = {}
        for index, row in enumerate(rows, start=2):
            room_id = str(first_value(row, ("CUSTOMER_SITE_ID", "customerSiteId", "SINK_SITE_ID"))).strip()
            longitude = parse_float(first_value(row, ("LONGITUDE", "longitude")))
            latitude = parse_float(first_value(row, ("LATITUDE", "latitude")))
            if not room_id or room_id in by_id or not valid_coordinate(longitude, latitude):
                warnings.append({"level": "warning", "code": "INVALID_ROOM", "file": file_name, "line": index, "message": "机房 ID 重复或坐标非法，已跳过"})
                continue
            room = {
                "id": room_id,
                "type": "room",
                "roomKind": room_kind,
                "name": str(first_value(row, ("ROOM_NAME", "roomName"), room_id)),
                "coord": [longitude, latitude],
                "district": str(first_value(row, ("ZONE_NAME", "ZONE_ID", "serviceName"), "")),
                "cluster": str(first_value(row, ("ZONE_ID", "zoneId", "serviceName"), "")),
                "level": str(first_value(row, ("LEVEL", "level"), "")),
                "propertyRight": str(first_value(row, ("PROPERTY_RIGHT", "propertyRight"), "")),
                "baseCapacity": parse_int(first_value(row, ("BASE_CAPACITY", "baseCapacity")), 0),
                "homeCapacity": parse_int(first_value(row, ("HOME_CAPACITY", "homeCapacity")), 0),
                "enterCapacity": parse_int(first_value(row, ("ENTER_CAPACITY", "enterCapacity")), 0),
                "cost": parse_float(first_value(row, ("COST", "cost")), 0.0),
                "loads": {},
                "loadMetrics": {},
                "relatedCount": 0,
                "avgDistance": 0.0,
                "maxDistance": 0.0,
                "properties": row,
            }
            rooms.append(room)
            by_id[room_id] = room
        return rooms, by_id

    def _parse_solution(
        self,
        snapshot: str,
        solution_path: Path,
        base_polygons: List[Dict[str, Any]],
        polygon_by_zone: Dict[str, str],
        base_businesses: List[Dict[str, Any]],
        business_by_id: Dict[str, Dict[str, Any]],
        base_rooms: List[Dict[str, Any]],
        room_by_id: Dict[str, Dict[str, Any]],
    ) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
        result_path = solution_path / "result.csv"
        if not result_path.is_file():
            raise ParseError("缺少核心输出 result.csv")
        warnings: List[Dict[str, Any]] = []
        polygons = json.loads(json.dumps(base_polygons, ensure_ascii=False))
        businesses = json.loads(json.dumps(base_businesses, ensure_ascii=False))
        existing_rooms = json.loads(json.dumps(base_rooms, ensure_ascii=False))
        local_business_by_id = {item["id"]: item for item in businesses}
        local_room_by_id = {item["id"]: item for item in existing_rooms}
        solution_mapping_path = solution_path / "solution.csv"
        if solution_mapping_path.is_file():
            mapping: Dict[str, Dict[str, str]] = {}
            invalid_mapping_rows: List[int] = []
            for line_number, row in enumerate(read_csv_rows(solution_mapping_path), start=2):
                polygon_id = str(first_value(row, ("polygon_id",))).strip()
                solution_group = str(first_value(row, ("solution",))).strip()
                cluster_name = str(first_value(row, ("cluster_name",))).strip()
                if not polygon_id or not solution_group:
                    invalid_mapping_rows.append(line_number)
                    continue
                mapping[polygon_id] = {"solutionGroup": solution_group, "clusterName": cluster_name}
            for polygon in polygons:
                assignment = mapping.get(polygon["id"])
                if assignment:
                    polygon["solutionGroup"] = assignment["solutionGroup"]
                    if assignment["clusterName"]:
                        polygon["cluster"] = assignment["clusterName"]
                        polygon["clusterName"] = assignment["clusterName"]
                    polygon["properties"].update({"solution": assignment["solutionGroup"], "cluster_name": assignment["clusterName"]})
            missing_polygon_ids = [polygon["id"] for polygon in polygons if not polygon["solutionGroup"]]
            if invalid_mapping_rows:
                warnings.append({"level": "warning", "code": "INVALID_SOLUTION_GROUP", "file": f"{snapshot}/{solution_path.name}/solution.csv", "line": invalid_mapping_rows[0], "message": f"{len(invalid_mapping_rows)} 行缺少 polygon_id 或 solution 分组编号，已跳过"})
            if missing_polygon_ids:
                warnings.append({"level": "warning", "code": "MISSING_POLYGON_SOLUTION_GROUP", "file": f"{snapshot}/{solution_path.name}/solution.csv", "message": f"{len(missing_polygon_ids)} 个 Polygon 未匹配综区分组，将使用中性色，示例：{', '.join(missing_polygon_ids[:5])}"})
        else:
            warnings.append({"level": "warning", "code": "MISSING_SOLUTION_MAPPING", "file": f"{snapshot}/{solution_path.name}/solution.csv", "message": "缺少 solution.csv，Polygon 无法按综区分组着色，将使用中性色"})

        new_rooms: List[Dict[str, Any]] = []
        new_room_path = solution_path / "new_co_location.json"
        if new_room_path.is_file():
            try:
                raw_rooms = json.loads(read_text_with_fallback(new_room_path))
                new_rooms, new_room_map = self._parse_rooms(raw_rooms if isinstance(raw_rooms, list) else [], "new", f"{snapshot}/{solution_path.name}/new_co_location.json", warnings)
                local_room_by_id.update(new_room_map)
            except json.JSONDecodeError as error:
                warnings.append({"level": "warning", "code": "INVALID_NEW_ROOM_JSON", "file": str(new_room_path.name), "message": str(error)})
        rooms = existing_rooms + new_rooms

        links: List[Dict[str, Any]] = []
        assigned_ids: set[str] = set()
        duplicate_ids: set[str] = set()
        abnormal = 0
        for line_number, row in enumerate(read_csv_rows(result_path), start=2):
            source_id = str(first_value(row, ("SOURCE_SITE_ID",))).strip()
            sink_id = str(first_value(row, ("SINK_SITE_ID",))).strip()
            room_name = str(first_value(row, ("ROOM_NAME",))).strip()
            business = local_business_by_id.get(source_id)
            if business is None:
                abnormal += 1
                warnings.append({"level": "warning", "code": "UNKNOWN_SOURCE", "file": f"{snapshot}/{solution_path.name}/result.csv", "line": line_number, "message": f"业务点不存在：{source_id}"})
                continue
            if source_id in assigned_ids:
                duplicate_ids.add(source_id)
            assigned_ids.add(source_id)
            if not sink_id or not room_name:
                business["status"] = "unconverged"
                business["reason"] = str(first_value(row, ("NON_CONVERGENCE_REASON",), "未分配目标机房"))
                business["properties"].update(row)
                continue
            room = local_room_by_id.get(sink_id)
            if room is None:
                abnormal += 1
                business["status"] = "abnormal"
                business["reason"] = f"目标机房不存在：{sink_id}"
                continue
            distance = parse_float(first_value(row, ("DISTANCE",)), 0.0) or 0.0
            business.update({"status": "converged", "reason": "", "sinkId": sink_id, "distance": distance})
            business["properties"].update(row)
            links.append({
                "id": f"LINK-{source_id}",
                "type": "link",
                "sourceId": source_id,
                "sinkId": sink_id,
                "distance": distance,
                "district": business.get("district", ""),
                "cluster": business.get("cluster", ""),
                "businessType": business.get("businessType", ""),
                "properties": row,
            })

        missing_ids = sorted(set(local_business_by_id) - assigned_ids)
        if missing_ids or duplicate_ids:
            issues: List[str] = []
            if missing_ids:
                issues.append(f"缺少 {len(missing_ids)} 个业务点，示例：{', '.join(missing_ids[:5])}")
            if duplicate_ids:
                duplicate_examples = sorted(duplicate_ids)
                issues.append(f"存在 {len(duplicate_ids)} 个重复业务点，示例：{', '.join(duplicate_examples[:5])}")
            raise ParseError(f"result.csv 与 input/site_data.csv 不一致：{'；'.join(issues)}")

        link_stats: Dict[str, List[float]] = defaultdict(list)
        for link in links:
            link_stats[link["sinkId"]].append(float(link["distance"]))
        for room in rooms:
            distances = link_stats.get(room["id"], [])
            room["relatedCount"] = len(distances)
            room["avgDistance"] = sum(distances) / len(distances) if distances else 0.0
            room["maxDistance"] = max(distances) if distances else 0.0
        self._apply_room_loads(solution_path, rooms, local_room_by_id, warnings)

        site_select_cost = self._read_site_select_cost(solution_path / "algo_result.json", warnings)
        unconverged = sum(1 for business in businesses if business.get("status") == "unconverged")
        abnormal += sum(1 for business in businesses if business.get("status") == "abnormal")
        average_distance = sum(float(link["distance"]) for link in links) / len(links) if links else 0.0
        metrics = {
            "rooms": len(rooms),
            "existingRooms": len(existing_rooms),
            "newRooms": len(new_rooms),
            "businesses": len(businesses),
            "converged": len(links),
            "unconverged": unconverged,
            "abnormal": abnormal,
            "averageDistance": average_distance,
            "siteSelectCost": site_select_cost,
        }
        payload = {
            "key": f"{snapshot}|{solution_path.name}",
            "context": {"snapshot": snapshot, "solution": solution_path.name},
            "districts": polygons,
            "businesses": businesses,
            "existingRooms": existing_rooms,
            "newRooms": new_rooms,
            "rooms": rooms,
            "links": links,
            "metrics": metrics,
        }
        summary = {"name": solution_path.name, "metrics": metrics, "warnings": len(warnings)}
        return payload, summary, warnings

    def _apply_room_loads(self, solution_path: Path, rooms: List[Dict[str, Any]], room_by_id: Dict[str, Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
        bearing_path = solution_path / "equipment_room_bearing_rate.csv"
        if not bearing_path.is_file():
            return
        unmatched_room_ids: List[str] = []
        for row in read_csv_rows(bearing_path):
            room_id = str(first_value(row, ("机房ID", "ROOM_ID"))).strip()
            room = room_by_id.get(room_id)
            if room is None:
                if room_id:
                    unmatched_room_ids.append(room_id)
                continue
            load_metrics: Dict[str, Dict[str, Optional[float]]] = {}
            for dimension in ("TOB", "TOH", "TOC"):
                capacity = parse_float(first_value(row, (f"{dimension}容量",)))
                current_load = parse_float(first_value(row, (f"{dimension}当前承载量",)))
                current_rate = parse_float(first_value(row, (f"{dimension}当前承载率",)))
                if current_rate is None and capacity not in (None, 0) and current_load is not None:
                    current_rate = current_load / capacity
                load_metrics[dimension] = {
                    "capacity": capacity,
                    "currentLoad": current_load,
                    "currentRate": current_rate,
                }
            room["loadMetrics"] = load_metrics
            room["loads"] = {dimension: values["currentRate"] for dimension, values in load_metrics.items()}
            room["potentialLoads"] = {
                "TOB": parse_float(first_value(row, ("TOB潜在承载率",))),
                "TOH": parse_float(first_value(row, ("TOH潜在承载率",))),
                "TOC": parse_float(first_value(row, ("TOC潜在承载率",))),
            }
            room["potentialIncome"] = parse_float(first_value(row, ("潜在收入",)))
        if unmatched_room_ids:
            warnings.append({
                "level": "warning",
                "code": "UNKNOWN_BEARING_ROOM",
                "file": str(bearing_path.name),
                "message": f"{len(unmatched_room_ids)} 条承载数据未匹配机房，示例：{', '.join(unmatched_room_ids[:5])}",
            })

    def _read_site_select_cost(self, path: Path, warnings: List[Dict[str, Any]]) -> Optional[float]:
        if not path.is_file():
            warnings.append({"level": "warning", "code": "MISSING_ALGO_RESULT", "file": str(path.name), "message": "缺少 algo_result.json，方案总成本不可用"})
            return None
        try:
            payload = json.loads(read_text_with_fallback(path))
        except json.JSONDecodeError as error:
            warnings.append({"level": "warning", "code": "INVALID_ALGO_RESULT", "file": str(path.name), "message": str(error)})
            return None
        names = payload.get("objective_name_list", [])
        values = payload.get("objectives", [])
        if "site_select_cost" in names:
            index = names.index("site_select_cost")
            if index < len(values):
                return parse_float(values[index])
        direct = payload.get("site_select_cost")
        return parse_float(direct)
