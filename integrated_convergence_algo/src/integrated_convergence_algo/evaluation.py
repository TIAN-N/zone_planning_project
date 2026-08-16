#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""统一结果评价与可行性校验。"""

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import numpy as np

from integrated_convergence_algo.config import CAPACITY_NAMES
from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult


@dataclass
class EvaluationReport:
    """结果统计及输出明细。

    Attributes:
        global_metrics: 全局目标和数量统计。
        room_metrics: 每个机房的负载和收敛统计。
        assignment_metrics: 每个业务点的候选排名和原因信息。
    """

    global_metrics: Dict[str, Any]
    room_metrics: List[Dict[str, Any]]
    assignment_metrics: List[Dict[str, Any]]


class SolutionEvaluator:
    """校验并评价统一求解结果。"""

    @classmethod
    def evaluate(
        cls,
        problem: ProblemData,
        result: SolverResult,
    ) -> EvaluationReport:
        """校验求解结果并计算全局、机房和业务点指标。

        Args:
            problem: 统一问题数据。
            result: 待评价的求解结果。

        Returns:
            可直接交给输出层的评价报告。

        Raises:
            ValueError: 结果违反任一硬约束。
        """

        usage = cls.validate(problem, result)
        assigned = result.assigned_co >= 0
        assigned_indices = np.flatnonzero(assigned)
        fiber_cost = float(
            np.sum(problem.cost_matrix[assigned_indices, result.assigned_co[assigned_indices]])
        )
        unassigned_penalty = float(np.sum(problem.punish_cost[~assigned]))
        opening_cost = float(np.sum(problem.co_open_cost[result.open_mask]))
        global_metrics: Dict[str, Any] = {
            "solver_name": result.solver_name,
            "status": result.status,
            "runtime_ms": round(float(result.runtime_ms), 6),
            "open_co_count": int(np.count_nonzero(result.open_mask)),
            "converged_sap_count": int(np.count_nonzero(assigned)),
            "unconverged_sap_count": int(np.count_nonzero(~assigned)),
            "fiber_cost": fiber_cost,
            "co_open_cost": opening_cost,
            "unconverged_penalty": unassigned_penalty,
            "total_cost": fiber_cost + opening_cost + unassigned_penalty,
        }
        room_metrics = cls._room_metrics(problem, result, usage)
        assignment_metrics = cls._assignment_metrics(problem, result)
        return EvaluationReport(global_metrics, room_metrics, assignment_metrics)

    @staticmethod
    def validate(problem: ProblemData, result: SolverResult) -> np.ndarray:
        """独立重算并校验所有硬约束。

        Args:
            problem: 统一问题数据。
            result: 待校验结果。

        Returns:
            形状为 ``(5, M)`` 的容量占用矩阵。
        """

        if result.assigned_co.shape != (problem.sap_count,):
            raise ValueError("assigned_co 形状错误")
        if result.open_mask.shape != (problem.co_count,):
            raise ValueError("open_mask 形状错误")
        if np.any(result.assigned_co < -1) or np.any(result.assigned_co >= problem.co_count):
            raise ValueError("assigned_co 存在越界索引")
        if np.any(problem.must_keep & ~result.open_mask):
            raise ValueError("必选机房未开启")
        open_indices = np.flatnonzero(result.open_mask)
        if open_indices.size > 1:
            conflicts = problem.exclusive_matrix[np.ix_(open_indices, open_indices)]
            if np.any(conflicts):
                raise ValueError("开启机房集合违反互斥约束")
        common_indices = np.asarray(
            [
                index
                for index, level in enumerate(problem.co_levels)
                if "common" in str(level).lower()
            ],
            dtype=np.int32,
        )
        if common_indices.size and not np.any(result.open_mask[common_indices]):
            raise ValueError("存在普汇机房但未开启任何普汇机房")

        physical = problem.physical_feasible_matrix()
        economic = problem.economic_feasible_matrix()
        usage = np.zeros_like(problem.lab_capacity)
        for sap_index, co_index in enumerate(result.assigned_co.tolist()):
            if co_index < 0:
                continue
            if not result.open_mask[co_index]:
                raise ValueError("业务点分配到未开启机房")
            if not physical[sap_index, co_index]:
                raise ValueError("业务点分配到物理不可达机房")
            if not economic[sap_index, co_index]:
                raise ValueError("业务点分配关系不具备正边际收益")
            usage[:, co_index] += problem.service_demand[:, sap_index]
        if np.any(usage > problem.lab_capacity + 1e-7):
            raise ValueError("机房容量超限")
        return usage

    @staticmethod
    def _room_metrics(
        problem: ProblemData,
        result: SolverResult,
        usage: np.ndarray,
    ) -> List[Dict[str, Any]]:
        """生成每个机房的负载率和收敛数量。"""

        records: List[Dict[str, Any]] = []
        for co_index in range(problem.co_count):
            assigned_indices = np.flatnonzero(result.assigned_co == co_index)
            record: Dict[str, Any] = {
                "co_id": problem.co_ids[co_index],
                "co_name": problem.co_names[co_index],
                "zone_id": problem.zone_id,
                "is_open": int(result.open_mask[co_index]),
                "converged_sap_count": int(assigned_indices.size),
                "toc_converged_count": int(
                    np.count_nonzero(problem.sap_types[assigned_indices] == "toc")
                ),
                "toh_converged_count": int(
                    np.count_nonzero(problem.sap_types[assigned_indices] == "toh")
                ),
                "tob_converged_count": int(
                    np.count_nonzero(problem.sap_types[assigned_indices] == "tob")
                ),
            }
            for dimension, name in enumerate(CAPACITY_NAMES):
                capacity = float(problem.lab_capacity[dimension, co_index])
                current_usage = float(usage[dimension, co_index])
                record["{}_usage".format(name)] = current_usage
                record["{}_capacity".format(name)] = capacity
                record["{}_load_rate".format(name)] = (
                    current_usage / capacity if capacity > 0 else 0.0
                )
            records.append(record)
        return records

    @staticmethod
    def _assignment_metrics(
        problem: ProblemData,
        result: SolverResult,
    ) -> List[Dict[str, Any]]:
        """生成每个业务点的候选排名和未收敛原因。"""

        physical = problem.physical_feasible_matrix()
        economic = problem.economic_feasible_matrix()
        near_tier_end = result.metadata.get("near_tier_end", [])
        records: List[Dict[str, Any]] = []
        for sap_index in range(problem.sap_count):
            candidates = np.flatnonzero(economic[sap_index])
            candidates = candidates[
                np.argsort(problem.cost_matrix[sap_index, candidates], kind="stable")
            ]
            co_index = int(result.assigned_co[sap_index])
            rank = 0
            if co_index >= 0:
                positions = np.flatnonzero(candidates == co_index)
                rank = int(positions[0] + 1) if positions.size else 0
            near_end = (
                int(near_tier_end[sap_index])
                if sap_index < len(near_tier_end)
                else min(2, int(candidates.size))
            )
            reason = ""
            if co_index < 0:
                if not np.any(physical[sap_index]):
                    reason = "NO_PHYSICAL_FEASIBLE_CO"
                elif not np.any(economic[sap_index]):
                    reason = "NO_POSITIVE_MARGIN_CO"
                else:
                    reason = "TYPE_CAPACITY_OR_OPENING_ECONOMY"
            records.append(
                {
                    "candidate_rank": rank,
                    "near_tier": int(0 < rank <= near_end),
                    "non_convergence_reason": reason,
                }
            )
        return records
