#!/usr/bin/env python
"""规划器参考实现（与 planner-cpp 同协议、同算法）。

职责：
  1. 给 C++ 实现提供第二双眼睛（tools/verify_planner_consistency.py 逐字段比对）；
  2. 在 C++ 没编出来之前充当 MockPlanner，让智能体层先跑通。

当前算法（v0.2）：
  - 纯步行：最短路（p50 分钟 + p90 用于不确定性）；
  - 叮叮车：步行到站 → 等车 → 乘车 → 步行到终点；等待按"赶上表列班次"的
    解析模型（设计文档 §5.2），准时概率 = Σ 能赶上的班次的"赶上概率" × 线路准点率；
  - 准时三档：P≥0.9 safe / P≥0.5 tight / P<0.5 late；
  - 最晚出发时间（leave-by）用 p90 + 安全余量，不用点估计。

用法：
    python tools/planner_reference.py --graph data/graph.jianhu-bohu.json < request.json
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))
SAFE_THRESHOLD = 0.90
TIGHT_THRESHOLD = 0.50
SAFETY_BUFFER = 3          # 分钟
LINE_RELIABILITY = 0.95    # 班车准点率假设，未观测（设计文档 §5.2）
WALK_SIGMA_DIVISOR = 1.28  # (p90-p50)/1.28 ≈ σ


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


def hhmm_to_minutes(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def abs_deps(deps: list[int], ref: int) -> list[int]:
    """把"当日分钟数"的班次映射到 ref 所在那一天的绝对分钟。

    ref 是绝对纪元分钟（UTC）。+08:00 地区当天 00:00 的绝对分钟 =
    ((ref + 480) // 1440) * 1440 - 480。
    """
    local = ref + 8 * 60
    day_start = (local // 1440) * 1440 - 8 * 60
    return [day_start + d for d in deps]


def normal_cdf(x: float) -> float:
    """标准正态 CDF（用 stdlib math.erf）。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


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


# ---------- 最短路（只走步行边） ----------

class WalkDists:
    """从 start 出发的步行最短路。每个点带 (分钟, 米, p90分钟, 边序列)。"""

    def __init__(self, graph: Graph, start: str) -> None:
        self.graph = graph
        self.start = start
        self.dist: dict[str, tuple[int, float, int]] = {start: (0, 0.0, 0)}
        self.prev: dict[str, int] = {}
        pq: list[tuple[int, str]] = [(0, start)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > self.dist[u][0]:
                continue
            for ei, e in enumerate(graph.edges):
                if not e.get("walkable", False):
                    continue
                if e["from"] != u:
                    continue
                v = e["to"]
                nd = d + int(e.get("walk_minutes", 0))
                np90 = self.dist[u][2] + int(e.get("walk_p90_minutes", e.get("walk_minutes", 0)))
                if nd < self.dist.get(v, (1 << 60, 0, 0))[0]:
                    self.dist[v] = (nd, self.dist[u][1] + float(e.get("distance_m", 0)), np90)
                    self.prev[v] = ei
                    heapq.heappush(pq, (nd, v))

    def edge_seq(self, target: str) -> list[int] | None:
        if target not in self.dist:
            return None
        seq: list[int] = []
        cur = target
        while cur != self.start:
            ei = self.prev.get(cur)
            if ei is None:
                return None
            seq.append(ei)
            cur = self.graph.edges[ei]["from"]
        seq.reverse()
        return seq


# ---------- 候选 ----------

def walk_candidate(graph: Graph, origin: str, target: str) -> dict | None:
    w = WalkDists(graph, origin)
    if target not in w.dist:
        return None
    minutes, meters, p90 = w.dist[target]
    return {
        "kind": "walk",
        "walk_min": minutes,
        "walk_m": meters,
        "p90": p90,
        "edge_seq": w.edge_seq(target) or [],
    }


def bus_candidates(graph: Graph, origin: str, target: str) -> list[dict]:
    w1 = WalkDists(graph, origin)
    out: list[dict] = []
    for ei, e in enumerate(graph.edges):
        if e.get("mode_hint") != "campus_bus":
            continue
        s1, s2 = e["from"], e["to"]
        if s1 not in w1.dist:
            continue
        w2 = WalkDists(graph, s2)
        if target not in w2.dist:
            continue
        out.append({
            "kind": "bus",
            "edge": ei,
            "s1": s1,
            "s2": s2,
            "w1": (w1.dist[s1], w1.edge_seq(s1) or []),
            "w2": (w2.dist[target], w2.edge_seq(target) or []),
            "ride": int(e.get("ride_minutes", e.get("walk_minutes", 8))),
            "board": int(e.get("board_buffer_minutes", 3)),
            "deps": [hhmm_to_minutes(x) for x in e.get("departures", [])],
        })
    return out


# ---------- 准时概率（设计文档 §5.2） ----------

def walk_ontime(cand: dict, depart: int, deadline: int) -> float:
    mu = cand["walk_min"]
    sigma = max((cand["p90"] - mu) / WALK_SIGMA_DIVISOR, 0.0)
    if sigma <= 0:
        return 1.0 if depart + mu <= deadline else 0.0
    return normal_cdf((deadline - depart - mu) / sigma)


def _catch_cdf(sigma1: float, depart: int, mu1: int, x: float) -> float:
    """P(出发后步行时间 ≤ x)，x 为"距出发的分钟数"。"""
    if x <= -1e12:
        return 0.0
    return normal_cdf((x - mu1) / sigma1)


def bus_ontime(cand: dict, depart: int, deadline: int) -> float:
    (mu1, _, p90_1), _ = cand["w1"]
    (mu2, _, _), _ = cand["w2"]
    sigma1 = max((p90_1 - mu1) / WALK_SIGMA_DIVISOR, 0.5)
    making = [d for d in abs_deps(cand["deps"], depart) if d + cand["ride"] + mu2 <= deadline]
    if not making:
        return 0.0
    prob = 0.0
    prev = -1e18
    for d in making:
        cur = _catch_cdf(sigma1, depart, mu1, d - cand["board"] - depart)
        prv = _catch_cdf(sigma1, depart, mu1, prev - cand["board"] - depart)
        prob += max(cur - prv, 0.0)
        prev = d
    return min(prob * LINE_RELIABILITY, 1.0)


def walk_leave_by(cand: dict, deadline: int) -> int:
    return deadline - cand["p90"] - SAFETY_BUFFER


def bus_leave_by(cand: dict, deadline: int) -> int | None:
    (mu1, _, p90_1), _ = cand["w1"]
    (mu2, _, _), _ = cand["w2"]
    making = [d for d in abs_deps(cand["deps"], deadline) if d + cand["ride"] + mu2 <= deadline]
    if not making:
        return None
    return max(d - cand["board"] - p90_1 - SAFETY_BUFFER for d in making)


def bus_pick_trip(cand: dict, depart: int, deadline: int | None) -> tuple[int, int]:
    """选一班的发车时刻（绝对分钟），用于展示时间线。

    优先选"能赶上且能到"的班；都没有就选下一班（用于 late 展示）。
    """
    ready = depart + cand["w1"][0][0]  # 走到站台的期望时刻
    for d in abs_deps(cand["deps"], depart):
        if d - cand["board"] < ready:
            continue
        if deadline is None or d + cand["ride"] + cand["w2"][0][0] <= deadline:
            return d, 0
    future = [d for d in abs_deps(cand["deps"], depart) if d - cand["board"] >= ready]
    if future:
        return future[0], 0
    return abs_deps(cand["deps"], depart)[-1], 1  # 全过了：用末班展示


def level_of(p: float) -> str:
    if p >= SAFE_THRESHOLD:
        return "safe"
    if p >= TIGHT_THRESHOLD:
        return "tight"
    return "late"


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
    return {"status": status, "generated_at": format_iso(now_minutes()), "error": body}


def _legs_from_edges(graph: Graph, edge_seq: list[int], cursor: int) -> tuple[list[dict], int]:
    legs: list[dict] = []
    for ei in edge_seq:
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
                "updated_at": e.get("source", {}).get("updated_at") or format_iso(now_minutes()),
            },
            "notes": e.get("note", ""),
        })
        cursor += int(e.get("walk_minutes", 0))
    return legs, cursor


def build_journey(graph: Graph, cand: dict, mode: str, depart: int, deadline: int | None,
                  probability: float, level: str) -> tuple[dict, int, int]:
    """组装 journey。返回 (journey, arrive, walk_meters)。"""
    legs: list[dict] = []
    confs: list[str] = []
    walk_m = 0
    cursor = depart

    if cand["kind"] == "walk":
        seq = cand["edge_seq"]
        walk_legs, cursor = _legs_from_edges(graph, seq, cursor)
        legs.extend(walk_legs)
        for ei in seq:
            confs.append(graph.edges[ei].get("confidence", "L-1"))
        walk_m = cand["walk_m"]
        arrive = cursor
    else:
        e = graph.edges[cand["edge"]]
        w1_seq = cand["w1"][1]
        w2_seq = cand["w2"][1]
        walk_legs, cursor = _legs_from_edges(graph, w1_seq, cursor)
        legs.extend(walk_legs)
        for ei in w1_seq:
            confs.append(graph.edges[ei].get("confidence", "L-1"))

        dep_trip, _late = bus_pick_trip(cand, depart, deadline)
        wait_min = max(dep_trip - cursor, 0)
        legs.append({
            "mode": "wait",
            "from": {"node_id": cand["s1"], "name": graph.name(cand["s1"])},
            "to": {"node_id": cand["s1"], "name": graph.name(cand["s1"])},
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + wait_min),
            "minutes": wait_min,
            "distance_m": 0,
            "confidence": e.get("confidence", "L-1"),
            "source": {
                "type": e.get("source", {}).get("type", "table"),
                "updated_at": e.get("source", {}).get("updated_at") or format_iso(now_minutes()),
            },
            "notes": "按表列班次等待",
        })
        cursor += wait_min
        confs.append(e.get("confidence", "L-1"))

        ride = cand["ride"]
        legs.append({
            "mode": "campus_bus",
            "from": {"node_id": cand["s1"], "name": graph.name(cand["s1"])},
            "to": {"node_id": cand["s2"], "name": graph.name(cand["s2"])},
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + ride),
            "minutes": ride,
            "distance_m": 0,
            "confidence": e.get("confidence", "L-1"),
            "source": {
                "type": e.get("source", {}).get("type", "table"),
                "updated_at": e.get("source", {}).get("updated_at") or format_iso(now_minutes()),
            },
            "notes": e.get("note", "叮叮车"),
        })
        cursor += ride
        confs.append(e.get("confidence", "L-1"))

        walk_legs, cursor = _legs_from_edges(graph, w2_seq, cursor)
        legs.extend(walk_legs)
        for ei in w2_seq:
            confs.append(graph.edges[ei].get("confidence", "L-1"))
        walk_m = cand["w1"][0][1] + cand["w2"][0][1]
        arrive = cursor

    summary = {
        "depart_at": format_iso(depart),
        "arrive_at": format_iso(arrive),
        "total_minutes": arrive - depart,
        "walk_meters": int(walk_m + 0.5),
        "walk_minutes": sum(x["minutes"] for x in legs if x["mode"] == "walk"),
        "transfers": 0,
        "cost_cny": 0,
    }
    on_time = {"probability": round(probability, 3), "level": level}
    if deadline is not None:
        on_time["deadline"] = format_iso(deadline)
        if cand["kind"] == "walk":
            lb = walk_leave_by(cand, deadline)
        else:
            lb = bus_leave_by(cand, deadline)
        on_time["latest_depart_at"] = format_iso(lb) if (lb is not None and level != "late") else None
    else:
        on_time["deadline"] = None
        on_time["latest_depart_at"] = None
    on_time["assumptions"] = [
        "步行耗时按 p50 估算，σ 由 p90 反推",
        "叮叮车按表列班次（占位假设，待实测），线路准点率按 0.95 假设",
        "未计入排队、找车与雨天减速",
    ]

    journey = {
        "journey_id": "j-001",
        "label": "fastest" if level == "late" else "recommended",
        "summary": summary,
        "on_time": on_time,
        "legs": legs,
        "confidence": worst_conf(confs),
        "unverified_conditions": (
            [] if cand["kind"] == "walk"
            else ["叮叮车班次为占位假设，未核实；若实际班次不同，结论会变"]
        ),
    }
    return journey, arrive, int(walk_m + 0.5)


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
    deadline: int | None = None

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
    else:
        return error("INVALID_REQUEST", "BAD_REQUEST", "time.mode 必须是 depart_now / depart_at / arrive_by")

    if deadline is not None and deadline < now:
        return error("INVALID_REQUEST", "BAD_REQUEST", "最晚到达时间已过去", "是否指明天？")
    if deadline is None and start > now + 1440:
        return error("INVALID_REQUEST", "BAD_REQUEST", "仅支持 24 小时内的出发时刻")

    if not graph.has(origin_id) or not graph.has(target_id):
        return error("NO_ROUTE", "NO_EDGE", "起点或终点不在节点表中", "请核对 node_id")

    walk = walk_candidate(graph, origin_id, target_id)
    buses = bus_candidates(graph, origin_id, target_id)
    candidates = [c for c in (walk, *buses) if c]
    if not candidates:
        return error("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")

    pref = (request.get("preferences") or [""])[0]
    depart = start

    scored: list[dict] = []
    for cand in candidates:
        if deadline is not None:
            p = walk_ontime(cand, depart, deadline) if cand["kind"] == "walk" \
                else bus_ontime(cand, depart, deadline)
        else:
            p = 1.0
        lvl = level_of(p)
        _, arrive, walk_m = build_journey(graph, cand, mode, depart, deadline, p, lvl)
        scored.append({
            "cand": cand, "p": p, "level": lvl, "arrive": arrive, "walk_m": walk_m,
        })

    if deadline is not None:
        safe = [s for s in scored if s["p"] >= SAFE_THRESHOLD]
        pool = safe if safe else scored
    else:
        pool = scored
    key = "walk_m" if pref == "least_walk" else "arrive"
    chosen = min(pool, key=lambda s: (s[key], s["arrive"]))

    cand = chosen["cand"]
    level = chosen["level"]
    p = chosen["p"]
    if deadline is not None and level != "safe":
        depart = start
    elif deadline is not None:
        depart = walk_leave_by(cand, deadline) if cand["kind"] == "walk" \
            else (bus_leave_by(cand, deadline) or start)
    journey, arrive, walk_m = build_journey(graph, cand, mode, depart, deadline, p, level)

    out: dict = {"generated_at": format_iso(now)}
    if level == "late":
        out["status"] = "NO_ROUTE"
        out["error"] = {
            "code": "DEADLINE_INFEASIBLE",
            "message": f"最快 {format_iso(arrive)} 到达，将迟到约 {arrive - (deadline or arrive)} 分钟",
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
        "叮叮车班次为占位假设，未核实",
        "结果不含实时数据",
    ]
    return out


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=str(Path(__file__).resolve().parent.parent
                                          / "data" / "graph.jianhu-bohu.json"))
    args = ap.parse_args()

    raw = sys.stdin.read()
    if not raw.strip():
        print(json.dumps(error("INVALID_REQUEST", "BAD_REQUEST", "标准输入为空"), ensure_ascii=False, indent=2))
        return 2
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
