#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""从综区规划 CSV/JSON 文件加载统一问题数据。"""

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from integrated_convergence_algo.config import (
    AlgorithmConfig,
    SAP_TYPE_ALIASES,
)
from integrated_convergence_algo.problem_data import ProblemData


class ProblemDataLoader:
    """将外部 CSV/JSON 文件转换为 ``ProblemData``。"""

    COMPUTER_FILE = "computer_lab_data.csv"
    SITE_FILE = "site_data.csv"
    RELATION_FILE = "site_lab_rel_cost_predict.csv"
    PARAM_FILE = "input_params.json"

    @classmethod
    def load(cls, input_dir: Path) -> Tuple[ProblemData, AlgorithmConfig]:
        """加载指定目录下的标准问题文件。

        Args:
            input_dir: 包含机房、业务点、成本关系和参数文件的目录。

        Returns:
            ``(ProblemData, AlgorithmConfig)`` 二元组。

        Raises:
            FileNotFoundError: 必需输入文件不存在。
            ValueError: 字段缺失、标识重复或关系引用未知对象。
        """

        input_path = Path(input_dir)
        computer_rows = cls._read_csv(input_path / cls.COMPUTER_FILE)
        site_rows = cls._read_csv(input_path / cls.SITE_FILE)
        relation_rows = cls._read_csv(input_path / cls.RELATION_FILE)
        params = cls._read_json(input_path / cls.PARAM_FILE)
        convergence_params = params.get("convergence", {})
        config = AlgorithmConfig.from_convergence_params(convergence_params)
        problem = cls._build_problem(
            computer_rows,
            site_rows,
            relation_rows,
            convergence_params,
        )
        return problem, config

    @staticmethod
    def _read_csv(path: Path) -> List[Dict[str, str]]:
        """读取 UTF-8 CSV 并规范字段名。

        Args:
            path: CSV 文件路径。

        Returns:
            字段名转为大写的行字典列表。
        """

        if not path.exists():
            raise FileNotFoundError(str(path))
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            return [
                {
                    str(key).strip().upper(): (value or "").strip()
                    for key, value in row.items()
                }
                for row in reader
            ]

    @staticmethod
    def _read_json(path: Path) -> Dict[str, Any]:
        """读取 JSON 参数文件。

        Args:
            path: JSON 文件路径。

        Returns:
            JSON 根对象。
        """

        if not path.exists():
            raise FileNotFoundError(str(path))
        with path.open("r", encoding="utf-8-sig") as stream:
            data = json.load(stream)
        if not isinstance(data, dict):
            raise ValueError("input_params.json 根节点必须为对象")
        return data

    @classmethod
    def _build_problem(
        cls,
        computer_rows: Sequence[Mapping[str, str]],
        site_rows: Sequence[Mapping[str, str]],
        relation_rows: Sequence[Mapping[str, str]],
        convergence_params: Mapping[str, Any],
    ) -> ProblemData:
        """根据标准化记录构建统一数组模型。

        Args:
            computer_rows: 机房 CSV 行。
            site_rows: 业务点 CSV 行。
            relation_rows: 业务点—机房成本关系 CSV 行。
            convergence_params: convergence 参数节。

        Returns:
            完成校验的 ``ProblemData``。
        """

        if not computer_rows or not site_rows:
            raise ValueError("机房和业务点文件均不得为空")

        co_ids = [cls._required(row, "CUSTOMER_SITE_ID") for row in computer_rows]
        sap_ids = [cls._required(row, "CUSTOMER_SITE_ID") for row in site_rows]
        cls._ensure_unique(co_ids, "机房")
        cls._ensure_unique(sap_ids, "业务点")
        co_index = {value: index for index, value in enumerate(co_ids)}
        sap_index = {value: index for index, value in enumerate(sap_ids)}

        co_names = [row.get("ROOM_NAME") or co_id for row, co_id in zip(computer_rows, co_ids)]
        co_levels = [row.get("LEVEL", "") for row in computer_rows]
        co_longitudes = np.asarray([cls._float(row, ("LONGITUDE",), 0.0) for row in computer_rows])
        co_latitudes = np.asarray([cls._float(row, ("LATITUDE",), 0.0) for row in computer_rows])
        co_admin_strict = np.asarray([row.get("ADMIN_STRICT", "") for row in computer_rows], dtype=object)
        zone_id = computer_rows[0].get("ZONE_ID", "")
        co_open_cost = np.asarray(
            [cls._float(row, ("COST",), 0.0) for row in computer_rows],
            dtype=np.float64,
        )
        must_keep = np.asarray(
            [cls._bool(row.get("MUST_KEEP", "0")) for row in computer_rows],
            dtype=bool,
        )
        lab_capacity = np.asarray(
            [
                [cls._float(row, ("BASE_CAPACITY",), 0.0) for row in computer_rows],
                [cls._float(row, ("CAPACITY_2",), 0.0) for row in computer_rows],
                [cls._float(row, ("CAPACITY_3",), 0.0) for row in computer_rows],
                [cls._float(row, ("HOME_CAPACITY",), 0.0) for row in computer_rows],
                [cls._float(row, ("ENTER_CAPACITY",), 0.0) for row in computer_rows],
            ],
            dtype=np.float64,
        )

        raw_types = [cls._required(row, "TYPE").lower() for row in site_rows]
        try:
            sap_types = [SAP_TYPE_ALIASES[value] for value in raw_types]
        except KeyError as error:
            raise ValueError("未知业务点 TYPE: {}".format(error.args[0])) from error
        sap_names = [row.get("SAP_NAME") or sap_id for row, sap_id in zip(site_rows, sap_ids)]
        sap_longitudes = np.asarray([cls._float(row, ("LONGITUDE",), 0.0) for row in site_rows])
        sap_latitudes = np.asarray([cls._float(row, ("LATITUDE",), 0.0) for row in site_rows])
        sap_admin_strict = np.asarray([row.get("ADMIN_STRICT", "") for row in site_rows], dtype=object)
        service_demand = np.zeros((5, len(site_rows)), dtype=np.float64)
        for index, (row, raw_type, sap_type) in enumerate(
            zip(site_rows, raw_types, sap_types)
        ):
            cls._fill_service_demand(
                service_demand,
                index,
                row,
                raw_type,
                sap_type,
            )

        benefit_defaults = convergence_params.get("potential_sap_benefit", {})
        punish_cost = np.asarray(
            [
                cls._punish_cost(row, raw_type, benefit_defaults)
                for row, raw_type in zip(site_rows, raw_types)
            ],
            dtype=np.float64,
        )

        cost_matrix = np.full(
            (len(site_rows), len(computer_rows)),
            np.inf,
            dtype=np.float64,
        )
        distance_matrix = np.zeros_like(cost_matrix, dtype=bool)
        for row in relation_rows:
            sap_id = cls._first(row, ("SOURCE_SITE_ID", "SAP_ID", "CUSTOMER_SITE_ID"))
            co_id = cls._first(row, ("SINK_SITE_ID", "CO_ID", "EQUIPMENT_ROOM_ID"))
            if sap_id not in sap_index:
                raise ValueError("成本关系引用未知业务点: {}".format(sap_id))
            if co_id not in co_index:
                raise ValueError("成本关系引用未知机房: {}".format(co_id))
            cost = cls._float(
                row,
                ("COST", "PREDICT_COST", "COST_PREDICT", "DISTANCE"),
                np.inf,
            )
            reachable = cls._bool(row.get("IS_REACHABLE", "1")) and np.isfinite(cost)
            i = sap_index[sap_id]
            j = co_index[co_id]
            if cost < cost_matrix[i, j]:
                cost_matrix[i, j] = cost
                distance_matrix[i, j] = reachable

        exclusive_matrix = np.zeros(
            (len(computer_rows), len(computer_rows)),
            dtype=bool,
        )
        for pair in convergence_params.get("lab_exclusive_pairs", []):
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("lab_exclusive_pairs 每项必须包含两个机房ID")
            left, right = pair
            if left not in co_index or right not in co_index:
                raise ValueError("互斥关系引用未知机房: {}".format(pair))
            exclusive_matrix[co_index[left], co_index[right]] = True
            exclusive_matrix[co_index[right], co_index[left]] = True

        return ProblemData(
            sap_ids=np.asarray(sap_ids, dtype=object),
            sap_names=np.asarray(sap_names, dtype=object),
            sap_types=np.asarray(sap_types, dtype=object),
            sap_longitudes=sap_longitudes,
            sap_latitudes=sap_latitudes,
            sap_admin_strict=sap_admin_strict,
            co_ids=np.asarray(co_ids, dtype=object),
            co_names=np.asarray(co_names, dtype=object),
            co_levels=np.asarray(co_levels, dtype=object),
            co_longitudes=co_longitudes,
            co_latitudes=co_latitudes,
            co_admin_strict=co_admin_strict,
            zone_id=zone_id,
            cost_matrix=cost_matrix,
            distance_matrix=distance_matrix,
            service_demand=service_demand,
            lab_capacity=lab_capacity,
            punish_cost=punish_cost,
            co_open_cost=co_open_cost,
            must_keep=must_keep,
            exclusive_matrix=exclusive_matrix,
            metadata={"convergence_params": dict(convergence_params)},
        )

    @classmethod
    def _fill_service_demand(
        cls,
        demand: np.ndarray,
        index: int,
        row: Mapping[str, str],
        raw_type: str,
        sap_type: str,
    ) -> None:
        """将单行 site_data 字段映射为五维容量需求。

        Args:
            demand: 待写入的 ``(5, N)`` 需求矩阵。
            index: 当前业务点索引。
            row: site_data.csv 行。
            raw_type: 原始 TYPE 字段。
            sap_type: 规范化后的 toc、toh 或 tob。
        """

        user_number = cls._float(row, ("USER_NUMBER",), 0.0)
        if sap_type == "toh":
            demand[3, index] = cls._float(row, ("HOME_DEMAND",), user_number)
        elif sap_type == "tob":
            demand[4, index] = cls._float(row, ("ENTER_DEMAND",), user_number)
        else:
            explicit_columns = (
                "BASE_DEMAND",
                "BASE_DEMAND_2",
                "BASE_DEMAND_3",
            )
            has_explicit = any(row.get(column, "") != "" for column in explicit_columns)
            if has_explicit:
                for dimension, column in enumerate(explicit_columns):
                    demand[dimension, index] = cls._float(row, (column,), 0.0)
            elif raw_type == "base_station_2":
                demand[1, index] = user_number
            elif raw_type == "base_station_3":
                demand[2, index] = user_number
            else:
                demand[0, index] = user_number

    @classmethod
    def _punish_cost(
        cls,
        row: Mapping[str, str],
        raw_type: str,
        defaults: Mapping[str, Any],
    ) -> float:
        """读取业务点惩罚，缺失时使用参数中的类型默认值。

        Args:
            row: site_data.csv 行。
            raw_type: 原始业务类型。
            defaults: 参数中的类型默认收益/惩罚映射。

        Returns:
            非负未收敛惩罚。
        """

        if row.get("PUNISH_COST", "") != "":
            return cls._float(row, ("PUNISH_COST",), 0.0)
        default = defaults.get(raw_type)
        if default is None and raw_type.startswith("base_station"):
            default = defaults.get("base_station")
        return float(default if default is not None else 100000.0)

    @staticmethod
    def _required(row: Mapping[str, str], key: str) -> str:
        """读取必填字符串字段。"""

        value = row.get(key, "")
        if value == "":
            raise ValueError("缺少必填字段 {}".format(key))
        return value

    @staticmethod
    def _first(row: Mapping[str, str], keys: Sequence[str]) -> str:
        """读取多个候选字段中的第一个非空值。"""

        for key in keys:
            value = row.get(key, "")
            if value != "":
                return value
        raise ValueError("缺少字段，候选项为 {}".format(keys))

    @staticmethod
    def _float(
        row: Mapping[str, str],
        keys: Sequence[str],
        default: float,
    ) -> float:
        """从候选字段读取浮点数。"""

        for key in keys:
            value = row.get(key, "")
            if value != "":
                return float(value)
        return float(default)

    @staticmethod
    def _bool(value: str) -> bool:
        """将常见 CSV 布尔文本转换为布尔值。"""

        return str(value).strip().lower() in {"1", "true", "yes", "y"}

    @staticmethod
    def _ensure_unique(values: Sequence[str], label: str) -> None:
        """校验标识列表不存在重复值。"""

        if len(set(values)) != len(values):
            raise ValueError("{}标识存在重复值".format(label))
