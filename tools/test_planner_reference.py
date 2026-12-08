"""参考实现的概率模型与核心分支单元测试（不依赖网络，纯标准库）。

    python -m unittest discover -s tools -p 'test_*.py' -v
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("planner_reference", ROOT / "tools" / "planner_reference.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)  # type: ignore[attr-defined]

TZ = timezone(timedelta(hours=8))
FIXED_NOW = int(datetime(2026, 12, 8, 7, 20, tzinfo=TZ).timestamp()) // 60  # 07:20


class TestProbability(unittest.TestCase):
    def test_normal_cdf(self):
        self.assertAlmostEqual(rp.normal_cdf(0), 0.5, places=6)
        self.assertAlmostEqual(rp.normal_cdf(1.28), 0.8997, places=3)

    def test_walk_ontime(self):
        cand = {"kind": "walk", "walk_min": 14, "p90": 19, "walk_m": 0, "edge_seq": []}
        # σ=(19-14)/1.28≈3.906, z=(20-14)/3.906≈1.536 → ≈0.938
        self.assertAlmostEqual(rp.walk_ontime(cand, depart=0, deadline=20), 0.938, places=2)
        # 确定性情形（无方差）
        cand0 = {"kind": "walk", "walk_min": 14, "p90": 14, "walk_m": 0, "edge_seq": []}
        self.assertEqual(rp.walk_ontime(cand0, depart=0, deadline=20), 1.0)
        self.assertEqual(rp.walk_ontime(cand0, depart=0, deadline=13), 0.0)

    def test_bus_ontime_analytic(self):
        # w1 μ=4 p90=6 → σ1=1.5625；w2 μ=2；ride=8；board=3
        # 班次用"当日分钟数"：07:30/07:45/08:00 = [450,465,480]；出发 07:20
        cand = {
            "kind": "bus", "w1": ((4, 0, 6), []), "w2": ((2, 0, 3), []),
            "ride": 8, "board": 3, "deps": [450, 465, 480],
        }
        # deadline=08:10（+50）：三班都能赶上
        # p1=F(450-3-440)=Φ(7-4)/1.5625=0.9726; p2=F(22)-F(7)≈0.0274; p3=0 → ×0.95≈0.95
        self.assertAlmostEqual(rp.bus_ontime(cand, FIXED_NOW, FIXED_NOW + 50), 0.95, places=2)
        # deadline=07:50（+30）：只有第一班 → P≈0.9726×0.95≈0.924
        self.assertAlmostEqual(rp.bus_ontime(cand, FIXED_NOW, FIXED_NOW + 30), 0.924, places=2)
        # deadline=07:35（+15）：全赶不上
        self.assertEqual(rp.bus_ontime(cand, FIXED_NOW, FIXED_NOW + 15), 0.0)

    def test_leave_by(self):
        walk = {"kind": "walk", "walk_min": 14, "p90": 19, "walk_m": 0, "edge_seq": []}
        self.assertEqual(rp.walk_leave_by(walk, FIXED_NOW + 50), FIXED_NOW + 50 - 19 - 3)
        bus = {
            "kind": "bus", "w1": ((4, 0, 6), []), "w2": ((2, 0, 3), []),
            "ride": 8, "board": 3, "deps": [450, 465, 480],
        }
        # 能赶上的班次里取 max(d_abs-3-6-3)：08:00 班 → 07:48 → FIXED_NOW+28
        self.assertEqual(rp.bus_leave_by(bus, FIXED_NOW + 50), FIXED_NOW + 28)

    def test_levels(self):
        self.assertEqual(rp.level_of(0.95), "safe")
        self.assertEqual(rp.level_of(0.60), "tight")
        self.assertEqual(rp.level_of(0.10), "late")


class TestRunEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = rp.load_graph(str(ROOT / "data" / "graph.jianhu-bohu.json"))
        cls.orig_now = rp.now_minutes
        rp.now_minutes = lambda: FIXED_NOW  # 固定 07:20，测试可复现

    @classmethod
    def tearDownClass(cls) -> None:
        rp.now_minutes = cls.orig_now

    def _req(self, mode: str, value: str | None) -> dict:
        return {
            "origin": {"node_id": "jh_main", "name": "鉴湖主楼"},
            "destination": {"node_id": "nh_bohu_zhu", "name": "博学主楼（新1）"},
            "time": {"mode": mode, "value": value},
        }

    def test_depart_now_walk(self):
        resp = rp.run(self._req("depart_now", None), self.graph)
        self.assertEqual(resp["status"], "OK")
        j = resp["journeys"][0]
        self.assertEqual(j["summary"]["total_minutes"], 14)
        self.assertEqual(j["summary"]["walk_meters"], 901)
        self.assertTrue(all(l["mode"] == "walk" for l in j["legs"]))
        self.assertEqual(j["on_time"]["level"], "safe")

    def test_arrive_by_walk_recommended(self):
        # 07:20 查 08:00 前到：步行 14min 稳妥，leave-by = 8:00 - p90(19) - 3 = 07:38
        resp = rp.run(self._req("arrive_by", "2026-12-08T08:00:00+08:00"), self.graph)
        self.assertEqual(resp["status"], "OK")
        j = resp["journeys"][0]
        self.assertEqual(j["on_time"]["level"], "safe")
        self.assertEqual(j["on_time"]["latest_depart_at"], "2026-12-08T07:38:00+08:00")
        self.assertEqual(j["legs"][0]["mode"], "walk")
        self.assertGreaterEqual(j["on_time"]["probability"], 0.9)

    def test_no_route_late(self):
        # 07:58 查 08:00 前到：步行要 14 分钟，必然迟到 → NO_ROUTE + fastest_partial
        rp.now_minutes = lambda: FIXED_NOW + 38
        try:
            resp = rp.run(self._req("arrive_by", "2026-12-08T08:00:00+08:00"), self.graph)
        finally:
            rp.now_minutes = lambda: FIXED_NOW
        self.assertEqual(resp["status"], "NO_ROUTE")
        self.assertEqual(resp["error"]["code"], "DEADLINE_INFEASIBLE")
        self.assertIn("fastest_partial", resp)
        self.assertEqual(resp["fastest_partial"]["on_time"]["level"], "late")

    def test_bus_journey_shape(self):
        # 用真实图构造班车候选（含真实步行边序列），验证 wait/campus_bus 腿的组装
        cands = rp.bus_candidates(self.graph, "jh_main", "nh_bohu_zhu")
        self.assertGreaterEqual(len(cands), 1)
        # 选"鉴湖站→博学楼站"方向的那条（反向班次是绕行候选，不作展示验证）
        cand = next(c for c in cands if c["s1"] == "jh_dingding_stop")
        journey, arrive, walk_m = rp.build_journey(
            self.graph, cand, "depart_now", FIXED_NOW, None, 0.95, "safe"
        )
        modes = [l["mode"] for l in journey["legs"]]
        self.assertIn("wait", modes)
        self.assertIn("campus_bus", modes)
        self.assertEqual(modes[0], "walk")
        self.assertEqual(modes[-1], "walk")
        self.assertEqual(journey["on_time"]["probability"], 0.95)


if __name__ == "__main__":
    unittest.main()
