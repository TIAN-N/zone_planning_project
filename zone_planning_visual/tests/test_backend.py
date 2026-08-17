#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""后端存储、解析与 HTTP API 自动化测试。"""

import gzip
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.parser import VersionParser
from backend.server import ZonePlanningApplication, create_server
from backend.storage import DatasetStorage, StorageError, safe_relative_path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_ROOT = PROJECT_ROOT / "sample_data" / "guangzhou_demo"


def import_sample(storage: DatasetStorage, parser: VersionParser, name: str = "自动化测试版本") -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """通过上传会话导入广州样例。

    Args:
        storage: 隔离存储实例。
        parser: 解析器实例。
        name: 版本名称。

    Returns:
        版本元数据和解析报告。
    """

    version = storage.create_version(name, "自动化测试")
    session = storage.create_upload_session(str(version["id"]), "new-version")
    for source in SAMPLE_ROOT.rglob("*"):
        if source.is_file():
            relative = Path(SAMPLE_ROOT.name) / source.relative_to(SAMPLE_ROOT)
            storage.write_upload_file(str(session["id"]), relative.as_posix(), source.read_bytes())
    storage.commit_upload_session(str(session["id"]))
    return version, parser.parse(str(version["id"]))


class IsolatedStorageTestCase(unittest.TestCase):
    """为每个用例建立独立运行时目录。"""

    def setUp(self) -> None:
        """初始化临时存储。"""

        self.temporary = tempfile.TemporaryDirectory()
        runtime = Path(self.temporary.name)
        self.storage = DatasetStorage(runtime / "datasets", runtime / "staging", runtime / "trash")
        self.parser = VersionParser(self.storage)

    def tearDown(self) -> None:
        """清理临时存储。"""

        self.temporary.cleanup()


class StorageAndParserTests(IsolatedStorageTestCase):
    """验证版本生命周期与核心数据关系。"""

    def test_safe_path_rejects_parent_escape(self) -> None:
        """上传路径不得逃逸暂存目录。"""

        with self.assertRaises(StorageError):
            safe_relative_path("../outside.csv")

    def test_parse_sample_and_all_solutions(self) -> None:
        """完整样例应解析出两个输出快照和六个方案。"""

        version, report = import_sample(self.storage, self.parser)
        self.assertEqual("ready", report["status"])
        self.assertEqual(11, report["stats"]["polygons"])
        self.assertEqual(1899, report["stats"]["businesses"])
        self.assertEqual(2, report["stats"]["snapshots"])
        self.assertEqual(6, report["stats"]["solutions"])
        cache = self.parser.cache_path(str(version["id"]), "output", "solution1")
        with gzip.open(cache, "rt", encoding="utf-8") as stream:
            payload = json.load(stream)
        self.assertEqual(1899, len(payload["businesses"]))
        self.assertEqual(payload["metrics"]["converged"], len(payload["links"]))
        self.assertEqual(43946288.0, payload["metrics"]["siteSelectCost"])

    def test_add_output_update_input_and_recoverable_delete(self) -> None:
        """输出追加、输入更新和可恢复删除应保持目录语义。"""

        version, _ = import_sample(self.storage, self.parser)
        version_id = str(version["id"])
        session = self.storage.create_upload_session(version_id, "add-output", "output3")
        source_output = SAMPLE_ROOT / "output2"
        for source in source_output.rglob("*"):
            if source.is_file():
                self.storage.write_upload_file(str(session["id"]), source.relative_to(source_output).as_posix(), source.read_bytes())
        self.storage.commit_upload_session(str(session["id"]))
        report = self.parser.parse(version_id)
        self.assertEqual(3, report["stats"]["snapshots"])

        input_session = self.storage.create_upload_session(version_id, "update-input")
        source_input = SAMPLE_ROOT / "input"
        for source in source_input.rglob("*"):
            if source.is_file():
                self.storage.write_upload_file(str(input_session["id"]), source.relative_to(source_input).as_posix(), source.read_bytes())
        commit = self.storage.commit_upload_session(str(input_session["id"]))
        self.assertIsNotNone(commit["backupPath"])
        self.assertTrue(Path(str(commit["backupPath"])).is_dir())
        self.storage.delete_version(version_id)
        self.assertFalse(self.storage.version_path(version_id).exists())
        self.assertTrue(any(self.storage.trash_root.iterdir()))


class ApiTests(IsolatedStorageTestCase):
    """验证浏览器依赖的 HTTP API 契约。"""

    def setUp(self) -> None:
        """启动使用隔离存储的随机端口服务。"""

        super().setUp()
        self.version, _ = import_sample(self.storage, self.parser, "API 测试版本")
        application = ZonePlanningApplication(self.storage)
        self.server, _ = create_server("127.0.0.1", 0, application)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        """停止 HTTP 服务并清理目录。"""

        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        super().tearDown()

    def request_json(self, path: str, method: str = "GET", payload: Dict[str, Any] = None) -> Tuple[int, Dict[str, Any]]:
        """发起 JSON 请求并返回状态码与响应。"""

        content = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = Request(self.base_url + path, data=content, method=method, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_health_catalog_tree_report_and_map(self) -> None:
        """核心只读 API 应返回可供前端消费的数据。"""

        status, health = self.request_json("/api/health")
        self.assertEqual(200, status)
        self.assertEqual("ok", health["status"])
        status, catalog = self.request_json("/api/versions")
        self.assertEqual(200, status)
        self.assertEqual(1, len(catalog["versions"]))
        version_id = str(self.version["id"])
        status, tree = self.request_json(f"/api/versions/{version_id}/tree")
        self.assertEqual(200, status)
        self.assertTrue(tree["children"])
        status, report = self.request_json(f"/api/versions/{version_id}/report")
        self.assertEqual("ready", report["status"])
        with urlopen(f"{self.base_url}/api/versions/{version_id}/snapshots/output/solutions/solution1/map", timeout=10) as response:
            payload = json.loads(gzip.decompress(response.read()).decode("utf-8"))
        self.assertEqual(1899, payload["metrics"]["businesses"])

    def test_create_validation_and_unknown_route(self) -> None:
        """API 应拒绝重名版本及未知路由。"""

        status, created = self.request_json("/api/versions", "POST", {"name": "新 API 版本"})
        self.assertEqual(201, status)
        self.assertEqual("新 API 版本", created["name"])
        status, _ = self.request_json("/api/versions", "POST", {"name": "新 API 版本"})
        self.assertEqual(400, status)
        status, _ = self.request_json("/api/not-found")
        self.assertEqual(404, status)


if __name__ == "__main__":
    unittest.main(verbosity=2)
