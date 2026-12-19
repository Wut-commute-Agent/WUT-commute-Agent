"""WUT 通勤智能体 · Python 智能体层（理解 → 天气 → 规划 → 表达）。

一个自然语言问题进来 → 一条带解释的路线出来。路线永远由 C++ 规划器算（`planner-cpp/`），
智能体只做理解、查天气、调规划器、把契约 JSON 说成人话。

模块划分（v0.3 三校区 · 天气感知）：
    places.py           地点/别名表：运行时从 data/graph.campus-mm.json 读取 nodes[].aliases + ambiguous_aliases
    weather_client.py   Open-Meteo 天气客户端（WMO 映射 / 快照 / 日报 / 10min 缓存 / 8s 超时 / 失败抛 WeatherError）
    weather_reply.py    天气日报 → 中文回复；weather_advice() 规则化出行建议
    text_parser.py      自然语言 → intent + 契约 v0.2 QueryRequest + weather_target（时间/偏好/方式/歧义）
    reply_renderer.py   事实包（PlannerResponse + 天气）→ 完整中文回复 + 事实校验 validate_text
    chat.py             全链路 ask()：parse → weather → plan → render（CLI 与 /chat 共用；stage 语义）
    planner_client.py   调规划器：优先 planner_cli.exe，退回 tools/planner_reference.py
    web_service.py      FastAPI：/health /weather /nlu/parse /plan /chat
    cli.py              命令行入口：python -m agent.cli "..."（--json / --no-weather / --graph / --now）
    llm_adapter.py      LLM 可选适配层（预留；未接入，规则解析优先）

详细说明、接口契约与 stage 语义见 agent/README.md；契约见 contract/v0.2/。
"""

__all__ = [
    "places",
    "weather_client",
    "weather_reply",
    "text_parser",
    "reply_renderer",
    "chat",
    "planner_client",
    "llm_adapter",
    "web_service",
    "cli",
]
