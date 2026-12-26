# 契约 v0.2（三校区 · 天气感知 · 多候选）

> 状态：**已完成并通过校验（2026-12-19）**。`schema_version = "0.2"`；当前图数据版本 `campus-mm-0.6`（106 节点；12-23 为 0.5/78 节点，12-20 为 0.4/69 节点）。
> **契约字段未变**：`contract/v0.2/examples/` 仍是 2026-12-20 在 `campus-mm-0.4` 上生成的快照（schema 校验通过）；0.5 新增教学通勤班车，周日 19:00 样例语义不变。重跑请用未来日期。
> 5 个请求样例 + 5 个响应样例由真实 exe 生成并通过 JSON Schema 校验（见 `examples/README.md`）。
> 变更要点见 [`../CHANGELOG.md`](../CHANGELOG.md)。v0.1 保留仅供历史对照，新调用方一律用 v0.2。

## 谁调谁

- 前端只连 Java 网关；Java 网关调 C++ 规划器（stdin/stdout JSON）或 Python 智能体 HTTP。
- 本仓库只包含算法（C++）与智能体（Python）；**不包含 Java 实现、不包含前端页面**。
- `request.weather` 由调用方（智能体或 Java 网关）查好后注入；不传 = 按晴好天气估算（兼容、可降级）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `request.schema.json` | 请求：origin/destination/time/preferences/options/weather |
| `response.schema.json` | 响应：status/weather/best_journey_id/journeys[]/error/... |
| `examples/req-*.json` | 请求样例（arrive_by / depart_now / 带天气） |
| `examples/resp-*.json` | 响应样例：纯步行、晴天步行推荐、雨天公交推荐、少走路、迟到不可达（由真实 `planner_cli.exe` 生成） |
| `examples/README.md` | 样例说明、生成时快照说明、重新生成/校验命令 |

## 请求速查

```json
{
  "origin": {"node_id": "jh_aite"},
  "destination": {"node_id": "jh_xuehai"},
  "time": {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"},
  "preferences": ["balanced"],
  "options": {"max_candidates": 5, "include_modes": ["walk", "campus_bus"]},
  "weather": {
    "valid_at": "2026-12-20T08:00:00+08:00", "condition": "rain", "label": "小雨",
    "temperature_c": 8.4, "feels_like_c": 5.6,
    "precipitation_probability": 80, "precipitation_mm": 1.2,
    "wind_speed_kmh": 18.0, "wind_direction_deg": 45,
    "humidity": 88, "uv_index": 1.2, "aqi": 62,
    "source": "open-meteo", "fetched_at": "2026-12-20T07:10:00+08:00", "is_forecast": true
  }
}
```

- `time.mode`：`depart_now`（value=null）｜`depart_at`｜`arrive_by`；支持未来 72 小时内。
- `preferences`：`balanced`（缺省）｜`fastest`｜`least_walk`｜`least_transfer`；空数组=balanced。
- `options.include_modes`：`["walk"]` 只步行；`["campus_bus"]` 只要需乘车的候选（仍含接驳步行）；缺省两者。
- 地点表：`data/graph.campus-mm.json` 的 `nodes[].aliases`（如 爱特楼=鉴湖主楼、学海楼=鉴4、马房山图书馆=东院图书馆）。

## 响应速查

- `status`：`OK`｜`NO_ROUTE`｜`INVALID_REQUEST`｜`PLANNER_ERROR`。
- `journeys[]` **顺序即推荐顺序**；`best_journey_id` 指向最佳；最佳排第一且 `is_best=true`。
- 每条 Journey：
  - `summary`：出发/到达、总分钟、步行/候车/乘车分钟、步行米数、`boardings`、`transfers`、`cost_cny`（未知 null）。
  - `on_time`：有 deadline → `probability`（0–1，3 位）、`level`（safe≥0.90 / tight≥0.50 / late）、`deadline`、`latest_depart_at`；**无 deadline → probability=null、level="unknown"**。
  - `score`：`total`、`breakdown{time,walk,wait,boarding,weather}`、`reasons[]`（人话、仅事实）。
  - `legs[]`：`walk`（带 `steps[]` 分步导航 + `geometry`）、`wait`、`campus_bus`（`line_id/line_name/vehicle/direction/stops`）。
  - `path`：`nodes`（节点 id 序列）、`waypoints`（**路线节点**，如 `["爱特楼","工大路","学海楼"]`）、`road_names`。
  - `weather_adjustment`、`confidence`（含公交 L0 / 纯步行 L1）、`unverified_conditions`。
- `weather`：规划器实际使用的折算结果（`walk_speed_factor`、`bus_ride_delay_minutes`、`bus_reliability`、`exposure_weights`、`impacts`）。
- `data_freshness`：`graph_version`、`graph_updated_at`、`realtime_available=false`、`weather_source`、`weather_valid_at`。
- `error`：`{code, message, hint?}`；`DEADLINE_INFEASIBLE` 另带 `fastest_partial`。
- `warnings[]`：数据来源/估算/天气快照等诚实声明。

## 错误码

| status | code | 含义 |
| --- | --- | --- |
| INVALID_REQUEST | BAD_REQUEST | 字段缺失/类型错/时间非法/起终点相同/未知 mode 或 preference / include_modes 非法 |
| NO_ROUTE | NO_EDGE | 节点不存在，或没有任何候选 |
| NO_ROUTE | DEADLINE_INFEASIBLE | 有候选但最新班次/步行也来不及；附 `fastest_partial` |
| PLANNER_ERROR | PLANNER_ERROR | 图加载失败/内部错误 |

退出码：0=业务结果（含 NO_ROUTE）；2=请求非法；3=内部错误/图错误。

## 语义要点（实现与参考实现必须一致）

- 天气折算、打分权重、公交概率、`latest_depart_at` 的精确公式见 [`docs/08-三校区路网与天气感知设计.md`](../../docs/08-三校区路网与天气感知设计.md) §5–§6 与 `docs/10-实现规范-v0.3.md` §4（实现依据）。
- 概率是**模型估计**（步行正态 + 班次均匀等待/时刻表 + 线路可靠性 0.95 起），不是承诺。
- 天气是 `valid_at` 时刻的**单点快照**，整段行程统一使用。
- 只枚举「纯步行」和「1 次上车」的候选；当前三校区所有跨校区 OD 均被覆盖。

## 本地校验

```powershell
python scripts/validate_contract.py
python scripts/validate_contract.py --check some_response.json --kind response
```
