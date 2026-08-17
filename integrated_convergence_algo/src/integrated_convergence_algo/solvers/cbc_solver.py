#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""基于 PuLP/CBC 的精确整数规划对照求解器。"""

import importlib
import sys
import time
import types
from typing import Any, Dict, Optional, Tuple

import numpy as np

from integrated_convergence_algo.config import AlgorithmConfig
from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult
from integrated_convergence_algo.solvers.base import ConvergenceSolver


def _load_pulp() -> Any:
    """延迟加载 PuLP，并隔离部分安装包误导入测试模块的问题。

    当前工程只需要 PuLP 建模 API 和 CBC，不需要在导入包时加载 PuLP
    自身测试模块或 Gurobi。标准 PuLP 安装不会使用该兼容分支。

    Returns:
        已加载的 ``pulp`` 模块。

    Raises:
        RuntimeError: PuLP 未安装或导入失败。
    """

    if "pulp" in sys.modules:
        return sys.modules["pulp"]
    test_module_name = "pulp.tests"
    inserted_stub = False
    if test_module_name not in sys.modules:
        test_stub = types.ModuleType(test_module_name)
        test_stub.pulpTestAll = lambda *args, **kwargs: None
        sys.modules[test_module_name] = test_stub
        inserted_stub = True
    try:
        return importlib.import_module("pulp")
    except Exception as error:
        if inserted_stub:
            sys.modules.pop(test_module_name, None)
        raise RuntimeError("PuLP 导入失败，无法使用 CBC 求解器") from error


class CbcSolver(ConvergenceSolver):
    """使用 PuLP 构建 MILP 并调用 CBC 的精确对照求解器。"""

    def __init__(self, config: Optional[AlgorithmConfig] = None):
        """初始化 CBC 求解器。

        Args:
            config: 包含 CBC 时间限制的算法配置。
        """

        self.config = config or AlgorithmConfig()

    def solve(self, problem: ProblemData) -> SolverResult:
        """构建并求解选站收敛整数规划模型。

        Args:
            problem: 已校验的统一问题数据。

        Returns:
            CBC 找到的最优解或时间限制内可行解。

        Raises:
            RuntimeError: 模型不可行、CBC 不可用或没有产生可行整数解。
        """

        pulp = _load_pulp()
        started = time.perf_counter()
        model = pulp.LpProblem("integrated_convergence", pulp.LpMinimize)
        economic = problem.economic_feasible_matrix()
        y_variables: Dict[int, Any] = {
            co_index: pulp.LpVariable(
                "y_{}".format(co_index),
                lowBound=0,
                upBound=1,
                cat=pulp.LpBinary,
            )
            for co_index in range(problem.co_count)
        }
        x_variables: Dict[Tuple[int, int], Any] = {}
        for sap_index, co_index in zip(*np.nonzero(economic)):
            key = (int(sap_index), int(co_index))
            x_variables[key] = pulp.LpVariable(
                "x_{}_{}".format(*key),
                lowBound=0,
                upBound=1,
                cat=pulp.LpBinary,
            )

        opening_cost = pulp.lpSum(
            problem.co_open_cost[co_index] * y_variables[co_index]
            for co_index in range(problem.co_count)
        )
        fiber_cost = pulp.lpSum(
            problem.cost_matrix[sap_index, co_index] * variable
            for (sap_index, co_index), variable in x_variables.items()
        )
        unconverged_penalty = pulp.lpSum(
            problem.punish_cost[sap_index]
            * (
                1
                - pulp.lpSum(
                    x_variables[(sap_index, co_index)]
                    for co_index in range(problem.co_count)
                    if (sap_index, co_index) in x_variables
                )
            )
            for sap_index in range(problem.sap_count)
        )
        model += opening_cost + fiber_cost + unconverged_penalty

        for sap_index in range(problem.sap_count):
            variables = [
                x_variables[(sap_index, co_index)]
                for co_index in range(problem.co_count)
                if (sap_index, co_index) in x_variables
            ]
            if variables:
                model += pulp.lpSum(variables) <= 1

        for (sap_index, co_index), variable in x_variables.items():
            model += variable <= y_variables[co_index]

        for co_index in range(problem.co_count):
            for dimension in range(problem.capacity_count):
                variables = [
                    problem.service_demand[dimension, sap_index]
                    * x_variables[(sap_index, co_index)]
                    for sap_index in range(problem.sap_count)
                    if (sap_index, co_index) in x_variables
                    and problem.service_demand[dimension, sap_index] > 0
                ]
                if variables:
                    model += (
                        pulp.lpSum(variables)
                        <= problem.lab_capacity[dimension, co_index]
                        * y_variables[co_index]
                    )

        for co_index in np.flatnonzero(problem.must_keep).tolist():
            model += y_variables[co_index] == 1

        for left in range(problem.co_count):
            for right in range(left + 1, problem.co_count):
                if problem.exclusive_matrix[left, right]:
                    model += y_variables[left] + y_variables[right] <= 1

        common_indices = [
            index
            for index, level in enumerate(problem.co_levels)
            if "common" in str(level).lower()
        ]
        if self.config.require_common_agg and common_indices:
            model += pulp.lpSum(y_variables[index] for index in common_indices) >= 1

        solver = pulp.PULP_CBC_CMD(
            msg=False,
            timeLimit=self.config.cbc_time_limit_seconds,
        )
        model.solve(solver)
        runtime_ms = (time.perf_counter() - started) * 1000.0
        model_status = str(pulp.LpStatus.get(model.status, model.status))
        solution_status_code = int(getattr(model, "sol_status", 0))
        solution_status = str(
            pulp.LpSolution.get(solution_status_code, solution_status_code)
        )
        proven_optimal = (
            model.status == pulp.LpStatusOptimal
            and solution_status_code == pulp.LpSolutionOptimal
        )
        if model_status in {"Infeasible", "Unbounded", "Undefined"}:
            raise RuntimeError("CBC 模型没有可行解，状态为 {}".format(model_status))
        if not proven_optimal and solution_status_code != pulp.LpSolutionIntegerFeasible:
            raise RuntimeError(
                "CBC 在时间上限内未返回整数可行解，模型状态为 {}，解状态为 {}".format(
                    model_status,
                    solution_status,
                )
            )
        status = "Optimal" if proven_optimal else "TimeLimitFeasible"

        open_mask = np.asarray(
            [
                float(y_variables[index].value() or 0.0) > 0.5
                for index in range(problem.co_count)
            ],
            dtype=bool,
        )
        assigned = np.full(problem.sap_count, -1, dtype=np.int32)
        for (sap_index, co_index), variable in x_variables.items():
            if float(variable.value() or 0.0) > 0.5:
                assigned[sap_index] = co_index
        if np.any(problem.must_keep & ~open_mask):
            raise RuntimeError("CBC 未返回完整整数可行解")
        objective_value = model.objective.value()
        return SolverResult(
            assigned_co=assigned,
            open_mask=open_mask,
            solver_name="PuLP-CBC",
            status=status,
            runtime_ms=runtime_ms,
            metadata={
                "objective_value": (
                    float(objective_value) if objective_value is not None else None
                ),
                "variable_count": len(x_variables) + len(y_variables),
                "constraint_count": len(model.constraints),
                "model_status": model_status,
                "solution_status": solution_status,
                "proven_optimal": proven_optimal,
            },
        )
