# 接口契约 v0.1

> ⚠️ **已废止 / 仅留档（2026-12-19）**：当前接入契约是 [`contract/v0.2/`](../v0.2/README.md)（三校区 + 天气 + 多候选 + 路线节点/分步导航）。
> 本目录的节点 id、`graph.jianhu-bohu.json` 与样例均不再被规划器/智能体使用。

> 状态：**提案，未冻结**。等团队确认后本目录成为唯一真源。
> 原则：代码从 schema 生成或校验，不允许口头传格式。

## 文件

| 文件 | 说明 |
| --- | --- |
| `request.schema.json` | 规划请求（JSON Schema 2020-12） |
| `response.schema.json` | 规划响应 |
| `examples/req-01-arrive-by.json` | 请求样例：最晚到达 |
| `examples/resp-01-arrive-by.json` | 响应样例：两条候选（recommended / least_walk） |
| `examples/resp-02-deadline-infeasible.json` | 响应样例：赶不上，但返回最快方案 |

## 五条约定

1. **时间一律是绝对时间**（ISO 8601 带 `+08:00`）。相对时间在 NLU 层解析完再进接口。
2. **请求严格、响应宽松**：请求 `additionalProperties: false`（写错字段立刻报错）；响应允许新增字段（向后兼容）。
3. **不为「有字段但没值」造默认值**：`cost_cny` 未知就是 `null`，不是 `0`。
4. **`journeys` 的顺序就是推荐顺序**。前端不要自己重排。
5. **破坏性变更必须升版本**：`v0.1 → v0.2` 允许，但要在群里公告并更新 `CHANGELOG.md`；进入联调后只做新增。

## 校验方式

```bash
# 安装（一次性）
pip install jsonschema

# 校验样例
python -c "
import json, jsonschema
s = json.load(open('v0.1/response.schema.json', encoding='utf-8'))
d = json.load(open('v0.1/examples/resp-01-arrive-by.json', encoding='utf-8'))
jsonschema.validate(d, s); print('OK')
"
```

## 待确认项（会前标记）

| # | 问题 | 影响 |
| --- | --- | --- |
| C-1 | 是否需要 `journey_id` 稳定（同一请求多次调用是否要求一致） | 前端做「刷新」时能否复用 |
| C-2 | 是否需要批量查询（一次问多个目的地） | 影响接口形态，晚加成本高 |
| C-3 | `label` 是否允许一条路线带多个标签 | 影响「推荐 = 最快」时怎么标 |
| C-4 | 错误是否需要 `request_id` 以便排查 | 联调时很实用 |
