#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""在隔离临时目录中启动浏览器 E2E 服务。"""

import os
import tempfile
from pathlib import Path
from typing import Tuple

from backend.parser import VersionParser
from backend.server import ZonePlanningApplication, create_server
from backend.storage import DatasetStorage


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_ROOT = PROJECT_ROOT / "sample_data" / "guangzhou_demo"


def seed_sample(storage: DatasetStorage) -> Tuple[str, VersionParser]:
    """向隔离服务导入标准广州样例。"""

    parser = VersionParser(storage)
    version = storage.create_version("广州综区规划标准样例", "E2E 隔离环境")
    session = storage.create_upload_session(str(version["id"]), "new-version")
    for source in SAMPLE_ROOT.rglob("*"):
        if source.is_file():
            relative = Path(SAMPLE_ROOT.name) / source.relative_to(SAMPLE_ROOT)
            storage.write_upload_file(str(session["id"]), relative.as_posix(), source.read_bytes())
    storage.commit_upload_session(str(session["id"]))
    parser.parse(str(version["id"]))
    return str(version["id"]), parser


def main() -> None:
    """启动监听可配置端口的临时服务。"""

    port = int(os.environ.get("ZONE_PLANNING_E2E_PORT", "8878"))
    with tempfile.TemporaryDirectory(prefix="zone-planning-e2e-server-") as directory:
        runtime = Path(directory)
        storage = DatasetStorage(runtime / "datasets", runtime / "staging", runtime / "trash")
        seed_sample(storage)
        application = ZonePlanningApplication(storage)
        server, _ = create_server("127.0.0.1", port, application)
        print(f"E2E 隔离服务：http://127.0.0.1:{port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
