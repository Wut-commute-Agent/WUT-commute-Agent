# -*- coding: utf-8 -*-
"""规划器端到端黄金用例（直接调 C++ planner_cli，真实三校区图）。

运行（仓库根目录）：
    pwsh planner-cpp/build.ps1
    python -m unittest discover -s tests -p 'test_*.py' -v

时间相关用例用相对时间（今天/明天/下一个工作日），避免固定日期过期。
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "planner-cpp" / "build" / "planner_cli.exe"
GRAPH = ROOT / "data" / "graph.campus-mm.json"
TZ = timezone(timedelta(hours=8))


def now_local() -> datetime:
    return datetime.now(TZ)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:00+08:00")


def run_planner(req: dict) -> dict:
    proc = subprocess.run(
        [str(EXE), str(GRAPH)],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
    )
    raw = proc.stdout.decode("utf-8", "replace").strip()
    if not raw:
        raise AssertionError(f"planner no output; exit={proc.returncode}; stderr={proc.stderr.decode('utf-8', 'replace')[:300]}")
    return json.loads(raw)


def next_weekday_0800() -> datetime | None:
    """72 小时内最近的周一~周五 08:00；没有则 None（校园巴士测试用）。"""
    base = now_local().replace(hour=8, minute=0, second=0, microsecond=0)
    for add in range(0, 4):
        dt = base + timedelta(days=add)
        if dt <= now_local():
            continue
        if dt.weekday() < 5:
            return dt
    return None


def weekend_evening_within_72h() -> datetime | None:
    """72 小时内最近的周六/周日 19:00；没有则 None。

    周末校园巴士/慧园专线停运，只有步行 + 鉴湖线/西院线，用于验证“晴天步行 vs 雨天叮叮车”的对照。
    工作日早上校园巴士也会参与竞争（可能成为 best），所以这几条对照用例只在周末跑。
    """
    for add in range(0, 4):
        dt = (now_local() + timedelta(days=add)).replace(hour=19, minute=0, second=0, microsecond=0)
        if dt > now_local() and dt.weekday() >= 5 and dt <= now_local() + timedelta(hours=72):
            return dt
    return None


def weather(condition: str = "rain", label: str = "小雨") -> dict:
    return {
        "valid_at": iso(now_local() + timedelta(hours=1)),
        "condition": condition, "label": label,
        "temperature_c": 8.0, "feels_like_c": 5.0,
        "precipitation_probability": 85, "precipitation_mm": 2.0,
        "wind_speed_kmh": 18.0, "wind_direction_deg": 45,
        "humidity": 88, "uv_index": 1.0, "aqi": 60,
        "source": "test-fixture", "fetched_at": iso(now_local()), "is_forecast": True,
    }


@unittest.skipUnless(EXE.exists(), "先运行 pwsh planner-cpp/build.ps1")
class PlannerCases(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    def _req(self, origin, dest, *, mode="depart_now", value=None, weather_obj=None, **extra):
        req = {
            "origin": {"node_id": origin},
            "destination": {"node_id": dest},
            "time": {"mode": mode, "value": value},
            "preferences": [],
            "options": {"max_candidates": 5, "include_modes": ["walk", "campus_bus"]},
        }
        if weather_obj is not None:
            req["weather"] = weather_obj
        req.update(extra)
        return req

    # ---- 1. 用户举的例子：爱特楼 → 学海楼，经过工大路 ----
    def test_aite_to_xuehai_via_gongda_road(self):
        t = (now_local() + timedelta(hours=1)).replace(minute=30, second=0, microsecond=0)
        if t <= now_local():
            t += timedelta(hours=1)
        r = run_planner(self._req("jh_aite", "jh_xuehai", mode="depart_at", value=iso(t)))
        self.assertEqual(r["status"], "OK")
        best = r["journeys"][0]
        self.assertIn("工大路", best["path"]["waypoints"])
        self.assertIn("工大路", best["path"]["road_names"])
        self.assertIn("工大路", best["title"])
        best_walk = next(l for l in best["legs"] if l["mode"] == "walk")
        steps_text = " ".join(s["instruction"] for s in best_walk["steps"])
        self.assertIn("工大路", steps_text)
        self.assertIn("学海楼", steps_text)
        self.assertEqual(best["label"], "recommended")
        self.assertTrue(best["is_best"])
        # 走 5 分钟能到，不应再凑一个 14 分钟的叮叮车备选
        self.assertEqual([j["modes"] for j in r["journeys"]], [["walk"]])
        self.assertEqual(best["summary"]["total_minutes"], 5)
        self.assertEqual(best["summary"]["walk_meters"], 404)

    # ---- 2. 八点前到：晴天步行第一 + 鉴湖线备选；最晚出发 & 准时概率 ----
    def test_arrive_by_clear_best_walk(self):
        target = weekend_evening_within_72h()
        if target is None:
            self.skipTest("72 小时内没有周末 19:00（工作日校园巴士会参与竞争，跳过「步行 vs 鉴湖线」对照）")
        r = run_planner(self._req("jh_aite", "nh_bohu_zhu", mode="arrive_by", value=iso(target)))
        self.assertEqual(r["status"], "OK")
        titles = [j["title"] for j in r["journeys"]]
        self.assertTrue(titles[0].startswith("步行"), titles)
        self.assertTrue(any("鉴湖线" in t for t in titles), titles)
        best = r["journeys"][0]
        ot = best["on_time"]
        self.assertEqual(ot["level"], "safe")
        self.assertGreaterEqual(ot["probability"], 0.9)
        self.assertEqual(ot["deadline"], iso(target))
        self.assertTrue(ot["latest_depart_at"])
        self.assertIn("地下通道", best["path"]["waypoints"])
        # 备选不应有被步行支配的垃圾（鉴湖线回行 / 西院线去行的奇葩换乘）
        for j in r["journeys"]:
            self.assertNotIn("回行", j["title"])

    # ---- 3. 同一问句换成雨天：步行降速 + 淋雨惩罚 → 叮叮车反超 ----
    def test_arrive_by_rain_prefers_bus(self):
        target = weekend_evening_within_72h()
        if target is None:
            self.skipTest("72 小时内没有周末 19:00（工作日校园巴士会参与竞争，跳过「晴天步行 vs 雨天叮叮车」对照）")
        r = run_planner(self._req("jh_aite", "nh_bohu_zhu", mode="arrive_by", value=iso(target), weather_obj=weather("rain", "小雨")))
        self.assertEqual(r["status"], "OK")
        w = r["weather"]
        self.assertTrue(w["provided"])
        self.assertAlmostEqual(w["walk_speed_factor"], 0.85, places=3)
        self.assertEqual(w["bus_ride_delay_minutes"], 1)
        self.assertLess(w["bus_reliability"], 0.95)
        self.assertTrue(any("步行速度 ×0.85" in x for x in w["impacts"]), w["impacts"])
        best = r["journeys"][0]
        self.assertIn("鉴湖线", best["title"])
        self.assertTrue(best["is_best"])
        walk_alt = next(j for j in r["journeys"] if j["modes"] == ["walk"])
        self.assertGreater(walk_alt["summary"]["walk_minutes"], best["summary"]["walk_minutes"])
        self.assertGreater(walk_alt["score"]["total"], best["score"]["total"])
        self.assertEqual(best["summary"]["ride_minutes"], 9)  # 8 + 雨天延误 1
        self.assertIn("小雨", " ".join(best["score"]["reasons"]))
        self.assertIn("rain", r["weather"]["condition"])

    # ---- 4. 少走路偏好：晴天也会选叮叮车 ----
    def test_least_walk_prefers_bus(self):
        target = weekend_evening_within_72h()
        if target is None:
            self.skipTest("72 小时内没有周末 19:00（工作日校园巴士会参与竞争，跳过「least_walk 选叮叮车」对照）")
        r = run_planner(self._req("jh_aite", "nh_bohu_zhu", mode="arrive_by", value=iso(target),
                                  preferences=["least_walk"]))
        self.assertEqual(r["status"], "OK")
        best = r["journeys"][0]
        self.assertIn("鉴湖线", best["title"])
        self.assertIn("少走路", " ".join(best["score"]["reasons"]))

    # ---- 5. 只走路 / 只坐车 ----
    def test_include_modes(self):
        target = (now_local() + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        walk_only = run_planner(self._req("jh_aite", "nh_bohu_zhu", mode="arrive_by", value=iso(target),
                                          options={"max_candidates": 5, "include_modes": ["walk"]}))
        self.assertEqual([j["modes"] for j in walk_only["journeys"]], [["walk"]])
        bus_only = run_planner(self._req("jh_aite", "nh_bohu_zhu", mode="arrive_by", value=iso(target),
                                         options={"max_candidates": 5, "include_modes": ["campus_bus"]}))
        self.assertTrue(bus_only["journeys"])
        self.assertTrue(all("campus_bus" in j["modes"] for j in bus_only["journeys"]))

    # ---- 6. 跨校区：鉴湖 → 马房山图书馆 有车可选 ----
    def test_cross_campus_to_mfs_library(self):
        target = (now_local() + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        r = run_planner(self._req("jh_aite", "mfs_library", mode="arrive_by", value=iso(target)))
        self.assertEqual(r["status"], "OK")
        self.assertGreaterEqual(len(r["journeys"]), 1)
        best = r["journeys"][0]
        self.assertIn("马房山图书馆", best["path"]["waypoints"][-1])
        # 至少有一个备选是西院线/校园巴士（视星期几），不能只有步行
        self.assertTrue(any("步行" not in j["title"] for j in r["journeys"]), [j["title"] for j in r["journeys"]])
        # 不能出现等 8 小时车的候选
        for j in r["journeys"]:
            self.assertLess(j["summary"]["total_minutes"], 120, j["title"])

    # ---- 7. 工作日：东院教四楼 → 管理学院 校园巴士 ----
    def test_weekday_school_bus(self):
        target = next_weekday_0800()
        if target is None:
            self.skipTest("72 小时内没有工作日 08:00（校园巴士仅工作日运行）")
        r = run_planner(self._req("mfs_hongyi", "nh_glxy", mode="arrive_by", value=iso(target)))
        self.assertEqual(r["status"], "OK")
        titles = [j["title"] for j in r["journeys"]]
        self.assertTrue(titles[0].startswith("校园巴士"), titles)
        # title 不应重复成「校园巴士 · 校园巴士（去行）」
        for t in titles:
            self.assertNotIn("校园巴士 · 校园巴士", t)

    # ---- 8. 无 deadline：不再假装 safe ----
    def test_depart_now_unknown_level(self):
        r = run_planner(self._req("jh_xuehai", "nh_bohu_zhu", mode="depart_now", value=None))
        self.assertEqual(r["status"], "OK")
        for j in r["journeys"]:
            self.assertIsNone(j["on_time"]["probability"])
            self.assertEqual(j["on_time"]["level"], "unknown")
            self.assertIsNone(j["on_time"]["latest_depart_at"])

    # ---- 9. 不可达：快到点的 deadline → NO_ROUTE + fastest_partial ----
    def test_deadline_infeasible(self):
        deadline = now_local() + timedelta(minutes=2)
        r = run_planner(self._req("jh_aite", "mfs_library", mode="arrive_by", value=iso(deadline)))
        self.assertEqual(r["status"], "NO_ROUTE")
        self.assertEqual(r["error"]["code"], "DEADLINE_INFEASIBLE")
        self.assertIn("fastest_partial", r)
        self.assertEqual(r["fastest_partial"]["label"], "fastest")
        self.assertFalse(r["fastest_partial"]["is_best"])
        for j in r["journeys"]:
            self.assertLess(j["summary"]["total_minutes"], 120)

    # ---- 10. 错误处理 ----
    def test_same_node(self):
        r = run_planner(self._req("jh_aite", "jh_aite"))
        self.assertEqual(r["status"], "INVALID_REQUEST")
        self.assertEqual(r["error"]["code"], "BAD_REQUEST")

    def test_unknown_node(self):
        r = run_planner(self._req("jh_aite", "no_such_place"))
        self.assertEqual(r["status"], "NO_ROUTE")
        self.assertEqual(r["error"]["code"], "NO_EDGE")

    def test_bad_request(self):
        r = run_planner({"origin": {"node_id": "jh_aite"}})
        self.assertEqual(r["status"], "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main(verbosity=2)
