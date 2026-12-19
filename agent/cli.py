"""命令行入口：不依赖 Web 框架，用来验证全链路（理解 → 天气 → 规划 → 表达）。

    python -m agent.cli "从鉴湖爱特楼到学海楼怎么走"
    python -m agent.cli "今天天气怎么样"
    python -m agent.cli --json "从爱特楼到博学主楼，八点前到"
    python -m agent.cli --no-weather "从爱特楼到博学主楼，八点前到"
    python -m agent.cli --graph data/graph.campus-mm.json "从鉴湖到马房山图书馆怎么走"

默认会查 Open-Meteo 天气（失败自动降级，不阻断路线）；`--no-weather` 可完全离线。
在仓库根目录运行。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from agent import chat, planner_client, reply_renderer, text_parser  # type: ignore
else:
    from . import chat, planner_client, reply_renderer, text_parser


def ask(
    text: str,
    graph: str | None = None,
    *,
    use_weather: bool = True,
    weather_client=None,
    now=None,
    planner=None,
) -> dict:
    """完整问答链路（转发到 agent.chat.ask；保留旧的 ask(text, graph=...) 签名）。"""
    return chat.ask(
        text,
        graph=graph,
        use_weather=use_weather,
        weather_client=weather_client,
        now=now,
        planner=planner,
    )


def _clarify(parsed: dict) -> str:
    """兼容旧函数名。"""
    return chat.build_clarify_reply(parsed)


def main(argv: list[str] | None = None) -> int:
    # 管道/重定向时 Windows 的 Python 默认用 GBK 写 stdout；这里统一成 UTF-8，保证 --json 可被程序解析，
    # 也避免 `--help` 的中文说明在管道里乱码（所以必须放在 argparse 之前）。
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # pragma: no cover - 某些被替换的流不支持 reconfigure
            pass

    ap = argparse.ArgumentParser(description="WUT 通勤智能体 · 命令行（三校区 · 天气感知）")
    ap.add_argument("text", help="自然语言问题")
    ap.add_argument("--graph", default=None, help="图数据文件路径（默认 data/graph.campus-mm.json）")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON（含 parsed / weather / response）")
    ap.add_argument("--no-weather", action="store_true", help="不查天气：路线按晴好天气估算；天气问题不回答")
    ap.add_argument("--now", default=None, help="调试用：注入当前时间（ISO 8601，如 2026-12-20T07:00:00+08:00）")
    args = ap.parse_args(argv)

    try:
        result = ask(
            args.text,
            graph=args.graph,
            use_weather=not args.no_weather,
            now=args.now,
        )
    except planner_client.PlannerError as exc:  # 兜底：ask 内部一般已捕获
        print(f"[规划器错误 {exc.code}] {exc}", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        stream = sys.stderr if result.get("stage") == "error" else sys.stdout
        print(result.get("reply") or "", file=stream)
    return 3 if result.get("stage") == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
