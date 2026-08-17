#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""后端路径与服务配置。"""

from pathlib import Path
from typing import Final


PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
FRONTEND_ROOT: Final[Path] = PROJECT_ROOT / "frontend"
RUNTIME_ROOT: Final[Path] = PROJECT_ROOT / "runtime"
DATASETS_ROOT: Final[Path] = RUNTIME_ROOT / "datasets"
STAGING_ROOT: Final[Path] = RUNTIME_ROOT / "staging"
TRASH_ROOT: Final[Path] = RUNTIME_ROOT / "trash"
INDEX_PATH: Final[Path] = DATASETS_ROOT / "index.json"
DEFAULT_HOST: Final[str] = "127.0.0.1"
DEFAULT_PORT: Final[int] = 8765
MAX_FILE_SIZE: Final[int] = 512 * 1024 * 1024
MAX_JSON_BODY: Final[int] = 2 * 1024 * 1024


def ensure_runtime_directories() -> None:
    """创建服务运行所需的本地目录。"""

    for directory in (DATASETS_ROOT, STAGING_ROOT, TRASH_ROOT):
        directory.mkdir(parents=True, exist_ok=True)

