"""调用规划器。

原则：智能体层**不实现任何路线计算**，只把 QueryRequest 交给规划器，拿回 JourneyResponse。
规划器可以是 C++ 的 planner_cli，也可以是 Python 参考实现（Mock），对上层完全透明。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_GRAPH_CANDIDATES = [
    ROOT / "data" / "graph.campus-mm.json",
]


class PlannerError(RuntimeError):
    def __init__(self, message: str, *, code: str = "PLANNER_ERROR") -> None:
        super().__init__(message)
        self.code = code


def _find_graph(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("PLANNER_GRAPH")
    if env:
        return Path(env)
    for cand in DEFAULT_GRAPH_CANDIDATES:
        if cand.exists():
            return cand
    raise PlannerError("找不到图数据文件（data/graph.*.json）", code="DATA_MISSING")


def _find_backend() -> tuple[list[str], bool]:
    """返回 (命令前缀, 是否用 --graph 传图)。

    注意 planner_cli 把图当作位置参数（argv[1]），而 planner_reference.py 用 --graph。
    两边的调用方式不同，这里统一封装掉。
    """
    env = os.environ.get("PLANNER_CLI")
    if env:
        # 允许直接指向 Python 参考实现：PLANNER_CLI=tools/planner_reference.py
        if env.lower().endswith(".py"):
            return [sys.executable, env], True
        return [env], False

    # 调试 / 联调用：PLANNER_BACKEND=reference 可强制走 Python 参考实现（默认仍优先 exe）
    backend_pref = os.environ.get("PLANNER_BACKEND", "").strip().lower()
    if backend_pref not in ("reference", "ref", "python"):
        for name in ("planner_cli.exe", "planner_cli"):
            cand = ROOT / "planner-cpp" / "build" / name
            if cand.exists():
                return [str(cand)], False

    ref = ROOT / "tools" / "planner_reference.py"
    if ref.exists():
        return [sys.executable, str(ref)], True
    raise PlannerError("既没有 planner_cli，也没有 tools/planner_reference.py", code="PLANNER_ERROR")


def plan(query: dict, *, graph: str | None = None, timeout: float = 10.0) -> dict:
    graph_path = _find_graph(graph)
    backend, dash_graph = _find_backend()
    if dash_graph:
        cmd = backend + ["--graph", str(graph_path)]
    else:
        cmd = backend + [str(graph_path)]
    payload = json.dumps(query, ensure_ascii=False).encode("utf-8")

    try:
        proc = subprocess.run(
            cmd,
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise PlannerError(f"规划器超时（>{timeout}s）", code="TIMEOUT") from exc
    except OSError as exc:
        raise PlannerError(f"无法启动规划器：{exc}", code="PLANNER_ERROR") from exc

    raw = proc.stdout.decode("utf-8", "replace").strip()
    if not raw:
        raise PlannerError(
            f"规划器没有输出（退出码 {proc.returncode}）：{proc.stderr.decode('utf-8', 'replace')[:300]}",
            code="PLANNER_ERROR",
        )
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PlannerError(f"规划器输出不是合法 JSON：{raw[:300]}", code="PLANNER_ERROR") from exc


def describe_backend() -> str:
    cmd, _ = _find_backend()
    return Path(cmd[-1]).name
