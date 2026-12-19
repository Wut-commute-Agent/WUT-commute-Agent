#!/usr/bin/env python
"""规划器参考实现（与 planner-cpp 同协议、同算法，v0.3 / campus-mm-0.3）。

职责：
  1. 给 C++ 实现提供第二双眼睛（tools/verify_planner_consistency.py 逐字段比对）；
  2. 在 C++ 没编出来之前充当 MockPlanner，让智能体层先跑通。

实现依据：`docs/10-实现规范-v0.3.md` §2–§4、§3（唯一依据）。要点：
  - 图：nodes / walk_edges（含 steps/geometry/road_names/note）/ bus_rides；
  - 候选：纯步行 + 每条 bus_ride 一段（walk→wait→bus→walk），≤1 次上车；
  - 天气折算：步行 factor、每 step 重新取整、bus 延误、可靠度、exposure 权重；
  - 打分（偏好权重表）、排序、裁剪、arrive_by 的 safe→tight→概率 选择；
  - 准时概率（步行正态 CDF；公交 catch × walk2 CDF × 可靠度）与 latest_depart_at。

用法：
    python tools/planner_reference.py --graph data/graph.campus-mm.json < request.json
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import sys
import time
from pathlib import Path

SAFE_THRESHOLD = 0.90
TIGHT_THRESHOLD = 0.50
SAFETY_BUFFER = 3            # 分钟
BASE_RELIABILITY = 0.95      # 基准准点率假设（未观测）
SIGMA_DIVISOR = 1.28         # (p90-p50)/1.28 ≈ σ
MAX_WINDOW_MINUTES = 72 * 60
GENERIC_ROADS = ("校内步道", "校内道路")
MANUAL_ESTIMATE_ROADS = ("博学楼群步道", "站前步道")
VALID_CONDITIONS = ("clear", "cloudy", "overcast", "fog", "drizzle", "rain",
                    "heavy_rain", "thunderstorm", "snow")
VALID_PREFS = ("balanced", "fastest", "least_walk", "least_transfer")


# ---------- 时间（纯整数运算，固定 +08:00，与 C++ time_util.hpp 逐位一致） ----------

def days_from_civil(y: int, m: int, d: int) -> int:
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = m - 3 if m > 2 else m + 9
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def civil_from_days(z: int) -> tuple[int, int, int]:
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    yy = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    y = yy + (1 if m <= 2 else 0)
    return y, m, d


def _is_leap(y: int) -> bool:
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0


def _days_in_month(y: int, m: int) -> int:
    if m < 1 or m > 12:
        return 0
    if m == 2 and _is_leap(y):
        return 29
    return (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[m - 1]


def now_minutes() -> int:
    return int(time.time()) // 60


_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(Z|[+-]\d{2}:\d{2})?$"
)


def parse_iso(text: str) -> int | None:
    """严格解析 ISO 8601（至少到分钟；秒/小数秒向下截断；缺时区按 +08:00）。"""
    if not isinstance(text, str):
        return None
    m = _ISO_RE.match(text)
    if not m:
        return None
    y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
    if m.group(6) is not None and int(m.group(6)) > 59:
        return None
    tz = m.group(8)
    offset = 8 * 60
    if tz:
        if tz == "Z":
            offset = 0
        else:
            oh, om = int(tz[1:3]), int(tz[4:6])
            if oh > 23 or om > 59:
                return None
            offset = oh * 60 + om
            if tz[0] == "-":
                offset = -offset
    if y < 1 or y > 9999 or mo < 1 or mo > 12 or d < 1 or d > _days_in_month(y, mo) \
            or h > 23 or mi > 59:
        return None
    return days_from_civil(y, mo, d) * 1440 + h * 60 + mi - offset


def format_iso(minutes: int) -> str:
    local = minutes + 8 * 60
    days = local // 1440
    rem = local % 1440
    y, m, d = civil_from_days(days)
    return f"{y:04d}-{m:02d}-{d:02d}T{rem // 60:02d}:{rem % 60:02d}:00+08:00"


def format_hhmm(abs_minutes: int) -> str:
    rem = (abs_minutes + 8 * 60) % 1440
    return f"{rem // 60:02d}:{rem % 60:02d}"


def local_day_index(utc_minutes: int) -> int:
    return (utc_minutes + 8 * 60) // 1440


def iso_weekday(day_index: int) -> int:
    """ISO 星期：周一=1 … 周日=7（1970-01-01 是周四=4）。"""
    return (day_index + 3) % 7 + 1


def hhmm_to_minutes(text: str) -> int | None:
    m = re.match(r"^([0-9]+):([0-9]+)$", text)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h < 0 or h > 47 or mi < 0 or mi > 59:
        return None
    return h * 60 + mi


# ---------- 数值 ----------

def int_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def round_to(x: float, f: float) -> float:
    return math.floor(x * f + 0.5) / f


def fmt_num(v: float) -> str:
    return format(v, ".10g")


def fmt_factor(v: float) -> str:
    """展示用倍率：固定两位小数（如 ×0.85 / ×0.95 / ×0.66）；impacts 与 score.reasons 共用。"""
    return format(v, ".2f")


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def level_of(p_out: float) -> str:
    if p_out >= SAFE_THRESHOLD:
        return "safe"
    if p_out >= TIGHT_THRESHOLD:
        return "tight"
    return "late"


CONF_RANK = {"L3": 3, "L2": 2, "L1": 1, "L0": 0}


def conf_rank(c: str) -> int:
    return CONF_RANK.get(c, -1)


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _get_str(obj: dict, key: str, default: str = "") -> str:
    v = obj.get(key)
    return v if isinstance(v, str) else default


def _get_num(obj: dict, key: str, default: float = 0.0) -> float:
    v = obj.get(key)
    return float(v) if _is_num(v) else default


# ---------- 天气折算（§4.2） ----------

def condition_delay(c: str) -> int:
    if c in ("rain", "fog"):
        return 1
    if c in ("heavy_rain", "thunderstorm", "snow"):
        return 2
    return 0


def condition_walk_factor(c: str) -> float:
    return {
        "drizzle": 0.93, "rain": 0.85, "heavy_rain": 0.75,
        "thunderstorm": 0.70, "snow": 0.75, "fog": 0.90,
    }.get(c, 1.0)


def condition_reliability_factor(c: str) -> float:
    return {
        "drizzle": 0.98, "rain": 0.97, "heavy_rain": 0.95,
        "thunderstorm": 0.95, "snow": 0.95, "fog": 0.96,
    }.get(c, 1.0)


def default_label(c: str) -> str:
    return {
        "clear": "晴", "cloudy": "多云", "overcast": "阴", "fog": "雾",
        "drizzle": "毛毛雨", "rain": "小雨", "heavy_rain": "大雨",
        "thunderstorm": "雷阵雨", "snow": "小雪",
    }.get(c, "晴")


def derive_weather(request: dict) -> dict:
    weather = request.get("weather")
    if not isinstance(weather, dict):
        return {
            "provided": False,
            "has_valid_at": False, "valid_at": "",
            "condition": "",
            "label": "未提供（按晴好天气）",
            "walk_factor": 1.0,
            "delay": 0,
            "reliability": BASE_RELIABILITY,
            "ww": 0.0, "ww_wait": 0.0,
            "effective": False,
            "impacts": ["未提供天气数据，按晴好天气估算"],
            "has_source": False, "source": "",
        }
    w = weather
    valid_at = w.get("valid_at")
    has_valid_at = isinstance(valid_at, str) and valid_at != ""
    source = w.get("source")
    has_source = isinstance(source, str) and source != ""
    cond = w.get("condition")
    if not (isinstance(cond, str) and cond in VALID_CONDITIONS):
        cond = "clear"
    label = w.get("label")
    if not (isinstance(label, str) and label != ""):
        label = default_label(cond)

    factor = condition_walk_factor(cond)
    feels = None
    v = w.get("feels_like_c")
    if _is_num(v):
        feels = float(v)
    else:
        v = w.get("temperature_c")
        if _is_num(v):
            feels = float(v)
    if feels is not None and feels >= 33.0:
        factor *= 0.92
    if feels is not None and feels <= 0.0:
        factor *= 0.95
    wind = w.get("wind_speed_kmh")
    has_wind = _is_num(wind)
    if has_wind:
        wind = float(wind)
        if wind >= 30.0:
            factor *= 0.95

    delay = condition_delay(cond)
    reliability = BASE_RELIABILITY * condition_reliability_factor(cond)

    ww = 0.0
    ww_wait = 0.0
    if cond == "drizzle":
        ww, ww_wait = 0.4, 0.2
    elif cond == "rain":
        ww, ww_wait = 1.0, 0.5
    elif cond == "heavy_rain":
        ww, ww_wait = 2.0, 1.0
    elif cond == "thunderstorm":
        ww, ww_wait = 3.0, 1.5
    elif cond == "snow":
        ww, ww_wait = 1.5, 1.0
    elif cond == "fog":
        ww, ww_wait = 0.3, 0.2
    if feels is not None and feels >= 33.0:
        ww += 0.6 + 0.1 * (feels - 33.0)
        ww_wait += 0.2
    if feels is not None and feels <= 2.0:
        ww += 0.2
        ww_wait += 0.3
    uv = w.get("uv_index")
    if _is_num(uv) and float(uv) >= 6.0:
        ww += 0.2
    if has_wind and wind >= 30.0:
        ww += 0.2
        ww_wait += 0.3
    precip = w.get("precipitation_probability")
    if _is_num(precip) and float(precip) >= 60.0 and cond in ("clear", "cloudy", "overcast"):
        ww += 0.3
        ww_wait += 0.15

    effective = (factor != 1.0) or (delay > 0) or (ww > 0.0) or (ww_wait > 0.0)
    impacts: list[str] = []
    # 只要最终 walk_factor != 1.0 就输出降速（与 condition 无关：低温/高温/大风也会触发）。
    if factor != 1.0:
        impacts.append(f"{label}：步行速度 ×{fmt_factor(factor)}")
    if delay > 0:
        impacts.append(f"{label}：上车后乘车时间 +{delay} 分钟")
    if ww + ww_wait > 0.0:
        impacts.append(f"{label}：步行/候车计入舒适度惩罚")
    if not impacts:
        impacts.append("无天气调整")

    return {
        "provided": True,
        "has_valid_at": has_valid_at, "valid_at": valid_at if has_valid_at else "",
        "condition": cond,
        "label": label,
        "walk_factor": factor,
        "delay": delay,
        "reliability": reliability,
        "ww": ww, "ww_wait": ww_wait,
        "effective": effective,
        "impacts": impacts,
        "has_source": has_source, "source": source if has_source else "",
    }


def weather_json(wd: dict) -> dict:
    return {
        "provided": wd["provided"],
        "valid_at": wd["valid_at"] if wd["has_valid_at"] else None,
        "condition": wd["condition"] if wd["provided"] else None,
        "label": wd["label"],
        "walk_speed_factor": wd["walk_factor"],
        "bus_ride_delay_minutes": wd["delay"],
        "bus_reliability": round_to(wd["reliability"], 10000.0),
        "exposure_weights": {"walk": wd["ww"], "wait": wd["ww_wait"]},
        "impacts": list(wd["impacts"]),
    }


# ---------- 图 ----------

class Graph:
    """campus-mm-0.3 图（nodes / walk_edges / bus_rides）。"""

    def __init__(self, data: dict) -> None:
        self.version = _get_str(data, "version", "unknown")
        self.updated_at = _get_str(data, "updated_at", "")
        self.nodes: dict[str, dict] = {}
        self.walk_edges: list[dict] = []
        self.bus_rides: list[dict] = []
        self.out_edges: dict[str, list[int]] = {}
        self.stop_display: dict[str, str] = {}

        for n in data.get("nodes", []):
            if not isinstance(n, dict):
                continue
            nid = _get_str(n, "id")
            if not nid:
                continue
            name = _get_str(n, "name") or nid
            short_name = _get_str(n, "short_name")
            lon, lat = n.get("lon"), n.get("lat")
            has_lonlat = _is_num(lon) and _is_num(lat)
            node = {
                "id": nid, "name": name, "short_name": short_name,
                "type": _get_str(n, "type"), "campus": _get_str(n, "campus"),
                "has_lonlat": has_lonlat,
                "lon": float(lon) if has_lonlat else 0.0,
                "lat": float(lat) if has_lonlat else 0.0,
            }
            self.nodes[nid] = node
        for node in self.nodes.values():
            disp = self._disp_of(node)
            if node["name"]:
                self.stop_display[node["name"]] = disp
            if node["short_name"]:
                self.stop_display[node["short_name"]] = disp
            self.stop_display[node["id"]] = disp

        for e in data.get("walk_edges", []):
            if not isinstance(e, dict):
                continue
            steps = []
            for k, s in enumerate(e.get("steps") or []):
                if not isinstance(s, dict):
                    continue
                idx = s.get("index")
                try:
                    idx_i = int_half_up(float(idx)) if _is_num(idx) else k + 1
                except (OverflowError, ValueError):
                    idx_i = k + 1
                steps.append({
                    "index": idx_i,
                    "turn": _get_str(s, "turn"),
                    "direction": _get_str(s, "direction"),
                    "road_name": _get_str(s, "road_name"),
                    "instruction": _get_str(s, "instruction"),
                    "distance_m": _get_num(s, "distance_m", 0.0),
                    "minutes": _get_num(s, "minutes", 0.0),
                })
            geom = []
            for p in e.get("geometry") or []:
                if isinstance(p, list) and len(p) >= 2 and _is_num(p[0]) and _is_num(p[1]):
                    geom.append([float(p[0]), float(p[1])])
            src = e.get("source") if isinstance(e.get("source"), dict) else {}
            minutes = _get_num(e, "minutes", 0.0)
            edge = {
                "from": _get_str(e, "from"), "to": _get_str(e, "to"),
                "distance_m": _get_num(e, "distance_m", 0.0),
                "minutes": minutes,
                "p90_minutes": _get_num(e, "p90_minutes", minutes),
                "steps": steps,
                "geometry": geom,
                "confidence": _get_str(e, "confidence", "L-1"),
                "source_type": _get_str(src, "type", "unknown"),
                "source_updated_at": _get_str(src, "updated_at"),
                "note": _get_str(e, "note"),
            }
            self.out_edges.setdefault(edge["from"], []).append(len(self.walk_edges))
            self.walk_edges.append(edge)

        for b in data.get("bus_rides") or []:
            if not isinstance(b, dict):
                continue
            deps = []
            for s in b.get("departures") or []:
                if isinstance(s, str):
                    v = hhmm_to_minutes(s)
                    if v is not None:
                        deps.append(v)
            deps.sort()
            service_days = []
            for s in b.get("service_days") or []:
                if _is_num(s):
                    day = int_half_up(float(s))
                    if 1 <= day <= 7:
                        service_days.append(day)
            stops = []
            for s in b.get("stops") or []:
                if isinstance(s, str):
                    stops.append(self.stop_display.get(s, s))
            src = b.get("source") if isinstance(b.get("source"), dict) else {}
            ride_minutes = int_half_up(_get_num(b, "ride_minutes", 0.0))
            if ride_minutes < 0:
                ride_minutes = 0
            board = int_half_up(_get_num(b, "board_buffer_minutes", 3.0))
            if board < 0:
                board = 0
            ride = {
                "from": _get_str(b, "from"), "to": _get_str(b, "to"),
                "line_id": _get_str(b, "line_id"),
                "line_name": _get_str(b, "line_name"),
                "vehicle": _get_str(b, "vehicle"),
                "direction": _get_str(b, "direction"),
                "departures": deps,
                "ride_minutes": ride_minutes,
                "board_buffer": board,
                "service_days": service_days,
                "stops": stops,
                "confidence": _get_str(b, "confidence", "L0"),
                "source_type": _get_str(src, "type", "unknown"),
                "source_updated_at": _get_str(src, "updated_at"),
                "note": _get_str(b, "note"),
            }
            self.bus_rides.append(ride)

    @staticmethod
    def _disp_of(node: dict) -> str:
        return node["short_name"] if node["short_name"] else node["name"]

    def has(self, node_id: str) -> bool:
        return node_id in self.nodes

    def name(self, node_id: str) -> str:
        node = self.nodes.get(node_id)
        if node is None:
            return node_id
        return self._disp_of(node)

    # 兼容旧接口：display == name（都已是 short_name 优先）
    def display(self, node_id: str) -> str:
        return self.name(node_id)


def load_graph(path: str) -> Graph:
    with open(path, encoding="utf-8") as f:
        return Graph(json.load(f))


# ---------- 天气折算后的步行图 ----------

def scale_minutes(base: float, factor: float) -> int:
    if base <= 0.0:
        return 0
    r = int_half_up(base * factor)
    return r if r >= 1 else 1


def build_scaled_graph(graph: Graph, factor: float) -> dict:
    edges = []
    for e in graph.walk_edges:
        step_minutes = [scale_minutes(st["minutes"], factor) for st in e["steps"]]
        if step_minutes:
            mu = sum(step_minutes)
        else:
            mu = scale_minutes(e["minutes"], factor)
        p90 = int(math.ceil(e["p90_minutes"] * factor))
        if p90 < mu:
            p90 = mu
        edges.append({"mu": mu, "p90": p90, "step_minutes": step_minutes})
    return {"g": graph, "edges": edges}


# ---------- 步行最短路（与 C++ 同序同 tie-break） ----------

def compute_tree(sg: dict, start: str) -> dict:
    graph: Graph = sg["g"]
    dist: dict[str, int] = {start: 0}
    prev: dict[str, int] = {}
    pq: list[tuple[int, str]] = [(0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, 1 << 60):
            continue
        for ei in graph.out_edges.get(u, []):
            e = graph.walk_edges[ei]
            nd = d + sg["edges"][ei]["mu"]
            cur = dist.get(e["to"])
            if cur is None or nd < cur:
                dist[e["to"]] = nd
                prev[e["to"]] = ei
                heapq.heappush(pq, (nd, e["to"]))
    return {"dist": dist, "prev": prev}


def make_path(sg: dict, tree: dict, start: str, target: str) -> dict:
    graph: Graph = sg["g"]
    dist, prev = tree["dist"], tree["prev"]
    if target not in dist:
        return {"reachable": False, "mu": 0, "p90": 0, "meters": 0.0, "edges": []}
    rev: list[int] = []
    cur = target
    while cur != start:
        ei = prev.get(cur)
        if ei is None:
            return {"reachable": False, "mu": 0, "p90": 0, "meters": 0.0, "edges": []}
        rev.append(ei)
        cur = graph.walk_edges[ei]["from"]
    edges = list(reversed(rev))
    return {
        "reachable": True,
        "mu": dist[target],
        "p90": sum(sg["edges"][ei]["p90"] for ei in edges),
        "meters": sum(graph.walk_edges[ei]["distance_m"] for ei in edges),
        "edges": edges,
    }


# ---------- 候选 ----------

def walk_latest(cand: dict, deadline: int) -> int:
    return deadline - cand["walk"]["p90"] - SAFETY_BUFFER


def bus_latest(cand: dict, deadline: int) -> int | None:
    latest = None
    for d in cand["deps"]:
        if d + cand["ride_adj"] + cand["w2"]["p90"] <= deadline:
            v = d - cand["board"] - cand["w1"]["p90"] - SAFETY_BUFFER
            if latest is None or v > latest:
                latest = v
    return latest


def walk_prob(cand: dict, depart: int, deadline: int) -> float:
    mu = float(cand["walk"]["mu"])
    p90 = float(cand["walk"]["p90"])
    sigma = max((p90 - mu) / SIGMA_DIVISOR, 0.0)
    if sigma <= 0.0:
        return 1.0 if depart + cand["walk"]["mu"] <= deadline else 0.0
    return normal_cdf((deadline - depart - cand["walk"]["mu"]) / sigma)


def bus_prob(cand: dict, depart: int, deadline: int, reliability: float) -> float:
    w1, w2 = cand["w1"], cand["w2"]
    mu1 = float(w1["mu"])
    p90_1 = float(w1["p90"])
    mu2 = int(w2["mu"])
    p90_2 = float(w2["p90"])
    ride_adj = cand["ride_adj"]
    board = cand["board"]
    # 可行班次（p90_2 判）为空 → latest=null，概率 0（late）。
    if not any(d + ride_adj + w2["p90"] <= deadline for d in cand["deps"]):
        return 0.0
    sigma1 = max((p90_1 - mu1) / SIGMA_DIVISOR, 0.5)
    sigma2 = max((p90_2 - mu2) / SIGMA_DIVISOR, 0.0)
    prob = 0.0
    first = True
    prev = 0
    for d in cand["deps"]:
        if d - board < depart + w1["mu"]:
            continue
        if d + ride_adj + mu2 > deadline:
            continue
        cur = normal_cdf((d - board - depart - w1["mu"]) / sigma1)
        if first:
            catch = cur
        else:
            catch = cur - normal_cdf((prev - board - depart - w1["mu"]) / sigma1)
        if sigma2 <= 0.0:
            walk2_ok = 1.0 if d + ride_adj + mu2 <= deadline else 0.0
        else:
            walk2_ok = normal_cdf((deadline - d - ride_adj - mu2) / sigma2)
        if catch > 0.0:
            prob += catch * walk2_ok
        prev = d
        first = False
    return min(prob * reliability, 1.0)


# ---------- 响应组装 ----------

def weights_for(pref: str) -> dict:
    table = {
        "balanced": {"time": 1.0, "walk": 0.6, "wait": 0.4, "boarding": 2.0, "weather": 1.2},
        "fastest": {"time": 1.0, "walk": 0.15, "wait": 0.15, "boarding": 1.0, "weather": 0.6},
        "least_walk": {"time": 0.8, "walk": 2.0, "wait": 0.2, "boarding": 1.5, "weather": 1.2},
        "least_transfer": {"time": 1.0, "walk": 0.4, "wait": 0.2, "boarding": 8.0, "weather": 0.8},
    }
    return table.get(pref, table["balanced"])


def pref_zh(pref: str) -> str:
    return {"least_walk": "少走路", "least_transfer": "少换乘", "fastest": "最快"}.get(pref, "")


def place_ref(graph: Graph, node_id: str) -> dict:
    node = graph.nodes.get(node_id)
    out: dict = {"node_id": node_id, "name": graph.display(node_id)}
    if node is not None and node["has_lonlat"]:
        out["lon"] = node["lon"]
        out["lat"] = node["lat"]
    return out


def source_json(type_: str, updated_at: str) -> dict:
    return {"type": type_ if type_ else "unknown", "updated_at": updated_at}


def push_adjacent(v: list[str], s: str) -> None:
    if s and (not v or v[-1] != s):
        v.append(s)


def push_distinct(v: list[str], s: str) -> None:
    if s and s not in v:
        v.append(s)


def build_walk_legs(sg: dict, path: dict, cursor: int) -> tuple[list[dict], int, list[str], list[str]]:
    graph: Graph = sg["g"]
    legs: list[dict] = []
    confs: list[str] = []
    road_seq: list[str] = []
    for ei in path["edges"]:
        e = graph.walk_edges[ei]
        se = sg["edges"][ei]
        leg: dict = {
            "mode": "walk",
            "from": place_ref(graph, e["from"]),
            "to": place_ref(graph, e["to"]),
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + se["mu"]),
            "minutes": se["mu"],
            "distance_m": int_half_up(e["distance_m"]),
            "road_names": [],
            "steps": [],
            "geometry": [[p[0], p[1]] for p in e["geometry"]],
            "confidence": e["confidence"],
            "source": source_json(e["source_type"], e["source_updated_at"]),
            "notes": e["note"],
        }
        cursor += se["mu"]
        leg_names: list[str] = []
        for k, st in enumerate(e["steps"]):
            sm = se["step_minutes"][k] if k < len(se["step_minutes"]) else 0
            leg["steps"].append({
                "index": st["index"],
                "turn": st["turn"],
                "direction": st["direction"],
                "road_name": st["road_name"],
                "distance_m": int_half_up(st["distance_m"]),
                "minutes": sm,
                "instruction": st["instruction"],
            })
            if st["road_name"]:
                road_seq.append(st["road_name"])
                push_distinct(leg_names, st["road_name"])
        leg["road_names"] = leg_names
        legs.append(leg)
        confs.append(e["confidence"])
    return legs, cursor, confs, road_seq


def build_journey(sg: dict, wd: dict, cand: dict, origin_id: str, target_id: str,
                  depart: int, has_deadline: bool, deadline: int | None,
                  has_prob: bool, prob_raw: float, level: str,
                  label: str, is_best: bool, journey_id: str,
                  weights: dict, pref: str) -> dict:
    """组装一条 journey。返回 {"journey", "score_raw", "boardings", "walk_minutes",
    "total_minutes", "arrive", "construction_index"}。"""
    graph: Graph = sg["g"]
    legs: list[dict] = []
    confs: list[str] = []
    road_seq: list[str] = []
    walk_m = 0.0
    walk_minutes_sum = 0
    wait_minutes = 0
    ride_minutes = 0
    boardings = 0
    has_walk_leg = False
    has_bus_leg = False
    cursor = depart
    path_nodes: list[str] = []
    waypoints: list[str] = []
    title = ""

    if cand["is_walk"]:
        wp = cand["walk"]
        wlegs, cursor, wconfs, road_seq = build_walk_legs(sg, wp, cursor)
        legs.extend(wlegs)
        confs.extend(wconfs)
        walk_m = wp["meters"]
        walk_minutes_sum = wp["mu"]
        has_walk_leg = bool(wp["edges"])

        path_nodes.append(origin_id)
        push_adjacent(path_nodes, target_id)
        named: list[str] = []
        for r in road_seq:
            if r not in GENERIC_ROADS:
                push_distinct(named, r)
        waypoints.append(graph.display(origin_id))
        if named:
            for r in named:
                push_adjacent(waypoints, r)
        else:
            for r in road_seq:
                push_adjacent(waypoints, r)
        push_adjacent(waypoints, graph.display(target_id))

        road_names: list[str] = []
        for r in road_seq:
            push_distinct(road_names, r)
            if len(road_names) >= 8:
                break
        first_named = ""
        for r in road_seq:
            if r not in GENERIC_ROADS:
                first_named = r
                break
        title = f"步行 · 经{first_named}" if first_named else "步行"
    else:
        r = graph.bus_rides[cand["ride_index"]]
        w1 = cand["w1"]
        w2 = cand["w2"]
        wlegs1, cursor, wconfs1, _ = build_walk_legs(sg, w1, cursor)
        legs.extend(wlegs1)
        confs.extend(wconfs1)
        has_walk_leg = bool(w1["edges"])
        walk_minutes_sum += w1["mu"]
        walk_m += w1["meters"]

        ready = depart + w1["mu"]
        chosen = None
        for d in cand["deps"]:
            if d - cand["board"] < ready:
                continue
            if has_deadline and d + cand["ride_adj"] + w2["mu"] > deadline:
                continue
            chosen = d
            break
        if chosen is None:
            for d in cand["deps"]:
                if d - cand["board"] >= ready:
                    chosen = d
                    break
        if chosen is None:
            chosen = cand["deps"][-1]  # 候选生成阶段已保证有赶得上的班次；保底不崩
        wait = chosen - ready
        if wait < 0:
            wait = 0

        wait_leg = {
            "mode": "wait",
            "from": place_ref(graph, r["from"]),
            "to": place_ref(graph, r["from"]),
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + wait),
            "minutes": wait,
            "distance_m": 0,
            "notes": (f"在{graph.display(r['from'])}等 {wait} 分钟，乘 "
                      f"{format_hhmm(chosen)} {r['line_name']}（{r['direction']}）"),
            "confidence": r["confidence"],
            "source": source_json(r["source_type"], r["source_updated_at"]),
        }
        cursor += wait
        legs.append(wait_leg)
        confs.append(r["confidence"])
        wait_minutes = wait

        bus_note = r["note"] if r["note"] else (r["line_name"] + r["direction"] + "；乘车时长为估算")
        if wd["delay"] > 0:
            bus_note += f"（含{wd['label']} +{wd['delay']} 分钟）"
        bus_leg = {
            "mode": "campus_bus",
            "line_id": r["line_id"],
            "line_name": r["line_name"],
            "vehicle": r["vehicle"],
            "direction": r["direction"],
            "from": place_ref(graph, r["from"]),
            "to": place_ref(graph, r["to"]),
            "start_at": format_iso(cursor),
            "end_at": format_iso(cursor + cand["ride_adj"]),
            "minutes": cand["ride_adj"],
            "distance_m": None,
            "stops": list(r["stops"]),
            "notes": bus_note,
            "confidence": r["confidence"],
            "source": source_json(r["source_type"], r["source_updated_at"]),
        }
        cursor += cand["ride_adj"]
        legs.append(bus_leg)
        confs.append(r["confidence"])
        has_bus_leg = True
        boardings = 1
        ride_minutes = cand["ride_adj"]

        wlegs2, cursor, wconfs2, _ = build_walk_legs(sg, w2, cursor)
        legs.extend(wlegs2)
        confs.extend(wconfs2)
        has_walk_leg = has_walk_leg or bool(w2["edges"])
        walk_minutes_sum += w2["mu"]
        walk_m += w2["meters"]

        path_nodes.append(origin_id)
        push_adjacent(path_nodes, r["from"])
        push_adjacent(path_nodes, r["to"])
        push_adjacent(path_nodes, target_id)
        waypoints.append(graph.display(origin_id))
        push_adjacent(waypoints, graph.display(r["from"]))
        push_adjacent(waypoints, graph.display(r["to"]))
        push_adjacent(waypoints, graph.display(target_id))
        if r["vehicle"] == r["line_name"]:
            title = f"{r['vehicle']}（{r['direction']}）"
        else:
            title = f"{r['vehicle']} · {r['line_name']}（{r['direction']}）"

    arrive = cursor
    total = arrive - depart
    walk_meters = int_half_up(walk_m)
    weather_effective = bool(wd["provided"] and wd["effective"])

    summary = {
        "depart_at": format_iso(depart),
        "arrive_at": format_iso(arrive),
        "total_minutes": total,
        "walk_minutes": walk_minutes_sum,
        "wait_minutes": wait_minutes,
        "ride_minutes": ride_minutes,
        "walk_meters": walk_meters,
        "boardings": boardings,
        "transfers": max(0, boardings - 1),
        "cost_cny": None,
    }

    on_time = {
        "probability": round_to(prob_raw, 1000.0) if has_prob else None,
        "level": level if has_prob else "unknown",
        "deadline": format_iso(deadline) if has_deadline else None,
        "latest_depart_at": format_iso(cand["latest"]) if (has_deadline and cand["has_latest"]) else None,
        "assumptions": [
            "步行耗时按 p50 估算，σ 由 p90 反推",
            "叮叮车/校园巴士按表列班次与准点率假设估算，未含实时到站",
            "未计入排队、找车等额外耗时",
        ],
    }

    b_time = total * weights["time"]
    b_walk = walk_minutes_sum * weights["walk"]
    b_wait = wait_minutes * weights["wait"]
    b_boarding = boardings * weights["boarding"]
    b_weather = (walk_minutes_sum * wd["ww"] + wait_minutes * wd["ww_wait"]) * weights["weather"]
    score_raw = b_time + b_walk + b_wait + b_boarding + b_weather

    reasons: list[str] = []
    if cand["is_walk"]:
        reasons.append(f"全程步行约 {total} 分钟，步行约 {walk_meters} 米")
    else:
        r = graph.bus_rides[cand["ride_index"]]
        reasons.append(
            f"乘 {r['line_name']}（{r['direction']}）约 {ride_minutes} 分钟；全程约 {total} 分钟，"
            f"其中步行 {walk_minutes_sum} 分钟、候车 {wait_minutes} 分钟"
        )
    if weather_effective:
        reasons.append(f"已按{wd['label']}折算：步行速度 ×{fmt_factor(wd['walk_factor'])}，"
                       f"并计入步行/候车舒适度")
    if pref and pref != "balanced":
        reasons.append(f"按“{pref_zh(pref)}”偏好排序")
    score = {
        "total": round_to(score_raw, 100.0),
        "breakdown": {
            "time": round_to(b_time, 100.0),
            "walk": round_to(b_walk, 100.0),
            "wait": round_to(b_wait, 100.0),
            "boarding": round_to(b_boarding, 100.0),
            "weather": round_to(b_weather, 100.0),
        },
        "reasons": reasons,
    }

    path: dict = {"nodes": path_nodes, "waypoints": waypoints}
    if cand["is_walk"]:
        road_names = []
        for r in road_seq:
            push_distinct(road_names, r)
            if len(road_names) >= 8:
                break
        path["road_names"] = road_names
    else:
        path["road_names"] = []

    weather_adjustment = {
        "applied": weather_effective,
        "walk_speed_factor": wd["walk_factor"],
        "bus_ride_delay_minutes": wd["delay"],
        "notes": list(wd["impacts"]) if weather_effective else [],
    }

    confidence = "L1" if cand["is_walk"] else "L0"
    if confs:
        confidence = confs[0]
        for cf in confs:
            if conf_rank(cf) < conf_rank(confidence):
                confidence = cf

    has_manual_walk = False
    for leg in legs:
        if leg["mode"] != "walk":
            continue
        if leg["confidence"] == "L0":
            has_manual_walk = True
        if leg.get("source", {}).get("type") == "manual-estimate":
            has_manual_walk = True
        for st in leg["steps"]:
            if st["road_name"] in MANUAL_ESTIMATE_ROADS:
                has_manual_walk = True
    unverified = ["步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测"]
    if has_manual_walk:
        unverified.append("含校内人工估算步道（博学楼群步道/站前步道，OSM 未画连廊/入口）")
    if has_bus_leg:
        unverified.append("叮叮车/校园巴士乘车时长与发班间隔含估算假设，未含满载拒载")

    modes = []
    if has_walk_leg:
        modes.append("walk")
    if has_bus_leg:
        modes.append("campus_bus")

    journey = {
        "journey_id": journey_id,
        "label": label,
        "title": title,
        "is_best": is_best,
        "modes": modes,
        "summary": summary,
        "on_time": on_time,
        "score": score,
        "legs": legs,
        "path": path,
        "weather_adjustment": weather_adjustment,
        "confidence": confidence,
        "unverified_conditions": unverified,
    }
    return {
        "journey": journey,
        "score_raw": score_raw,
        "prob_raw": prob_raw,
        "level": level,
        "boardings": boardings,
        "walk_minutes": walk_minutes_sum,
        "wait_minutes": wait_minutes,
        "total_minutes": total,
        "arrive": arrive,
        "construction_index": cand["construction_index"],
    }


def _score_key(b: dict) -> tuple:
    return (b["score_raw"], b["boardings"], b["walk_minutes"], b["arrive"], b["construction_index"])


def dominates(y: dict, x: dict) -> bool:
    """支配（§4.3）：Y 在 total/walk_minutes/wait_minutes/boardings 四项均不差于 X，且
    (至少一项严格) 或 (四项全等且 Y.score 更低 / 同分构造在前) ⇒ 剔除 X。"""
    if y["total_minutes"] > x["total_minutes"]:
        return False
    if y["walk_minutes"] > x["walk_minutes"]:
        return False
    if y["wait_minutes"] > x["wait_minutes"]:
        return False
    if y["boardings"] > x["boardings"]:
        return False
    if (y["total_minutes"] < x["total_minutes"] or y["walk_minutes"] < x["walk_minutes"]
            or y["wait_minutes"] < x["wait_minutes"] or y["boardings"] < x["boardings"]):
        return True
    if y["score_raw"] < x["score_raw"]:
        return True
    if y["score_raw"] == x["score_raw"] and y["construction_index"] < x["construction_index"]:
        return True
    return False


def prune_dominated(items: list[dict], get_built) -> list[dict]:
    out: list[dict] = []
    for i, x in enumerate(items):
        xb = get_built(x)
        if any(i != j and dominates(get_built(y), xb) for j, y in enumerate(items)):
            continue
        out.append(x)
    return out


def error(status: str, code: str, message: str, hint: str = "") -> dict:
    body: dict = {"code": code, "message": message}
    if hint:
        body["hint"] = hint
    return {
        "schema_version": "0.2",
        "status": status,
        "generated_at": format_iso(now_minutes()),
        "error": body,
        "best_journey_id": None,
        "journeys": [],
    }


def _err(status: str, code: str, message: str, hint: str = "") -> dict:
    return error(status, code, message, hint)


def run(request: dict, graph: Graph) -> dict:
    if not isinstance(request, dict):
        return _err("INVALID_REQUEST", "BAD_REQUEST", "请求必须是 JSON 对象")
    for key in ("origin", "destination", "time"):
        if not isinstance(request.get(key), dict):
            return _err("INVALID_REQUEST", "BAD_REQUEST", f"缺少必填字段或类型错误: {key}")

    o = request["origin"]
    d = request["destination"]
    t = request["time"]

    origin_id = o.get("node_id")
    if not isinstance(origin_id, str) or not origin_id:
        return _err("INVALID_REQUEST", "BAD_REQUEST", "origin.node_id 缺失或类型错误")
    target_id = d.get("node_id")
    if not isinstance(target_id, str) or not target_id:
        return _err("INVALID_REQUEST", "BAD_REQUEST", "destination.node_id 缺失或类型错误")
    if origin_id == target_id:
        return _err("INVALID_REQUEST", "BAD_REQUEST", "起点与终点相同")

    mode = t.get("mode")
    if not isinstance(mode, str) or mode not in ("depart_now", "depart_at", "arrive_by"):
        return _err("INVALID_REQUEST", "BAD_REQUEST", "time.mode 必须是 depart_now / depart_at / arrive_by")

    now = now_minutes()
    start = now
    deadline: int | None = None
    has_deadline = False
    has_value = "value" in t and t["value"] is not None
    if mode == "depart_now":
        if has_value:
            return _err("INVALID_REQUEST", "BAD_REQUEST", "depart_now 时 time.value 必须为 null")
    else:
        if not has_value or not isinstance(t["value"], str):
            return _err("INVALID_REQUEST", "BAD_REQUEST", "depart_at / arrive_by 必须提供 time.value")
        parsed = parse_iso(t["value"])
        if parsed is None:
            return _err("INVALID_REQUEST", "BAD_REQUEST", "time.value 不是合法的 ISO 8601 时间")
        if mode == "depart_at":
            start = parsed
            if start > now + MAX_WINDOW_MINUTES:
                return _err("INVALID_REQUEST", "BAD_REQUEST", "仅支持 72 小时内的出发时刻")
        else:
            deadline = parsed
            has_deadline = True
            if deadline < now:
                return _err("INVALID_REQUEST", "BAD_REQUEST", "最晚到达时间已过去", "是否指明天？")
            if deadline > now + MAX_WINDOW_MINUTES:
                return _err("INVALID_REQUEST", "BAD_REQUEST", "仅支持 72 小时内的到达时刻")

    pref = "balanced"
    if "preferences" in request and request["preferences"] is not None:
        p = request["preferences"]
        if not isinstance(p, list):
            return _err("INVALID_REQUEST", "BAD_REQUEST", "preferences 必须是数组")
        if len(p) > 1:
            return _err("INVALID_REQUEST", "BAD_REQUEST", "preferences 最多 1 项")
        if len(p) == 1:
            if not isinstance(p[0], str) or p[0] not in VALID_PREFS:
                return _err("INVALID_REQUEST", "BAD_REQUEST",
                            "preferences[0] 必须是 balanced / fastest / least_walk / least_transfer")
            pref = p[0]

    max_candidates = 5
    include_walk = True
    include_bus = True
    if "options" in request and request["options"] is not None:
        opt = request["options"]
        if not isinstance(opt, dict):
            return _err("INVALID_REQUEST", "BAD_REQUEST", "options 必须是对象")
        if "max_candidates" in opt and opt["max_candidates"] is not None:
            mc = opt["max_candidates"]
            if not isinstance(mc, int) or isinstance(mc, bool) or mc < 1 or mc > 8:
                return _err("INVALID_REQUEST", "BAD_REQUEST", "options.max_candidates 必须是 1–8 的整数")
            max_candidates = mc
        if "include_modes" in opt and opt["include_modes"] is not None:
            im = opt["include_modes"]
            bad = False
            w = b = False
            if not isinstance(im, list) or len(im) == 0:
                bad = True
            else:
                for x in im:
                    if not isinstance(x, str):
                        bad = True
                        break
                    if x == "walk":
                        if w:
                            bad = True
                            break
                        w = True
                    elif x == "campus_bus":
                        if b:
                            bad = True
                            break
                        b = True
                    else:
                        bad = True
                        break
            if bad:
                return _err("INVALID_REQUEST", "BAD_REQUEST",
                            "options.include_modes 必须是 walk / campus_bus 的非空子集")
            include_walk, include_bus = w, b

    wd = derive_weather(request)

    if not graph.has(origin_id) or not graph.has(target_id):
        return _err("NO_ROUTE", "NO_EDGE", "起点或终点不在节点表中",
                    "请核对 node_id（三校区地点表见 data/graph.campus-mm.json）")

    # ---- 步行图 / 候选生成（§4.1） ----
    sg = build_scaled_graph(graph, wd["walk_factor"])
    trees: dict[str, dict] = {}

    def tree_for(src: str) -> dict:
        if src not in trees:
            trees[src] = compute_tree(sg, src)
        return trees[src]

    def build_candidates_for(svc_day: int, anchor: int) -> list[dict]:
        """给定服务日（本地日序号）与“出发锚点”生成候选（先步行，再按 bus_rides 图序）。"""
        out: list[dict] = []
        svc_weekday = iso_weekday(svc_day)
        svc_day_start = svc_day * 1440 - 8 * 60

        if include_walk:
            wp = make_path(sg, tree_for(origin_id), origin_id, target_id)
            if wp["reachable"]:
                out.append({
                    "is_walk": True,
                    "construction_index": len(out),
                    "walk": wp,
                    "ride_index": -1,
                    "w1": None, "w2": None,
                    "ride_adj": 0, "board": 0, "deps": [],
                    "has_latest": False, "latest": 0,
                })

        if include_bus:
            seen: set[tuple[str, str, str, str]] = set()
            for ri, r in enumerate(graph.bus_rides):
                if not r["departures"]:
                    continue
                if r["service_days"] and svc_weekday not in r["service_days"]:
                    continue
                key = (r["line_id"], r["direction"], r["from"], r["to"])
                if key in seen:
                    continue
                seen.add(key)
                w1 = make_path(sg, tree_for(origin_id), origin_id, r["from"])
                if not w1["reachable"]:
                    continue
                w2 = make_path(sg, tree_for(r["to"]), r["to"], target_id)
                if not w2["reachable"]:
                    continue
                deps = sorted(svc_day_start + dep for dep in r["departures"])
                # 至少要有一班“从出发锚点还赶得上”的班次；否则丢弃（不造负等待/过去班次）。
                if not any(dd - r["board_buffer"] >= anchor + w1["mu"] for dd in deps):
                    continue
                out.append({
                    "is_walk": False,
                    "construction_index": len(out),
                    "walk": None,
                    "ride_index": ri,
                    "w1": w1, "w2": w2,
                    "ride_adj": r["ride_minutes"] + wd["delay"],
                    "board": r["board_buffer"],
                    "deps": deps,
                    "has_latest": False, "latest": 0,
                })
        return out

    # 服务日期：有 deadline 用 deadline 的本地日期，否则用出发的本地日期。
    service_anchor = deadline if has_deadline else start
    service_day = local_day_index(service_anchor)
    candidates = build_candidates_for(service_day, now if has_deadline else start)

    if not candidates:
        return _err("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")

    weights = weights_for(pref)

    def build_at(cand: dict, depart: int, has_prob: bool, prob_raw: float, level: str,
                 label: str, is_best: bool, journey_id: str) -> dict:
        return build_journey(sg, wd, cand, origin_id, target_id, depart, has_deadline,
                             deadline, has_prob, prob_raw, level, label, is_best,
                             journey_id, weights, pref)

    def find_walk_total(built: list[dict]) -> int:
        """纯步行候选的 total（用于裁剪）；built 与 candidates 同序。-1 表示没有纯步行候选。"""
        for k, b in enumerate(built[:len(candidates)]):
            if candidates[k]["is_walk"]:
                return b["total_minutes"]
        return -1

    journeys: list[dict] = []

    if has_deadline:
        # arrive_by：先算 latest；latest=null 的候选直接丢弃（不可行）。
        feasible: list[dict] = []
        for c in candidates:
            if c["is_walk"]:
                latest = walk_latest(c, deadline)
                ok = True
            else:
                latest = bus_latest(c, deadline)
                ok = latest is not None
            if not ok:
                continue
            c["has_latest"] = True
            c["latest"] = latest
            feasible.append(c)
        candidates = feasible

        def build_now_fastest() -> dict | None:
            """NO_ROUTE 的 fastest_partial：depart=now，服务日取 now 的本地日期，选现在出发最快者。"""
            now_cands = build_candidates_for(local_day_index(now), now)
            fastest: dict | None = None
            for c in now_cands:
                if c["is_walk"]:
                    latest = walk_latest(c, deadline)
                    ok = True
                else:
                    latest = bus_latest(c, deadline)
                    ok = latest is not None
                c["has_latest"] = ok
                c["latest"] = latest if ok else 0
                p = walk_prob(c, now, deadline) if c["is_walk"] \
                    else bus_prob(c, now, deadline, wd["reliability"])
                p_out = round_to(p, 1000.0)
                lvl = level_of(p_out)
                b = build_at(c, now, True, p, lvl, "fastest", False, "j-001")
                if fastest is None or b["arrive"] < fastest["arrive"] \
                        or (b["arrive"] == fastest["arrive"] and _score_key(b) < _score_key(fastest)):
                    fastest = b
            return fastest

        def deadline_infeasible(fp: dict) -> dict:
            hint = "可考虑提前出发、改用其他交通方式，或放宽到达时间"
            p_out = round_to(fp["prob_raw"], 1000.0)
            msg = (f"无法在 {format_iso(deadline)} 前到达；按当前时间出发最快 "
                   f"{format_iso(fp['arrive'])} 到达，准时概率 {fmt_num(p_out)}")
            out = _err("NO_ROUTE", "DEADLINE_INFEASIBLE", msg, hint)
            out["fastest_partial"] = fp["journey"]
            return out

        if not candidates:
            fp = build_now_fastest()
            if fp is None:
                return _err("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")
            return deadline_infeasible(fp)

        scored: list[dict] = []
        for ci, c in enumerate(candidates):
            # arrive_by 且 latest 非空：depart=max(now, latest)；若 latest 已过则从 now 重算。
            dep = max(now, c["latest"])
            p = walk_prob(c, dep, deadline) if c["is_walk"] \
                else bus_prob(c, dep, deadline, wd["reliability"])
            p_out = round_to(p, 1000.0)
            lvl = level_of(p_out)
            b = build_at(c, dep, True, p, lvl, "", False, "")
            scored.append({"ci": ci, "b": b, "p_raw": p, "p_out": p_out, "level": lvl})

        # 裁剪①：纯步行 total ≤ 15 时，丢弃 total > walk_total + 15 的公交候选。
        walk_total = find_walk_total([s["b"] for s in scored])
        kept: list[dict] = []
        for s in scored:
            is_walk = candidates[s["ci"]]["is_walk"]
            if not is_walk and walk_total >= 0 and walk_total <= 15 \
                    and s["b"]["total_minutes"] > walk_total + 15:
                continue
            kept.append(s)

        # 裁剪②：支配剔除（§4.3）——排序 / 取前 max_candidates / 选 best 之前。
        kept = prune_dominated(kept, lambda s: s["b"])
        if not kept:
            return _err("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")

        safe = [s for s in kept if s["level"] == "safe"]
        tight = [s for s in kept if s["level"] == "tight"]
        if safe:
            best = min(safe, key=lambda s: _score_key(s["b"]))
        elif tight:
            best = min(tight, key=lambda s: _score_key(s["b"]))
        else:
            best = None
            for s in kept:
                if best is None:
                    best = s
                elif s["p_out"] > best["p_out"]:
                    best = s
                elif s["p_out"] == best["p_out"] and _score_key(s["b"]) < _score_key(best["b"]):
                    best = s

        if best["level"] == "late":
            fp = build_now_fastest()
            if fp is None:
                return _err("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")
            return deadline_infeasible(fp)

        rest = [s["b"] for s in kept if s["ci"] != best["ci"]]
        rest.sort(key=_score_key)
        final_list = [best["b"]] + rest
        emit_n = min(max_candidates, len(final_list))
        for i in range(emit_n):
            j = final_list[i]["journey"]
            j["journey_id"] = f"j-{i + 1:03d}"
            if i == 0:
                j["label"] = "recommended"
                j["is_best"] = True
            else:
                j["label"] = "alternative"
                j["is_best"] = False
            journeys.append(j)
    else:
        built = [build_at(c, start, False, 0.0, "", "", False, "") for c in candidates]
        walk_total = find_walk_total(built)
        kept_built: list[dict] = []
        for k, b in enumerate(built):
            is_walk = candidates[k]["is_walk"]
            if not is_walk and walk_total >= 0 and walk_total <= 15 \
                    and b["total_minutes"] > walk_total + 15:
                continue
            kept_built.append(b)
        # 支配剔除（§4.3）：排序 / 截断之前。
        kept_built = prune_dominated(kept_built, lambda b: b)
        if not kept_built:
            return _err("NO_ROUTE", "NO_EDGE", "两点之间没有可行路线")
        kept_built.sort(key=_score_key)
        emit_n = min(max_candidates, len(kept_built))
        for i in range(emit_n):
            j = kept_built[i]["journey"]
            j["journey_id"] = f"j-{i + 1:03d}"
            if i == 0:
                j["label"] = "recommended"
                j["is_best"] = True
            else:
                j["label"] = "alternative"
                j["is_best"] = False
            journeys.append(j)

    def echo_place(src: dict, node_id: str) -> dict:
        name = src.get("name")
        if not (isinstance(name, str) and name != ""):
            name = graph.display(node_id)
        return {"node_id": node_id, "name": name}

    echo = {
        "origin": echo_place(o, origin_id),
        "destination": echo_place(d, target_id),
        "time_mode": mode,
        "deadline": format_iso(deadline) if has_deadline else None,
        "weather_used": bool(wd["provided"]),
    }

    fresh = {
        "graph_version": graph.version,
        "realtime_available": False,
        "weather_source": wd["source"] if wd["has_source"] else None,
        "weather_valid_at": wd["valid_at"] if wd["has_valid_at"] else None,
    }
    if graph.updated_at:
        fresh["graph_updated_at"] = graph.updated_at

    warnings = [
        "结果不含实时数据（无实时到站/路况）",
        "步行耗时与班次均为估算，未经实地实测",
        "天气为请求传入的快照（规划器未实时查询）" if wd["provided"]
        else "未提供天气数据，按晴好天气估算",
    ]

    return {
        "schema_version": "0.2",
        "status": "OK",
        "generated_at": format_iso(now),
        "request_echo": echo,
        "weather": weather_json(wd),
        "best_journey_id": "j-001" if journeys else None,
        "journeys": journeys,
        "data_freshness": fresh,
        "warnings": warnings,
    }


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=str(Path(__file__).resolve().parent.parent
                                          / "data" / "graph.campus-mm.json"))
    args = ap.parse_args()

    raw = sys.stdin.read()
    if not raw.strip():
        print(json.dumps(error("INVALID_REQUEST", "BAD_REQUEST", "标准输入为空：请通过 stdin 传入请求 JSON"),
                         ensure_ascii=False, indent=2))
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

    result = run(request, graph)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result.get("status")
    if status == "INVALID_REQUEST":
        return 2
    if status == "PLANNER_ERROR":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
