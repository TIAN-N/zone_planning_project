#!/usr/bin/env python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""后端存储、解析与 HTTP API 自动化测试。"""

import csv
import gzip
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.config import MAX_CSV_FIELD_CHARS
from backend.parser import ParseError, VersionParser, read_csv_rows
from backend.server import ZonePlanningApplication, create_server
from backend.storage import DatasetStorage, StorageError, atomic_write_json, exclusive_file_lock, safe_relative_path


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


class CsvReaderTests(unittest.TestCase):
    """验证未知来源 CSV 的超长字段与标准格式兼容性。"""

    def setUp(self) -> None:
        """创建隔离 CSV 临时目录。"""

        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        """清理隔离 CSV 临时目录。"""

        self.temporary.cleanup()

    def _write_csv(self, name: str, value: str) -> Path:
        path = self.root / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["id", "boundary"])
            writer.writerow(["polygon-1", value])
        return path

    def test_default_limit_accepts_128_kib_and_one_mib_fields(self) -> None:
        """默认 64 MiB 上限应接受超过旧限制及 1 MiB 的合法字段。"""

        self.assertEqual(64 * 1024 * 1024, MAX_CSV_FIELD_CHARS)
        for size in (131073, 1024 * 1024):
            path = self._write_csv(f"long-{size}.csv", "X" * size)
            rows = read_csv_rows(path)
            self.assertEqual(size, len(rows[0]["boundary"]))

    def test_csv_reader_preserves_embedded_newlines(self) -> None:
        """标准流读取应正确保留带引号字段中的换行。"""

        path = self._write_csv("multiline.csv", "第一行\n第二行")
        rows = read_csv_rows(path)
        self.assertEqual("第一行\n第二行", rows[0]["boundary"])

    def test_csv_reader_reports_file_line_and_config_for_oversized_field(self) -> None:
        """超过配置上限时应返回可定位、可调整的中文错误。"""

        path = self._write_csv("oversized.csv", "X" * 2048)
        with patch("backend.parser.MAX_CSV_FIELD_CHARS", 1024):
            with self.assertRaises(ParseError) as context:
                read_csv_rows(path)
        message = str(context.exception)
        self.assertIn("oversized.csv", message)
        self.assertIn("第 2 行", message)
        self.assertIn("ZONE_PLANNING_MAX_CSV_FIELD_CHARS", message)

    def test_oversized_core_csv_becomes_parse_report_instead_of_internal_error(self) -> None:
        """核心CSV超限应形成阻断解析报告，不得向服务层泄漏csv.Error。"""

        project = self.root / "project"
        input_root = project / "input"
        solution_root = project / "output" / "solution1"
        input_root.mkdir(parents=True)
        solution_root.mkdir(parents=True)
        with (input_root / "polygon.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["id", "cluster_name", "boundary"])
            writer.writerow(["polygon-1", "cluster-1", "X" * 2048])
        (input_root / "site_data.csv").write_text("CUSTOMER_SITE_ID,LONGITUDE,LATITUDE\nsite-1,113,23\n", encoding="utf-8")
        (input_root / "computer_lab_data.csv").write_text("CUSTOMER_SITE_ID,ROOM_NAME,LONGITUDE,LATITUDE\nroom-1,room,113,23\n", encoding="utf-8")
        (solution_root / "result.csv").write_text("SOURCE_SITE_ID,SINK_SITE_ID,ROOM_NAME\nsite-1,room-1,room\n", encoding="utf-8")
        with patch("backend.parser.MAX_CSV_FIELD_CHARS", 1024):
            report = VersionParser(None).validate_files_root(project)
        self.assertEqual("failed", report["status"])
        self.assertEqual("CORE_PARSE_FAILED", report["errors"][0]["code"])
        self.assertIn("polygon.csv", report["errors"][0]["message"])


class ConcurrentStorageSafetyTests(unittest.TestCase):
    """验证本地索引的原子写入与跨进程互斥。"""

    def setUp(self) -> None:
        """创建隔离临时目录。"""

        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        """清理隔离临时目录。"""

        self.temporary.cleanup()

    def test_atomic_write_ignores_stale_fixed_temporary_file(self) -> None:
        """历史固定 tmp 文件不得阻断新的唯一临时文件写入。"""

        target = self.root / "index.json"
        stale = self.root / "index.json.tmp"
        stale.write_text("stale", encoding="utf-8")
        atomic_write_json(target, {"versions": [{"id": "dataset-1"}]})
        self.assertEqual({"versions": [{"id": "dataset-1"}]}, json.loads(target.read_text(encoding="utf-8")))
        self.assertEqual("stale", stale.read_text(encoding="utf-8"))
        self.assertEqual([], list(self.root.glob(".index.json.*.tmp")))

    def test_cross_process_file_lock_times_out_with_clear_error(self) -> None:
        """另一进程持有索引锁时应超时并返回可理解的冲突信息。"""

        lock_path = self.root / ".index.lock"
        child_code = (
            "import sys,time\n"
            "from pathlib import Path\n"
            "from backend.storage import exclusive_file_lock\n"
            "with exclusive_file_lock(Path(sys.argv[1])):\n"
            " print('locked', flush=True)\n"
            " time.sleep(3)\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", child_code, str(lock_path)],
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertIsNotNone(process.stdout)
            self.assertEqual("locked", process.stdout.readline().strip())
            with self.assertRaisesRegex(StorageError, "另一个本地服务占用"):
                with exclusive_file_lock(lock_path, timeout=0.1):
                    pass
        finally:
            process.terminate()
            process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()


class StorageAndParserTests(IsolatedStorageTestCase):
    """验证版本生命周期与核心数据关系。"""

    def test_safe_path_rejects_parent_escape(self) -> None:
        """上传路径不得逃逸暂存目录。"""

        with self.assertRaises(StorageError):
            safe_relative_path("../outside.csv")

    def test_disk_synchronization_detects_added_changed_and_removed_versions(self) -> None:
        """磁盘目录的新增、内容变化和删除应同步到版本索引。"""

        version, _ = import_sample(self.storage, self.parser)
        version_id = str(version["id"])
        self.assertEqual({"added": [], "changed": [], "removed": []}, self.storage.synchronize_with_disk())

        source_file = self.storage.version_files_path(version_id) / "input" / "polygon.csv"
        source_file.write_bytes(source_file.read_bytes())
        changes = self.storage.synchronize_with_disk()
        self.assertEqual([version_id], changes["changed"])
        self.parser.parse(version_id)
        self.assertEqual([], self.storage.synchronize_with_disk()["changed"])

        discovered_id = "manual-dataset"
        discovered_files = self.storage.datasets_root / discovered_id / "files"
        shutil.copytree(SAMPLE_ROOT, discovered_files)
        changes = self.storage.synchronize_with_disk()
        self.assertEqual([discovered_id], changes["added"])
        self.assertEqual("discovered", self.storage.get_version(discovered_id)["status"])
        self.assertEqual("ready", self.parser.parse(discovered_id)["status"])

        shutil.rmtree(self.storage.version_path(version_id))
        changes = self.storage.synchronize_with_disk()
        self.assertEqual([version_id], changes["removed"])
        self.assertNotIn(version_id, [item["id"] for item in self.storage.list_versions()])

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
        self.assertTrue(all(room["name"] for room in payload["existingRooms"]))
        self.assertTrue(all(room["name"] for room in payload["newRooms"]))
        self.assertTrue(any("汇聚机房" in room["name"] for room in payload["existingRooms"]))
        self.assertTrue(any("新增综合机房" in room["name"] for room in payload["newRooms"]))
        for room in (payload["existingRooms"][0], payload["newRooms"][0]):
            self.assertEqual({"TOB", "TOH", "TOC"}, set(room["loadMetrics"]))
            for metrics in room["loadMetrics"].values():
                self.assertIsNotNone(metrics["capacity"])
                self.assertIsNotNone(metrics["currentLoad"])
                self.assertIsNotNone(metrics["currentRate"])
                self.assertAlmostEqual(metrics["currentLoad"] / metrics["capacity"], metrics["currentRate"], places=4)
        solution_groups = {polygon["solutionGroup"] for polygon in payload["districts"]}
        self.assertEqual({"0", "1", "2", "3"}, solution_groups)
        self.assertTrue(all(polygon["clusterName"] for polygon in payload["districts"]))
        groups_by_name = {polygon["name"]: polygon["solutionGroup"] for polygon in payload["districts"]}
        self.assertEqual(groups_by_name["荔湾区"], groups_by_name["越秀区"])
        self.assertEqual(groups_by_name["越秀区"], groups_by_name["海珠区"])
        self.assertEqual(groups_by_name["黄埔区"], groups_by_name["增城区"])
        self.assertEqual(groups_by_name["花都区"], groups_by_name["从化区"])
        self.storage.update_version(str(version["id"]), {"cacheSchemaVersion": 1})
        rebuilt_cache = self.parser.cache_path(str(version["id"]), "output", "solution1")
        self.assertTrue(rebuilt_cache.is_file())
        self.assertEqual(3, self.storage.get_version(str(version["id"]))["cacheSchemaVersion"])

    def test_guangzhou_bearing_reports_match_documented_schema(self) -> None:
        """广州六份机房承载表应严格符合输入输出文档字段约定。"""

        expected_fields = [
            "机房ID", "综区ID",
            "TOB当前承载量", "TOB潜在承载量", "TOB容量", "TOB当前承载率", "TOB潜在承载率",
            "TOH当前承载量", "TOH潜在承载量", "TOH容量", "TOH当前承载率", "TOH潜在承载率",
            "TOC当前承载量", "TOC潜在承载量", "TOC容量", "TOC当前承载率", "TOC潜在承载率",
            "机房当前承载率得分", "机房潜在承载率得分", "潜在收入",
        ]
        report_paths = sorted(SAMPLE_ROOT.glob("output*/solution*/equipment_room_bearing_rate.csv"))
        existing_room_ids = {row["CUSTOMER_SITE_ID"] for row in read_csv_rows(SAMPLE_ROOT / "input" / "computer_lab_data.csv")}
        self.assertEqual(6, len(report_paths))
        for report_path in report_paths:
            with self.subTest(report=str(report_path.relative_to(SAMPLE_ROOT))):
                with report_path.open("r", encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    self.assertEqual(expected_fields, reader.fieldnames)
                    rows = list(reader)
                self.assertGreater(len(rows), 0)
                new_rooms = json.loads((report_path.parent / "new_co_location.json").read_text(encoding="utf-8"))
                expected_room_ids = existing_room_ids | {str(room["customerSiteId"]) for room in new_rooms}
                self.assertEqual(expected_room_ids, {row["机房ID"] for row in rows})
                for row in rows:
                    current_rates: List[float] = []
                    potential_rates: List[float] = []
                    for dimension in ("TOB", "TOH", "TOC"):
                        capacity = float(row[f"{dimension}容量"])
                        current_rate = float(row[f"{dimension}当前承载率"])
                        potential_rate = float(row[f"{dimension}潜在承载率"])
                        self.assertAlmostEqual(float(row[f"{dimension}当前承载量"]) / capacity, current_rate, delta=0.00006)
                        self.assertAlmostEqual(float(row[f"{dimension}潜在承载量"]) / capacity, potential_rate, delta=0.00006)
                        current_rates.append(current_rate)
                        potential_rates.append(potential_rate)
                    self.assertAlmostEqual(sum(current_rates) / 3, float(row["机房当前承载率得分"]), delta=0.0001)
                    self.assertAlmostEqual(sum(potential_rates) / 3, float(row["机房潜在承载率得分"]), delta=0.0001)

    def test_room_load_metrics_derive_rate_and_warn_unknown_room(self) -> None:
        """承载率缺失时应安全补算，并告警无法关联的机房。"""

        solution_root = Path(self.temporary.name) / "solution1"
        solution_root.mkdir()
        report_path = solution_root / "equipment_room_bearing_rate.csv"
        report_path.write_text(
            "机房ID,TOB容量,TOB当前承载量,TOH容量,TOH当前承载量,TOC容量,TOC当前承载量\n"
            "room-1,100,40,200,50,0,0\n"
            "unknown-room,100,20,200,40,50,10\n",
            encoding="utf-8",
        )
        room = {"id": "room-1", "loads": {}, "loadMetrics": {}}
        warnings: list[Dict[str, Any]] = []
        self.parser._apply_room_loads(solution_root, [room], {"room-1": room}, warnings)
        self.assertEqual(0.4, room["loadMetrics"]["TOB"]["currentRate"])
        self.assertEqual(0.25, room["loadMetrics"]["TOH"]["currentRate"])
        self.assertIsNone(room["loadMetrics"]["TOC"]["currentRate"])
        self.assertEqual("UNKNOWN_BEARING_ROOM", warnings[0]["code"])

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

    def test_full_replace_removes_old_dataset_without_backup(self) -> None:
        """完整替换应删除旧输入、旧快照和历史备份，只保留新数据集。"""

        version, _ = import_sample(self.storage, self.parser)
        version_id = str(version["id"])
        backup_root = self.storage.version_path(version_id) / "backups"
        backup_root.mkdir(parents=True)
        (backup_root / "old-data.txt").write_text("旧数据", encoding="utf-8")
        session = self.storage.create_upload_session(version_id, "full-replace")
        for source in SAMPLE_ROOT.rglob("*"):
            relative = source.relative_to(SAMPLE_ROOT)
            if source.is_file() and relative.parts[0] != "output2":
                self.storage.write_upload_file(str(session["id"]), (Path(SAMPLE_ROOT.name) / relative).as_posix(), source.read_bytes())
        candidate = self.storage.full_replacement_candidate(str(session["id"]))
        self.assertEqual("ready", self.parser.validate_files_root(candidate)["status"])
        commit = self.storage.commit_upload_session(str(session["id"]))
        self.assertIsNone(commit["backupPath"])
        self.assertFalse(backup_root.exists())
        self.assertFalse((self.storage.version_files_path(version_id) / "output2").exists())
        report = self.parser.parse(version_id)
        self.assertEqual(1, report["stats"]["snapshots"])

    def test_full_replace_rejects_incomplete_result_before_switch(self) -> None:
        """待上传 result 未覆盖业务点全集时应校验失败且旧数据保持不变。"""

        version, _ = import_sample(self.storage, self.parser)
        version_id = str(version["id"])
        original_result = self.storage.version_files_path(version_id) / "output" / "solution1" / "result.csv"
        original_bytes = original_result.read_bytes()
        session = self.storage.create_upload_session(version_id, "full-replace")
        for source in SAMPLE_ROOT.rglob("*"):
            if not source.is_file():
                continue
            relative = source.relative_to(SAMPLE_ROOT)
            content = source.read_bytes()
            if relative.as_posix() == "output/solution1/result.csv":
                lines = content.splitlines(keepends=True)
                content = b"".join(lines[:100])
            self.storage.write_upload_file(str(session["id"]), (Path(SAMPLE_ROOT.name) / relative).as_posix(), content)
        candidate = self.storage.full_replacement_candidate(str(session["id"]))
        validation = self.parser.validate_files_root(candidate)
        self.assertEqual("failed", validation["status"])
        self.assertTrue(any(issue["code"] == "RESULT_COVERAGE_MISMATCH" for issue in validation["errors"]))
        self.storage.discard_upload_session(str(session["id"]))
        self.assertEqual(original_bytes, original_result.read_bytes())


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

    def test_duplicate_listener_is_rejected(self) -> None:
        """同一地址端口不得启动第二个正式服务实例。"""

        with self.assertRaises(OSError):
            duplicate, _ = create_server("127.0.0.1", self.server.server_address[1], ZonePlanningApplication(self.storage))
            duplicate.server_close()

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

    def test_catalog_refresh_removes_version_deleted_from_disk(self) -> None:
        """查询版本清单时应移除磁盘上已经删除的数据版本。"""

        version_id = str(self.version["id"])
        shutil.rmtree(self.storage.version_path(version_id))
        status, catalog = self.request_json("/api/versions")
        self.assertEqual(200, status)
        self.assertEqual([], catalog["versions"])
        self.assertEqual([version_id], catalog["synchronization"]["removed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
