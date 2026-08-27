#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""使用 zone_planning_visual 后端真实解析器验证测试集可直接上传。"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


def build_parser() -> argparse.ArgumentParser:
    """创建平台上传验证参数解析器。"""

    parser = argparse.ArgumentParser(description="验证测试集可被可视化平台解析")
    parser.add_argument("--dataset-root", type=Path, default=Path("dataset"))
    parser.add_argument(
        "--platform-root",
        type=Path,
        default=Path("../zone_planning_visual"),
    )
    return parser


def validate_platform_uploads(
    dataset_root: Path,
    platform_root: Path,
) -> List[Dict[str, Any]]:
    """复制测试集到临时平台存储并执行完整解析。

    Args:
        dataset_root: 四套测试集的根目录。
        platform_root: ``zone_planning_visual`` 项目目录。

    Returns:
        每套数据的平台解析状态、错误、警告与规模统计。

    Raises:
        RuntimeError: 任一数据集未达到平台 ``ready`` 状态或存在错误。
    """

    resolved_platform = Path(platform_root).resolve()
    sys.path.insert(0, str(resolved_platform))
    from backend.parser import VersionParser  # pylint: disable=import-outside-toplevel
    from backend.storage import DatasetStorage  # pylint: disable=import-outside-toplevel

    reports: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_root = Path(temp_dir)
        storage = DatasetStorage(
            datasets_root=temp_root / "datasets",
            staging_root=temp_root / "staging",
            trash_root=temp_root / "trash",
        )
        parser = VersionParser(storage)
        dataset_dirs = [
            path for path in Path(dataset_root).iterdir()
            if path.is_dir()
            and (path / "input").is_dir()
            and (path / "output").is_dir()
        ]
        for dataset_dir in sorted(dataset_dirs):
            version = storage.create_version(dataset_dir.name)
            files_path = storage.version_files_path(version["id"])
            for folder_name in ("input", "output"):
                shutil.copytree(
                    dataset_dir / folder_name,
                    files_path / folder_name,
                    dirs_exist_ok=True,
                )
            report = parser.parse(version["id"])
            summary = {
                "dataset": dataset_dir.name,
                "status": report["status"],
                "errors": len(report["errors"]),
                "warnings": len(report["warnings"]),
                **report["stats"],
            }
            reports.append(summary)
            if report["status"] != "ready" or report["errors"]:
                raise RuntimeError(
                    "{} 平台解析失败: {}".format(dataset_dir.name, report)
                )
    return reports


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数、运行平台验证并打印摘要。"""

    args = build_parser().parse_args(argv)
    for report in validate_platform_uploads(args.dataset_root, args.platform_root):
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
