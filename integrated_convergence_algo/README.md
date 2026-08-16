# integrated_convergence_algo

面向综区业务点—机房收敛规划的独立算法包，包含：

- RCA-LS 容量感知启发式求解器；
- PuLP/CBC 精确求解器，用于小规模质量对照；
- CSV/JSON 输入适配器；
- 测试数据构造脚本；
- 统一结果评价和 CSV 输出。

## 快速开始

```powershell
python scripts/generate_test_data.py --output-dir test_data/small --sap-count 60 --co-count 8 --seed 7
$env:PYTHONPATH = "src"
python -m integrated_convergence_algo.cli --input-dir test_data/small --output-dir output --solver heuristic
python -m unittest discover -s tests -v
```

算法运行目录只输出：

- `convergence_result.csv`：每个现网业务点一行；
- `result_statistics.csv`：一行全局统计及每个机房一行负载统计。

详细设计、迭代记录和测试结果见 `docs`。

