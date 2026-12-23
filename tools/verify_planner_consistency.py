#!/usr/bin/env python
"""C++ 规划器 vs Python 参考实现：双跑逐字段一致性 + 真实 OD 摘要。

用法：
    python tools/verify_planner_consistency.py
    python tools/verify_planner_consistency.py --exe path/to/planner_cli.exe --graph data/graph.campus-mm.json

设计说明：
- 同一份请求分别喂给 C++（planer_cli.exe）与 Python 参考实现（tools/planner_reference.py）。
- 逐字段比较 JSON 结构；浮点容差 1e-6；journey 顺序必须一致（不排序）；journey_id 序列单独比对
  后再从字段比较中忽略（下一条：id 由输出顺序决定，也一并核对）。
- 只忽略随运行时刻变化的 generated_at；对 depart_now / 临近 deadline 的“时间敏感”用例，
  额外忽略 start_at/end_at/depart_at/arrive_at（同一分钟内两次运行应完全一致；不一致会重试）。
- 用例由图节点别名自动解析（真实图 78 节点；也支持 planner-cpp/tests/fixture_graph.json 小图）。
  缺节点时该用例标记 [跳过]，不算失败；真实图上应全部执行。
- 覆盖：纯步行、鉴湖→南湖、鉴湖→马房山、南湖→马房山、跨校区、arrive_by、depart_now、
  depart_at、雨天/晴天/大雪/高温大风、least_walk/fastest/least_transfer、include_modes、
  max_candidates、NO_ROUTE/DEADLINE_INFEASIBLE、各类 INVALID_REQUEST、天气脏字段容错。
- 末尾打印一组真实 OD 摘要（爱特楼→学海楼 depart_now；爱特楼→博学主楼 arrive_by 08:00 晴/雨；
  鉴湖→马房山图书馆；东院教四楼→管理学院）。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "tools" / "planner_reference.py"
DEFAULT_GRAPH = ROOT / "data" / "graph.campus-mm.json"
FIXTURE_GRAPH = ROOT / "planner-cpp" / "tests" / "fixture_graph.json"

# 始终忽略（随运行时刻变化）。
BASE_IGNORED = {"generated_at", "journey_id"}
# 仅“时间敏感”用例忽略（depart_now / deadline≈now 时，出发分钟随 now 变化）。
TIME_IGNORED = {"depart_at", "arrive_at", "start_at", "end_at"}
FLOAT_TOL = 1e-6


# ---------- 参考实现模块（只用来做节点解析/时间格式化，不参与对比） ----------

def load_ref_module():
    spec = importlib.util.spec_from_file_location("planner_reference", REF)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


RP = load_ref_module()


# ---------- 节点发现（按 id / name / short_name / aliases 匹配） ----------

class NodeIndex:
    def __init__(self, graph: dict) -> None:
        self.nodes = [n for n in graph.get("nodes", []) if isinstance(n, dict) and n.get("id")]
        self.by_label: dict[str, list[dict]] = {}
        for n in self.nodes:
            labels = [n.get("id"), n.get("name"), n.get("short_name")]
            labels.extend(n.get("aliases") or [])
            for label in labels:
                if isinstance(label, str) and label:
                    self.by_label.setdefault(label, []).append(n)

    def _labels(self, n: dict) -> list[str]:
        out = [n.get("name", ""), n.get("short_name", "")]
        out.extend(n.get("aliases") or [])
        return [x for x in out if isinstance(x, str)]

    def find(self, *keys: str | None) -> dict | None:
        for k in keys:
            if not k:
                continue
            hits = self.by_label.get(k)
            if hits:
                return hits[0]
        for k in keys:
            if not k:
                continue
            for n in self.nodes:
                if any(k in label for label in self._labels(n)):
                    return n
        return None


def nid(idx: NodeIndex, *keys: str) -> str | None:
    n = idx.find(*keys)
    return n["id"] if n else None


def next_clock(now: int, hhmm: str, min_lead: int) -> int:
    """下一班“本地 HH:MM 且距 now 至少 min_lead 分钟”的绝对分钟。"""
    h, m = (int(x) for x in hhmm.split(":"))
    day = (now + 8 * 60) // 1440
    cand = day * 1440 + h * 60 + m - 8 * 60
    while cand < now + min_lead:
        cand += 1440
    return cand


def iso(minutes: int) -> str:
    return RP.format_iso(minutes)


# ---------- 用例构造 ----------

def build_cases(graph_path: str) -> list[dict]:
    raw = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    idx = NodeIndex(raw)
    now = int(time.time()) // 60

    # 真实图节点 id（按别名自动解析；fixture 小图也能尽量命中）。
    A = nid(idx, "jh_aite", "爱特楼", "鉴湖爱特楼")
    B = nid(idx, "jh_xuehai", "学海楼")
    C = nid(idx, "nh_bohu_zhu", "博学主楼")
    E = nid(idx, "nh_bohu_e", "博学东楼")
    AITE_STOP = nid(idx, "jh_aite_stop", "叮叮车·爱特楼站")
    NH_STOP = nid(idx, "nh_dingding_stop", "叮叮车·博学东楼站")
    MFS = nid(idx, "mfs_library", "马房山图书馆")
    MFS_W = nid(idx, "mfs_w_library", "西院图书馆")
    NH_LIB = nid(idx, "nh_library", "南湖图书馆")
    HONGYI = nid(idx, "mfs_hongyi", "弘毅楼", "东院教四楼")
    GLXY = nid(idx, "nh_glxy", "管理学院楼")
    BOHU_W = nid(idx, "nh_bohu_w", "博学西楼")
    # 2026-12-23：教学通勤班车（余区/徐东）停靠点（真实图有；fixture 没有则 skip）
    YU_ACT = nid(idx, "yu_activity_center", "余区大学生活动中心")
    YU_YOUYI = nid(idx, "yu_youyi_xiaoqu", "友谊小区")
    NH_SOUTH = nid(idx, "nh_south_gate", "南湖南院南门")
    MFS_FEIMA = nid(idx, "mfs_feima", "飞马广场")
    NH_MATH = nid(idx, "nh_math_stats", "数学与统计楼")

    # 回退：小 fixture 里没有的节点，用“不同校区的一对楼”代替，保证用例仍能跑。
    def pair(*pairs: tuple[str | None, str | None]) -> tuple[str, str] | None:
        for a, b in pairs:
            if a and b and a != b:
                return a, b
        return None

    P_WALK = pair((A, B)) or pair((A, BOHU_W))
    P_JH_NH = pair((A, C), (A, E))
    P_JH_MFS = pair((A, MFS), (A, MFS_W))
    P_NH_MFS = pair((NH_LIB, MFS), (E, MFS), (B, C))
    P_MFS_NH = pair((MFS, B), (MFS, C))
    P_EAST_GLXY = pair((HONGYI, GLXY), (MFS, C), (MFS_W, C))
    P_MFS_INNER = pair((MFS, MFS_W), (MFS, HONGYI), (MFS, C))

    dep_fixed = iso(next_clock(now, "09:10", 20))      # 固定钟点 depart_at（完全确定）
    ddl_far = iso(next_clock(now, "08:00", 150))       # 固定钟点 arrive_by（latest 远在 now 之后）
    dep_now = iso(now)
    ddl_soon = iso(now + 15)                           # 15 分钟后到 → 大概率 DEADLINE_INFEASIBLE
    ddl_past = iso(now - 10)                           # 已过去 → INVALID_REQUEST
    dep_far = iso(now + 73 * 60)                       # 超过 72h → INVALID_REQUEST
    ddl_0900 = iso(next_clock(now, "09:00", 150))      # 09:00 前到（教学通勤班车 07:30 班可用）
    ddl_1900 = iso(next_clock(now, "19:00", 150))      # 19:00 前到（教学通勤班车 17:30 回行可用）

    rain = {
        "valid_at": ddl_far, "condition": "rain", "label": "小雨",
        "temperature_c": 8.4, "feels_like_c": 5.6,
        "precipitation_probability": 80, "precipitation_mm": 1.2,
        "wind_speed_kmh": 18.0, "wind_direction_deg": 45,
        "humidity": 88, "uv_index": 1.2, "aqi": 62,
        "source": "open-meteo", "fetched_at": ddl_far, "is_forecast": True,
    }
    clear = {
        "valid_at": ddl_far, "condition": "clear", "label": "晴",
        "temperature_c": 20.0, "feels_like_c": 20.0,
        "precipitation_probability": 5, "wind_speed_kmh": 8.0,
        "uv_index": 3.0, "source": "open-meteo", "is_forecast": True,
    }
    heavy = {
        "valid_at": dep_fixed, "condition": "heavy_rain", "label": "大雨",
        "temperature_c": 34.0, "feels_like_c": 36.0,
        "precipitation_probability": 95, "wind_speed_kmh": 33.0,
        "uv_index": 8.0, "source": "open-meteo", "is_forecast": True,
    }
    snow = {
        "valid_at": ddl_far, "condition": "snow", "label": "中雪",
        "temperature_c": -2.0, "feels_like_c": -5.0,
        "wind_speed_kmh": 12.0, "uv_index": 1.0, "source": "open-meteo",
    }
    heavy_arrive = {
        "valid_at": ddl_far, "condition": "heavy_rain", "label": "大雨",
        "temperature_c": 12.0, "feels_like_c": 10.0,
        "precipitation_probability": 95, "wind_speed_kmh": 15.0,
        "uv_index": 1.0, "source": "open-meteo", "is_forecast": True,
    }
    garbage_weather = {
        "valid_at": 12345, "condition": 123, "label": 5,
        "temperature_c": "hot", "feels_like_c": "warm",
        "wind_speed_kmh": "strong", "uv_index": "high",
        "precipitation_probability": "many", "source": 7,
    }

    def req(origin: str, dest: str, mode: str, value, *, weather=None,
            preferences=None, options=None) -> dict:
        r: dict = {
            "origin": {"node_id": origin},
            "destination": {"node_id": dest},
            "time": {"mode": mode, "value": value},
        }
        if weather is not None:
            r["weather"] = weather
        if preferences is not None:
            r["preferences"] = preferences
        if options is not None:
            r["options"] = options
        return r

    cases: list[dict] = []

    def add(name: str, payload: dict | None, *, time_sensitive: bool = False) -> None:
        if payload is None:
            cases.append({"name": name, "skip": True, "time_sensitive": False})
        else:
            cases.append({"name": name, "payload": payload,
                          "time_sensitive": time_sensitive, "skip": False})

    # --- 1. 纯步行 / 鉴湖内部 ---
    add("01-walk-aite-xuehai-depart_at-clear", req(P_WALK[0], P_WALK[1], "depart_at", dep_fixed, weather=clear)
        if P_WALK else None)
    add("02-walk-aite-xuehai-depart_now-include-walk",
        req(P_WALK[0], P_WALK[1], "depart_now", None,
            options={"include_modes": ["walk"]}) if P_WALK else None, time_sensitive=True)

    # --- 2. 鉴湖 → 南湖 ---
    add("03-jianhu-nanhu-arrive_by-clear", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=clear)
        if P_JH_NH else None)
    add("04-jianhu-nanhu-arrive_by-rain", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=rain)
        if P_JH_NH else None)
    add("05-jianhu-nanhu-depart_at", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed)
        if P_JH_NH else None)
    add("06-jianhu-nanhu-depart_now", req(P_JH_NH[0], P_JH_NH[1], "depart_now", None)
        if P_JH_NH else None, time_sensitive=True)
    add("07-jianhu-nanhu-arrive_by-rain-least_walk",
        req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=rain,
            preferences=["least_walk"]) if P_JH_NH else None)
    add("08-jianhu-nanhu-arrive_by-snow", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=snow)
        if P_JH_NH else None)
    add("09-jianhu-nanhu-arrive_by-soon-infeasible",
        req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_soon) if P_JH_NH else None, time_sensitive=True)

    # --- 3. 鉴湖 → 马房山 ---
    add("10-jianhu-mfsshan-depart_at", req(P_JH_MFS[0], P_JH_MFS[1], "depart_at", dep_fixed)
        if P_JH_MFS else None)
    add("11-jianhu-mfsshan-depart_now-rain", req(P_JH_MFS[0], P_JH_MFS[1], "depart_now", None, weather=rain)
        if P_JH_MFS else None, time_sensitive=True)
    add("12-jianhu-mfsshan-arrive_by", req(P_JH_MFS[0], P_JH_MFS[1], "arrive_by", ddl_far, weather=clear)
        if P_JH_MFS else None)

    # --- 4. 南湖 → 马房山 / 跨校区 ---
    add("13-nanhu-mfsshan-depart_at", req(P_NH_MFS[0], P_NH_MFS[1], "depart_at", dep_fixed)
        if P_NH_MFS else None)
    add("14-nanhu-mfsshan-arrive_by-drizzle",
        req(P_NH_MFS[0], P_NH_MFS[1], "arrive_by", ddl_far,
            weather={"valid_at": ddl_far, "condition": "drizzle", "label": "毛毛雨",
                     "temperature_c": 12.0, "feels_like_c": 11.0,
                     "precipitation_probability": 55, "wind_speed_kmh": 10.0, "uv_index": 2.0})
        if P_NH_MFS else None)
    add("15-cross-mfsshan-to-jianhu-depart_at", req(P_MFS_NH[0], P_MFS_NH[1], "depart_at", dep_fixed)
        if P_MFS_NH else None)
    add("16-cross-east-to-management-depart_at", req(P_EAST_GLXY[0], P_EAST_GLXY[1], "depart_at", dep_fixed)
        if P_EAST_GLXY else None)
    add("17-cross-east-to-management-arrive_by-least_transfer",
        req(P_EAST_GLXY[0], P_EAST_GLXY[1], "arrive_by", ddl_far, weather=clear,
            preferences=["least_transfer"]) if P_EAST_GLXY else None)
    add("18-cross-east-to-management-depart_now",
        req(P_EAST_GLXY[0], P_EAST_GLXY[1], "depart_now", None) if P_EAST_GLXY else None,
        time_sensitive=True)
    add("19-mfsshan-inner-depart_at", req(P_MFS_INNER[0], P_MFS_INNER[1], "depart_at", dep_fixed)
        if P_MFS_INNER else None)

    # --- 5. 偏好 / include_modes / max_candidates ---
    add("20-pref-fastest", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed, preferences=["fastest"])
        if P_JH_NH else None)
    add("21-pref-least_walk", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                  preferences=["least_walk"]) if P_JH_NH else None)
    add("22-pref-least_transfer", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                      preferences=["least_transfer"]) if P_JH_NH else None)
    add("23-include-walk-only", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                    options={"include_modes": ["walk"]}) if P_JH_NH else None)
    add("24-include-bus-only", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                   options={"include_modes": ["campus_bus"]}) if P_JH_NH else None)
    add("25-include-bus-only-arrive_by", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far,
                                             options={"include_modes": ["campus_bus"]})
        if P_JH_NH else None)
    add("26-max-candidates-1", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                   options={"max_candidates": 1}) if P_JH_NH else None)
    add("27-max-candidates-8", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                   options={"max_candidates": 8}) if P_JH_NH else None)
    add("28-preferences-empty-balanced", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                             preferences=[]) if P_JH_NH else None)

    # --- 6. 天气 ---
    add("29-weather-rain-depart_at", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed, weather=rain)
        if P_JH_NH else None)
    add("30-weather-heavy-hot-wind-depart_at",
        req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed, weather=heavy) if P_JH_NH else None)
    add("31-weather-garbage-fields-ignored",
        req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed, weather=garbage_weather)
        if P_JH_NH else None)
    add("32-weather-empty-object", req(P_WALK[0], P_WALK[1], "depart_at", dep_fixed, weather={})
        if P_WALK else None)
    add("33-weather-absent-baseline", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed)
        if P_JH_NH else None)

    # --- 7. 请求级细节 ---
    add("34-request-name-echo", {
        "origin": {"node_id": P_JH_NH[0], "name": "我的起点"},
        "destination": {"node_id": P_JH_NH[1], "name": "我的终点"},
        "time": {"mode": "depart_at", "value": dep_fixed},
    } if P_JH_NH else None)
    add("35-locale-ignored", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                 options={"locale": "en-US"}) if P_JH_NH else None)
    add("36-pref-null", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                            preferences=None) if P_JH_NH else None)

    # --- 8. 错误场景 ---
    add("40-invalid-same-origin-dest", req(P_WALK[0], P_WALK[0], "depart_now", None) if P_WALK else None)
    add("41-invalid-unknown-origin-node", req("no_such_node_xyz", P_WALK[1], "depart_now", None)
        if P_WALK else None)
    add("42-invalid-unknown-destination-node", req(P_WALK[0], "no_such_node_xyz", "depart_now", None)
        if P_WALK else None)
    add("43-invalid-unknown-preference", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                             preferences=["comfortable"]) if P_JH_NH else None)
    add("44-invalid-two-preferences", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                           preferences=["fastest", "least_walk"]) if P_JH_NH else None)
    add("45-invalid-include-modes", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                        options={"include_modes": ["walk", "bike"]}) if P_JH_NH else None)
    add("46-invalid-include-modes-empty", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                              options={"include_modes": []}) if P_JH_NH else None)
    add("47-invalid-max-candidates-0", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                           options={"max_candidates": 0}) if P_JH_NH else None)
    add("48-invalid-max-candidates-9", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                           options={"max_candidates": 9}) if P_JH_NH else None)
    add("49-invalid-mode", {"origin": {"node_id": P_JH_NH[0]}, "destination": {"node_id": P_JH_NH[1]},
                            "time": {"mode": "later", "value": None}} if P_JH_NH else None)
    add("50-invalid-time-value", req(P_JH_NH[0], P_JH_NH[1], "depart_at", "not-a-time")
        if P_JH_NH else None)
    add("51-invalid-deadline-past", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_past)
        if P_JH_NH else None)
    add("52-invalid-depart-too-far", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_far)
        if P_JH_NH else None)
    add("53-invalid-arrive-by-too-far", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", dep_far)
        if P_JH_NH else None)
    add("54-invalid-depart-now-with-value", req(P_JH_NH[0], P_JH_NH[1], "depart_now", dep_fixed)
        if P_JH_NH else None)
    add("55-invalid-missing-time-value", {
        "origin": {"node_id": P_JH_NH[0]}, "destination": {"node_id": P_JH_NH[1]},
        "time": {"mode": "arrive_by"},
    } if P_JH_NH else None)
    add("56-invalid-missing-origin", {
        "destination": {"node_id": P_JH_NH[1]}, "time": {"mode": "depart_now", "value": None},
    } if P_JH_NH else None)
    add("57-invalid-origin-node-id-type", {
        "origin": {"node_id": 123}, "destination": {"node_id": P_JH_NH[1]},
        "time": {"mode": "depart_now", "value": None},
    } if P_JH_NH else None)
    add("58-invalid-preferences-not-array", req(P_JH_NH[0], P_JH_NH[1], "depart_at", dep_fixed,
                                                preferences="fastest") if P_JH_NH else None)

    # --- 教学通勤班车（2026-12-23 新增；真实图才跑） ---
    add("59-teaching1-yuqu-maqu-arrive_by",
        req(YU_ACT, MFS_FEIMA, "arrive_by", ddl_0900) if YU_ACT and MFS_FEIMA else None)
    add("60-teaching3-dongyuan-nanhu-arrive_by",
        req(HONGYI, E, "arrive_by", ddl_far) if HONGYI and E else None)
    add("61-teaching2-nanhu-yuqu-arrive_by",
        req(NH_SOUTH, YU_ACT, "arrive_by", ddl_far) if NH_SOUTH and YU_ACT else None)
    add("62-teaching2-yuqu-nanhu-arrive_by",
        req(YU_ACT, NH_SOUTH, "arrive_by", ddl_far) if YU_ACT and NH_SOUTH else None)
    add("63-teaching1-maqu-yuqu-arrive_by",
        req(MFS_FEIMA, YU_ACT, "arrive_by", ddl_1900) if MFS_FEIMA and YU_ACT else None)

    # 供“真实 OD 摘要”使用的请求（单独跑一次 exe 展示）。
    showcase: list[tuple[str, dict]] = []
    weather_compare: list[tuple[str, dict]] = []
    if P_WALK:
        showcase.append(("爱特楼→学海楼（depart_now，无天气）",
                         req(P_WALK[0], P_WALK[1], "depart_now", None)))
    if P_JH_NH:
        showcase.append(("爱特楼→博学主楼（arrive_by 08:00，晴）",
                         req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=clear)))
        showcase.append(("爱特楼→博学主楼（arrive_by 08:00，小雨）",
                         req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=rain)))
        showcase.append(("爱特楼→博学主楼（arrive_by 08:00，大雨）",
                         req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far, weather=heavy_arrive)))
        weather_compare.append(("晴 clear", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far,
                                                 weather=clear)))
        weather_compare.append(("小雨 rain", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far,
                                                  weather=rain)))
        weather_compare.append(("大雨 heavy_rain", req(P_JH_NH[0], P_JH_NH[1], "arrive_by", ddl_far,
                                                        weather=heavy_arrive)))
    if P_JH_MFS:
        showcase.append(("鉴湖→马房山图书馆（depart_now，无天气）",
                         req(P_JH_MFS[0], P_JH_MFS[1], "depart_now", None)))
    if P_EAST_GLXY:
        showcase.append(("东院教四楼→管理学院（depart_now，无天气）",
                         req(P_EAST_GLXY[0], P_EAST_GLXY[1], "depart_now", None)))
    return cases, showcase, weather_compare


# ---------- 进程调用 ----------

def start_pair(exe: Path, graph: str, payload: bytes):
    p_cpp = subprocess.Popen([str(exe), graph], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p_ref = subprocess.Popen([sys.executable, str(REF), "--graph", graph],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p_cpp, p_ref


def collect(proc, payload: bytes) -> tuple[int, str, str]:
    try:
        out, err = proc.communicate(payload, timeout=120)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def run_exe(exe: Path, graph: str, payload: dict) -> tuple[int, dict | None, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    proc = subprocess.run([str(exe), graph], input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=120)
    try:
        return proc.returncode, json.loads(proc.stdout.decode("utf-8", "replace")), ""
    except json.JSONDecodeError:
        return proc.returncode, None, proc.stderr.decode("utf-8", "replace")


# ---------- 逐字段比较 ----------

def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def diff_json(a, b, ignore: set[str], path: str = "") -> list[str]:
    problems: list[str] = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in ignore:
                continue
            p = f"{path}/{k}"
            if k not in a:
                problems.append(f"{p}: 仅 Python 参考实现有")
            elif k not in b:
                problems.append(f"{p}: 仅 C++ 有")
            else:
                problems.extend(diff_json(a[k], b[k], ignore, p))
        return problems
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            problems.append(f"{path or '<root>'}: 数组长度不同 {len(a)} vs {len(b)}")
        for i in range(min(len(a), len(b))):
            problems.extend(diff_json(a[i], b[i], ignore, f"{path}[{i}]"))
        return problems
    if _is_number(a) and _is_number(b):
        tol = FLOAT_TOL + 1e-12 * max(abs(a), abs(b))
        if abs(a - b) > tol:
            problems.append(f"{path or '<root>'}: 数值不同 {a!r} vs {b!r} (差 {abs(a - b):.3g})")
        return problems
    if type(a) is not type(b):
        return [f"{path or '<root>'}: 类型不同 {type(a).__name__} vs {type(b).__name__}"]
    if a != b:
        return [f"{path or '<root>'}: {a!r} != {b!r}"]
    return problems


def check_journey_ids(a: dict, b: dict) -> list[str]:
    """journey_id 序列 + journey 顺序必须一致（不参与逐字段比较，但单独核对）。"""
    problems: list[str] = []
    ids_a = [j.get("journey_id") for j in a.get("journeys", []) if isinstance(j, dict)]
    ids_b = [j.get("journey_id") for j in b.get("journeys", []) if isinstance(j, dict)]
    if ids_a != ids_b:
        problems.append(f"/journeys[*]/journey_id 序列不同: {ids_a} vs {ids_b}")
    if ids_a and ids_a[0] != a.get("best_journey_id"):
        problems.append(f"/best_journey_id={a.get('best_journey_id')!r} 与第一条 journey {ids_a[0]!r} 不一致")
    fa = a.get("fastest_partial")
    fb = b.get("fastest_partial")
    if isinstance(fa, dict) or isinstance(fb, dict):
        ia = fa.get("journey_id") if isinstance(fa, dict) else None
        ib = fb.get("journey_id") if isinstance(fb, dict) else None
        if ia != ib:
            problems.append(f"/fastest_partial/journey_id 不同: {ia!r} vs {ib!r}")
    return problems


def check_invariants(resp: dict, request: dict) -> list[str]:
    """契约级不变量（只看响应自身，不依赖 C++/Python 谁对）。"""
    problems: list[str] = []
    status = resp.get("status")
    if resp.get("schema_version") != "0.2":
        problems.append("schema_version != 0.2")
    if status == "OK":
        js = resp.get("journeys")
        if not isinstance(js, list) or not js:
            return problems + ["OK 响应没有 journeys"]
        opts = request.get("options") or {}
        mc = opts.get("max_candidates", 5)
        if len(js) > mc:
            problems.append(f"journeys 数量 {len(js)} 超过 max_candidates={mc}")
        if resp.get("best_journey_id") != js[0].get("journey_id"):
            problems.append("best_journey_id 不是第一条 journey_id")
        if js[0].get("is_best") is not True or js[0].get("label") != "recommended":
            problems.append("第一条 journey 必须 is_best=true 且 label=recommended")
        for i, j in enumerate(js):
            if i > 0 and (j.get("is_best") is not False or j.get("label") != "alternative"):
                problems.append(f"journeys[{i}] 应为 is_best=false / alternative")
            ot = j.get("on_time", {})
            if ot.get("probability") is None:
                if ot.get("level") != "unknown" or ot.get("deadline") is not None \
                        or ot.get("latest_depart_at") is not None:
                    problems.append(f"journeys[{i}] 无概率时应 level=unknown/deadline=null/latest=null")
            else:
                p = ot["probability"]
                expect = "safe" if p >= 0.90 else ("tight" if p >= 0.50 else "late")
                if ot.get("level") != expect:
                    problems.append(f"journeys[{i}] probability={p} 与 level={ot.get('level')} 阈值不自洽")
                if ot.get("deadline") is None:
                    problems.append(f"journeys[{i}] 有概率但 deadline=null")
            sm = j.get("summary", {})
            parts = [j.get("score", {}).get("breakdown", {}).get(k, 0) for k in
                     ("time", "walk", "wait", "boarding", "weather")]
            total = j.get("score", {}).get("total", 0)
            if abs(total - sum(parts)) > 0.031:
                problems.append(f"journeys[{i}] score.total={total} 与 breakdown 之和 {sum(parts):.2f} 不一致")
            if sm.get("boardings", 0) != 0 and sm.get("transfers") != max(0, sm["boardings"] - 1):
                problems.append(f"journeys[{i}] transfers 与 boardings 不一致")
            if "walk" not in j.get("modes", []) and "campus_bus" not in j.get("modes", []):
                problems.append(f"journeys[{i}] modes 为空")
            lv = [l.get("mode") for l in j.get("legs", [])]
            if any(x not in ("walk", "wait", "campus_bus") for x in lv):
                problems.append(f"journeys[{i}] legs 有未知 mode")
    elif status == "NO_ROUTE":
        if resp.get("error", {}).get("code") == "DEADLINE_INFEASIBLE":
            fp = resp.get("fastest_partial")
            if not isinstance(fp, dict):
                problems.append("DEADLINE_INFEASIBLE 缺少 fastest_partial")
            else:
                if fp.get("label") != "fastest" or fp.get("is_best") is not False:
                    problems.append("fastest_partial 必须 label=fastest 且 is_best=false")
                if fp.get("on_time", {}).get("level") != "late":
                    problems.append("fastest_partial 应为 late")
            if resp.get("journeys") not in ([], None):
                problems.append("DEADLINE_INFEASIBLE 时 journeys 应为空")
    elif status == "INVALID_REQUEST":
        if resp.get("error", {}).get("code") != "BAD_REQUEST":
            problems.append("INVALID_REQUEST 应配 BAD_REQUEST")
        if resp.get("journeys") not in ([], None):
            problems.append("INVALID_REQUEST 时 journeys 应为空")
    return problems


# ---------- 真实 OD 摘要 ----------

def _fmt_time(iso_text: str | None) -> str:
    if not isinstance(iso_text, str) or len(iso_text) < 16:
        return str(iso_text)
    return iso_text[11:16]


def print_showcase(exe: Path, graph: str, showcase: list[tuple[str, dict]],
                   weather_compare: list[tuple[str, dict]]) -> None:
    if not showcase:
        print("（图上没有可展示的 OD 节点）")
        return
    print("=" * 78)
    print("真实 OD 摘要（C++ planner_cli.exe 实际输出；时间显示为 +08:00 的 HH:MM）")
    print("=" * 78)
    for label, payload in showcase:
        rc, resp, err = run_exe(exe, graph, payload)
        print(f"\n■ {label}  [rc={rc}]")
        if resp is None:
            print(f"  非 JSON 输出: {err.strip()[:300]}")
            continue
        status = resp.get("status")
        if status != "OK":
            err_obj = resp.get("error", {})
            print(f"  status={status} code={err_obj.get('code')} message={err_obj.get('message')}")
            fp = resp.get("fastest_partial")
            if isinstance(fp, dict):
                sm = fp.get("summary", {})
                print(f"  fastest_partial: {fp.get('title')}  {_fmt_time(sm.get('depart_at'))}→"
                      f"{_fmt_time(sm.get('arrive_at'))}  total={sm.get('total_minutes')}min  "
                      f"walk={sm.get('walk_meters')}m  P={fp.get('on_time', {}).get('probability')} "
                      f"level={fp.get('on_time', {}).get('level')}")
            continue
        js = resp.get("journeys", [])
        w = resp.get("weather", {})
        print(f"  status=OK  best={resp.get('best_journey_id')}  journeys={len(js)}  "
              f"weather={w.get('label')}（provided={w.get('provided')}, "
              f"factor={w.get('walk_speed_factor')}, delay={w.get('bus_ride_delay_minutes')}）")
        for i, j in enumerate(js):
            sm = j.get("summary", {})
            ot = j.get("on_time", {})
            tag = "★" if i == 0 else " "
            print(f"  {tag} {j.get('journey_id')} [{j.get('label')}] {j.get('title')}  "
                  f"modes={j.get('modes')}  conf={j.get('confidence')}")
            print(f"      {_fmt_time(sm.get('depart_at'))} 出发 → {_fmt_time(sm.get('arrive_at'))} 到  "
                  f"全程 {sm.get('total_minutes')} 分钟（步行 {sm.get('walk_minutes')} / 候车 "
                  f"{sm.get('wait_minutes')} / 乘车 {sm.get('ride_minutes')}）  "
                  f"{sm.get('walk_meters')} 米  boardings={sm.get('boardings')}")
            on = (f"P={ot.get('probability')} level={ot.get('level')} "
                  f"latest={_fmt_time(ot.get('latest_depart_at'))} deadline={_fmt_time(ot.get('deadline'))}")
            print(f"      准时: {on}")
            print(f"      路线节点: {' → '.join(j.get('path', {}).get('waypoints', []))}")
            print(f"      路名: {j.get('path', {}).get('road_names', [])}")
            print(f"      评分: total={j.get('score', {}).get('total')} "
                  f"breakdown={j.get('score', {}).get('breakdown')}")
            print(f"      reasons: {'；'.join(j.get('score', {}).get('reasons', []))}")
            if j.get("unverified_conditions"):
                print(f"      声明: {'；'.join(j['unverified_conditions'])}")
            legs = j.get("legs", [])
            brief = []
            for l in legs:
                if l.get("mode") == "walk":
                    brief.append(f"walk {l.get('minutes')}min/{l.get('distance_m')}m "
                                 f"({len(l.get('steps', []))} steps)")
                elif l.get("mode") == "wait":
                    brief.append(f"wait {l.get('minutes')}min")
                elif l.get("mode") == "campus_bus":
                    brief.append(f"bus {l.get('line_name')} {l.get('minutes')}min")
            print(f"      legs: {' + '.join(brief)}")
            first_wait = next((l for l in legs if l.get("mode") == "wait"), None)
            if first_wait:
                print(f"      wait.notes: {first_wait.get('notes')}")
            first_bus = next((l for l in legs if l.get("mode") == "campus_bus"), None)
            if first_bus:
                print(f"      bus.stops: {first_bus.get('stops')}")
                print(f"      bus.notes: {first_bus.get('notes')}")

    if weather_compare:
        print()
        print("-" * 78)
        print("天气对照：爱特楼→博学主楼 arrive_by 08:00（best 与步行备选的 score / P / level）")
        print("-" * 78)
        for label, payload in weather_compare:
            rc, resp, _ = run_exe(exe, graph, payload)
            if resp is None or resp.get("status") != "OK":
                print(f"  {label}: 非 OK（{None if resp is None else resp.get('status')}）")
                continue
            js = resp.get("journeys", [])
            best = js[0]
            walk_j = next((j for j in js if j.get("modes") == ["walk"]), None)
            bsm = best.get("summary", {})
            bot = best.get("on_time", {})
            line = (f"  {label:<18} best={best.get('title')}  score={best.get('score', {}).get('total')}  "
                    f"total={bsm.get('total_minutes')}min  步行{bsm.get('walk_minutes')}/候车"
                    f"{bsm.get('wait_minutes')}/乘车{bsm.get('ride_minutes')}  "
                    f"P={bot.get('probability')} {bot.get('level')}")
            if walk_j is not None:
                line += f"  | 步行备选 score={walk_j.get('score', {}).get('total')} " \
                        f"P={walk_j.get('on_time', {}).get('probability')} " \
                        f"{walk_j.get('on_time', {}).get('level')}"
            else:
                line += "  | 无步行备选（已被支配剔除）"
            print(line)


# ---------- 主流程 ----------

def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "planner-cpp" / "build" / "planner_cli.exe"))
    ap.add_argument("--graph", default=str(DEFAULT_GRAPH))
    args = ap.parse_args()

    exe = Path(args.exe)
    if not exe.exists():
        exe = exe.with_suffix("")
    if not exe.exists():
        print(f"[跳过] 找不到 planner_cli：{args.exe}")
        print("       先构建：pwsh planner-cpp/build.ps1")
        print("       —— 这不是失败，但说明 C++ 侧还没有被验证过。")
        return 0

    graph = args.graph
    if not Path(graph).exists():
        if Path(FIXTURE_GRAPH).exists():
            print(f"[提示] 找不到真实图 {graph}，暂时改用小 fixture：{FIXTURE_GRAPH}")
            graph = str(FIXTURE_GRAPH)
        else:
            print(f"[错误] 找不到图数据：{graph}")
            return 1
    graph_mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(Path(graph).stat().st_mtime))
    print(f"图数据: {graph}")
    print(f"        修改时间 {graph_mtime}；{Path(graph).stat().st_size / 1024:.0f} KB")
    print(f"C++:    {exe}")

    cases, showcase, weather_compare = build_cases(graph)

    failures = 0
    executed = 0
    skipped = 0
    total_attempts = 0
    for case in cases:
        if case.get("skip"):
            skipped += 1
            print(f"[跳过] {case['name']}（图上缺少对应节点）")
            continue
        payload = case["payload"]
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ignore = set(BASE_IGNORED)
        if case.get("time_sensitive"):
            ignore |= TIME_IGNORED
        attempts = 3 if case.get("time_sensitive") else 2
        problems: list[str] = []
        rc_cpp = rc_ref = 0
        for attempt in range(attempts):
            total_attempts += 1
            p_cpp, p_ref = start_pair(exe, graph, data)
            rc_cpp, out_cpp, err_cpp = collect(p_cpp, data)
            rc_ref, out_ref, err_ref = collect(p_ref, data)
            problems = []
            try:
                a = json.loads(out_cpp)
            except json.JSONDecodeError:
                problems = [f"C++ 输出不是 JSON (rc={rc_cpp}): {err_cpp.strip()[:300]}"]
                a = None
            try:
                b = json.loads(out_ref)
            except json.JSONDecodeError:
                problems += [f"参考实现输出不是 JSON (rc={rc_ref}): {err_ref.strip()[:300]}"]
                b = None
            if a is not None and b is not None:
                if rc_cpp != rc_ref:
                    problems.append(f"退出码不同: C++ {rc_cpp} vs Python {rc_ref}")
                problems += check_journey_ids(a, b)
                problems += diff_json(a, b, ignore)
                problems += [f"[不变量] {p}" for p in check_invariants(a, payload)]
            if not problems:
                break
        if problems:
            failures += 1
            print(f"[失败] {case['name']}  ({len(problems)} 处问题，重试后仍不一致)")
            for p in problems[:20]:
                print(f"        {p}")
        else:
            executed += 1
            try:
                status = a.get("status")
            except Exception:
                status = "?"
            n_j = len(a.get("journeys", [])) if isinstance(a, dict) else 0
            print(f"[通过] {case['name']}  status={status}  journeys={n_j}  "
                  f"rc_cpp={rc_cpp} rc_ref={rc_ref}")

    # --- CLI 级检查（main.cpp / reference main） ---
    print()
    print("-- CLI 级检查 --")
    valid_payload = None
    for case in cases:
        if not case.get("skip") and case["payload"].get("time", {}).get("mode") == "depart_now":
            valid_payload = case["payload"]
            break
    if valid_payload is None:
        for case in cases:
            if not case.get("skip"):
                valid_payload = case["payload"]
                break
    cli_fail = 0
    if valid_payload is not None:
        data = json.dumps(valid_payload, ensure_ascii=False).encode("utf-8")
        # 1) stdin 非法 JSON → INVALID_REQUEST/BAD_REQUEST，退出码 2
        p_cpp, p_ref = start_pair(exe, graph, b"{not json")
        rc_cpp, out_cpp, _ = collect(p_cpp, b"{not json")
        rc_ref, out_ref, _ = collect(p_ref, b"{not json")
        try:
            a = json.loads(out_cpp)
            b = json.loads(out_ref)
            ok = (rc_cpp == 2 and rc_ref == 2 and a.get("status") == "INVALID_REQUEST"
                  and b.get("status") == "INVALID_REQUEST"
                  and a.get("error", {}).get("code") == "BAD_REQUEST"
                  and b.get("error", {}).get("code") == "BAD_REQUEST"
                  # JSON 解析器的异常措辞（nlohmann vs json.JSONDecodeError）不强求一致
                  and diff_json(a, b, BASE_IGNORED | {"message"}) == [])
        except Exception:
            ok = False
        if ok:
            print("[通过] cli-invalid-json  rc=2  INVALID_REQUEST/BAD_REQUEST")
        else:
            cli_fail += 1
            print(f"[失败] cli-invalid-json  rc_cpp={rc_cpp} rc_ref={rc_ref} "
                  f"cpp={out_cpp.strip()[:120]!r} ref={out_ref.strip()[:120]!r}")
        # 2) 图文件不存在 → PLANNER_ERROR，退出码 3
        missing_graph = str(Path(graph).with_name("__no_such_graph__.json"))
        p_cpp = subprocess.run([str(exe), missing_graph], input=data, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=120)
        p_ref = subprocess.run([sys.executable, str(REF), "--graph", missing_graph], input=data,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        try:
            a = json.loads(p_cpp.stdout.decode("utf-8", "replace"))
            b = json.loads(p_ref.stdout.decode("utf-8", "replace"))
            ok = (p_cpp.returncode == 3 and p_ref.returncode == 3
                  and a.get("status") == "PLANNER_ERROR" and b.get("status") == "PLANNER_ERROR"
                  and a.get("error", {}).get("code") == "PLANNER_ERROR"
                  and b.get("error", {}).get("code") == "PLANNER_ERROR")
        except Exception:
            ok = False
        if ok:
            print("[通过] cli-missing-graph-file  rc=3  PLANNER_ERROR/PLANNER_ERROR")
        else:
            cli_fail += 1
            print(f"[失败] cli-missing-graph-file  rc_cpp={p_cpp.returncode} rc_ref={p_ref.returncode}")
        # 3) exe 缺图参数 → PLANNER_ERROR，退出码 3
        p_cpp = subprocess.run([str(exe)], input=data, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=120)
        try:
            a = json.loads(p_cpp.stdout.decode("utf-8", "replace"))
            ok = (p_cpp.returncode == 3 and a.get("status") == "PLANNER_ERROR"
                  and a.get("error", {}).get("code") == "PLANNER_ERROR")
        except Exception:
            ok = False
        if ok:
            print("[通过] cli-missing-graph-arg  rc=3  PLANNER_ERROR/PLANNER_ERROR")
        else:
            cli_fail += 1
            print(f"[失败] cli-missing-graph-arg  rc_cpp={p_cpp.returncode}")

    print()
    print_showcase(exe, graph, showcase, weather_compare)

    print()
    print("=" * 78)
    total_cases = len(cases)
    print(f"用例：{executed} 通过 / {failures} 失败 / {skipped} 跳过（共 {total_cases}；"
          f"重试 {total_attempts - (executed + failures)} 次）；CLI 检查失败 {cli_fail} 项")
    if failures or cli_fail:
        print("结果：不一致 ✗")
        return 1
    if executed == 0:
        print("结果：没有可执行用例（图上节点缺失太多）✗")
        return 1
    print(f"结果：全部 {executed} 个用例一致 ✓（逐字段，浮点容差 {FLOAT_TOL:g}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
