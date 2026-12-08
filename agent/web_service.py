"""FastAPI 服务：把智能体层暴露成 HTTP，供后端（Java）直接调用。

启动：
    pip install -r agent/requirements.txt
    uvicorn agent.web_service:app --reload --port 8000   （在仓库根目录）

端点：/health  /nlu/parse  /plan  /chat（详情见仓库根 README）
设计：所有端点都是无状态的，规划器在子进程里跑。模型挂了不影响规划，规划挂了返回错误码。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from . import planner_client, reply_renderer, text_parser

app = FastAPI(title="WUT Commute Agent", version="0.2.0")


class TextIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    graph: str | None = None


class QueryIn(BaseModel):
    query: dict[str, Any]
    graph: str | None = None


@app.get("/health")
def health() -> dict:
    try:
        backend = planner_client.describe_backend()
    except planner_client.PlannerError as exc:
        backend = f"unavailable: {exc}"
    return {"status": "ok", "planner_backend": backend}


@app.post("/nlu/parse")
def nlu_parse(body: TextIn) -> dict:
    parsed = text_parser.parse(body.text)
    return {**parsed, "need_confirmation": text_parser.needs_confirmation(parsed)}


@app.post("/plan")
def plan(body: QueryIn) -> dict:
    return planner_client.plan(body.query, graph=body.graph)


@app.post("/chat")
def chat(body: TextIn) -> dict:
    parsed = text_parser.parse(body.text)
    if parsed["missing"] or parsed["ambiguous"]:
        return {
            "stage": "need_clarification",
            "reply": _clarify(parsed),
            "parsed": parsed,
        }

    try:
        response = planner_client.plan(parsed["query"], graph=body.graph)
    except planner_client.PlannerError as exc:
        return {"stage": "error", "reply": "路线服务暂时不可用。", "error": exc.code}

    facts = reply_renderer.facts_from_response(response)
    if facts is None:
        return {
            "stage": "no_route",
            "reply": response.get("error", {}).get("message", "没有找到可行路线。"),
            "response": response,
        }

    rendered = reply_renderer.render(facts)
    return {
        "stage": "ok" if response["status"] == "OK" else "late",
        "reply": rendered["text"],
        "render_mode": rendered["mode"],
        "render_warnings": rendered["warnings"],
        "journeys": response.get("journeys", []),
        "data_freshness": response.get("data_freshness", {}),
    }


def _clarify(parsed: dict) -> str:
    if parsed["ambiguous"]:
        amb = parsed["ambiguous"][0]
        names = "、".join(c["name"] for c in amb["candidates"])
        return f"你说的「{amb['matched']}」是指哪一个：{names}？"
    if "origin" in parsed["missing"]:
        return "你从哪里出发？"
    return "你要去哪里？"


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
