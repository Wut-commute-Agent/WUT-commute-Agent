"""命令行入口：不依赖 Web 框架，用来验证全链路（理解 → 规划 → 表达）。

    python -m agent.cli "从鉴湖主楼到博学主楼，八点前到"
    python -m agent.cli --json "十分钟后去博学主楼"

在仓库根目录运行。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from agent import planner_client, reply_renderer, text_parser  # type: ignore
else:
    from . import planner_client, reply_renderer, text_parser


def ask(text: str, graph: str | None = None) -> dict:
    """完整的问答链路：理解 → 规划 → 表达。返回结构化结果，便于测试与调试。"""
    parsed = text_parser.parse(text)

    if parsed["missing"] or parsed["ambiguous"]:
        return {
            "stage": "need_clarification",
            "parsed": parsed,
            "reply": _clarify(parsed),
        }

    response = planner_client.plan(parsed["query"], graph=graph)
    facts = reply_renderer.facts_from_response(response)

    if facts is None:
        err = response.get("error", {})
        return {
            "stage": "no_route",
            "parsed": parsed,
            "response": response,
            "reply": err.get("message", "没有找到可行路线。"),
        }

    rendered = reply_renderer.render(facts)
    return {
        "stage": "ok" if response["status"] == "OK" else "late",
        "parsed": parsed,
        "response": response,
        "reply": rendered["text"],
        "render_mode": rendered["mode"],
        "render_warnings": rendered["warnings"],
    }


def _clarify(parsed: dict) -> str:
    pieces: list[str] = []
    if parsed["ambiguous"]:
        amb = parsed["ambiguous"][0]
        names = "、".join(c["name"] for c in amb["candidates"])
        pieces.append(f"你说的「{amb['matched']}」是指哪一个：{names}？")
    if "origin" in parsed["missing"]:
        pieces.append("你从哪里出发？")
    if "destination" in parsed["missing"]:
        pieces.append("你要去哪里？")
    return " ".join(pieces) or "能再说清楚一点吗？"


def main() -> int:
    ap = argparse.ArgumentParser(description="WUT 通勤智能体 · 命令行")
    ap.add_argument("text", help="自然语言问题")
    ap.add_argument("--graph", default=None, help="图数据文件路径")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON 而不是一句话")
    args = ap.parse_args()

    try:
        result = ask(args.text, graph=args.graph)
    except planner_client.PlannerError as exc:
        print(f"[规划器错误 {exc.code}] {exc}", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result["reply"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
