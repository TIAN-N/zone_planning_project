#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""将标准广州样例导入本地数据版本。"""

import argparse
import json
from pathlib import Path
from typing import Optional, Sequence

from backend.parser import VersionParser
from backend.storage import DatasetStorage, StorageError


def import_sample(source: Path, name: str, note: str) -> dict:
    """通过正式上传会话导入样例数据。"""

    storage = DatasetStorage()
    existing = next((item for item in storage.list_versions() if item.get("name") == name), None)
    if existing:
        return {"version": existing, "skipped": True}
    version = storage.create_version(name, note)
    session = storage.create_upload_session(str(version["id"]), "new-version")
    try:
        for path in source.rglob("*"):
            if path.is_file():
                storage.write_upload_file(str(session["id"]), path.relative_to(source).as_posix(), path.read_bytes())
        storage.commit_upload_session(str(session["id"]))
        report = VersionParser(storage).parse(str(version["id"]))
        return {"version": storage.get_version(str(version["id"])), "report": report, "skipped": False}
    except Exception:
        try:
            storage.delete_version(str(version["id"]))
        except StorageError:
            pass
        raise


def build_argument_parser() -> argparse.ArgumentParser:
    """创建导入脚本命令行参数。"""

    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="导入广州综区规划演示版本")
    parser.add_argument("--source", type=Path, default=project_root / "sample_data" / "guangzhou_demo")
    parser.add_argument("--name", default="广州综区规划标准样例")
    parser.add_argument("--note", default="基于广州 2024 年人口密度构造的端到端演示数据")
    return parser


def main(arguments: Optional[Sequence[str]] = None) -> None:
    """执行样例导入。"""

    options = build_argument_parser().parse_args(arguments)
    result = import_sample(options.source.resolve(), options.name, options.note)
    print(json.dumps({"versionId": result["version"]["id"], "status": result["version"]["status"], "skipped": result["skipped"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

