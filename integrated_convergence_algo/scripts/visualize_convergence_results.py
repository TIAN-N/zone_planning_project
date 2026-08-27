#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""将测试集收敛关系绘制为无需额外三方依赖的PNG图片。"""

import argparse
import colorsys
import csv
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np


IMAGE_WIDTH = 1800
IMAGE_HEIGHT = 1400
IMAGE_MARGIN = 80
BACKGROUND_COLOR = (250, 251, 253)
UNASSIGNED_COLOR = (120, 120, 120)


def build_parser() -> argparse.ArgumentParser:
    """创建收敛结果PNG绘制命令行解析器。

    Returns:
        命令行参数解析器。
    """

    parser = argparse.ArgumentParser(description="绘制测试集收敛结果PNG")
    parser.add_argument("--dataset-root", type=Path, default=Path("dataset"))
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("docs/visualizations"),
    )
    parser.add_argument(
        "--solutions",
        nargs="+",
        default=("solution1", "solution2"),
    )
    parser.add_argument("--width", type=int, default=IMAGE_WIDTH)
    parser.add_argument("--height", type=int, default=IMAGE_HEIGHT)
    return parser


def render_all(
    dataset_root: Path,
    output_dir: Path,
    solutions: Sequence[str],
    width: int = IMAGE_WIDTH,
    height: int = IMAGE_HEIGHT,
) -> List[Path]:
    """绘制根目录下全部正式测试集的指定方案。

    Args:
        dataset_root: 包含正式测试集目录的根路径。
        output_dir: PNG和颜色映射表输出目录。
        solutions: 需要绘制的方案目录名。
        width: 图片宽度，单位像素。
        height: 图片高度，单位像素。

    Returns:
        已生成PNG文件路径列表。

    Raises:
        ValueError: 图片尺寸过小或没有发现正式测试集。
    """

    if width < 400 or height < 300:
        raise ValueError("PNG宽度不得小于400，高度不得小于300")
    dataset_dirs = [
        path for path in Path(dataset_root).iterdir()
        if path.is_dir()
        and (path / "input" / "site_data.csv").is_file()
        and (path / "input" / "computer_lab_data.csv").is_file()
        and (path / "output").is_dir()
    ]
    if not dataset_dirs:
        raise ValueError("未发现可绘制的正式测试集")
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    mapping_rows: List[Dict[str, Any]] = []
    generated: List[Path] = []
    for dataset_dir in sorted(dataset_dirs):
        for solution_name in solutions:
            result_path = dataset_dir / "output" / solution_name / "result.csv"
            bearing_path = (
                dataset_dir
                / "output"
                / solution_name
                / "equipment_room_bearing_rate.csv"
            )
            if not result_path.is_file() or not bearing_path.is_file():
                continue
            png_path = output_path / "{}__{}.png".format(
                dataset_dir.name,
                solution_name,
            )
            rows = render_solution(
                dataset_dir,
                solution_name,
                png_path,
                width,
                height,
            )
            mapping_rows.extend(rows)
            generated.append(png_path)
    generated_set = {path.resolve() for path in generated}
    for stale_path in output_path.glob("test*__solution*.png"):
        if stale_path.resolve() not in generated_set:
            stale_path.unlink()
    _write_color_mapping(output_path / "room_color_mapping.csv", mapping_rows)
    return generated


def render_solution(
    dataset_dir: Path,
    solution_name: str,
    output_path: Path,
    width: int,
    height: int,
) -> List[Dict[str, Any]]:
    """绘制单套数据单个方案的业务点、机房与收敛连线。

    Args:
        dataset_dir: 单套正式测试集目录。
        solution_name: `solution1`或`solution2`等方案目录名。
        output_path: 目标PNG文件。
        width: 图片宽度。
        height: 图片高度。

    Returns:
        当前图片的机房颜色映射记录。
    """

    sites = _read_csv(dataset_dir / "input" / "site_data.csv")
    rooms = _read_csv(dataset_dir / "input" / "computer_lab_data.csv")
    results = _read_csv(dataset_dir / "output" / solution_name / "result.csv")
    bearing = _read_csv(
        dataset_dir / "output" / solution_name / "equipment_room_bearing_rate.csv"
    )
    site_by_id = {row["CUSTOMER_SITE_ID"]: row for row in sites}
    room_by_id = {row["CUSTOMER_SITE_ID"]: row for row in rooms}
    open_by_id = {row["机房ID"]: row.get("是否开启", "0") == "1" for row in bearing}
    count_by_id = {
        row["机房ID"]: int(float(row.get("收敛业务点数", "0") or 0))
        for row in bearing
    }
    room_ids = sorted(room_by_id)
    colors = {
        room_id: _room_color(index, len(room_ids))
        for index, room_id in enumerate(room_ids)
    }
    all_rows = list(site_by_id.values()) + list(room_by_id.values())
    project = _build_projection(all_rows, width, height)
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[:, :] = BACKGROUND_COLOR
    _draw_grid(canvas)
    result_by_site = {row["SOURCE_SITE_ID"]: row for row in results}

    for site_id, result in result_by_site.items():
        room_id = result.get("SINK_SITE_ID", "").strip()
        if not room_id or site_id not in site_by_id or room_id not in room_by_id:
            continue
        site_point = project(site_by_id[site_id])
        room_point = project(room_by_id[room_id])
        _draw_line(canvas, site_point, room_point, colors[room_id], alpha=0.16)

    for site_id, site in site_by_id.items():
        point = project(site)
        result = result_by_site.get(site_id, {})
        room_id = result.get("SINK_SITE_ID", "").strip()
        if room_id in colors:
            _draw_circle(canvas, point, 3, colors[room_id], alpha=0.92)
        else:
            _draw_cross(canvas, point, 4, UNASSIGNED_COLOR)

    for room_id in room_ids:
        point = project(room_by_id[room_id])
        color = colors[room_id]
        _draw_circle(canvas, point, 11, (25, 25, 25), alpha=1.0)
        if open_by_id.get(room_id, False):
            _draw_circle(canvas, point, 8, color, alpha=1.0)
        else:
            _draw_circle(canvas, point, 7, BACKGROUND_COLOR, alpha=1.0)
            _draw_cross(canvas, point, 6, color)

    assigned_count = sum(
        bool(result.get("SINK_SITE_ID", "").strip())
        for result in results
    )
    metadata = {
        "dataset": dataset_dir.name,
        "solution": solution_name,
        "business_count": str(len(sites)),
        "assigned_count": str(assigned_count),
        "unassigned_count": str(len(sites) - assigned_count),
        "room_count": str(len(rooms)),
        "open_room_count": str(sum(open_by_id.values())),
        "legend": "line/site color equals target room; gray cross means unassigned",
    }
    _write_png(output_path, canvas, metadata)
    return [
        {
            "dataset": dataset_dir.name,
            "solution": solution_name,
            "room_id": room_id,
            "room_name": room_by_id[room_id].get("ROOM_NAME", room_id),
            "red": colors[room_id][0],
            "green": colors[room_id][1],
            "blue": colors[room_id][2],
            "is_open": int(open_by_id.get(room_id, False)),
            "assigned_site_count": count_by_id.get(room_id, 0),
        }
        for room_id in room_ids
    ]


def _build_projection(
    rows: Sequence[Mapping[str, str]],
    width: int,
    height: int,
) -> Any:
    """创建保持经纬度纵横比例的像素投影函数。"""

    longitudes = np.asarray([float(row["LONGITUDE"]) for row in rows])
    latitudes = np.asarray([float(row["LATITUDE"]) for row in rows])
    center_latitude = float(np.mean(latitudes))
    x_values = longitudes * np.cos(np.radians(center_latitude))
    x_min, x_max = float(np.min(x_values)), float(np.max(x_values))
    y_min, y_max = float(np.min(latitudes)), float(np.max(latitudes))
    x_span = max(x_max - x_min, 1e-12)
    y_span = max(y_max - y_min, 1e-12)
    available_width = width - 2 * IMAGE_MARGIN
    available_height = height - 2 * IMAGE_MARGIN
    scale = min(available_width / x_span, available_height / y_span)
    content_width = x_span * scale
    content_height = y_span * scale
    offset_x = (width - content_width) / 2.0
    offset_y = (height - content_height) / 2.0

    def project(row: Mapping[str, str]) -> Tuple[int, int]:
        longitude = float(row["LONGITUDE"])
        latitude = float(row["LATITUDE"])
        x_value = longitude * np.cos(np.radians(center_latitude))
        x = int(round(offset_x + (x_value - x_min) * scale))
        y = int(round(height - offset_y - (latitude - y_min) * scale))
        return x, y

    return project


def _room_color(index: int, count: int) -> Tuple[int, int, int]:
    """使用黄金角错位生成稳定、高区分度的机房颜色。"""

    hue = (index * 0.6180339887498949) % 1.0
    saturation = 0.68 + 0.18 * ((index % 3) / 2.0)
    value = 0.72 + 0.20 * ((index % 2))
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return int(red * 255), int(green * 255), int(blue * 255)


def _draw_grid(canvas: np.ndarray) -> None:
    """绘制便于和地图位置对比的浅色规则网格。"""

    color = np.asarray((231, 235, 240), dtype=np.uint8)
    for fraction in np.linspace(0.1, 0.9, 9):
        x = int(round((canvas.shape[1] - 1) * fraction))
        y = int(round((canvas.shape[0] - 1) * fraction))
        canvas[:, max(x - 1, 0):x + 1] = color
        canvas[max(y - 1, 0):y + 1, :] = color


def _draw_line(
    canvas: np.ndarray,
    start: Tuple[int, int],
    end: Tuple[int, int],
    color: Tuple[int, int, int],
    alpha: float,
) -> None:
    """使用等距采样和透明混合绘制连线。"""

    x1, y1 = start
    x2, y2 = end
    steps = max(abs(x2 - x1), abs(y2 - y1), 1) + 1
    xs = np.rint(np.linspace(x1, x2, steps)).astype(np.int32)
    ys = np.rint(np.linspace(y1, y2, steps)).astype(np.int32)
    valid = (
        (xs >= 0) & (xs < canvas.shape[1])
        & (ys >= 0) & (ys < canvas.shape[0])
    )
    xs, ys = xs[valid], ys[valid]
    existing = canvas[ys, xs].astype(np.float64)
    blended = existing * (1.0 - alpha) + np.asarray(color) * alpha
    canvas[ys, xs] = np.clip(blended, 0, 255).astype(np.uint8)


def _draw_circle(
    canvas: np.ndarray,
    center: Tuple[int, int],
    radius: int,
    color: Tuple[int, int, int],
    alpha: float,
) -> None:
    """绘制实心圆形标记。"""

    x, y = center
    x_min, x_max = max(0, x - radius), min(canvas.shape[1] - 1, x + radius)
    y_min, y_max = max(0, y - radius), min(canvas.shape[0] - 1, y + radius)
    yy, xx = np.ogrid[y_min:y_max + 1, x_min:x_max + 1]
    mask = (xx - x) ** 2 + (yy - y) ** 2 <= radius ** 2
    region = canvas[y_min:y_max + 1, x_min:x_max + 1]
    existing = region[mask].astype(np.float64)
    region[mask] = np.clip(
        existing * (1.0 - alpha) + np.asarray(color) * alpha,
        0,
        255,
    ).astype(np.uint8)


def _draw_cross(
    canvas: np.ndarray,
    center: Tuple[int, int],
    radius: int,
    color: Tuple[int, int, int],
) -> None:
    """绘制未收敛点或关闭机房的叉形标记。"""

    x, y = center
    for offset in range(-radius, radius + 1):
        for px, py in ((x + offset, y + offset), (x + offset, y - offset)):
            if 0 <= px < canvas.shape[1] and 0 <= py < canvas.shape[0]:
                canvas[py, px] = color


def _write_png(
    path: Path,
    canvas: np.ndarray,
    metadata: Mapping[str, str],
) -> None:
    """使用标准库编码RGB PNG，并写入可审计文本元数据。"""

    height, width, channels = canvas.shape
    if channels != 3 or canvas.dtype != np.uint8:
        raise ValueError("PNG画布必须为uint8 RGB数组")
    raw = b"".join(
        b"\x00" + canvas[row_index].tobytes()
        for row_index in range(height)
    )
    chunks = [
        _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
    ]
    for key, value in metadata.items():
        chunks.append(
            _png_chunk(
                b"tEXt",
                str(key).encode("latin-1", errors="replace")
                + b"\x00"
                + str(value).encode("latin-1", errors="replace"),
            )
        )
    chunks.extend([
        _png_chunk(b"IDAT", zlib.compress(raw, level=6)),
        _png_chunk(b"IEND", b""),
    ])
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(chunks))


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """编码单个PNG数据块。"""

    checksum = zlib.crc32(chunk_type)
    checksum = zlib.crc32(data, checksum) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", checksum)


def _read_csv(path: Path) -> List[Dict[str, str]]:
    """读取UTF-8 CSV为行字典。"""

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_color_mapping(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    """写出PNG颜色与机房ID的对应关系。"""

    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数并生成全部PNG。"""

    args = build_parser().parse_args(argv)
    for path in render_all(
        args.dataset_root,
        args.output_dir,
        args.solutions,
        args.width,
        args.height,
    ):
        print("已生成: {}".format(path.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
