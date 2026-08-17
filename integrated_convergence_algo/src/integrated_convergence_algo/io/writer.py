#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""最终算法结果 CSV 输出。"""

import csv
from pathlib import Path
from typing import Any, Dict, List

from integrated_convergence_algo.evaluation import EvaluationReport
from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult


class ResultWriter:
    """只写出最终收敛关系和统一结果统计两个 CSV。"""

    CONVERGENCE_FILE = "convergence_result.csv"
    STATISTICS_FILE = "result_statistics.csv"

    @classmethod
    def write(
        cls,
        output_dir: Path,
        problem: ProblemData,
        result: SolverResult,
        report: EvaluationReport,
        prefix: str = "",
    ) -> None:
        """写出最终两个 CSV 文件。

        Args:
            output_dir: 结果目录，不存在时自动创建。
            problem: 统一问题数据。
            result: 求解结果。
            report: 已校验的评价报告。
            prefix: 可选文件名前缀，例如 ``rca_ls_`` 或 ``cbc_``。
        """

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        cls._write_convergence(
            output_path / (prefix + cls.CONVERGENCE_FILE),
            problem,
            result,
            report,
        )
        cls._write_statistics(output_path / (prefix + cls.STATISTICS_FILE), report)

    @staticmethod
    def _write_convergence(
        path: Path,
        problem: ProblemData,
        result: SolverResult,
        report: EvaluationReport,
    ) -> None:
        """写出每个业务点一行的最终收敛关系。"""

        fields = [
            "sap_id",
            "sap_name",
            "sap_type",
            "sap_longitude",
            "sap_latitude",
            "Admin_strict",
            "co_id",
            "co_name",
            "co_longitude",
            "co_latitude",
            "converged",
            "fiber_cost",
            "candidate_rank",
            "near_tier",
            "non_convergence_reason",
        ]
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for sap_index, assignment_metric in enumerate(report.assignment_metrics):
                co_index = int(result.assigned_co[sap_index])
                row: Dict[str, Any] = {
                    "sap_id": problem.sap_ids[sap_index],
                    "sap_name": problem.sap_names[sap_index],
                    "sap_type": problem.sap_types[sap_index],
                    "sap_longitude": problem.sap_longitudes[sap_index],
                    "sap_latitude": problem.sap_latitudes[sap_index],
                    "Admin_strict": problem.sap_admin_strict[sap_index],
                    "co_id": problem.co_ids[co_index] if co_index >= 0 else "",
                    "co_name": problem.co_names[co_index] if co_index >= 0 else "",
                    "co_longitude": problem.co_longitudes[co_index] if co_index >= 0 else "",
                    "co_latitude": problem.co_latitudes[co_index] if co_index >= 0 else "",
                    "converged": int(co_index >= 0),
                    "fiber_cost": (
                        float(problem.cost_matrix[sap_index, co_index])
                        if co_index >= 0
                        else 0.0
                    ),
                    **assignment_metric,
                }
                writer.writerow(row)

    @staticmethod
    def _write_statistics(path: Path, report: EvaluationReport) -> None:
        """写出一行全局统计及每个机房一行负载统计。"""

        global_fields = list(report.global_metrics.keys())
        room_fields: List[str] = []
        for record in report.room_metrics:
            for key in record.keys():
                if key not in room_fields:
                    room_fields.append(key)
        fields = ["record_type"] + global_fields + room_fields
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerow({"record_type": "GLOBAL", **report.global_metrics})
            for room_record in report.room_metrics:
                writer.writerow({"record_type": "CO", **room_record})
