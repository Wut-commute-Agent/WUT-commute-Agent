#!/usr/bin/env python
"""固定时刻的 OD 演示：07:20 查"08:00 前从鉴湖主楼到博学主楼"。

输出步行与叮叮车两种候选的准时概率与最晚出发时间，用来人工核对模型。
    python tools/demo_od.py
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("planner_reference", ROOT / "tools" / "planner_reference.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)  # type: ignore[attr-defined]

TZ = timezone(timedelta(hours=8))
NOW = int(datetime(2026, 12, 8, 7, 20, tzinfo=TZ).timestamp()) // 60  # 07:20
DEADLINE = NOW + 40  # 08:00


def main() -> int:
    g = rp.load_graph(str(ROOT / "data" / "graph.jianhu-bohu.json"))
    walk = rp.walk_candidate(g, "jh_main", "nh_bohu_zhu")
    buses = [c for c in rp.bus_candidates(g, "jh_main", "nh_bohu_zhu") if c["s1"] == "jh_dingding_stop"]
    bus = buses[0] if buses else None

    print("场景：07:20 从鉴湖主楼出发，08:00 前到博学主楼\n")
    if walk:
        p = rp.walk_ontime(walk, NOW, DEADLINE)
        lb = rp.walk_leave_by(walk, DEADLINE)
        print(f"纯步行：{walk['walk_min']} 分钟 / {int(walk['walk_m'])} 米")
        print(f"  准时概率 P = {p:.3f}（{rp.level_of(p)}）")
        print(f"  最晚 {rp.format_iso(lb)[11:16]} 出发")
    if bus:
        p = rp.bus_ontime(bus, NOW, DEADLINE)
        lb = rp.bus_leave_by(bus, DEADLINE)
        print(f"\n叮叮车：步行 {bus['w1'][0][0]} 分 → 等车 → 乘车 {bus['ride']} 分 → 步行 {bus['w2'][0][0]} 分")
        print(f"  准时概率 P = {p:.3f}（{rp.level_of(p)}）")
        if lb is not None:
            print(f"  最晚 {rp.format_iso(lb)[11:16]} 出发")
    return 0


if __name__ == "__main__":
    sys.exit(main())
