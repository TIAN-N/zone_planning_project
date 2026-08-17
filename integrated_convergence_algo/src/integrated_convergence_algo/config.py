#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""算法配置及业务类型常量。"""

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Tuple


CAPACITY_NAMES: Tuple[str, ...] = (
    "toc_base",
    "toc_base_2",
    "toc_base_3",
    "toh_home",
    "tob_enterprise",
)

TYPE_CAPACITY_INDICES: Dict[str, Tuple[int, ...]] = {
    "toc": (0, 1, 2),
    "toh": (3,),
    "tob": (4,),
}

SAP_TYPE_ALIASES: Dict[str, str] = {
    "toc": "toc",
    "base_station": "toc",
    "base_station_2": "toc",
    "base_station_3": "toc",
    "toh": "toh",
    "home": "toh",
    "tob": "tob",
    "enterprise": "tob",
    "enterprises": "tob",
}


@dataclass(frozen=True)
class AlgorithmConfig:
    """RCA-LS 与 CBC 共用的算法配置。

    Attributes:
        top_k: 高频分配阶段保留的候选机房数。
        near_max_k: 自适应近端梯队的最大机房数。
        far_fast_k: 远端快速搜索的最大候选排名。
        near_gap_ratio: 划分候选成本明显断层的相对阈值。
        construction_variants: 确定性构造解数量，取值范围为 1～3。
        open_eval_top_b: 每轮执行完整增量评估的候选机房数。
        open_gain_epsilon: 接受开关站变化所需的最小净收益。
        repair_target_labs: 每个未收敛点最多检查的修复目标机房数。
        repair_victims: 每个目标机房最多检查的可搬迁业务点数。
        repair_alt_labs: 每个被搬迁点最多检查的替代机房数。
        scarcity_alpha: 容量机会成本的强度系数。
        scarcity_gamma: 高负载率的非线性放大指数。
        require_common_agg: 存在普汇机房时是否强制至少开启一个。
        cbc_time_limit_seconds: CBC 求解时间上限。
        time_budget_ms: RCA-LS 核心搜索软时间预算，构造完整可行解优先。
    """

    top_k: int = 8
    near_max_k: int = 4
    far_fast_k: int = 8
    near_gap_ratio: float = 0.50
    construction_variants: int = 3
    open_eval_top_b: int = 4
    open_gain_epsilon: float = 1e-6
    repair_target_labs: int = 3
    repair_victims: int = 6
    repair_alt_labs: int = 3
    scarcity_alpha: float = 2.0
    scarcity_gamma: float = 2.0
    require_common_agg: bool = True
    cbc_time_limit_seconds: float = 120.0
    time_budget_ms: float = 500.0

    @classmethod
    def from_convergence_params(
        cls,
        params: Mapping[str, Any],
    ) -> "AlgorithmConfig":
        """从 input_params.json 的 convergence 节构造配置。

        Args:
            params: convergence 参数字典，未知字段会被忽略。

        Returns:
            合法的算法配置对象。
        """

        field_names = set(cls.__dataclass_fields__.keys())
        values = {key: value for key, value in params.items() if key in field_names}
        return cls(**values)
