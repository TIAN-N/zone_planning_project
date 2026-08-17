#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""在同一输入与同一目标下对比 RCA-LS 和 120 秒 CBC 结果。"""

import argparse
import csv
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from integrated_convergence_algo.evaluation import EvaluationReport, SolutionEvaluator
from integrated_convergence_algo.io import ProblemDataLoader, ResultWriter
from integrated_convergence_algo.solvers import CbcSolver, RcaLsSolver


def build_parser() -> argparse.ArgumentParser:
    """创建求解器对比命令行解析器。

    Returns:
        命令行参数解析器。
    """

    parser = argparse.ArgumentParser(description="对比 RCA-LS 与 CBC 120 秒结果")
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser


def run_comparison(input_dir: Path, output_dir: Path) -> Dict[str, Any]:
    """运行两个求解器并写出前缀结果和差异统计。

    Args:
        input_dir: 同一组标准输入文件目录。
        output_dir: 对比输出目录。

    Returns:
        写入 ``solver_comparison.csv`` 的单行指标。
    """

    problem, config = ProblemDataLoader.load(input_dir)
    heuristic_result = RcaLsSolver(config).solve(problem)
    heuristic_report = SolutionEvaluator.evaluate(problem, heuristic_result)
    ResultWriter.write(output_dir, problem, heuristic_result, heuristic_report, prefix="rca_ls_")

    cbc_result = CbcSolver(config).solve(problem)
    cbc_report = SolutionEvaluator.evaluate(problem, cbc_result)
    ResultWriter.write(output_dir, problem, cbc_result, cbc_report, prefix="cbc_")
    comparison = _comparison_row(heuristic_report, cbc_report)
    _write_comparison(output_dir / "solver_comparison.csv", comparison)
    return comparison


def _comparison_row(heuristic: EvaluationReport, cbc: EvaluationReport) -> Dict[str, Any]:
    """计算目标 gap、分项差值与运行耗时差异。"""

    h = heuristic.global_metrics
    c = cbc.global_metrics
    cbc_total = float(c["total_cost"])
    denominator = max(abs(cbc_total), 1e-9)
    return {
        "comparison_basis": "CBC_120S_RESULT",
        "cbc_status": c["status"],
        "cbc_is_proven_optimal": int(str(c["status"]).lower() == "optimal"),
        "rca_ls_total_cost": h["total_cost"],
        "cbc_total_cost": cbc_total,
        "objective_gap_pct": (float(h["total_cost"]) - cbc_total) / denominator * 100.0,
        "fiber_cost_difference": float(h["fiber_cost"]) - float(c["fiber_cost"]),
        "co_open_cost_difference": float(h["co_open_cost"]) - float(c["co_open_cost"]),
        "unconverged_penalty_difference": float(h["unconverged_penalty"]) - float(c["unconverged_penalty"]),
        "converged_sap_count_difference": int(h["converged_sap_count"]) - int(c["converged_sap_count"]),
        "rca_ls_runtime_ms": h["runtime_ms"],
        "cbc_runtime_ms": c["runtime_ms"],
    }


def _write_comparison(path: Path, row: Dict[str, Any]) -> None:
    """把单行对比指标写为 UTF-8 CSV。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row.keys()))
        writer.writeheader()
        writer.writerow(row)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数并执行求解器对比。"""

    args = build_parser().parse_args(argv)
    comparison = run_comparison(args.input_dir, args.output_dir)
    print("CBC 120秒基准 gap={:.6f}%".format(float(comparison["objective_gap_pct"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
