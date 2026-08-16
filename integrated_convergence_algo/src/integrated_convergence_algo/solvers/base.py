#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""求解器抽象接口。"""

from abc import ABC, abstractmethod

from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult


class ConvergenceSolver(ABC):
    """业务点收敛求解器统一接口。"""

    @abstractmethod
    def solve(self, problem: ProblemData) -> SolverResult:
        """求解机房开启和业务点分配。

        Args:
            problem: 已完成校验的统一问题数据。

        Returns:
            包含机房开启和业务点分配的求解结果。
        """

        raise NotImplementedError

