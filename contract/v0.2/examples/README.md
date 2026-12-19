# 契约 v0.2 样例（真实 planner_cli 生成）

> 由 2026-12-19 23:41 的 `planner-cpp/build/planner_cli.exe` + `data/graph.campus-mm.json` 实际运行生成。
> 时间是**生成时快照**：`depart_now` 的出发时刻、`generated_at`、天气会随运行时刻不同；结构与语义是契约依据。
> `resp-04` 的 deadline（2026-12-19T23:50）只在生成时有效；重跑请改成未来 2 分钟内的 deadline。

| 请求 | 响应 | 要点 |
| --- | --- | --- |
| `req-01-arrive-by.json` | `resp-01-arrive-by.json` | 爱特楼→博学主楼 `arrive_by 2026-12-20T08:00`，无天气（晴好）。best=步行 18min（P 0.987 safe，07:35 最晚出发），备选=叮叮车·鉴湖线（去行）22min。 |
| `req-02-arrive-by-rain.json` | `resp-02-rain-bus.json` | 同一问句 + 小雨快照。best 变为**叮叮车·鉴湖线（去行）** 23min（score 43.8，P 0.921 safe），步行 44.8、西院线 47.4；`weather.walk_speed_factor=0.85`、`impacts` 含步行降速/公交 +1 分钟/暴露惩罚。 |
| `req-03-depart-now-gongda.json` | `resp-03-walk-gongda.json` | 爱特楼→学海楼 `depart_now`（23:41，已过末班）。唯一步行 5min/404m；`waypoints=["爱特楼","工大路","学海楼"]`；steps 走 校内道路→工大路；`on_time.level="unknown"`、`probability=null`。 |
| `req-04-deadline-infeasible.json` | `resp-04-deadline-infeasible.json` | 爱特楼→马房山图书馆，deadline 仅约 9 分钟后 → `NO_ROUTE/DEADLINE_INFEASIBLE` + `fastest_partial`（步行 30min，label=fastest）。 |
| `req-05-least-walk.json` | `resp-05-least-walk.json` | 同一问句晴天 + `preferences=["least_walk"]` → best=叮叮车·鉴湖线（去行）22min（score 32.7），步行 18min（score 50.4）。 |

重新生成（需规划器可执行文件；`req-04` 请改成未来时间）：

```powershell
$req = Get-Content contract/v0.2/examples/req-01-arrive-by.json -Raw -Encoding UTF8
$req | planner-cpp/build/planner_cli.exe data/graph.campus-mm.json | Out-File -Encoding utf8 out.json
python scripts/validate_contract.py --check out.json --kind response
```

校验全部样例：`python scripts/validate_contract.py`。
