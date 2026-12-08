"""WUT 通勤智能体 · 智能体层。

模块划分（对应 docs/02 §8）：
    entities.py       别名表与实体解析（唯一实体来源）
    nlu.py            自然语言 → QueryRequest（规则优先，可换 LLM）
    llm.py            LLM 适配层（可选，没配 key 就不启用）
    planner_client.py 调规划器（planner_cli 或 ref_planner），只消费契约 JSON
    render.py         事实包 → 人话，带一致性校验
    service.py        FastAPI：/chat /nlu/parse /plan
    cli.py            无框架的命令行入口，便于测试
"""

__all__ = ["entities", "nlu", "llm", "planner_client", "render", "service", "cli"]
