# -*- coding: utf-8 -*-
"""三校区 + 天气场景演示（直接调 C++ planner_cli，不联网）。

    python tools/demo_scenarios.py
    python tools/demo_scenarios.py --exe planner-cpp/build/planner_cli.exe

四个场景：
1. 爱特楼 → 学海楼（经过工大路）
2. 爱特楼 → 博学主楼，明天 08:00 前到（晴天 vs 小雨，看推荐如何变化）
3. 鉴湖（爱特楼）→ 马房山图书馆，明天 08:00 前到
4. 南湖图书馆 → 西院图书馆，明天 08:00 前到
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TZ = timezone(timedelta(hours=8))


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:00+08:00")


def run(exe, graph, req):
    proc = subprocess.run([str(exe), str(graph)], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    return json.loads(proc.stdout.decode("utf-8"))


def show(r, max_alt=2):
    if r.get("status") != "OK":
        print("   ", r.get("status"), r.get("error"))
        p = r.get("fastest_partial")
        if p:
            print("    最快也要:", p["summary"]["total_minutes"], "分钟 →", p["summary"]["arrive_at"][11:16], "到")
        return
    for i, j in enumerate(r["journeys"][: 1 + max_alt]):
        s, ot = j["summary"], j["on_time"]
        mark = "★推荐" if j["is_best"] else " 备选"
        tail = ""
        if ot["level"] != "unknown":
            tail = f" | 最晚 {ot['latest_depart_at'][11:16]} 出发 P={ot['probability']} {ot['level']}"
        print(f"   {mark} {j['title']}：{s['depart_at'][11:16]}→{s['arrive_at'][11:16]} {s['total_minutes']}min"
              f"（步行{s['walk_minutes']}/候车{s['wait_minutes']}/乘车{s['ride_minutes']}）{tail}")
        print("        节点:", " → ".join(j["path"]["waypoints"]))
        if j["is_best"]:
            for leg in j["legs"]:
                for st in leg.get("steps", [])[:4]:
                    print("         ·", st["instruction"])
                if leg["mode"] == "wait":
                    print("         ·", leg.get("notes", ""))
    if r.get("weather", {}).get("provided"):
        print("   天气:", r["weather"]["label"], "|", "；".join(r["weather"]["impacts"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "planner-cpp" / "build" / "planner_cli.exe"))
    ap.add_argument("--graph", default=str(ROOT / "data" / "graph.campus-mm.json"))
    args = ap.parse_args()

    now = datetime.now(TZ)
    target = (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    soon = (now + timedelta(hours=1)).replace(minute=30, second=0, microsecond=0)

    def req(o, d, mode, value, weather=None):
        q = {"origin": {"node_id": o}, "destination": {"node_id": d},
             "time": {"mode": mode, "value": value}}
        if weather:
            q["weather"] = weather
        return q

    rain = {"valid_at": iso(target), "condition": "rain", "label": "小雨", "temperature_c": 8.4,
            "feels_like_c": 5.6, "precipitation_probability": 80, "precipitation_mm": 1.2,
            "wind_speed_kmh": 18.0, "wind_direction_deg": 45, "humidity": 88, "uv_index": 1.2,
            "aqi": 62, "source": "demo-fixture", "fetched_at": iso(now), "is_forecast": True}

    print("场景 1：爱特楼 → 学海楼（经过工大路）")
    show(run(args.exe, args.graph, req("jh_aite", "jh_xuehai", "depart_at", iso(soon))))
    print("\n场景 2a：爱特楼 → 博学主楼，明天 08:00 前到（晴 / 无天气数据）")
    show(run(args.exe, args.graph, req("jh_aite", "nh_bohu_zhu", "arrive_by", iso(target))))
    print("\n场景 2b：同一问句，小雨")
    show(run(args.exe, args.graph, req("jh_aite", "nh_bohu_zhu", "arrive_by", iso(target), rain)))
    print("\n场景 3：爱特楼 → 马房山图书馆，明天 08:00 前到")
    show(run(args.exe, args.graph, req("jh_aite", "mfs_library", "arrive_by", iso(target))))
    print("\n场景 4：南湖图书馆 → 西院图书馆，明天 08:00 前到")
    show(run(args.exe, args.graph, req("nh_library", "mfs_w_library", "arrive_by", iso(target))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
