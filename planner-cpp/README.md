# planner-cpp

WUT 通勤智能体的**算法侧**：C++17 规划器（独立命令行程序）+ 同语义 Python 参考实现 + 双跑一致性校验。
契约 `contract/v0.2/`（schema_version `0.2`），图数据 `data/graph.campus-mm.json`（`campus-mm-0.6`，多校区/徐东 / 106 节点 / 11130 步行边 / 220 班次；含教学通勤班车）。
唯一实现依据：`docs/10-实现规范-v0.3.md` §2–§4、§3。

## 契约

```
stdin   ← PlannerRequest JSON   （contract/v0.2/request.schema.json）
stdout  → PlannerResponse JSON  （contract/v0.2/response.schema.json）
stderr  → 人类看的日志（当前不写）
退出码  → 0 业务结果（OK / NO_ROUTE，含 DEADLINE_INFEASIBLE）
          2 请求非法（JSON 解析失败 / INVALID_REQUEST）
          3 内部错误 / 图数据不可用（PLANNER_ERROR）
```

用法：`planner_cli <graph.json> < request.json`（也兼容 `planner_cli --graph <graph.json>`）。
**输出永远是合法 JSON**；调用方以 `status` 为准，退出码见上。图参数缺失或文件不存在 → `PLANNER_ERROR` 退出码 3；
stdin 非法 JSON → `INVALID_REQUEST/BAD_REQUEST` 退出码 2。

### 常驻 serve 模式

`planner_cli --serve <graph.json>` 启动时只载图一次，成功后在 stdout 输出一行 ready JSON 并 flush：

```json
{"ready":true,"schema_version":"0.2","graph_version":"campus-mm-0.6"}
```

随后从 stdin 按行读 **compact 请求 JSON**（单行，无换行），每个请求在 stdout 输出一行 **compact 响应 JSON**
并 flush。协议、状态与字段与一次性模式完全一致，只是不做 pretty 缩进、也没有每请求退出码。坏请求
（某行不是合法 JSON）返回一行协议错误 `{"protocol_error":true,"code":"INVALID_REQUEST","message":"…"}`
后继续读下一行；图加载失败输出一行协议错误 `{"protocol_error":true,"code":"PLANNER_ERROR","message":"…"}`
并 `exit 3`。进程保持到 stdin EOF。一次性 `planner_cli <graph.json> < request` 的退出码与输出格式完全不变。

`planner.cpp` 相应拆为 `parse_request`（请求校验）+ `plan_on_graph`（预载 `Graph` 后算路），对外新增
`wut::run_with_graph(request, graph)`（返回紧凑单行 JSON），一次性 `wut::run` 仍用 `.dump(2)` 输出。

## 构建

本机没有 MSVC；用 Code::Blocks 自带 MinGW g++ 14.2（PATH 里已有 `cmake/ninja/g++`）。中文路径下 CMake/Ninja 会报
“Illegal byte sequence”，所以脚本把源码暂存到系统临时目录编译，再把**静态链接**的 exe 拷回 `planner-cpp/build/`：

```powershell
powershell -ExecutionPolicy Bypass -File planner-cpp/build.ps1
# 有 pwsh 6+ 的终端也可以：pwsh planner-cpp/build.ps1
```

`-Wall -Wextra -Wpedantic` 下**零警告**；`-static -static-libgcc -static-libstdc++` 产出不依赖 MinGW DLL 的单文件 exe。
依赖只有 vendored 的 `third_party/nlohmann/json.hpp`。Docker 构建见 `Dockerfile`（纯 ASCII 路径下可直接 CMake）。

## 实现范围（v0.3）

| 模块 | 行为 |
| --- | --- |
| 图加载 | `nodes / walk_edges（steps、geometry、road_names、note）/ bus_rides`；`source` 透传；`stops` 按节点 `name → short_name` 映射 |
| 展示名 | 统一 `short_name`（缺失回退 `name`）：leg.from/to、path.waypoints、stops、wait notes、title、reasons、request_echo 回退 |
| 候选 | 纯步行 + 每条 `bus_ride` 一段（walk→wait→bus→walk，≤1 次上车）；`(line_id,direction,from,to)` 去重；`service_days` 按服务日 ISO 星期过滤 |
| 天气 | condition 降速 + 体感/风速修正；bus 延误、可靠度、exposure 权重；`impacts` 固定文案；无天气按晴好 |
| 步行缩放 | 每个 step `max(1, lround(base×factor))`（base=0 → 0）；edge `mu=Σstep minutes`；`p90=max(mu, ceil(p90_base×factor))`；最短路用缩放后的 mu 再跑 Dijkstra |
| 打分 | 权重表（balanced 1.0/0.6/0.4/2.0/1.2 等）；`breakdown` 各项 + `weather`；`total` 2 位输出、比较用 double |
| 排序/裁剪 | total→boardings→walk_minutes→arrive→构造顺序；`walk≤15` 时丢 `total > walk_total+15` 的公交；**支配剔除**；`max_candidates` 截断 |
| arrive_by | `latest_depart_at`（walk=`deadline-p90-3`；bus=可行班次(p90_2)的 `max(d-board-p90_1-3)`，无可行→null）；`latest=null` 候选直接丢弃；`depart=max(now,latest)`，latest 已过则用 now 重算 P/level；best 按 safe→tight→(概率高→分数低)；全 late → `NO_ROUTE/DEADLINE_INFEASIBLE` + `fastest_partial`（now 出发、服务日取 now 本地日、选现在最快） |
| 概率 | 步行 `Φ((deadline-depart-mu)/σ)`；公交 `Σ max(catch,0)×walk2_ok × reliability`（`σ1≥0.5`、`σ2≥0`）；无 deadline → null/unknown |
| 导航 | walk leg 透传 `steps`（turn/direction/road_name/distance_m/instruction，minutes 为缩放值）与 `geometry`；`title`/`waypoints`/`road_names` 按 §3.2（waypoints 去掉通用路名 `校内步道/校内道路` 并全局保序去重；road_names 含通用名、最多 8 个） |
| 错误 | `INVALID_REQUEST/BAD_REQUEST`、`NO_ROUTE/NO_EDGE`（带 node_id 提示）、`NO_ROUTE/DEADLINE_INFEASIBLE`（带 fastest_partial）、`PLANNER_ERROR/PLANNER_ERROR` |

### 规范歧义 / 实现取舍

1. **arrive_by 的 depart**：每个候选先算 `latest`，`depart=max(now, latest)` 后再算 P/level 并建 journey/打分（而不是先按 now 打分再改 depart）——这样“提前一天查 8 点前到”不会因按 now 出发等 8 小时车而误选步行；`latest=null`（p90 下无可行班次）的候选直接丢弃。
2. **NO_ROUTE 的 fastest_partial**：用 `depart=now`、服务日期取 **now 的本地日期** 重新生成候选，取“现在出发到达最早”的一条（同 arrive 并列比 score/构造顺序），`label=fastest,is_best=false`。`include_modes=["campus_bus"]` 且 now 后已无班次 → 无候选，返回 `NO_ROUTE/NO_EDGE`。
3. **无 deadline 的公交**：当日（服务日）`d-board >= depart+mu1` 一班都赶不上 → 丢弃该公交候选；全部丢弃且无步行 → `NO_ROUTE/NO_EDGE`。
4. **概率与等级**：`probability` 四舍五入（half-up）到 3 位；`level` 用**取整后**的概率按 ≥0.90/≥0.50 判定（保证输出 P 与 level 阈值自洽）；`score` 比较用未取整 double、输出 2 位。
5. **天气脏字段**：非对象 weather 视为未提供；单字段类型错忽略该字段；`condition` 缺失/非法按 `clear`；`label` 用非空字符串否则按 condition 映射；无 weather 时 `condition/valid_at=null`。
6. **weather_adjustment.applied** = 有 weather 且（factor≠1 或 delay>0 或 exposure>0）；`notes` = 生效时的 `weather.impacts`。
7. **impacts / reasons**：最终 `walk_speed_factor != 1.0` 就输出 `{label}：步行速度 ×{factor}`（两位小数，如 ×0.95 / ×0.85 / ×0.66，与 `score.reasons` 共用同一格式）；`bus_ride_delay_minutes>0`、`exposure>0` 各一条；都无 → `无天气调整`。`weather.bus_reliability` 输出 4 位小数。
8. **手工估算步道**：walk leg `confidence=L0` / `source.type=manual-estimate` / 任一 step `road_name ∈ {博学楼群步道, 站前步道}` 时，`unverified_conditions` 追加 `含校内人工估算步道（博学楼群步道/站前步道，OSM 未画连廊/入口）`；含公交再追加公交估算声明。纯步行至少含 OSM 估算声明。
9. **支配剔除**（§4.3）：`Y.total≤X.total && Y.walk_minutes≤X.walk_minutes && Y.wait_minutes≤X.wait_minutes && Y.boardings≤X.boardings` 且至少一项严格（或四项全等时 Y.score 更低 / 同分构造在前）→ 剔除 X；在 walk≤15 裁剪之后、排序/选 best/截断之前做。
10. **时间**：内部统一 UTC 分钟；本地日/星期/格式化固定 +08:00（1970-01-01 周四 → ISO 周一=1）；`parse_iso` 支持 `YYYY-MM-DDTHH:MM[:SS[.frac]][Z|±HH:MM]`（缺时区按 +08:00；秒向下截断）。
11. **`time.mode` / `max_candidates` / `include_modes`** 等非法值一律 `INVALID_REQUEST/BAD_REQUEST`；`preferences:null` 视为缺省；`options` 子字段 `null` 视为缺省。
12. **title**：`vehicle == line_name` → `{vehicle}（{direction}）`（如 `校园巴士（去行）`）；否则 `{vehicle} · {line_name}（{direction}）`（如 `叮叮车 · 鉴湖线（去行）`）。

## 测试与验证

```powershell
# 1) 单元测试（参考实现；fixture 小图 + 真实图回归，纯标准库、不联网）
$py = "$env:USERPROFILE\AppData\Local\Programs\Python\Python312\python.exe"
& $py -m unittest discover -s tools -p 'test_*.py' -v

# 2) C++ vs Python 参考实现：55 个用例逐字段一致 + 真实 OD 摘要 + CLI 退出码检查
& $py tools/verify_planner_consistency.py --exe planner-cpp/build/planner_cli.exe
```

- 测试小图：`planner-cpp/tests/fixture_graph.json`（手写 10 节点 / 14 步行边 / 4 班次；不是真实数据，仅锁行为）。
- 一致性脚本自动按节点别名解析真实图节点；真实图缺失时回落 fixture。忽略 `generated_at` / `journey_id`（id 序列单独核对）；
  浮点容差 `1e-6`；`depart_now` 等时间敏感用例忽略时间戳并最多重试 3 次（避开分钟边界）。
- 用例覆盖：纯步行、鉴湖→南湖、鉴湖→马房山、南湖→马房山、跨校区、arrive_by、depart_now、depart_at、晴/小雨/大雨/大雪/毛毛雨/高温大风、least_walk/fastest/least_transfer、include_modes、max_candidates、DEADLINE_INFEASIBLE、各类 INVALID_REQUEST、天气脏字段。
- 摘要打印：爱特楼→学海楼（depart_now）；爱特楼→博学主楼 arrive_by 08:00 晴/小雨/大雨（best + 步行备选 score/P/level）；鉴湖→马房山图书馆；东院教四楼→管理学院。

### 当前实测（2026-12-23，图 `campus-mm-0.6` 106 节点 / 11130 边 / 220 班次；以下 12-19 数据为历史参考）

- 构建：零警告；单测 65 项通过；一致性 55/55 通过，CLI 检查 3/3。
- 爱特楼→学海楼（depart_at 07:30）：`步行 · 经工大路` 5min/404m，waypoints `爱特楼 → 工大路 → 学海楼`，steps `校内道路(156m,2min) → 工大路(248m,3min)`；无公交备选（bus 被支配/裁剪）。
- 爱特楼→博学主楼 arrive_by 08:00：晴 best 步行 18min score 28.8（P 0.987 safe）；小雨 best 鉴湖线（去行）23min score 43.8（P 0.921 safe，步行备选 44.8）；大雨 best 鉴湖线（去行）22min score 50.2（P 0.902 safe，步行备选 60.0）。
- 爱特楼→马房山图书馆（步行）：30min/2161m，waypoints `爱特楼 → 工大路 → 工大北路 → 马房山大道西 → 武工路 → 桂竹园南路 → 马房山图书馆`。
- 周一 07:20 东院教四楼→管理学院：best `校园巴士（去行）`；周日无校园巴士（西院线/步行仍在）。

## 目录

```
src/main.cpp        CLI 入口：stdin/stdout、退出码（按 status 决定 2/3）、图参数（位置参数，兼容 --graph / --serve）
src/planner.cpp     请求校验 → 天气折算 → 步行图缩放/Dijkstra → 候选 → 概率 → 打分/裁剪/支配/选择 → 响应组装
src/planner.hpp     对外接口：run(request, graph_path) / error_response(...)
src/graph.hpp       图模型与 campus-mm-0.6 JSON 加载（steps/geometry/road_names/note、stops 短名映射）
src/time_util.hpp   时间解析/格式化、本地日、ISO 星期（固定 +08:00，纯整数运算）
tests/fixture_graph.json  单元测试用小手写图（非真实数据）
build.ps1           中文路径安全构建（暂存临时目录 + 静态链接）
CMakeLists.txt      /utf-8（MSVC）与 -Wall -Wextra -Wpedantic（GCC）必须保留
```

参考实现：`tools/planner_reference.py`（同语义、可当 MockPlanner）；`tools/test_planner_reference.py` 单测；
`tools/verify_planner_consistency.py` 双跑一致性 + 真实 OD 摘要。
