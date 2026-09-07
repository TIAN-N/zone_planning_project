#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""基于 Python 标准库的本地 HTTP 与 API 服务。"""

from __future__ import annotations

import gzip
import json
import mimetypes
import re
import socket
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from backend.config import DEFAULT_HOST, DEFAULT_PORT, FRONTEND_ROOT, MAX_FILE_SIZE, MAX_JSON_BODY
from backend.parser import VersionParser
from backend.storage import DatasetStorage, StorageError


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    """禁止同一地址端口被多个本地服务进程重复绑定。"""

    allow_reuse_address = False

    def server_bind(self) -> None:
        """在 Windows 上启用独占地址绑定后再监听端口。"""

        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class ZonePlanningApplication:
    """组合数据存储、解析器与请求处理器。"""

    def __init__(self, storage: Optional[DatasetStorage] = None) -> None:
        """初始化应用级服务实例。

        Args:
            storage: 可选的存储实例，测试时用于隔离数据目录。
        """

        self.storage = storage or DatasetStorage()
        self.parser = VersionParser(self.storage)

    def synchronize_versions(self) -> Dict[str, Any]:
        """同步磁盘数据集目录、版本索引和解析状态。

        Returns:
            本次新增、更新、删除和重新解析的数据版本清单。
        """

        changes = self.storage.synchronize_with_disk()
        reparsed = []
        for version_id in dict.fromkeys(changes["added"] + changes["changed"]):
            self.parser.parse(version_id)
            reparsed.append(version_id)
        return {**changes, "updated": changes["changed"], "reparsed": reparsed}

    def handler_class(self) -> type["ZonePlanningRequestHandler"]:
        """返回绑定当前应用实例的请求处理器类型。"""

        application = self

        class BoundHandler(ZonePlanningRequestHandler):
            app = application

        return BoundHandler


class ZonePlanningRequestHandler(BaseHTTPRequestHandler):
    """处理前端静态资源和 JSON/文件 API。"""

    app: ZonePlanningApplication
    server_version = "ZonePlanningVisual/1.0"

    def do_GET(self) -> None:
        """处理查询与静态文件请求。"""

        self._dispatch("GET")

    def do_POST(self) -> None:
        """处理创建、提交和解析请求。"""

        self._dispatch("POST")

    def do_PUT(self) -> None:
        """处理上传文件请求。"""

        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        """处理删除数据版本请求。"""

        self._dispatch("DELETE")

    def do_HEAD(self) -> None:
        """处理浏览器静态资源探测。"""

        self._dispatch("HEAD")

    def log_message(self, format_text: str, *args: Any) -> None:
        """使用紧凑格式输出本地访问日志。"""

        print(f"[{self.log_date_time_string()}] {self.client_address[0]} {format_text % args}")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path.startswith("/api/"):
                self._handle_api(method, parsed.path, parse_qs(parsed.query))
            else:
                self._serve_static(parsed.path, head_only=method == "HEAD")
        except StorageError as error:
            self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            self._send_json({"error": f"请求内容格式错误：{error}"}, HTTPStatus.BAD_REQUEST)
        except FileNotFoundError as error:
            self._send_json({"error": str(error)}, HTTPStatus.NOT_FOUND)
        except Exception as error:  # pylint: disable=broad-exception-caught
            traceback.print_exc()
            self._send_json({"error": f"服务内部错误：{error}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _handle_api(self, method: str, path: str, query: Dict[str, list[str]]) -> None:
        if method == "GET" and path == "/api/health":
            self._send_json({"status": "ok", "service": "zone-planning-visual"})
            return
        if method == "GET" and path == "/api/versions":
            synchronization = self.app.synchronize_versions()
            versions = []
            for item in self.app.storage.list_versions():
                enriched = dict(item)
                enriched["tree"] = self.app.storage.get_tree(str(item["id"]))
                versions.append(enriched)
            self._send_json({"versions": versions, "synchronization": synchronization})
            return
        if method == "POST" and path == "/api/versions":
            payload = self._read_json_body()
            version = self.app.storage.create_version(str(payload.get("name", "")), str(payload.get("note", "")))
            self._send_json(version, HTTPStatus.CREATED)
            return

        version_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)", path)
        if version_match:
            version_id = version_match.group(1)
            if method == "GET":
                version = dict(self.app.storage.get_version(version_id))
                version["tree"] = self.app.storage.get_tree(version_id)
                self._send_json(version)
                return
            if method == "DELETE":
                deleted = self.app.storage.delete_version(version_id)
                self._send_json({"deleted": deleted})
                return

        tree_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)/tree", path)
        if method == "GET" and tree_match:
            self._send_json(self.app.storage.get_tree(tree_match.group(1)))
            return

        report_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)/report", path)
        if method == "GET" and report_match:
            version = self.app.storage.get_version(report_match.group(1))
            self._send_json(version.get("parseReport", {"status": version.get("status", "unknown")}))
            return

        parse_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)/parse", path)
        if method == "POST" and parse_match:
            report = self.app.parser.parse(parse_match.group(1))
            self._send_json(report, HTTPStatus.OK if report.get("status") == "ready" else HTTPStatus.UNPROCESSABLE_ENTITY)
            return

        session_create_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)/upload-sessions", path)
        if method == "POST" and session_create_match:
            payload = self._read_json_body()
            session = self.app.storage.create_upload_session(session_create_match.group(1), str(payload.get("mode", "")), payload.get("target"))
            self._send_json(session, HTTPStatus.CREATED)
            return

        session_file_match = re.fullmatch(r"/api/upload-sessions/([a-f0-9]{32})/files", path)
        if method == "PUT" and session_file_match:
            relative_path = query.get("path", [""])[0]
            content = self._read_binary_body(MAX_FILE_SIZE)
            result = self.app.storage.write_upload_file(session_file_match.group(1), relative_path, content)
            self._send_json(result, HTTPStatus.CREATED)
            return

        session_commit_match = re.fullmatch(r"/api/upload-sessions/([a-f0-9]{32})/commit", path)
        if method == "POST" and session_commit_match:
            session_id = session_commit_match.group(1)
            session = self.app.storage.get_upload_session(session_id)
            if session.get("mode") == "full-replace":
                candidate = self.app.storage.full_replacement_candidate(session_id)
                validation = self.app.parser.validate_files_root(candidate)
                if validation.get("status") != "ready":
                    self.app.storage.discard_upload_session(session_id)
                    issues = validation.get("errors") or validation.get("warnings") or []
                    detail = str(issues[0].get("message", "未发现可用方案")) if issues else "未发现可用方案"
                    self._send_json({"error": f"完整数据集校验失败：{detail}", "report": validation}, HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
            commit = self.app.storage.commit_upload_session(session_id)
            report = self.app.parser.parse(str(commit["versionId"]))
            status = HTTPStatus.OK if report.get("status") == "ready" else HTTPStatus.UNPROCESSABLE_ENTITY
            self._send_json({"commit": commit, "report": report, "version": self.app.storage.get_version(str(commit["versionId"]))}, status)
            return

        map_match = re.fullmatch(r"/api/versions/([a-z0-9-]+)/snapshots/(output\d*)/solutions/(solution\d+)/map", path)
        if method == "GET" and map_match:
            cache_path = self.app.parser.cache_path(map_match.group(1), map_match.group(2), map_match.group(3))
            self._send_gzip_json(cache_path)
            return
        self._send_json({"error": "API 路由不存在"}, HTTPStatus.NOT_FOUND)

    def _read_json_body(self) -> Dict[str, Any]:
        content = self._read_binary_body(MAX_JSON_BODY)
        if not content:
            return {}
        payload = json.loads(content.decode("utf-8"))
        if not isinstance(payload, dict):
            raise StorageError("JSON 请求体必须为对象")
        return payload

    def _read_binary_body(self, limit: int) -> bytes:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError as error:
            raise StorageError("Content-Length 不合法") from error
        if length < 0 or length > limit:
            raise StorageError("请求体超过允许大小")
        return self.rfile.read(length)

    def _send_json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        accepts_gzip = "gzip" in self.headers.get("Accept-Encoding", "") and len(content) > 4096
        if accepts_gzip:
            content = gzip.compress(content, compresslevel=4)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        if accepts_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _send_gzip_json(self, path: Path) -> None:
        content = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _serve_static(self, request_path: str, head_only: bool = False) -> None:
        decoded_path = unquote(request_path).lstrip("/") or "index.html"
        candidate = (FRONTEND_ROOT / decoded_path).resolve()
        root = FRONTEND_ROOT.resolve()
        if root not in candidate.parents and candidate != root:
            self._send_json({"error": "静态资源路径不安全"}, HTTPStatus.BAD_REQUEST)
            return
        if not candidate.is_file():
            candidate = FRONTEND_ROOT / "index.html"
        content = candidate.read_bytes()
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if candidate.suffix in {".html", ".css", ".js", ".json", ".geojson"}:
            content_type = f"{content_type}; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if not head_only:
            self.wfile.write(content)


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    application: Optional[ZonePlanningApplication] = None,
) -> Tuple[ThreadingHTTPServer, ZonePlanningApplication]:
    """创建可供命令行或测试启动的本地服务器。

    Args:
        host: 监听地址。
        port: 监听端口，传入 0 时由系统分配空闲端口。
        application: 可选应用实例，便于测试注入隔离存储。

    Returns:
        HTTP 服务与应用实例。
    """

    server = ExclusiveThreadingHTTPServer((host, port), BaseHTTPRequestHandler)
    try:
        application = application or ZonePlanningApplication()
        server.RequestHandlerClass = application.handler_class()
    except Exception:
        server.server_close()
        raise
    server.daemon_threads = True
    return server, application
