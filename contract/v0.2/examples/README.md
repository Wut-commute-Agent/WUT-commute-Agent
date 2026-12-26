# 契约 v0.2 样例（真实 planner_cli 生成）

> 由 2026-12-20 16:00 的 `planner-cpp/build/planner_cli.exe` + `data/graph.campus-mm.json`（**campus-mm-0.4**，69 节点；**当前图已升级到 campus-mm-0.6 / 106 节点**（0.5 教学通勤班车 + 0.6 地图地点补齐）；本目录是 0.4 快照，schema 仍 v0.2，校验通过）实际运行生成。
> 时间是**生成时快照**：`depart_now` 的出发时刻、`generated_at`、天气会随运行时刻不同；结构与语义是契约依据。
> `resp-04` 的 deadline（2026-12-20T16:05）只在生成时有效（生成时 now≈16:00，deadline=now+5min）；重跑请改成未来 5 分钟左右的 deadline。
> 三个 arrive_by 样例统一用 **2026-12-20 19:00（周日）**：周日晚校园巴士/慧园专线停运，只有步行 + 鉴湖线/西院线，用来对照“晴天步行 vs 雨天叮叮车”。（若换成工作日 08:00，校园巴士会参与竞争，甚至成为最佳。）

| 请求 | 响应 | 要点 |
| --- | --- | --- |
| `req-01-arrive-by.json` | `resp-01-arrive-by.json` | 爱特楼→博学主楼 `arrive_by 2026-12-20T19:00`，无天气（晴好）。best=步行 18min（P 0.987 safe，最晚 18:35 出发，score 28.8），备选=叮叮车·鉴湖线（去行）22min（score 30.8）。 |
| `req-02-arrive-by-rain.json` | `resp-02-rain-bus.json` | 同一问句 + 小雨快照（valid_at 19:00）。best 变为**叮叮车·鉴湖线（去行）** 23min（score 43.8，P 0.921 safe），步行 44.8、西院线 47.4；`weather.walk_speed_factor=0.85`、`impacts` 含步行降速/公交 +1 分钟/暴露惩罚。 |
| `req-03-depart-now-gongda.json` | `resp-03-walk-gongda.json` | 爱特楼→学海楼 `depart_now`（16:00 周日）。唯一步行 5min/404m；`waypoints=["爱特楼","工大路","学海楼"]`；steps 走 校内道路→工大路；`on_time.level="unknown"`、`probability=null`。 |
| `req-04-deadline-infeasible.json` | `resp-04-deadline-infeasible.json` | 爱特楼→马房山图书馆，deadline 仅约 5 分钟后 → `NO_ROUTE/DEADLINE_INFEASIBLE` + `fastest_partial`（西院线回行 29min，label=fastest，P=0 late）。 |
| `req-05-least-walk.json` | `resp-05-least-walk.json` | 同一问句晴天 + `preferences=["least_walk"]` → best=叮叮车·鉴湖线（去行）22min（score 32.7），步行 18min（score 50.4）。 |

> 新地点示例（不在契约样例里，可 CLI 直接问）：`从学海3舍到博学主楼怎么走`、`从慧苑餐厅到智苑食堂怎么走`、`从经济学院到管理学院怎么走`。nlu 文档见 `docs/11`。

重新生成（需规划器可执行文件；`req-04` 请改成未来时间）：

```powershell
$req = Get-Content contract/v0.2/examples/req-01-arrive-by.json -Raw -Encoding UTF8
$req | planner-cpp/build/planner_cli.exe data/graph.campus-mm.json | Out-File -Encoding utf8 out.json
python scripts/validate_contract.py --check out.json --kind response
```

校验全部样例：`python scripts/validate_contract.py`。
