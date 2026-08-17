#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""算法命令行入口。"""

import argparse
from pathlib import Path
from typing import Optional, Sequence

from integrated_convergence_algo.evaluation import SolutionEvaluator
from integrated_convergence_algo.io import ProblemDataLoader, ResultWriter
from integrated_convergence_algo.solvers import CbcSolver, RcaLsSolver


def build_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器。

    Returns:
        已配置输入目录、输出目录和求解器参数的解析器。
    """

    parser = argparse.ArgumentParser(description="业务点选站收敛规划")
    parser.add_argument("--input-dir", required=True, type=Path, help="输入文件目录")
    parser.add_argument("--output-dir", required=True, type=Path, help="最终结果目录")
    parser.add_argument(
        "--solver",
        choices=("heuristic", "cbc"),
        default="heuristic",
        help="求解器类型",
    )
    parser.add_argument("--output-prefix", default="", help="输出文件名前缀")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """加载数据、运行求解器并写出最终 CSV。

    Args:
        argv: 可选命令行参数；为空时读取进程参数。

    Returns:
        成功时返回 0。
    """

    args = build_parser().parse_args(argv)
    problem, config = ProblemDataLoader.load(args.input_dir)
    solver = CbcSolver(config) if args.solver == "cbc" else RcaLsSolver(config)
    result = solver.solve(problem)
    report = SolutionEvaluator.evaluate(problem, result)
    ResultWriter.write(args.output_dir, problem, result, report, prefix=args.output_prefix)
    print(
        "solver={solver}, status={status}, total_cost={cost:.3f}, runtime_ms={runtime:.3f}".format(
            solver=result.solver_name,
            status=result.status,
            cost=report.global_metrics["total_cost"],
            runtime=result.runtime_ms,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
