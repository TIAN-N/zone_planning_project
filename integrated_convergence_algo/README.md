# integrated_convergence_algo

面向综区业务点—机房收敛规划的独立算法包，包含：

- RCA-LS 容量感知启发式求解器；
- PuLP/CBC 精确求解器，用于小规模质量对照；
- CSV/JSON 输入适配器；
- 测试数据构造脚本；
- 统一结果评价和 CSV 输出。

## 快速开始

```powershell
python scripts/generate_test_data.py --output-dir dataset/test1_6_60_yuexiu_dense/input --sap-count 60 --co-count 6 --district yuexiu --ratio-2h 1
$env:PYTHONPATH = "src;."
python scripts/run_solver_comparison.py --input-dir dataset/test1_6_60_yuexiu_dense/input --output-dir dataset/test1_6_60_yuexiu_dense/output
python scripts/validate_datasets.py --dataset-root dataset
python -m unittest discover -s tests -v
```

单算法运行输出两个文件；双求解器对比通过 `rca_ls_` 和 `cbc_` 前缀区分，并增加 `solver_comparison.csv`。`dataset/` 已加入 `.gitignore`，不会提交 Git。

- `convergence_result.csv`：每个现网业务点一行；
- `result_statistics.csv`：一行全局统计及每个机房一行负载统计。

详细设计、迭代记录和测试结果见 `docs`。
