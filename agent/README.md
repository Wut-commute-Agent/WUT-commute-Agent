# agent · Python 智能体服务

**自然语言进，路线解释出。** 本目录只做「理解」和「表达」，**不做路线计算**——路线永远由 C++ 规划器（`planner-cpp/`）算，中间只传契约 JSON。

## 每个文件是干什么的

| 文件 | 职责 | 谁会调用它 |
| --- | --- | --- |
| `web_service.py` | FastAPI HTTP 服务：`/health` `/nlu/parse` `/plan` `/chat` | **后端（Java）** |
| `cli.py` | 命令行入口，不起服务也能跑全链路 | 开发调试、测试 |
| `text_parser.py` | 自然语言 → `QueryRequest`（规则解析优先，配了 LLM key 才用模型） | `web_service` / `cli` |
| `places.py` | 地名与别名表（"鉴湖主楼"="爱特楼"→`jh_main`），**唯一实体来源** | `text_parser` |
| `llm_adapter.py` | LLM 可选适配层；没配 key 返回 None，自动回落规则解析 | `text_parser`（预留） |
| `planner_client.py` | 调用规划器：优先 `planner_cli.exe`，退回 `planner_reference.py` | `web_service` / `cli` |
| `reply_renderer.py` | 把路线"事实包"渲染成人话，渲染后校验不编造 | `web_service` / `cli` |
| `tests/test_text_parser.py` | 自然语言解析的回归测试 | CI / 开发者 |

## 数据流（一句话链路）

```
用户文字 ──text_parser──▶ QueryRequest(JSON)
                              │
        planner_client ──stdin/stdout──▶ planner_cli.exe（C++）
                              ▼
        JourneyResponse(JSON) ──reply_renderer──▶ 一句人话 + 结构化结果
```

## 运行

```bash
# 命令行（无需任何依赖）
python -m agent.cli "从鉴湖主楼到博学主楼，八点前到"

# 单元测试
python -m unittest discover -s agent/tests -v

# HTTP 服务（后端接入用）
pip install -r agent/requirements.txt
uvicorn agent.web_service:app --host 0.0.0.0 --port 8000
```

## 后端怎么调（curl 示例）

```bash
# 一句话问答（推荐）：后端只传文字，其余全自动
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"text":"从鉴湖主楼到博学主楼，八点前到"}'

# 结构化规划：前端表单已经解析好了，直接传查询条件
curl -X POST http://127.0.0.1:8000/plan \
  -H "Content-Type: application/json" \
  -d '{"query":{"origin":{"node_id":"jh_main"},"destination":{"node_id":"nh_bohu_zhu"},"time":{"mode":"arrive_by","value":"2026-12-09T08:00:00+08:00"}}}'

# 只看解析结果
curl -X POST http://127.0.0.1:8000/nlu/parse \
  -H "Content-Type: application/json" -d '{"text":"十分钟后去博学主楼"}'

# 健康检查（看当前用的是 C++ 还是参考实现）
curl http://127.0.0.1:8000/health
```

请求/响应的完整字段定义在 [`contract/v0.1/`](../contract/v0.1/)，样例文件也在那里。
