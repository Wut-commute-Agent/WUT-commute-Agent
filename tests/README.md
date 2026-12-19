# tests · 集成/黄金用例

- `test_planner_cases.py`：**12 条**端到端用例，直接调真实 `planner-cpp/build/planner_cli.exe` + 真实图；覆盖：
  - 爱特楼→学海楼：仅步行、途经工大路、waypoints/steps 正确；
  - 爱特楼→博学主楼 `arrive_by 08:00`：晴天步行 best + 鉴湖线备选；雨天（注入 rain 天气）叮叮车反超；`least_walk` 晴天也选公交；
  - `include_modes=["walk"]` / `["campus_bus"]`；
  - 跨校区 鉴湖→马房山图书馆（无 8 小时等车垃圾候选）；
  - 工作日 东院教四楼→管理学院 校园巴士（周中动态选日期；周末自动 skip）；
  - 无 deadline → `probability=null, level="unknown"`；
  - 不可达 → `NO_ROUTE/DEADLINE_INFEASIBLE + fastest_partial`；
  - 错误：同点 / 未知节点 / 缺字段。
- 运行（仓库根目录）：

```powershell
pwsh planner-cpp/build.ps1
python -m unittest discover -s tests -p 'test_*.py' -v
```

> 时间相关用例用**相对当前时间**（明天/下一个工作日/now+2min），避免固定日期过期。
> 请求/响应的结构化黄金样例见 [`contract/v0.2/examples/`](../contract/v0.2/examples/README.md)。

更细的算法/概率单测在 `tools/test_planner_reference.py`（65 条）；双跑一致性在 `tools/verify_planner_consistency.py`（55 用例）；智能体离线单测在 `agent/tests/`（236 条）。
