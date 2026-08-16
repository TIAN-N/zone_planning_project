#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""统一求解结果模型。"""

from dataclasses import dataclass, field
from typing import Any, Dict

import numpy as np


@dataclass
class SolverResult:
    """启发式与精确求解器共用的结果对象。

    Attributes:
        assigned_co: 每个业务点对应的机房索引，-1 表示未收敛。
        open_mask: 机房开启标志。
        solver_name: 产生结果的求解器名称。
        status: 求解状态。
        runtime_ms: 核心求解耗时，单位毫秒。
        metadata: 迭代次数、修复次数等扩展信息。
    """

    assigned_co: np.ndarray
    open_mask: np.ndarray
    solver_name: str
    status: str
    runtime_ms: float
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """将结果字段转换为稳定的数组类型。"""

        self.assigned_co = np.asarray(self.assigned_co, dtype=np.int32)
        self.open_mask = np.asarray(self.open_mask, dtype=bool)

