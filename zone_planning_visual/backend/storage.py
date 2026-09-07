#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""数据版本、上传会话与本地文件存储。"""

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterator, List, Optional, Tuple

import msvcrt

from backend.config import DATASETS_ROOT, STAGING_ROOT, TRASH_ROOT


_VERSION_ID_PATTERN = re.compile(r"[^a-z0-9-]+")
_SNAPSHOT_PATTERN = re.compile(r"^output\d*$")
_LOCK = threading.RLock()
_INDEX_LOCK_TIMEOUT_SECONDS = 10.0
_ATOMIC_REPLACE_ATTEMPTS = 8


class StorageError(ValueError):
    """表示本地数据存储请求不合法。"""


def utc_now_text() -> str:
    """返回不带时区歧义的本地时间文本。"""

    return datetime.now().astimezone().isoformat(timespec="seconds")


def atomic_write_json(path: Path, payload: Any) -> None:
    """以临时文件替换方式写入 JSON。

    Args:
        path: 目标文件路径。
        payload: 可 JSON 序列化的数据。
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary_path.open("w", encoding="utf-8", newline="") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(_ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(temporary_path, path)
                return
            except PermissionError:
                if attempt == _ATOMIC_REPLACE_ATTEMPTS - 1:
                    raise
                time.sleep(0.025 * (attempt + 1))
    except PermissionError as error:
        raise StorageError(f"无法更新本地索引文件：{path}。请确认没有旧服务占用该目录。") from error
    finally:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def exclusive_file_lock(path: Path, timeout: float = _INDEX_LOCK_TIMEOUT_SECONDS) -> Iterator[None]:
    """使用 Windows 文件锁串行化跨进程索引事务。

    Args:
        path: 锁文件路径。
        timeout: 获取锁的最长等待秒数。

    Yields:
        成功持锁后的事务执行区间。

    Raises:
        StorageError: 指定时间内无法获得文件锁。
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        acquired = False
        while not acquired:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError as error:
                if time.monotonic() >= deadline:
                    raise StorageError("版本索引正被另一个本地服务占用，请关闭重复服务后重试。") from error
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def safe_relative_path(raw_path: str) -> PurePosixPath:
    """校验并返回安全的上传相对路径。

    Args:
        raw_path: 浏览器提交的 POSIX 风格相对路径。

    Returns:
        规范化后的相对路径。

    Raises:
        StorageError: 路径为空、绝对路径或包含父级跳转。
    """

    normalized = raw_path.replace("\\", "/").strip("/")
    relative = PurePosixPath(normalized)
    if not normalized or relative.is_absolute() or ".." in relative.parts or any(part in ("", ".") for part in relative.parts):
        raise StorageError("上传文件路径不安全")
    return relative


class DatasetStorage:
    """管理数据版本和上传会话的文件生命周期。"""

    def __init__(
        self,
        datasets_root: Path = DATASETS_ROOT,
        staging_root: Path = STAGING_ROOT,
        trash_root: Path = TRASH_ROOT,
    ) -> None:
        """初始化本地目录和版本索引。

        Args:
            datasets_root: 数据版本持久化目录。
            staging_root: 上传会话暂存目录。
            trash_root: 删除版本的可恢复回收目录。
        """

        self.datasets_root = datasets_root
        self.staging_root = staging_root
        self.trash_root = trash_root
        self.index_path = datasets_root / "index.json"
        self.index_lock_path = datasets_root / ".index.lock"
        for directory in (self.datasets_root, self.staging_root, self.trash_root):
            directory.mkdir(parents=True, exist_ok=True)
        with _LOCK, exclusive_file_lock(self.index_lock_path):
            if not self.index_path.exists():
                atomic_write_json(self.index_path, {"versions": []})

    def list_versions(self) -> List[Dict[str, Any]]:
        """返回所有未删除数据版本的元数据。"""

        with _LOCK, exclusive_file_lock(self.index_lock_path):
            return list(self._read_index().get("versions", []))

    def synchronize_with_disk(self) -> Dict[str, List[str]]:
        """以 datasets 目录为事实来源同步版本索引。

        Returns:
            新发现、内容变化和已从磁盘删除的版本 ID 清单。
        """

        with _LOCK, exclusive_file_lock(self.index_lock_path):
            index = self._read_index()
            versions = list(index.get("versions", []))
            indexed_by_id = {str(item.get("id")): item for item in versions}
            disk_directories = {
                path.name: path
                for path in self.datasets_root.iterdir()
                if path.is_dir() and re.fullmatch(r"[a-z0-9-]+", path.name)
            }
            removed = sorted(set(indexed_by_id) - set(disk_directories))
            added: List[str] = []
            changed: List[str] = []
            synchronized: List[Dict[str, Any]] = []

            for version_id, version_root in sorted(disk_directories.items()):
                source_state = self.source_state(version_id)
                version = indexed_by_id.get(version_id)
                if version is None:
                    timestamp = datetime.fromtimestamp(version_root.stat().st_mtime).astimezone().isoformat(timespec="seconds")
                    version = {
                        "id": version_id,
                        "name": version_id,
                        "note": "从 datasets 目录自动发现",
                        "status": "discovered",
                        "createdAt": timestamp,
                        "updatedAt": timestamp,
                        "sizeBytes": source_state["sourceSizeBytes"],
                        "snapshots": [],
                        "warnings": 0,
                        "errors": 0,
                        "stats": {},
                    }
                    added.append(version_id)
                elif version.get("sourceFingerprint") != source_state["sourceFingerprint"]:
                    changed.append(version_id)
                synchronized.append(version)

            if removed or added:
                index["versions"] = synchronized
                atomic_write_json(self.index_path, index)
            return {"added": added, "changed": changed, "removed": removed}

    def source_state(self, version_id: str) -> Dict[str, Any]:
        """计算版本源文件的轻量内容指纹。

        指纹只覆盖 input/outputX 源文件目录，不包含解析缓存和备份。

        Args:
            version_id: 数据版本 ID。

        Returns:
            源文件指纹、文件数量、总大小和最新修改时间。
        """

        files_root = self.version_files_path(version_id)
        digest = hashlib.blake2b(digest_size=16)
        file_count = 0
        size_bytes = 0
        latest_modified_ns = 0
        if files_root.exists():
            for path in sorted((item for item in files_root.rglob("*") if item.is_file()), key=lambda item: item.as_posix()):
                if files_root == self.version_path(version_id) and any(part in {"cache", "backups"} for part in path.relative_to(files_root).parts):
                    continue
                stat = path.stat()
                relative = path.relative_to(files_root).as_posix()
                digest.update(relative.encode("utf-8"))
                digest.update(str(stat.st_size).encode("ascii"))
                digest.update(str(stat.st_mtime_ns).encode("ascii"))
                file_count += 1
                size_bytes += stat.st_size
                latest_modified_ns = max(latest_modified_ns, stat.st_mtime_ns)
        return {
            "sourceFingerprint": digest.hexdigest(),
            "sourceFileCount": file_count,
            "sourceSizeBytes": size_bytes,
            "sourceModifiedNs": latest_modified_ns,
        }

    def get_version(self, version_id: str) -> Dict[str, Any]:
        """按 ID 获取数据版本。

        Args:
            version_id: 数据版本 ID。

        Returns:
            数据版本元数据。
        """

        for version in self.list_versions():
            if version.get("id") == version_id:
                return version
        raise StorageError(f"数据版本不存在：{version_id}")

    def create_version(self, name: str, note: str = "") -> Dict[str, Any]:
        """创建待上传的数据版本。

        Args:
            name: 用户可见版本名称。
            note: 可选备注。

        Returns:
            新建版本元数据。
        """

        clean_name = name.strip()
        if not clean_name:
            raise StorageError("版本名称不能为空")
        with _LOCK, exclusive_file_lock(self.index_lock_path):
            index = self._read_index()
            if any(item.get("name") == clean_name for item in index.get("versions", [])):
                raise StorageError("版本名称已经存在")
            base_id = _VERSION_ID_PATTERN.sub("-", clean_name.lower()).strip("-")[:36] or "dataset"
            version_id = f"{base_id}-{uuid.uuid4().hex[:8]}"
            version = {
                "id": version_id,
                "name": clean_name,
                "note": note.strip(),
                "status": "uploading",
                "createdAt": utc_now_text(),
                "updatedAt": utc_now_text(),
                "sizeBytes": 0,
                "snapshots": [],
                "warnings": 0,
                "errors": 0,
                "stats": {},
            }
            index.setdefault("versions", []).append(version)
            atomic_write_json(self.index_path, index)
            self.version_files_path(version_id).mkdir(parents=True, exist_ok=True)
            return version

    def update_version(self, version_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """更新版本索引中的指定字段。"""

        with _LOCK, exclusive_file_lock(self.index_lock_path):
            index = self._read_index()
            for version in index.get("versions", []):
                if version.get("id") == version_id:
                    version.update(updates)
                    version["updatedAt"] = utc_now_text()
                    atomic_write_json(self.index_path, index)
                    return version
        raise StorageError(f"数据版本不存在：{version_id}")

    def delete_version(self, version_id: str) -> Dict[str, Any]:
        """将数据版本移动到回收目录并移除索引。"""

        with _LOCK, exclusive_file_lock(self.index_lock_path):
            index = self._read_index()
            versions = index.get("versions", [])
            matched = next((item for item in versions if item.get("id") == version_id), None)
            if matched is None:
                raise StorageError(f"数据版本不存在：{version_id}")
            source = self.version_path(version_id)
            if source.exists():
                target = self.trash_root / f"{version_id}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
                shutil.move(str(source), str(target))
            index["versions"] = [item for item in versions if item.get("id") != version_id]
            atomic_write_json(self.index_path, index)
            return matched

    def create_upload_session(self, version_id: str, mode: str, target: Optional[str] = None) -> Dict[str, Any]:
        """创建文件上传临时会话。"""

        self.get_version(version_id)
        allowed_modes = {"new-version", "add-output", "replace-output", "update-input", "full-replace"}
        if mode not in allowed_modes:
            raise StorageError("不支持的上传模式")
        if mode in {"add-output", "replace-output"} and (not target or not _SNAPSHOT_PATTERN.fullmatch(target)):
            raise StorageError("输出快照名称必须为 output 或 outputX")
        session_id = uuid.uuid4().hex
        session_path = self.staging_root / session_id
        (session_path / "files").mkdir(parents=True)
        metadata = {"id": session_id, "versionId": version_id, "mode": mode, "target": target, "createdAt": utc_now_text(), "fileCount": 0, "sizeBytes": 0}
        atomic_write_json(session_path / "session.json", metadata)
        return metadata

    def write_upload_file(self, session_id: str, relative_path: str, content: bytes) -> Dict[str, Any]:
        """写入上传会话中的单个文件。"""

        session, session_path = self._load_session(session_id)
        relative = safe_relative_path(relative_path)
        target = session_path / "files" / Path(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        session["fileCount"] = int(session.get("fileCount", 0)) + 1
        session["sizeBytes"] = int(session.get("sizeBytes", 0)) + len(content)
        atomic_write_json(session_path / "session.json", session)
        return {"path": relative.as_posix(), "sizeBytes": len(content)}

    def full_replacement_candidate(self, session_id: str) -> Path:
        """返回完整替换会话中规范化后的待校验数据集根目录。

        Args:
            session_id: 完整替换上传会话 ID。

        Returns:
            包含 input/outputX 的暂存目录。
        """

        session, session_path = self._load_session(session_id)
        if session.get("mode") != "full-replace":
            raise StorageError("当前上传会话不是完整数据集替换")
        uploaded_root = session_path / "files"
        if not any(uploaded_root.rglob("*")):
            raise StorageError("上传会话中没有文件")
        return self._strip_single_project_root(uploaded_root)

    def get_upload_session(self, session_id: str) -> Dict[str, Any]:
        """返回上传会话元数据副本。"""

        session, _ = self._load_session(session_id)
        return dict(session)

    def discard_upload_session(self, session_id: str) -> None:
        """删除失败或取消的上传暂存会话。"""

        _, session_path = self._load_session(session_id)
        shutil.rmtree(session_path, ignore_errors=True)

    def commit_upload_session(self, session_id: str) -> Dict[str, Any]:
        """将完整上传会话原子提交到目标版本目录。

        Returns:
            包含版本 ID、模式和备份路径的提交信息。
        """

        session, session_path = self._load_session(session_id)
        uploaded_root = session_path / "files"
        if not any(uploaded_root.rglob("*")):
            raise StorageError("上传会话中没有文件")
        version_id = str(session["versionId"])
        mode = str(session["mode"])
        version_files = self.version_files_path(version_id)
        backup_path: Optional[Path] = None
        with _LOCK:
            if mode == "full-replace":
                normalized_source = self._strip_single_project_root(uploaded_root)
                version_root = self.version_path(version_id)
                if version_files == version_root:
                    for old_path in list(version_root.iterdir()):
                        if old_path.is_dir():
                            shutil.rmtree(old_path)
                        else:
                            old_path.unlink()
                    for source in list(normalized_source.iterdir()):
                        shutil.move(str(source), str(version_root / source.name))
                else:
                    for child_name in ("files", "cache", "backups"):
                        old_path = version_root / child_name
                        if old_path.is_dir():
                            shutil.rmtree(old_path)
                        elif old_path.exists():
                            old_path.unlink()
                    shutil.move(str(normalized_source), str(version_files))
            elif mode == "new-version":
                normalized_source = self._strip_single_project_root(uploaded_root)
                if version_files.exists() and any(version_files.iterdir()):
                    raise StorageError("新版本目录已经包含文件")
                if version_files.exists():
                    version_files.rmdir()
                shutil.move(str(normalized_source), str(version_files))
            elif mode in {"add-output", "replace-output"}:
                target_name = str(session["target"])
                source = self._locate_named_or_content_root(uploaded_root, target_name)
                target = version_files / target_name
                if mode == "add-output" and target.exists():
                    raise StorageError("输出快照已经存在")
                if mode == "replace-output" and not target.exists():
                    raise StorageError("待替换的输出快照不存在")
                if target.exists():
                    backup_path = self._backup_target(version_id, target)
                shutil.move(str(source), str(target))
            else:
                source = self._locate_named_or_content_root(uploaded_root, "input")
                target = version_files / "input"
                if target.exists():
                    backup_path = self._backup_target(version_id, target)
                shutil.move(str(source), str(target))
            shutil.rmtree(session_path, ignore_errors=True)
        return {"versionId": version_id, "mode": mode, "target": session.get("target"), "backupPath": str(backup_path) if backup_path else None}

    def get_tree(self, version_id: str) -> Dict[str, Any]:
        """返回版本文件目录树和文件大小。"""

        root = self.version_files_path(version_id)
        if not root.exists():
            return {"name": version_id, "type": "directory", "children": []}

        def build(path: Path) -> Dict[str, Any]:
            if path.is_file():
                return {"name": path.name, "type": "file", "sizeBytes": path.stat().st_size}
            children = [build(child) for child in sorted(path.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))]
            return {"name": path.name, "type": "directory", "children": children}

        tree = build(root)
        tree["name"] = version_id
        return tree

    def version_path(self, version_id: str) -> Path:
        """返回版本根目录。"""

        safe_id = self._validated_version_id(version_id)
        return self.datasets_root / safe_id

    def version_files_path(self, version_id: str) -> Path:
        """返回版本原始文件目录。"""

        version_root = self.version_path(version_id)
        canonical = version_root / "files"
        if canonical.exists() or not (version_root / "input").is_dir():
            return canonical
        return version_root

    def version_cache_path(self, version_id: str) -> Path:
        """返回版本解析缓存目录。"""

        return self.version_path(version_id) / "cache"

    def _read_index(self) -> Dict[str, Any]:
        try:
            return json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise StorageError(f"版本索引不可用：{error}") from error

    def _validated_version_id(self, version_id: str) -> str:
        if not re.fullmatch(r"[a-z0-9-]+", version_id):
            raise StorageError("数据版本 ID 不合法")
        return version_id

    def _load_session(self, session_id: str) -> Tuple[Dict[str, Any], Path]:
        if not re.fullmatch(r"[a-f0-9]{32}", session_id):
            raise StorageError("上传会话 ID 不合法")
        session_path = self.staging_root / session_id
        metadata_path = session_path / "session.json"
        if not metadata_path.exists():
            raise StorageError("上传会话不存在或已经提交")
        return json.loads(metadata_path.read_text(encoding="utf-8")), session_path

    @staticmethod
    def _strip_single_project_root(root: Path) -> Path:
        children = list(root.iterdir())
        if len(children) == 1 and children[0].is_dir() and not (root / "input").exists():
            return children[0]
        return root

    @staticmethod
    def _locate_named_or_content_root(root: Path, target_name: str) -> Path:
        direct = root / target_name
        if direct.is_dir():
            return direct
        children = list(root.iterdir())
        if len(children) == 1 and children[0].is_dir() and children[0].name == target_name:
            return children[0]
        return root

    def _backup_target(self, version_id: str, target: Path) -> Path:
        backup_root = self.version_path(version_id) / "backups"
        backup_root.mkdir(parents=True, exist_ok=True)
        backup = backup_root / f"{target.name}-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        shutil.move(str(target), str(backup))
        return backup
