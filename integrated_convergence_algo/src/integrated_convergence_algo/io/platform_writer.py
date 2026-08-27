#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""面向 zone_planning_visual 的方案目录与文件输出。"""

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence

from integrated_convergence_algo.evaluation import EvaluationReport
from integrated_convergence_algo.problem_data import ProblemData
from integrated_convergence_algo.solution import SolverResult


class PlatformResultWriter:
    """把统一求解结果转换为可视化平台的 ``solutionX`` 格式。"""

    @classmethod
    def write_solution(
        cls,
        solution_dir: Path,
        problem: ProblemData,
        result: SolverResult,
        report: EvaluationReport,
        algorithm_name: str,
    ) -> Dict[str, Any]:
        """写出单个可视化方案需要的五个文件。

        Args:
            solution_dir: ``output/solutionX`` 目录。
            problem: 统一问题数据。
            result: 求解器结果。
            report: 已独立校验的评价报告。
            algorithm_name: 平台详情中展示的算法名称。

        Returns:
            同时写入 ``algo_result.json`` 的指标对象。
        """

        target = Path(solution_dir)
        target.mkdir(parents=True, exist_ok=True)
        district_code = cls._district_code(problem)
        district_name = cls._district_name(problem)
        cls._write_result(
            target / "result.csv",
            problem,
            result,
            report,
            algorithm_name,
            district_name,
        )
        cls._write_solution_mapping(
            target / "solution.csv",
            district_code,
            district_name,
            algorithm_name,
        )
        cls._write_bearing_rate(
            target / "equipment_room_bearing_rate.csv",
            problem,
            result,
            report,
            algorithm_name,
            district_name,
        )
        cls._write_json(target / "new_co_location.json", [])
        payload = cls.build_algorithm_result(report, algorithm_name)
        cls._write_json(target / "algo_result.json", payload)
        return payload

    @staticmethod
    def build_algorithm_result(
        report: EvaluationReport,
        algorithm_name: str,
    ) -> Dict[str, Any]:
        """构造平台方案指标 JSON。

        Args:
            report: 求解结果评价报告。
            algorithm_name: 算法展示名。

        Returns:
            包含总成本及成本分项的指标对象。
        """

        metrics = report.global_metrics
        names = [
            "site_select_cost",
            "unconverged_penalty",
            "fiber_cost",
            "co_open_cost",
            "converged_sap_count",
            "open_co_count",
            "runtime_ms",
        ]
        values = [
            metrics["total_cost"],
            metrics["unconverged_penalty"],
            metrics["fiber_cost"],
            metrics["co_open_cost"],
            metrics["converged_sap_count"],
            metrics["open_co_count"],
            metrics["runtime_ms"],
        ]
        return {
            "algorithm_name": algorithm_name,
            "solver_status": metrics["status"],
            "objectives": values,
            "objective_name_list": names,
            "constraints": [0],
            "constraint_name_list": ["HARD_CONSTRAINT_VIOLATION"],
        }

    @classmethod
    def write_snapshot_metadata(
        cls,
        output_dir: Path,
        algorithm_results: Sequence[Dict[str, Any]],
    ) -> None:
        """写出平台 output 快照的状态和方案列表。

        Args:
            output_dir: 平台 ``output`` 目录。
            algorithm_results: 按 ``solution1``、``solution2`` 顺序排列的指标。
        """

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        cls._write_json(
            output_path / "status.json",
            {"status": "finished the task!!!", "code": "8003", "progress": 100},
        )
        cls._write_json(
            output_path / "algo_result_list.json",
            {"algorithm_result_list": list(algorithm_results)},
        )

    @classmethod
    def _write_result(
        cls,
        path: Path,
        problem: ProblemData,
        result: SolverResult,
        report: EvaluationReport,
        algorithm_name: str,
        district_name: str,
    ) -> None:
        """写出平台核心业务点分配表。"""

        rows: List[Dict[str, Any]] = []
        fiber_price = float(
            problem.metadata.get("convergence_params", {}).get(
                "fiber_cost_per_km",
                10000.0,
            )
        )
        for sap_index, assignment_metric in enumerate(report.assignment_metrics):
            co_index = int(result.assigned_co[sap_index])
            converged = co_index >= 0
            fiber_cost = (
                float(problem.cost_matrix[sap_index, co_index])
                if converged
                else 0.0
            )
            distance_m = (
                fiber_cost / fiber_price * 1000.0
                if converged and fiber_price > 0
                else ""
            )
            rows.append({
                "SOURCE_SITE_ID": problem.sap_ids[sap_index],
                "SAP_NAME": problem.sap_names[sap_index],
                "SINK_SITE_ID": problem.co_ids[co_index] if converged else "",
                "ROOM_NAME": problem.co_names[co_index] if converged else "",
                "CLUSTER_ID": district_name,
                "NON_CONVERGENCE_REASON": (
                    "" if converged else assignment_metric["non_convergence_reason"]
                ),
                "NON_CONVERGENCE_CO": "",
                "COST_MISSING_CO": "",
                "DISTANCE": round(float(distance_m), 3) if converged else "",
                "ALGORITHM": algorithm_name,
                "IS_OPEN": int(converged and result.open_mask[co_index]),
                "FIBER_COST": fiber_cost,
                "CANDIDATE_RANK": assignment_metric["candidate_rank"],
                "NEAR_TIER": assignment_metric["near_tier"],
            })
        cls._write_csv(path, rows)

    @classmethod
    def _write_solution_mapping(
        cls,
        path: Path,
        district_code: str,
        district_name: str,
        algorithm_name: str,
    ) -> None:
        """写出行政区 Polygon 到 Cluster 的方案映射。"""

        cls._write_csv(path, [{
            "polygon_id": district_code,
            "cluster_name": district_name,
            "solution": 0,
            "algorithm": algorithm_name,
        }])

    @classmethod
    def _write_bearing_rate(
        cls,
        path: Path,
        problem: ProblemData,
        result: SolverResult,
        report: EvaluationReport,
        algorithm_name: str,
        district_name: str,
    ) -> None:
        """写出平台可识别的 TOB/TOH/TOC 承载率。"""

        rows: List[Dict[str, Any]] = []
        for co_index, room in enumerate(report.room_metrics):
            toc_load = max(
                float(room["toc_base_load_rate"]),
                float(room["toc_base_2_load_rate"]),
                float(room["toc_base_3_load_rate"]),
            )
            rows.append({
                "机房ID": problem.co_ids[co_index],
                "综区ID": district_name,
                "TOB当前承载率": room["tob_enterprise_load_rate"],
                "TOB潜在承载率": 0.0,
                "TOH当前承载率": room["toh_home_load_rate"],
                "TOH潜在承载率": 0.0,
                "TOC当前承载率": toc_load,
                "TOC潜在承载率": 0.0,
                "潜在收入": 0.0,
                "是否开启": int(result.open_mask[co_index]),
                "收敛业务点数": room["converged_sap_count"],
                "机房名称": problem.co_names[co_index],
                "算法": algorithm_name,
            })
        cls._write_csv(path, rows)

    @staticmethod
    def _district_code(problem: ProblemData) -> str:
        """读取数据集行政区划代码。"""

        metadata = problem.metadata.get("convergence_params", {}).get(
            "dataset_metadata",
            {},
        )
        return str(metadata.get("district_code", problem.zone_id))

    @staticmethod
    def _district_name(problem: ProblemData) -> str:
        """读取数据集行政区名称。"""

        metadata = problem.metadata.get("convergence_params", {}).get(
            "dataset_metadata",
            {},
        )
        if metadata.get("district_name"):
            return str(metadata["district_name"])
        admin = str(problem.sap_admin_strict[0])
        return admin.rsplit("/", 1)[-1] if admin else problem.zone_id

    @staticmethod
    def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
        """以 UTF-8 BOM 写出非空平台 CSV。"""

        if not rows:
            raise ValueError("平台 CSV 不得为空: {}".format(path.name))
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        """以 UTF-8 写出平台 JSON。"""

        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
