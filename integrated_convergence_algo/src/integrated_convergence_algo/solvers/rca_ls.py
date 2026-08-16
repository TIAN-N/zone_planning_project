#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""RCA-LS 鲁棒容量感知启发式求解器。"""

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from integrated_convergence_algo.config import (
    AlgorithmConfig,
    TYPE_CAPACITY_INDICES,
)
from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult
from integrated_convergence_algo.solvers.base import ConvergenceSolver


@dataclass
class _SearchState:
    """RCA-LS 单次求解共享的只读预计算结果。"""

    physical: np.ndarray
    economic: np.ndarray
    candidate_order: np.ndarray
    candidate_count: np.ndarray
    near_mask: np.ndarray
    near_tier_end: np.ndarray


@dataclass
class _ConstructedSolution:
    """内部可行解及其增量维护状态。"""

    assigned_co: np.ndarray
    open_mask: np.ndarray
    remaining_capacity: np.ndarray
    total_cost: float
    variant: int
    repair_count: int = 0
    near_repatriation_count: int = 0


class RcaLsSolver(ConvergenceSolver):
    """类型容量隔离、增量经济开站和近端优先的启发式求解器。"""

    def __init__(self, config: Optional[AlgorithmConfig] = None):
        """初始化 RCA-LS 求解器。

        Args:
            config: 算法配置；为空时使用默认配置。
        """

        self.config = config or AlgorithmConfig()

    def solve(self, problem: ProblemData) -> SolverResult:
        """构造机房开启方案和业务点收敛方案。

        Args:
            problem: 已校验的统一问题数据。

        Returns:
            可直接评价和输出的启发式求解结果。
        """

        started = time.perf_counter()
        state = self._prepare(problem)
        open_mask, forced_open = self._initial_open_mask(problem, state)
        current = self._seed_solution(problem, state, open_mask)
        deadline = time.perf_counter() + max(self.config.time_budget_ms, 1.0) / 1000.0

        open_history: List[Dict[str, Any]] = []
        for _ in range(problem.co_count):
            if time.perf_counter() >= deadline:
                break
            candidate_indices = self._select_open_candidates(
                problem,
                state,
                current,
            )
            if not candidate_indices:
                break
            best_trial: Optional[_ConstructedSolution] = None
            best_co = -1
            best_gain = self.config.open_gain_epsilon
            for co_index in candidate_indices:
                if time.perf_counter() >= deadline and best_trial is not None:
                    break
                trial = self._trial_open_room(
                    problem,
                    state,
                    current,
                    co_index,
                )
                gain = current.total_cost - trial.total_cost
                if gain > best_gain + 1e-12:
                    best_gain = gain
                    best_co = co_index
                    best_trial = trial
            if best_trial is None:
                break
            open_history.append(
                {
                    "co_index": int(best_co),
                    "co_id": str(problem.co_ids[best_co]),
                    "incremental_gain": float(best_gain),
                }
            )
            current = best_trial

        if time.perf_counter() < deadline:
            reconstructed = self._construct_best(
                problem,
                state,
                current.open_mask,
            )
            reconstructed = self._repair_unassigned(problem, state, reconstructed)
            reconstructed = self._repatriate_to_near(problem, state, reconstructed)
            if reconstructed.total_cost < current.total_cost - 1e-9:
                current = reconstructed
        if time.perf_counter() < deadline:
            current = self._close_unprofitable_rooms(
                problem,
                state,
                current,
                forced_open,
                deadline,
            )
        if time.perf_counter() < deadline:
            current = self._repair_unassigned(problem, state, current)
        current = self._repatriate_to_near(problem, state, current)
        runtime_ms = (time.perf_counter() - started) * 1000.0
        return SolverResult(
            assigned_co=current.assigned_co,
            open_mask=current.open_mask,
            solver_name="RCA-LS-v1",
            status="FEASIBLE",
            runtime_ms=runtime_ms,
            metadata={
                "construction_variant": current.variant,
                "repair_count": current.repair_count,
                "near_repatriation_count": current.near_repatriation_count,
                "open_history": open_history,
                "near_tier_end": state.near_tier_end.tolist(),
                "total_cost": current.total_cost,
                "time_budget_ms": self.config.time_budget_ms,
                "time_budget_exhausted": time.perf_counter() >= deadline,
            },
        )

    def _prepare(self, problem: ProblemData) -> _SearchState:
        """预计算可行关系、候选顺序和自适应近端梯队。

        Args:
            problem: 统一问题数据。

        Returns:
            求解期间共享的只读搜索状态。
        """

        physical = problem.physical_feasible_matrix()
        economic = problem.economic_feasible_matrix()
        sortable_cost = np.where(economic, problem.cost_matrix, np.inf)
        candidate_order = np.argsort(sortable_cost, axis=1, kind="stable")
        candidate_count = np.count_nonzero(economic, axis=1).astype(np.int32)
        near_mask = np.zeros_like(economic, dtype=bool)
        near_tier_end = np.zeros(problem.sap_count, dtype=np.int32)
        finite_costs = problem.cost_matrix[economic]
        cost_scale = (
            max(float(np.median(finite_costs)) * 0.05, 1e-9)
            if finite_costs.size
            else 1.0
        )
        for sap_index in range(problem.sap_count):
            count = int(candidate_count[sap_index])
            if count == 0:
                continue
            ordered = candidate_order[sap_index, :count]
            near_count = min(count, max(1, self.config.near_max_k))
            if count >= 3:
                costs = problem.cost_matrix[sap_index, ordered]
                upper = min(count - 1, self.config.near_max_k)
                previous_gaps: List[float] = []
                for position in range(1, upper):
                    gap = float(costs[position + 1] - costs[position])
                    ratio = gap / max(float(costs[0]), cost_scale, 1e-9)
                    local_scale = float(np.median(previous_gaps)) if previous_gaps else 0.0
                    if ratio >= self.config.near_gap_ratio and (
                        local_scale <= 0.0 or gap >= 2.0 * local_scale
                    ):
                        near_count = max(2, position + 1)
                        break
                    previous_gaps.append(gap)
            near_tier_end[sap_index] = near_count
            near_mask[sap_index, ordered[:near_count]] = True
        return _SearchState(
            physical=physical,
            economic=economic,
            candidate_order=candidate_order,
            candidate_count=candidate_count,
            near_mask=near_mask,
            near_tier_end=near_tier_end,
        )

    def _initial_open_mask(
        self,
        problem: ProblemData,
        state: _SearchState,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """开启必选机房并满足至少一个普汇机房约束。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。

        Returns:
            ``(open_mask, forced_open_mask)``。
        """

        open_mask = problem.must_keep.copy()
        common_indices = np.asarray(
            [
                index
                for index, level in enumerate(problem.co_levels)
                if "common" in str(level).lower()
            ],
            dtype=np.int32,
        )
        if (
            self.config.require_common_agg
            and common_indices.size
            and not np.any(open_mask[common_indices])
        ):
            compatible = [
                int(index)
                for index in common_indices
                if self._compatible_with_open(problem, open_mask, int(index))
            ]
            if not compatible:
                raise ValueError("没有与必选集合兼容的普汇机房")
            scores = [self._optimistic_room_gain(problem, state, None, index) for index in compatible]
            best_position = max(
                range(len(compatible)),
                key=lambda position: (
                    scores[position],
                    -problem.co_open_cost[compatible[position]],
                    -compatible[position],
                ),
            )
            open_mask[compatible[best_position]] = True
        return open_mask, open_mask.copy()

    def _seed_solution(
        self,
        problem: ProblemData,
        state: _SearchState,
        forced_open: np.ndarray,
    ) -> _ConstructedSolution:
        """通过局部装包快速构造强制站集的初始可行解。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            forced_open: 必选及普汇硬约束机房集合。

        Returns:
            强制机房已开启、容量严格可行的初始解。
        """

        empty_open = np.zeros(problem.co_count, dtype=bool)
        assigned = np.full(problem.sap_count, -1, dtype=np.int32)
        current = _ConstructedSolution(
            assigned_co=assigned,
            open_mask=empty_open,
            remaining_capacity=problem.lab_capacity.copy(),
            total_cost=float(np.sum(problem.punish_cost)),
            variant=0,
        )
        for co_index in np.flatnonzero(forced_open).tolist():
            current = self._trial_open_room(
                problem,
                state,
                current,
                int(co_index),
            )
        return current

    def _construct_best(
        self,
        problem: ProblemData,
        state: _SearchState,
        open_mask: np.ndarray,
    ) -> _ConstructedSolution:
        """用多种确定性顺序构造并选择固定站集下的最好分配。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            open_mask: 固定机房开启集合。

        Returns:
            固定站集下找到的最好可行分配。
        """

        best: Optional[_ConstructedSolution] = None
        configured_variant_count = min(max(self.config.construction_variants, 1), 3)
        if problem.sap_count >= 3000:
            variant_count = 1
        elif problem.sap_count >= 1000:
            variant_count = min(configured_variant_count, 2)
        else:
            variant_count = configured_variant_count
        for variant in range(variant_count):
            assigned = np.full(problem.sap_count, -1, dtype=np.int32)
            remaining = problem.lab_capacity.copy()
            for sap_type in ("toc", "toh", "tob"):
                indices = np.flatnonzero(problem.sap_types == sap_type)
                order = self._business_order(
                    problem,
                    state,
                    open_mask,
                    indices,
                    sap_type,
                    variant,
                )
                for sap_index in order.tolist():
                    co_index = self._choose_room(
                        problem,
                        state,
                        open_mask,
                        remaining,
                        int(sap_index),
                    )
                    if co_index >= 0:
                        assigned[sap_index] = co_index
                        remaining[:, co_index] -= problem.service_demand[:, sap_index]
            total_cost = self._total_cost(problem, assigned, open_mask)
            candidate = _ConstructedSolution(
                assigned_co=assigned,
                open_mask=open_mask.copy(),
                remaining_capacity=remaining,
                total_cost=total_cost,
                variant=variant,
            )
            if best is None or self._assignment_key(problem, candidate) < self._assignment_key(
                problem,
                best,
            ):
                best = candidate
        if best is None:
            raise RuntimeError("未生成任何构造解")
        return best

    def _business_order(
        self,
        problem: ProblemData,
        state: _SearchState,
        open_mask: np.ndarray,
        indices: np.ndarray,
        sap_type: str,
        variant: int,
    ) -> np.ndarray:
        """生成指定业务类型的一种确定性处理顺序。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            open_mask: 当前机房开启集合。
            indices: 当前类型业务点索引。
            sap_type: toc、toh 或 tob。
            variant: 0=高惩罚，1=单位容量收益，2=候选稀缺。

        Returns:
            排序后的业务点索引。
        """

        if indices.size == 0:
            return indices
        open_candidates = state.economic[np.ix_(indices, np.flatnonzero(open_mask))]
        counts = np.count_nonzero(open_candidates, axis=1)
        penalties = problem.punish_cost[indices]
        if variant == 0:
            order = np.lexsort((indices, counts, -penalties))
            return indices[order]

        best_cost = np.full(indices.size, np.inf, dtype=np.float64)
        best_load = np.full(indices.size, np.inf, dtype=np.float64)
        dimensions = TYPE_CAPACITY_INDICES[sap_type]
        open_indices = np.flatnonzero(open_mask)
        for position, sap_index in enumerate(indices.tolist()):
            candidates = open_indices[state.economic[sap_index, open_indices]]
            if candidates.size == 0:
                continue
            costs = problem.cost_matrix[sap_index, candidates]
            best_cost[position] = float(np.min(costs))
            demand = problem.service_demand[np.asarray(dimensions), sap_index]
            capacities = problem.lab_capacity[np.ix_(dimensions, candidates)]
            ratios = np.max(
                demand[:, np.newaxis] / np.maximum(capacities, 1e-9),
                axis=0,
            )
            best_load[position] = float(np.min(ratios))
        margin = np.maximum(penalties - best_cost, 0.0)
        density = margin / np.maximum(best_load, 1e-9)
        if variant == 1:
            order = np.lexsort((indices, counts, -penalties, -density))
        else:
            regret = self._cost_regret(problem, state, indices)
            order = np.lexsort((indices, -penalties, -regret, counts))
        return indices[order]

    @staticmethod
    def _cost_regret(
        problem: ProblemData,
        state: _SearchState,
        indices: np.ndarray,
    ) -> np.ndarray:
        """计算业务点最优与次优经济候选的成本差。"""

        regret = np.zeros(indices.size, dtype=np.float64)
        for position, sap_index in enumerate(indices.tolist()):
            count = int(state.candidate_count[sap_index])
            if count == 1:
                regret[position] = problem.punish_cost[sap_index]
            elif count >= 2:
                first, second = state.candidate_order[sap_index, :2]
                regret[position] = (
                    problem.cost_matrix[sap_index, second]
                    - problem.cost_matrix[sap_index, first]
                )
        return regret

    def _choose_room(
        self,
        problem: ProblemData,
        state: _SearchState,
        open_mask: np.ndarray,
        remaining: np.ndarray,
        sap_index: int,
    ) -> int:
        """按近端优先和容量机会成本选择机房。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            open_mask: 当前机房开启集合。
            remaining: 当前剩余容量。
            sap_index: 待分配业务点索引。

        Returns:
            机房索引；无可行机房时返回 -1。
        """

        count = int(state.candidate_count[sap_index])
        if count == 0:
            return -1
        candidates = state.candidate_order[sap_index, :count]
        candidates = candidates[open_mask[candidates]]
        if candidates.size == 0:
            return -1
        near_candidates = candidates[state.near_mask[sap_index, candidates]]
        co_index = self._best_capacity_feasible_room(
            problem,
            remaining,
            sap_index,
            near_candidates,
        )
        if co_index >= 0:
            return co_index
        far_candidates = candidates[~state.near_mask[sap_index, candidates]]
        fast_candidates = far_candidates[: self.config.far_fast_k]
        co_index = self._best_capacity_feasible_room(
            problem,
            remaining,
            sap_index,
            fast_candidates,
        )
        if co_index >= 0 or fast_candidates.size == far_candidates.size:
            return co_index
        return self._best_capacity_feasible_room(
            problem,
            remaining,
            sap_index,
            far_candidates,
        )

    def _best_capacity_feasible_room(
        self,
        problem: ProblemData,
        remaining: np.ndarray,
        sap_index: int,
        candidates: np.ndarray,
    ) -> int:
        """在一层候选中选择调整成本最低且容量可行的机房。"""

        if candidates.size == 0:
            return -1
        sap_type = str(problem.sap_types[sap_index])
        dimensions = np.asarray(TYPE_CAPACITY_INDICES[sap_type], dtype=np.int32)
        demand = problem.service_demand[dimensions, sap_index]
        capacities = problem.lab_capacity[np.ix_(dimensions, candidates)]
        remaining_values = remaining[np.ix_(dimensions, candidates)]
        fit = np.all(demand[:, np.newaxis] <= remaining_values + 1e-9, axis=0)
        candidates = candidates[fit]
        if candidates.size == 0:
            return -1
        capacities = problem.lab_capacity[np.ix_(dimensions, candidates)]
        remaining_values = remaining[np.ix_(dimensions, candidates)]
        used_rate = 1.0 - remaining_values / np.maximum(capacities, 1e-9)
        demand_rate = demand[:, np.newaxis] / np.maximum(capacities, 1e-9)
        scarcity = np.sum(
            demand_rate * np.power(np.maximum(used_rate, 0.0), self.config.scarcity_gamma),
            axis=0,
        )
        score = (
            problem.cost_matrix[sap_index, candidates]
            + self.config.scarcity_alpha
            * problem.punish_cost[sap_index]
            * scarcity
        )
        return int(candidates[int(np.argmin(score))])

    def _select_open_candidates(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: _ConstructedSolution,
    ) -> List[int]:
        """用安全上界和容量装包分数筛选待精评估机房。"""

        assigned = current.assigned_co
        current_cost = problem.punish_cost.copy()
        assigned_indices = np.flatnonzero(assigned >= 0)
        current_cost[assigned_indices] = problem.cost_matrix[
            assigned_indices,
            assigned[assigned_indices],
        ]
        contribution = np.maximum(
            current_cost[:, np.newaxis] - problem.cost_matrix,
            0.0,
        )
        contribution[~state.economic] = 0.0
        optimistic = np.sum(contribution, axis=0) - problem.co_open_cost
        eligible = ~current.open_mask
        if np.any(current.open_mask):
            conflicts = np.any(
                problem.exclusive_matrix[:, current.open_mask],
                axis=1,
            )
            eligible &= ~conflicts
        eligible &= optimistic > self.config.open_gain_epsilon
        candidates = np.flatnonzero(eligible)
        if candidates.size == 0:
            return []
        order = np.lexsort((candidates, -optimistic[candidates]))
        limit = (
            1
            if problem.sap_count >= 500
            else max(1, self.config.open_eval_top_b)
        )
        return candidates[order[:limit]].astype(int).tolist()

    def _optimistic_room_gain(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: Optional[_ConstructedSolution],
        co_index: int,
    ) -> float:
        """计算忽略容量冲突的开站净收益上界。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            current: 当前解；为空时视为所有业务点未收敛。
            co_index: 待开启机房索引。

        Returns:
            忽略容量冲突后的乐观净收益。
        """

        candidates = np.flatnonzero(state.economic[:, co_index])
        if candidates.size == 0:
            return -float(problem.co_open_cost[co_index])
        if current is None:
            contribution = (
                problem.punish_cost[candidates]
                - problem.cost_matrix[candidates, co_index]
            )
        else:
            assigned = current.assigned_co[candidates]
            current_cost = np.where(
                assigned >= 0,
                problem.cost_matrix[candidates, np.maximum(assigned, 0)],
                problem.punish_cost[candidates],
            )
            contribution = np.maximum(
                current_cost - problem.cost_matrix[candidates, co_index],
                0.0,
            )
        return float(np.sum(contribution) - problem.co_open_cost[co_index])

    def _greedy_room_gain(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: _ConstructedSolution,
        co_index: int,
    ) -> float:
        """按类型容量装包估计候选机房的可实现净收益。"""

        total_gain = -float(problem.co_open_cost[co_index])
        for sap_type, dimensions_tuple in TYPE_CAPACITY_INDICES.items():
            dimensions = np.asarray(dimensions_tuple, dtype=np.int32)
            candidates = np.flatnonzero(
                (problem.sap_types == sap_type) & state.economic[:, co_index]
            )
            if candidates.size == 0:
                continue
            assigned = current.assigned_co[candidates]
            current_cost = np.where(
                assigned >= 0,
                problem.cost_matrix[candidates, np.maximum(assigned, 0)],
                problem.punish_cost[candidates],
            )
            contribution = np.maximum(
                current_cost - problem.cost_matrix[candidates, co_index],
                0.0,
            )
            positive = contribution > 0
            candidates = candidates[positive]
            contribution = contribution[positive]
            if candidates.size == 0:
                continue
            demand = problem.service_demand[np.ix_(dimensions, candidates)]
            capacity = problem.lab_capacity[dimensions, co_index]
            normalized = np.max(
                demand / np.maximum(capacity[:, np.newaxis], 1e-9),
                axis=0,
            )
            order = np.argsort(
                -(contribution / np.maximum(normalized, 1e-9)),
                kind="stable",
            )
            remaining = capacity.copy()
            for position in order.tolist():
                item_demand = demand[:, position]
                if np.all(item_demand <= remaining + 1e-9):
                    remaining -= item_demand
                    total_gain += float(contribution[position])
        return total_gain

    def _trial_open_room(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: _ConstructedSolution,
        co_index: int,
    ) -> _ConstructedSolution:
        """局部模拟开启一个机房后的新增收敛和近端回迁。

        该方法只处理与新机房直接相关的业务点，避免候选精评估反复执行
        全量三路构造。正式完成增站后仍会对最终站集执行一次全量重构。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            current: 当前可行解。
            co_index: 待开启机房索引。

        Returns:
            开启候选机房后的局部增量可行解。
        """

        assigned = current.assigned_co.copy()
        open_mask = current.open_mask.copy()
        remaining = current.remaining_capacity.copy()
        open_mask[co_index] = True
        for sap_type, dimensions_tuple in TYPE_CAPACITY_INDICES.items():
            dimensions = np.asarray(dimensions_tuple, dtype=np.int32)
            candidates = np.flatnonzero(
                (problem.sap_types == sap_type) & state.economic[:, co_index]
            )
            if candidates.size == 0:
                continue
            old_rooms = assigned[candidates]
            old_cost = np.where(
                old_rooms >= 0,
                problem.cost_matrix[candidates, np.maximum(old_rooms, 0)],
                problem.punish_cost[candidates],
            )
            contribution = old_cost - problem.cost_matrix[candidates, co_index]
            positive = contribution > 1e-9
            candidates = candidates[positive]
            contribution = contribution[positive]
            if candidates.size == 0:
                continue
            demand = problem.service_demand[np.ix_(dimensions, candidates)]
            capacity = problem.lab_capacity[dimensions, co_index]
            normalized = np.max(
                demand / np.maximum(capacity[:, np.newaxis], 1e-9),
                axis=0,
            )
            near_priority = state.near_mask[candidates, co_index].astype(np.int32)
            density = contribution / np.maximum(normalized, 1e-9)
            order = np.lexsort((candidates, -density, -near_priority))
            candidate_limit = min(order.size, 512)
            for position in order[:candidate_limit].tolist():
                sap_index = int(candidates[position])
                item_demand = problem.service_demand[dimensions, sap_index]
                if not np.all(
                    item_demand <= remaining[dimensions, co_index] + 1e-9
                ):
                    continue
                old_room = int(assigned[sap_index])
                if old_room >= 0:
                    remaining[:, old_room] += problem.service_demand[:, sap_index]
                assigned[sap_index] = co_index
                remaining[:, co_index] -= problem.service_demand[:, sap_index]
        trial = _ConstructedSolution(
            assigned_co=assigned,
            open_mask=open_mask,
            remaining_capacity=remaining,
            total_cost=self._total_cost(problem, assigned, open_mask),
            variant=current.variant,
            repair_count=current.repair_count,
            near_repatriation_count=current.near_repatriation_count,
        )
        return self._repatriate_to_near(problem, state, trial)

    def _repair_unassigned(
        self,
        problem: ProblemData,
        state: _SearchState,
        solution: _ConstructedSolution,
    ) -> _ConstructedSolution:
        """用直接插入和单点搬迁修复高价值未收敛点。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            solution: 待修复可行解。

        Returns:
            原地改进后的可行解。
        """

        unassigned = np.flatnonzero(solution.assigned_co < 0)
        unassigned = unassigned[
            np.argsort(-problem.punish_cost[unassigned], kind="stable")
        ]
        repair_count = 0
        for sap_index in unassigned.tolist():
            direct = self._choose_room(
                problem,
                state,
                solution.open_mask,
                solution.remaining_capacity,
                sap_index,
            )
            if direct >= 0:
                solution.assigned_co[sap_index] = direct
                solution.remaining_capacity[:, direct] -= problem.service_demand[:, sap_index]
                repair_count += 1
                continue
            if self._single_relocation(problem, state, solution, sap_index):
                repair_count += 1
        solution.repair_count += repair_count
        solution.total_cost = self._total_cost(
            problem,
            solution.assigned_co,
            solution.open_mask,
        )
        return solution

    def _single_relocation(
        self,
        problem: ProblemData,
        state: _SearchState,
        solution: _ConstructedSolution,
        sap_index: int,
    ) -> bool:
        """搬迁一个同类型占用者，为未收敛点腾出容量。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            solution: 当前可行解。
            sap_index: 待插入业务点。

        Returns:
            是否完成正收益搬迁和插入。
        """

        sap_type = str(problem.sap_types[sap_index])
        dimensions = np.asarray(TYPE_CAPACITY_INDICES[sap_type], dtype=np.int32)
        candidate_count = int(state.candidate_count[sap_index])
        target_rooms = state.candidate_order[sap_index, :candidate_count]
        target_rooms = target_rooms[solution.open_mask[target_rooms]][
            : self.config.repair_target_labs
        ]
        for target in target_rooms.tolist():
            occupants = np.flatnonzero(
                (solution.assigned_co == target) & (problem.sap_types == sap_type)
            )
            if occupants.size == 0:
                continue
            loss_order = np.argsort(problem.punish_cost[occupants], kind="stable")
            for victim in occupants[loss_order[: self.config.repair_victims]].tolist():
                target_remaining = (
                    solution.remaining_capacity[dimensions, target]
                    + problem.service_demand[dimensions, victim]
                )
                if not np.all(
                    problem.service_demand[dimensions, sap_index]
                    <= target_remaining + 1e-9
                ):
                    continue
                victim_count = int(state.candidate_count[victim])
                alternatives = state.candidate_order[victim, :victim_count]
                alternatives = alternatives[
                    solution.open_mask[alternatives] & (alternatives != target)
                ][: self.config.repair_alt_labs]
                for alternative in alternatives.tolist():
                    if not np.all(
                        problem.service_demand[dimensions, victim]
                        <= solution.remaining_capacity[dimensions, alternative] + 1e-9
                    ):
                        continue
                    incremental_gain = (
                        problem.punish_cost[sap_index]
                        - problem.cost_matrix[sap_index, target]
                        - problem.cost_matrix[victim, alternative]
                        + problem.cost_matrix[victim, target]
                    )
                    if incremental_gain <= self.config.open_gain_epsilon:
                        continue
                    solution.assigned_co[victim] = alternative
                    solution.remaining_capacity[:, target] += problem.service_demand[:, victim]
                    solution.remaining_capacity[:, alternative] -= problem.service_demand[:, victim]
                    solution.assigned_co[sap_index] = target
                    solution.remaining_capacity[:, target] -= problem.service_demand[:, sap_index]
                    return True
        return False

    def _repatriate_to_near(
        self,
        problem: ProblemData,
        state: _SearchState,
        solution: _ConstructedSolution,
    ) -> _ConstructedSolution:
        """将可以无损回迁的远端业务点迁回近端梯队。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            solution: 当前可行解。

        Returns:
            完成近端回迁后的可行解。
        """

        repatriation_count = 0
        for sap_index, current_co in enumerate(solution.assigned_co.tolist()):
            if current_co < 0 or state.near_mask[sap_index, current_co]:
                continue
            count = int(state.candidate_count[sap_index])
            near_rooms = state.candidate_order[sap_index, :count]
            near_rooms = near_rooms[
                state.near_mask[sap_index, near_rooms]
                & solution.open_mask[near_rooms]
            ]
            sap_type = str(problem.sap_types[sap_index])
            dimensions = np.asarray(TYPE_CAPACITY_INDICES[sap_type], dtype=np.int32)
            for target in near_rooms.tolist():
                if problem.cost_matrix[sap_index, target] > problem.cost_matrix[
                    sap_index,
                    current_co,
                ] + 1e-9:
                    continue
                if np.all(
                    problem.service_demand[dimensions, sap_index]
                    <= solution.remaining_capacity[dimensions, target] + 1e-9
                ):
                    solution.assigned_co[sap_index] = target
                    solution.remaining_capacity[:, current_co] += problem.service_demand[:, sap_index]
                    solution.remaining_capacity[:, target] -= problem.service_demand[:, sap_index]
                    repatriation_count += 1
                    break
        solution.near_repatriation_count += repatriation_count
        solution.total_cost = self._total_cost(
            problem,
            solution.assigned_co,
            solution.open_mask,
        )
        return solution

    def _close_unprofitable_rooms(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: _ConstructedSolution,
        forced_open: np.ndarray,
        deadline: float,
    ) -> _ConstructedSolution:
        """尝试关闭经济上冗余的非强制机房。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            current: 当前可行解。
            forced_open: 必选或普汇硬约束强制开启标志。
            deadline: 核心搜索软截止时间。

        Returns:
            关站后总经济成本不增的最好方案。
        """

        candidates = np.flatnonzero(current.open_mask & ~forced_open)
        candidates = candidates[
            np.argsort(-problem.co_open_cost[candidates], kind="stable")
        ]
        for co_index in candidates.tolist():
            if time.perf_counter() >= deadline:
                break
            trial = self._trial_close_room(problem, state, current, co_index)
            if current.total_cost - trial.total_cost > self.config.open_gain_epsilon:
                current = trial
        return current

    def _trial_close_room(
        self,
        problem: ProblemData,
        state: _SearchState,
        current: _ConstructedSolution,
        co_index: int,
    ) -> _ConstructedSolution:
        """局部模拟关站，并仅重分配该机房原有业务点。

        Args:
            problem: 统一问题数据。
            state: 预计算搜索状态。
            current: 当前可行解。
            co_index: 待关闭机房索引。

        Returns:
            关站后的局部重分配可行解。
        """

        assigned = current.assigned_co.copy()
        open_mask = current.open_mask.copy()
        remaining = current.remaining_capacity.copy()
        occupants = np.flatnonzero(assigned == co_index)
        assigned[occupants] = -1
        remaining[:, co_index] = problem.lab_capacity[:, co_index]
        open_mask[co_index] = False
        trial = _ConstructedSolution(
            assigned_co=assigned,
            open_mask=open_mask,
            remaining_capacity=remaining,
            total_cost=0.0,
            variant=current.variant,
            repair_count=current.repair_count,
            near_repatriation_count=current.near_repatriation_count,
        )
        order = occupants[
            np.argsort(-problem.punish_cost[occupants], kind="stable")
        ]
        for sap_index in order.tolist():
            target = self._choose_room(
                problem,
                state,
                open_mask,
                remaining,
                int(sap_index),
            )
            if target >= 0:
                assigned[sap_index] = target
                remaining[:, target] -= problem.service_demand[:, sap_index]
        trial.total_cost = self._total_cost(problem, assigned, open_mask)
        return self._repatriate_to_near(problem, state, trial)

    @staticmethod
    def _compatible_with_open(
        problem: ProblemData,
        open_mask: np.ndarray,
        co_index: int,
    ) -> bool:
        """判断候选机房是否与当前开启集合互斥。"""

        return not np.any(problem.exclusive_matrix[co_index] & open_mask)

    @staticmethod
    def _total_cost(
        problem: ProblemData,
        assigned: np.ndarray,
        open_mask: np.ndarray,
    ) -> float:
        """计算开启、光缆和未收敛惩罚的总经济成本。"""

        converged = assigned >= 0
        indices = np.flatnonzero(converged)
        fiber = float(np.sum(problem.cost_matrix[indices, assigned[indices]]))
        opening = float(np.sum(problem.co_open_cost[open_mask]))
        penalty = float(np.sum(problem.punish_cost[~converged]))
        return opening + fiber + penalty

    @staticmethod
    def _assignment_key(
        problem: ProblemData,
        solution: _ConstructedSolution,
    ) -> Tuple[float, float, int]:
        """固定开启集合下按惩罚、光缆成本和变体编号比较方案。"""

        unassigned = solution.assigned_co < 0
        penalty = float(np.sum(problem.punish_cost[unassigned]))
        assigned_indices = np.flatnonzero(~unassigned)
        fiber = float(
            np.sum(
                problem.cost_matrix[
                    assigned_indices,
                    solution.assigned_co[assigned_indices],
                ]
            )
        )
        return penalty, fiber, solution.variant
