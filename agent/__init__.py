"""WUT 通勤智能体 · Python 智能体层（理解与表达，不算路线）。

一个自然语言问题进来 → 一条带解释的路线出来。路线永远由 C++ 规划器算。

模块划分（每个文件的名字就是它的职责）：
    places.py           地名与别名表（唯一实体来源，模型不许发明地名）
    text_parser.py      自然语言 → QueryRequest（规则优先，配 key 可切 LLM）
    llm_adapter.py      LLM 适配层（可选；没配 key 就返回 None）
    planner_client.py   调规划器（planner_cli 或 planner_reference），只消费契约 JSON
    reply_renderer.py   事实包 → 人话，带一致性校验（禁编造）
    web_service.py      FastAPI：/health /nlu/parse /plan /chat（供后端调用）
    cli.py              命令行入口，无框架也能跑全链路
"""

__all__ = [
    "places",
    "text_parser",
    "llm_adapter",
    "planner_client",
    "reply_renderer",
    "web_service",
    "cli",
]
