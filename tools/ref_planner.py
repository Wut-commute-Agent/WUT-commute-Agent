#!/usr/bin/env python
"""规划器参考实现（与 planner-cpp 同协议、同算法）。

存在的意义只有两个，不是生产代码：
  1. 给 C++ 实现提供第二双眼睛：同一输入，两边输出逐字段比对（tools/compare.py）；
  2. 在 C++ 还没编出来之前，充当后端的 MockPlanner，让前端先跑通链路。

用法：
    python tools/ref_planner.py --graph data/graph.sample.json < request.json
"""

from __future__ import annotations

import argparse
import heapq
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))


# ---------- 时间 ----------

def now_minutes() -> int:
    return int(datetime.now(TZ).timestamp()) // 60


def parse_iso(text: str) -> int | None:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return int(dt.timestamp()) // 60


def format_iso(minutes: int) -> str:
    return datetime.fromtimestamp(minutes * 60, TZ).strftime("%Y-%m-%dT%H:%M:00+08:00")


# ---------- 图 ----------

class Graph:
    def __init__(self, data: dict) -> None:
        self.version = data.get("version", "unknown")
        self.updated_at = data.get("updated_at", "")
        self.nodes = {n["id"]: n for n in data.get("nodes", [])}
        self.edges = data.get("edges", [])

    def has(self, node_id: str) -> bool:
        return node_id in self.nodes

    def name(self, node_id: str) -> str:
        return self.nodes[node_id].get("name", node_id)


def load_graph(path: str) -> Graph:
    with open(path, encoding="utf-8") as f:
        return Graph(json.load(f))


# ---------- 最短路（第一阶段：仅步行、单目标） ----------

def dijkstra(graph: Graph, origin: str, target: str) -> dict | None:
    adj: dict[str, list[int]] = {}
    for i, e in enumerate(graph.edges):
        if e.get("walkable", False):
            adj.setdefault(e["from"], []).append(i)

    dist = {origin: 0}
    prev: dict[str, int] = {}
    pq = [(0, origin)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, 1 << 60):
            continue
        if u == target:
            break
        for ei in adj.get(u, []):
            e = graph.edges[ei]
            nd = d + int(e.get("walk_minutes", 0))
            if nd < dist.get(e["to"], 1 << 60):
                dist[e["to"]] = nd
                prev[e["to"]] = ei
                heapq.heappush(pq, (nd, e["to"]))

    if target not in dist:
        return None

    seq: list[int] = []
    cur = target
    while cur != origin:
        ei = prev.get(cur)
        if ei is None:
            return None
        seq.append(ei)
        cur = graph.edges[ei]["from"]
    seq.reverse()

    meters = sum(float(graph.edges[i].get("distance_m", 0)) for i in seq)
    return {"edges": seq, "minutes": dist[target], "meters": meters}


# ---------- 响应 ----------

CONF_RANK = {"L3": 3, "L2": 2, "L1": 1, "L0": 0, "L-1": -1}


def worst_conf(items: list[str]) -> str:
    worst = "L3"
    for c in items:
        if CONF_RANK.get(c, -1) < CONF_RANK.get(worst, 3):
            worst = c
    return worst


def error(status: str, code: str, message: str, hint: str = "") -> dict:
    body = {"code": code, "message": message}
    if hint:
        body["hint"] = hint
    return {
        "status": status,
        "generated_at": format_iso(now_minutes()),
        "error": body,
    }


def run(request: dict, graph: Graph) -> dict:
    if not isinstance(request, dict):
        return error("INVALID_REQUEST", "BAD_REQUEST", "请求必须是 JSON 对象")

    for key in ("origin", "destination", "time"):
        if not isinstance(request.get(key), dict):
            return error("INVALID_REQUEST", "BAD_REQUEST", f"缺少必填字段或类型错误: {key}")

    origin_id = request["origin"].get("node_id")
    target_id = request["destination"].get("node_id")
    if not isinstance(origin_id, str) or not origin_id:
        return error("INVALID_REQUEST", "BAD_REQUEST", "origin.node_id 缺失或类型错误")
    if not isinstance(target_id, str) or not target_id:
        return error("INVALID_REQUEST", "BAD_REQUEST", "destination.node_id 缺失或类型错误")
    if origin_id == target_id:
        return error("INVALID_REQUEST", "BAD_REQUEST", "起点与终点相同")

    t = request["time"]
    mode = t.get("mode", "depart_now")
    now = now_minutes()
    start = now
    deadline = 0
    has_deadline = False

    if mode == "depart_now":
        start = now
    elif mode in ("depart_at", "arrive_by"):
        if not isinstance(t.get("value"), str):
            return error("INVALID_REQUEST", "BAD_REQUEST", "depart_at / arrive_by 必须提供 time.value")
        parsed = parse_iso(t["value"])
        if parsed is None:
            return error("INVALID_REQUEST", "BAD_REQUEST", "time.value 不是合法的 ISO 8601 时间")
        if mode == "depart_at":
            start = parsed
        else:
            deadline = parsed
            has_deadline = True
    else:
        return error("INVALID_REQUEST", "BAD_REQUEST",
                     "time.mode 必须是 depart_now / depart_at / arrive_by")

    if has_deadline and deadline < now:
        return error("INVALID_REQUEST", "BAD_REQUEST", "最晚到达时间已过去", "是否指明天？")
    if not has_deadline and start > now + 1440:
        return error("INVALID_REQUEST", "BAD_REQUEST", "仅支持 24 小时内的出发时刻")

    if not graph.has(origin_id) or not graph.has(target_id):
        return error("NO_ROUTE", "NO_EDGE", "起点或终点不在节点表中",
                     "请核对 node_id，可用节点见 data/graph.sample.json")

    found = dijkstra(graph, origin_id, target_id)
    if found is None:
        return error("NO_ROUTE", "NO_EDGE", "两点之间没有可步行路线")

    buffer_min = 3
    if not has_deadline:
        depart = start
        arrive = depart + found["minutes"]
        level, probability = "safe", 0.9
    else:
        latest = deadline - found["minutes"] - buffer_min
        if latest >= now:
            depart = latest
            arrive = deadline - buffer_min
            level, probability = "safe", 0.9
        else:
            depart = now
            arrive = depart + found["minutes"]
            if arrive <= deadline:
                level, probability = "tight", 0.6
            else:
                level, probability = "late", 0.0

    summary = {
        "depart_at": format_iso(depart),
        "arrive_at": format_iso(arrive),
        "total_minutes": found["minutes"],
        "walk_meters": int(found["meters"] + 0.5),
        "walk_minutes": found["minutes"],
        "transfers": 0,
        "cost_cny": 0,
    }

    on_time = {"probability": probability, "level": level}
    if has_deadline:
        on_time["deadline"] = format_iso(deadline)
        on_time["latest_depart_at"] = (
            None if level == "late" else format_iso(deadline - found["minutes"] - buffer_min)
        )
    else:
        on_time["deadline"] = None
        on_time["latest_depart_at"] = None
    on_time["assumptions"] = [
        "原型阶段：步行耗时取自图数据中的静态值",
        "准时概率为占位值，未按设计文档 §5 的分布模型计算",
        "未计入候车、排队、找车与雨天减速",
    ]

    legs = []
    confidences = []
    cursor = depart
    for ei in found["edges"]:
        e = graph.edges[ei]
        legs.append({
            "mode": "walk",
            "from": {"node_id": e["from"], "name": graph.name(e["from"])},
            "to": {"node_id": e["to"], "name": graph.name(e["to"])},
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + int(e.get("walk_minutes", 0))),
            "minutes": int(e.get("walk_minutes", 0)),
            "distance_m": int(float(e.get("distance_m", 0)) + 0.5),
            "confidence": e.get("confidence", "L-1"),
            "source": {
                "type": e.get("source", {}).get("type", "guess"),
                "updated_at": e.get("source", {}).get("updated_at") or format_iso(now),
            },
            "notes": "",
        })
        cursor += int(e.get("walk_minutes", 0))
        confidences.append(e.get("confidence", "L-1"))

    journey = {
        "journey_id": "j-001",
        "label": "fastest" if level == "late" else "recommended",
        "summary": summary,
        "on_time": on_time,
        "legs": legs,
        "confidence": worst_conf(confidences),
        "unverified_conditions": [],
    }

    out: dict = {"generated_at": format_iso(now)}
    if level == "late":
        out["status"] = "NO_ROUTE"
        out["error"] = {
            "code": "DEADLINE_INFEASIBLE",
            "message": f"最快 {format_iso(arrive)} 到达，将迟到约 {arrive - deadline} 分钟",
            "hint": "可考虑提前出发或改用其他交通方式",
        }
        out["fastest_partial"] = journey
    else:
        out["status"] = "OK"
        out["journeys"] = [journey]

    freshness = {"graph_version": graph.version, "realtime_available": False}
    if graph.updated_at:
        freshness["graph_updated_at"] = graph.updated_at
    out["data_freshness"] = freshness
    out["warnings"] = [
        "原型阶段：仅实现步行方式，未接入班车与骑行",
        "结果不含实时数据",
    ]
    return out


def main() -> int:
    # Windows 控制台默认按本地代码页编解码，中文会乱；这里强制 UTF-8。
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=str(Path(__file__).resolve().parent.parent
                                          / "data" / "graph.sample.json"))
    args = ap.parse_args()

    raw = sys.stdin.read()
    if not raw.strip():
        print(json.dumps(error("INVALID_REQUEST", "BAD_REQUEST",
                               "标准输入为空：请通过 stdin 传入请求 JSON"),
                         ensure_ascii=False, indent=2))
        return 2

    # 兼容 Windows 管道/记事本可能带入的 UTF-8 BOM
    raw = raw.lstrip("\ufeff")

    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps(error("INVALID_REQUEST", "BAD_REQUEST", f"请求不是合法 JSON: {exc}"),
                         ensure_ascii=False, indent=2))
        return 2

    try:
        graph = load_graph(args.graph)
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps(error("PLANNER_ERROR", "PLANNER_ERROR", f"读取图数据失败: {exc}"),
                         ensure_ascii=False, indent=2))
        return 3

    print(json.dumps(run(request, graph), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
