#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""运行四个规模、多随机种子的RCA-LS与CBC 120秒质量回归。"""

import argparse
import csv
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from integrated_convergence_algo.evaluation import SolutionEvaluator
from integrated_convergence_algo.io import ProblemDataLoader
from integrated_convergence_algo.solvers import CbcSolver, RcaLsSolver
from scripts.build_guangzhou_benchmark_datasets import DATASET_SPECS, DatasetSpec
from scripts.generate_test_data import generate_dataset


def build_parser() -> argparse.ArgumentParser:
    """创建多种子质量回归命令行解析器。

    Returns:
        命令行参数解析器。
    """

    parser = argparse.ArgumentParser(description="运行RCA-LS多种子质量回归")
    parser.add_argument("--output-root", type=Path, default=Path("dataset/quality_regression"))
    parser.add_argument("--seed-count", type=int, default=10)
    parser.add_argument("--cbc-time-limit", type=float, default=120.0)
    parser.add_argument(
        "--boundary-geojson",
        type=Path,
        default=Path("../zone_planning_visual/frontend/data/guangzhou-districts.geojson"),
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--scales",
        nargs="+",
        default=None,
        help="仅运行指定测试规格名称；默认运行全部四种规模",
    )
    parser.add_argument(
        "--refresh-heuristic",
        action="store_true",
        help="复用已保存的CBC结果，仅刷新RCA-LS结果和gap",
    )
    return parser


def run_regression(
    output_root: Path,
    seed_count: int,
    cbc_time_limit: float,
    boundary_geojson: Path,
    resume: bool = False,
    refresh_heuristic: bool = False,
    scales: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """生成多种子数据并执行统一目标的双求解器对比。

    Args:
        output_root: 回归输入和汇总结果目录。
        seed_count: 每个规模的随机种子数量。
        cbc_time_limit: 每个场景CBC时间上限，单位秒。
        boundary_geojson: 广州行政区边界GeoJSON。
        resume: 是否跳过汇总文件中已完成的规模—种子组合。
        refresh_heuristic: 是否复用CBC结果，仅重新运行RCA-LS。
        scales: 可选的测试规格名称白名单。

    Returns:
        全部已完成场景的汇总行。

    Raises:
        ValueError: 种子数量或CBC时限不为正。
    """

    if seed_count <= 0 or cbc_time_limit <= 0:
        raise ValueError("seed_count和cbc_time_limit必须为正数")
    output_path = Path(output_root)
    output_path.mkdir(parents=True, exist_ok=True)
    summary_path = output_path / "benchmark_summary.csv"
    rows = _read_summary(summary_path) if resume else []
    if refresh_heuristic:
        if not rows:
            raise ValueError("refresh_heuristic要求已有benchmark_summary.csv")
        return _refresh_heuristic_rows(output_path, summary_path, rows)
    completed: Set[Tuple[str, int]] = {
        (str(row["scale_name"]), int(row["seed"]))
        for row in rows
    }
    selected_specs = _select_specs(scales)
    total_cases = len(selected_specs) * seed_count
    case_number = len(completed)
    for spec in selected_specs:
        for seed_offset in range(seed_count):
            seed = spec.seed + seed_offset
            key = (spec.name, seed)
            if key in completed:
                continue
            case_number += 1
            case_name = "{}_seed{:03d}".format(spec.name, seed)
            input_dir = output_path / case_name / "input"
            _generate_case(spec, seed, input_dir, boundary_geojson)
            problem, config = ProblemDataLoader.load(input_dir)
            config = replace(config, cbc_time_limit_seconds=cbc_time_limit)
            heuristic = RcaLsSolver(config).solve(problem)
            heuristic_report = SolutionEvaluator.evaluate(problem, heuristic)
            cbc = CbcSolver(config).solve(problem)
            cbc_report = SolutionEvaluator.evaluate(problem, cbc)
            heuristic_cost = float(heuristic_report.global_metrics["total_cost"])
            cbc_cost = float(cbc_report.global_metrics["total_cost"])
            gap_pct = (heuristic_cost - cbc_cost) / max(abs(heuristic_cost), 1e-9) * 100.0
            row = {
                "scale_name": spec.name,
                "seed": seed,
                "co_count": spec.co_count,
                "sap_count": spec.sap_count,
                "capacity_ratio_target": spec.capacity_ratio,
                "rca_ls_total_cost": heuristic_cost,
                "cbc_total_cost": cbc_cost,
                "gap_pct": gap_pct,
                "rca_ls_runtime_ms": heuristic.runtime_ms,
                "cbc_runtime_ms": cbc.runtime_ms,
                "cbc_status": cbc.status,
                "rca_ls_converged": heuristic_report.global_metrics["converged_sap_count"],
                "cbc_converged": cbc_report.global_metrics["converged_sap_count"],
                "quality_pass": int(gap_pct <= 1.0 + 1e-9),
                "runtime_pass": int(heuristic.runtime_ms <= 500.0 + 1e-9),
            }
            rows.append(row)
            _write_summary(summary_path, rows)
            print(
                "[{}/{}] {} gap={:.6f}% RCA-LS={:.3f}ms CBC={}".format(
                    case_number,
                    total_cases,
                    case_name,
                    gap_pct,
                    heuristic.runtime_ms,
                    cbc.status,
                ),
                flush=True,
            )
    return rows


def _select_specs(scales: Optional[Sequence[str]]) -> List[DatasetSpec]:
    """按名称筛选需要回归的测试规格。

    Args:
        scales: 测试规格名称白名单；为空时返回全部规格。

    Returns:
        保持正式规格顺序的测试规格列表。

    Raises:
        ValueError: 指定了不存在的测试规格名称。
    """

    if not scales:
        return list(DATASET_SPECS)
    requested = set(scales)
    available = {spec.name for spec in DATASET_SPECS}
    unknown = requested - available
    if unknown:
        raise ValueError("未知测试规格: {}".format(", ".join(sorted(unknown))))
    return [spec for spec in DATASET_SPECS if spec.name in requested]


def _refresh_heuristic_rows(
    output_root: Path,
    summary_path: Path,
    rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """复用已保存的CBC结果刷新启发式成本、耗时和gap。"""

    for index, row in enumerate(rows, start=1):
        case_name = "{}_seed{:03d}".format(row["scale_name"], int(row["seed"]))
        problem, config = ProblemDataLoader.load(output_root / case_name / "input")
        heuristic = RcaLsSolver(config).solve(problem)
        report = SolutionEvaluator.evaluate(problem, heuristic)
        heuristic_cost = float(report.global_metrics["total_cost"])
        cbc_cost = float(row["cbc_total_cost"])
        gap_pct = (heuristic_cost - cbc_cost) / max(abs(heuristic_cost), 1e-9) * 100.0
        row.update({
            "rca_ls_total_cost": heuristic_cost,
            "gap_pct": gap_pct,
            "rca_ls_runtime_ms": heuristic.runtime_ms,
            "rca_ls_converged": report.global_metrics["converged_sap_count"],
            "quality_pass": int(gap_pct <= 1.0 + 1e-9),
            "runtime_pass": int(heuristic.runtime_ms <= 500.0 + 1e-9),
        })
        _write_summary(summary_path, rows)
        print(
            "[{}/{}] {} gap={:.6f}% RCA-LS={:.3f}ms".format(
                index,
                len(rows),
                case_name,
                gap_pct,
                heuristic.runtime_ms,
            ),
            flush=True,
        )
    return rows


def _generate_case(
    spec: DatasetSpec,
    seed: int,
    input_dir: Path,
    boundary_geojson: Path,
) -> None:
    """按正式基准规格生成一个随机种子场景。"""

    generate_dataset(
        output_dir=input_dir,
        sap_count=spec.sap_count,
        co_count=spec.co_count,
        seed=seed,
        district=spec.district,
        feature=spec.feature,
        ratio_2h=1.0,
        ratio_2c=0.0,
        ratio_2b=0.0,
        max_convergence_km=10.0,
        fiber_cost_per_km=10000.0,
        capacity_ratio_min=1.0,
        capacity_ratio_max=1.5,
        boundary_geojson=boundary_geojson,
        compact_radius_km=spec.compact_radius_km,
        site_spread_km=spec.site_spread_km,
        target_capacity_ratio=spec.capacity_ratio,
        fixed_home_capacity=spec.fixed_home_capacity,
        spatial_layout=spec.spatial_layout,
    )


def _read_summary(path: Path) -> List[Dict[str, Any]]:
    """读取已有回归汇总，文件不存在时返回空列表。"""

    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_summary(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    """覆盖写出当前全部回归汇总行。"""

    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """解析参数并执行多种子质量回归。"""

    args = build_parser().parse_args(argv)
    rows = run_regression(
        args.output_root,
        args.seed_count,
        args.cbc_time_limit,
        args.boundary_geojson,
        args.resume,
        args.refresh_heuristic,
        args.scales,
    )
    failed = [
        row for row in rows
        if int(row["quality_pass"]) != 1 or int(row["runtime_pass"]) != 1
    ]
    print("完成{}个场景，失败{}个".format(len(rows), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
