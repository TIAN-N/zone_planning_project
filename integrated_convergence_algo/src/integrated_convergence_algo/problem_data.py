#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""核心问题数据模型。"""

from dataclasses import dataclass, field
from typing import Any, Dict, Tuple

import numpy as np

from integrated_convergence_algo.config import CAPACITY_NAMES, TYPE_CAPACITY_INDICES


@dataclass
class ProblemData:
    """封装选站收敛算法需要的结构化字段和 NumPy 数组。

    数组的业务点轴统一为第一维或最后一维 ``N``，机房轴统一为
    ``M``。容量数组固定为 ``(5, N)`` 和 ``(5, M)``。

    Attributes:
        sap_ids: 业务点唯一标识，形状为 ``(N,)``。
        sap_names: 业务点名称，形状为 ``(N,)``。
        sap_types: 规范化类型，仅允许 toc、toh、tob。
        sap_longitudes: 业务点 WGS84 经度。
        sap_latitudes: 业务点 WGS84 纬度。
        sap_admin_strict: 业务点严格行政区关联。
        co_ids: 机房唯一标识，形状为 ``(M,)``。
        co_names: 机房名称，形状为 ``(M,)``。
        co_levels: 机房层级，形状为 ``(M,)``。
        co_longitudes: 机房 WGS84 经度。
        co_latitudes: 机房 WGS84 纬度。
        co_admin_strict: 机房严格行政区关联。
        zone_id: 当前综区标识。
        cost_matrix: 光缆成本矩阵，形状为 ``(N, M)``。
        distance_matrix: 距离可达矩阵，形状为 ``(N, M)``。
        service_demand: 业务点容量需求，形状为 ``(5, N)``。
        lab_capacity: 机房剩余容量，形状为 ``(5, M)``。
        punish_cost: 未收敛惩罚，形状为 ``(N,)``。
        co_open_cost: 机房开启成本，形状为 ``(M,)``。
        must_keep: 必选机房标志，形状为 ``(M,)``。
        exclusive_matrix: 机房互斥矩阵，形状为 ``(M, M)``。
        metadata: 不参与求解的扩展元数据。
    """

    sap_ids: np.ndarray
    sap_names: np.ndarray
    sap_types: np.ndarray
    sap_longitudes: np.ndarray
    sap_latitudes: np.ndarray
    sap_admin_strict: np.ndarray
    co_ids: np.ndarray
    co_names: np.ndarray
    co_levels: np.ndarray
    co_longitudes: np.ndarray
    co_latitudes: np.ndarray
    co_admin_strict: np.ndarray
    zone_id: str
    cost_matrix: np.ndarray
    distance_matrix: np.ndarray
    service_demand: np.ndarray
    lab_capacity: np.ndarray
    punish_cost: np.ndarray
    co_open_cost: np.ndarray
    must_keep: np.ndarray
    exclusive_matrix: np.ndarray
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """规范数组类型并执行完整的数据一致性校验。"""

        self.sap_ids = np.asarray(self.sap_ids, dtype=object)
        self.sap_names = np.asarray(self.sap_names, dtype=object)
        self.sap_types = np.char.lower(np.asarray(self.sap_types, dtype=str))
        self.sap_longitudes = np.asarray(self.sap_longitudes, dtype=np.float64)
        self.sap_latitudes = np.asarray(self.sap_latitudes, dtype=np.float64)
        self.sap_admin_strict = np.asarray(self.sap_admin_strict, dtype=object)
        self.co_ids = np.asarray(self.co_ids, dtype=object)
        self.co_names = np.asarray(self.co_names, dtype=object)
        self.co_levels = np.asarray(self.co_levels, dtype=object)
        self.co_longitudes = np.asarray(self.co_longitudes, dtype=np.float64)
        self.co_latitudes = np.asarray(self.co_latitudes, dtype=np.float64)
        self.co_admin_strict = np.asarray(self.co_admin_strict, dtype=object)
        self.cost_matrix = np.asarray(self.cost_matrix, dtype=np.float64)
        self.distance_matrix = np.asarray(self.distance_matrix, dtype=bool)
        self.service_demand = np.asarray(self.service_demand, dtype=np.float64)
        self.lab_capacity = np.asarray(self.lab_capacity, dtype=np.float64)
        self.punish_cost = np.asarray(self.punish_cost, dtype=np.float64)
        self.co_open_cost = np.asarray(self.co_open_cost, dtype=np.float64)
        self.must_keep = np.asarray(self.must_keep, dtype=bool)
        self.exclusive_matrix = np.asarray(self.exclusive_matrix, dtype=bool)
        self.validate()

    @property
    def sap_count(self) -> int:
        """返回业务点数量。"""

        return int(self.sap_ids.shape[0])

    @property
    def co_count(self) -> int:
        """返回机房数量。"""

        return int(self.co_ids.shape[0])

    @property
    def capacity_count(self) -> int:
        """返回容量维度数量。"""

        return len(CAPACITY_NAMES)

    def validate(self) -> None:
        """校验数组形状、数值范围和类型容量隔离。

        Raises:
            ValueError: 输入形状不一致、存在负值或类型映射错误。
        """

        n = self.sap_ids.shape[0]
        m = self.co_ids.shape[0]
        expected_shapes: Tuple[Tuple[str, Tuple[int, ...]], ...] = (
            ("sap_names", (n,)),
            ("sap_types", (n,)),
            ("sap_longitudes", (n,)),
            ("sap_latitudes", (n,)),
            ("sap_admin_strict", (n,)),
            ("co_names", (m,)),
            ("co_levels", (m,)),
            ("co_longitudes", (m,)),
            ("co_latitudes", (m,)),
            ("co_admin_strict", (m,)),
            ("cost_matrix", (n, m)),
            ("distance_matrix", (n, m)),
            ("service_demand", (len(CAPACITY_NAMES), n)),
            ("lab_capacity", (len(CAPACITY_NAMES), m)),
            ("punish_cost", (n,)),
            ("co_open_cost", (m,)),
            ("must_keep", (m,)),
            ("exclusive_matrix", (m, m)),
        )
        for name, shape in expected_shapes:
            if getattr(self, name).shape != shape:
                raise ValueError(
                    "{} 形状应为 {}，实际为 {}".format(
                        name,
                        shape,
                        getattr(self, name).shape,
                    )
                )

        if n == 0 or m == 0:
            raise ValueError("业务点和机房均不能为空")
        if np.any(self.service_demand < 0) or np.any(self.lab_capacity < 0):
            raise ValueError("容量需求和机房容量不得为负数")
        if np.any(self.punish_cost < 0) or np.any(self.co_open_cost < 0):
            raise ValueError("惩罚和开启成本不得为负数")
        if np.any((self.sap_longitudes < -180) | (self.sap_longitudes > 180)):
            raise ValueError("业务点经度超出合法范围")
        if np.any((self.sap_latitudes < -90) | (self.sap_latitudes > 90)):
            raise ValueError("业务点纬度超出合法范围")
        if np.any((self.co_longitudes < -180) | (self.co_longitudes > 180)):
            raise ValueError("机房经度超出合法范围")
        if np.any((self.co_latitudes < -90) | (self.co_latitudes > 90)):
            raise ValueError("机房纬度超出合法范围")
        if np.any(np.diag(self.exclusive_matrix)):
            raise ValueError("机房不能与自身互斥")
        if not np.array_equal(self.exclusive_matrix, self.exclusive_matrix.T):
            raise ValueError("机房互斥矩阵必须对称")

        valid_types = set(TYPE_CAPACITY_INDICES.keys())
        unknown_types = set(self.sap_types.tolist()) - valid_types
        if unknown_types:
            raise ValueError("存在未知业务类型: {}".format(sorted(unknown_types)))

        for sap_type, active_dimensions in TYPE_CAPACITY_INDICES.items():
            sap_indices = np.flatnonzero(self.sap_types == sap_type)
            inactive_dimensions = tuple(
                index
                for index in range(len(CAPACITY_NAMES))
                if index not in active_dimensions
            )
            if sap_indices.size and inactive_dimensions:
                inactive_demand = self.service_demand[
                    np.ix_(inactive_dimensions, sap_indices)
                ]
                if np.any(inactive_demand > 0):
                    raise ValueError(
                        "{} 业务点使用了其他类型的容量维度".format(sap_type)
                    )

        must_indices = np.flatnonzero(self.must_keep)
        if must_indices.size > 1:
            must_conflicts = self.exclusive_matrix[np.ix_(must_indices, must_indices)]
            if np.any(must_conflicts):
                raise ValueError("必选机房之间存在互斥冲突")

    def physical_feasible_matrix(self) -> np.ndarray:
        """生成距离、有限成本和单点容量均可行的物理关系矩阵。

        Returns:
            形状为 ``(N, M)`` 的布尔矩阵。
        """

        feasible = self.distance_matrix & np.isfinite(self.cost_matrix)
        for sap_type, dimensions in TYPE_CAPACITY_INDICES.items():
            sap_indices = np.flatnonzero(self.sap_types == sap_type)
            if sap_indices.size == 0:
                continue
            demand = self.service_demand[np.ix_(dimensions, sap_indices)]
            capacity = self.lab_capacity[np.asarray(dimensions), :]
            single_fit = np.all(
                demand[:, :, np.newaxis] <= capacity[:, np.newaxis, :] + 1e-9,
                axis=0,
            )
            feasible[sap_indices, :] &= single_fit
        return feasible

    def economic_feasible_matrix(self) -> np.ndarray:
        """生成边际收益为正的经济可收敛关系矩阵。

        Returns:
            物理可达且光缆成本严格小于未收敛惩罚的布尔矩阵。
        """

        return self.physical_feasible_matrix() & (
            self.cost_matrix < self.punish_cost[:, np.newaxis]
        )
