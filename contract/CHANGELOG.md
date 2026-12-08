# 契约变更记录

> 规则：每次改 schema 或样例都记一行。改 prompt、改算法行为也记（联调时能救命）。

## v0.1（提案，未冻结）

- 建立 `request.schema.json` / `response.schema.json`（JSON Schema 2020-12）。
- 时间统一为带 `+08:00` 的绝对时间；相对时间由 NLU 层解析。
- 请求 `additionalProperties: false`，响应允许新增字段。
- `journeys[]` 顺序即推荐顺序。
- 新增 `on_time`：`level`（safe/tight/late）、`probability`、`latest_depart_at`、`assumptions`。
- 新增 `legs[].confidence`（L3/L2/L1/L0/L-1）与 `source`。
- 新增 `data_freshness.realtime_available`，用于全链路降级。
- `leg.mode` 增加 `wait`，把候车单独成段（用户最不确定的就是这一段）。
- 错误码枚举：`NO_EDGE` / `DEADLINE_INFEASIBLE` / `DATA_MISSING` / `OUT_OF_SERVICE_HOURS` / `BAD_REQUEST` / `PLANNER_ERROR` / `TIMEOUT`。
- `DEADLINE_INFEASIBLE` 必须带 `fastest_partial`，用于说明「差多少」。

### 待确认（见 `contract/v0.1/README.md`）

- C-1 `journey_id` 是否需要稳定
- C-2 是否需要批量查询
- C-3 `label` 是否允许一条路线多标签
- C-4 错误是否带 `request_id`
