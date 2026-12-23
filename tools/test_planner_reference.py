"""规划器参考实现（tools/planner_reference.py）的单元测试 —— v0.3 / campus-mm-0.5。

纯标准库、不依赖网络；用 `planner-cpp/tests/fixture_graph.json` 小图锁定确定性行为，
有真实图 `data/graph.campus-mm.json` 时再跑一组真实 OD 的回归测试（缺失则跳过）。

    python -m unittest discover -s tools -p 'test_*.py' -v

覆盖：天气折算（factor/delay/reliability/exposure/impacts）、步行 steps 缩放、准时概率
（步行正态 CDF；公交 catch × walk2 × 可靠度）、latest_depart_at、arrive_by 选择与
NO_ROUTE/DEADLINE_INFEASIBLE + fastest_partial、支配剔除、步行≤15 裁剪、include_modes、
preferences 权重与 reasons、service_days、错误码、waypoints/road_names/title、真实 OD。
"""

from __future__ import annotations

import importlib.util
import json
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "planner-cpp" / "tests" / "fixture_graph.json"
REAL_GRAPH = ROOT / "data" / "graph.campus-mm.json"

spec = importlib.util.spec_from_file_location("planner_reference", ROOT / "tools" / "planner_reference.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)  # type: ignore[attr-defined]

# 固定“现在”：2026-12-21（周一）07:20 +08:00（这样 fixture 里周一至周五的“马房山线”会运行）。
MON_NOW = rp.parse_iso("2026-12-21T07:20:00+08:00")
SUN_NOW = rp.parse_iso("2026-12-20T07:20:00+08:00")


def _rain(label="小雨"):
    return {
        "valid_at": "2026-12-21T08:00:00+08:00", "condition": "rain", "label": label,
        "temperature_c": 8.4, "feels_like_c": 5.6,
        "precipitation_probability": 80, "precipitation_mm": 1.2,
        "wind_speed_kmh": 18.0, "wind_direction_deg": 45, "humidity": 88,
        "uv_index": 1.2, "aqi": 62, "source": "open-meteo",
        "fetched_at": "2026-12-21T07:10:00+08:00", "is_forecast": True,
    }


def _heavy_arrive():
    return {
        "valid_at": "2026-12-21T08:00:00+08:00", "condition": "heavy_rain", "label": "大雨",
        "temperature_c": 12.0, "feels_like_c": 10.0,
        "precipitation_probability": 95, "wind_speed_kmh": 15.0,
        "uv_index": 1.0, "source": "open-meteo", "is_forecast": True,
    }


def _clear_arrive():
    return {
        "valid_at": "2026-12-21T08:00:00+08:00", "condition": "clear", "label": "晴",
        "temperature_c": 20.0, "feels_like_c": 20.0,
        "precipitation_probability": 5, "wind_speed_kmh": 8.0,
        "uv_index": 3.0, "source": "open-meteo", "is_forecast": True,
    }


def _req(origin, dest, mode, value, *, weather=None, preferences=None, options=None):
    r = {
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


def _next_clock(now_min: int, hhmm: str, min_lead: int) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    day = (now_min + 8 * 60) // 1440
    cand = day * 1440 + h * 60 + m - 8 * 60
    while cand < now_min + min_lead:
        cand += 1440
    return cand


def _next_weekday_clock(now_min: int, weekday: int, hhmm: str, min_lead: int) -> int:
    """下一个 ISO 星期 weekday（周一=1）的本地 HH:MM，且距 now 至少 min_lead 分钟。"""
    h, m = (int(x) for x in hhmm.split(":"))
    day = (now_min + 8 * 60) // 1440
    cand = day * 1440 + h * 60 + m - 8 * 60
    while cand < now_min + min_lead or rp.iso_weekday((cand + 8 * 60) // 1440) != weekday:
        cand += 1440
    return cand


# =====================================================================
# 一、天气折算（§4.2）
# =====================================================================

class TestWeather(unittest.TestCase):
    def test_absent_defaults(self):
        wd = rp.derive_weather({})
        self.assertFalse(wd["provided"])
        self.assertEqual(wd["label"], "未提供（按晴好天气）")
        self.assertEqual(wd["walk_factor"], 1.0)
        self.assertEqual(wd["delay"], 0)
        self.assertEqual(wd["reliability"], 0.95)
        self.assertEqual((wd["ww"], wd["ww_wait"]), (0.0, 0.0))
        self.assertEqual(wd["impacts"], ["未提供天气数据，按晴好天气估算"])
        wj = rp.weather_json(wd)
        self.assertIsNone(wj["valid_at"])
        self.assertIsNone(wj["condition"])
        self.assertEqual(wj["bus_reliability"], 0.95)

    def test_rain(self):
        wd = rp.derive_weather({"weather": _rain()})
        self.assertTrue(wd["provided"])
        self.assertEqual(wd["condition"], "rain")
        self.assertEqual(wd["label"], "小雨")
        self.assertAlmostEqual(wd["walk_factor"], 0.85)
        self.assertEqual(wd["delay"], 1)
        self.assertAlmostEqual(wd["reliability"], 0.9215)
        self.assertEqual((wd["ww"], wd["ww_wait"]), (1.0, 0.5))
        self.assertTrue(wd["effective"])
        self.assertEqual(wd["impacts"], [
            "小雨：步行速度 ×0.85",
            "小雨：上车后乘车时间 +1 分钟",
            "小雨：步行/候车计入舒适度惩罚",
        ])
        wj = rp.weather_json(wd)
        assert wj["bus_reliability"] is not None
        self.assertEqual(round(wj["bus_reliability"] * 10000), 9215)
        self.assertEqual(wj["bus_reliability"], 0.9215)

    def test_cold_clear_still_reports_speed_factor(self):
        """晴但体感 -5.5℃ → factor 0.95；impacts 必须报降速（与 condition 无关）。"""
        w = {"valid_at": "2026-12-21T08:00:00+08:00", "condition": "clear", "label": "晴",
             "temperature_c": -2.0, "feels_like_c": -5.5, "wind_speed_kmh": 8.0,
             "uv_index": 2.0, "precipitation_probability": 0, "source": "open-meteo"}
        wd = rp.derive_weather({"weather": w})
        self.assertAlmostEqual(wd["walk_factor"], 0.95)
        self.assertEqual(wd["delay"], 0)
        self.assertAlmostEqual(wd["reliability"], 0.95)
        self.assertAlmostEqual(wd["ww"], 0.2)
        self.assertAlmostEqual(wd["ww_wait"], 0.3)
        self.assertEqual(wd["impacts"], ["晴：步行速度 ×0.95", "晴：步行/候车计入舒适度惩罚"])
        self.assertEqual(rp.weather_json(wd)["bus_reliability"], 0.95)

    def test_hot_wind_uv_precip(self):
        w = {"valid_at": "2026-12-21T08:00:00+08:00", "condition": "clear", "label": "晴",
             "temperature_c": 35.0, "feels_like_c": 36.0, "wind_speed_kmh": 32.0,
             "uv_index": 7.0, "precipitation_probability": 70, "source": "open-meteo"}
        wd = rp.derive_weather({"weather": w})
        # factor = 0.92 (feels>=33) * 0.95 (wind>=30) = 0.874
        self.assertAlmostEqual(wd["walk_factor"], 0.92 * 0.95, places=12)
        # ww: 0.6+0.1*3=0.9; +0.2(uv) +0.2(wind) +0.3(precip>=60&clear) = 1.6
        self.assertAlmostEqual(wd["ww"], 1.6, places=12)
        # ww_wait: 0.2 + 0.3(wind) + 0.15(precip) = 0.65
        self.assertAlmostEqual(wd["ww_wait"], 0.65, places=12)
        self.assertEqual(wd["delay"], 0)
        self.assertEqual(wd["impacts"], ["晴：步行速度 ×0.87", "晴：步行/候车计入舒适度惩罚"])
        # 倍率展示固定两位小数，与 score.reasons 共用同一格式
        self.assertEqual(rp.fmt_factor(wd["walk_factor"]), "0.87")

    def test_condition_tables(self):
        cases = {
            "drizzle": (0.93, 0, 0.98, 0.4, 0.2),
            "rain": (0.85, 1, 0.97, 1.0, 0.5),
            "heavy_rain": (0.75, 2, 0.95, 2.0, 1.0),
            "thunderstorm": (0.70, 2, 0.95, 3.0, 1.5),
            "snow": (0.75, 2, 0.95, 1.5, 1.0),
            "fog": (0.90, 1, 0.96, 0.3, 0.2),
        }
        for cond, (factor, delay, relf, ww, ww_wait) in cases.items():
            with self.subTest(cond=cond):
                w = {"valid_at": "2026-12-21T08:00:00+08:00", "condition": cond,
                     "temperature_c": 15.0, "feels_like_c": 15.0}
                wd = rp.derive_weather({"weather": w})
                self.assertAlmostEqual(wd["walk_factor"], factor)
                self.assertEqual(wd["delay"], delay)
                self.assertAlmostEqual(wd["reliability"], 0.95 * relf)
                self.assertEqual((wd["ww"], wd["ww_wait"]), (ww, ww_wait))
                self.assertTrue(wd["impacts"][0].endswith(f"步行速度 ×{rp.fmt_factor(factor)}"))
        # 严重天气：可靠性 0.95 → 0.9025（P 至少 ≈0.902，不会掉到 tight）
        self.assertAlmostEqual(0.95 * 0.95, 0.9025)

    def test_heavy_rain_safe_reliability(self):
        w = _heavy_arrive()
        wd = rp.derive_weather({"weather": w})
        self.assertAlmostEqual(wd["reliability"], 0.9025)
        self.assertEqual(rp.weather_json(wd)["bus_reliability"], 0.9025)
        self.assertEqual(wd["delay"], 2)
        self.assertEqual(len(wd["impacts"]), 3)

    def test_garbage_fields_ignored(self):
        w = {"valid_at": 123, "condition": 456, "label": 7, "temperature_c": "hot",
             "feels_like_c": "warm", "wind_speed_kmh": "strong", "uv_index": "high",
             "precipitation_probability": "many", "source": 9}
        wd = rp.derive_weather({"weather": w})
        self.assertTrue(wd["provided"])
        self.assertEqual(wd["condition"], "clear")
        self.assertEqual(wd["label"], "晴")
        self.assertEqual(wd["walk_factor"], 1.0)
        self.assertEqual(wd["delay"], 0)
        self.assertEqual(wd["reliability"], 0.95)
        self.assertEqual(wd["impacts"], ["无天气调整"])
        wj = rp.weather_json(wd)
        self.assertIsNone(wj["valid_at"])
        self.assertIsNone(wj["valid_at"])

    def test_weather_not_object_treated_as_absent(self):
        for bad in (None, "rain", 5, [1, 2]):
            wd = rp.derive_weather({"weather": bad})
            self.assertFalse(wd["provided"])
            self.assertEqual(wd["walk_factor"], 1.0)


# =====================================================================
# 二、概率 / latest / 等级
# =====================================================================

class TestProbability(unittest.TestCase):
    def test_normal_cdf(self):
        self.assertAlmostEqual(rp.normal_cdf(0), 0.5, places=9)
        self.assertAlmostEqual(rp.normal_cdf(1.28), 0.8997, places=3)

    def test_walk_ontime(self):
        cand = {"is_walk": True, "walk": {"mu": 14, "p90": 19}, "w1": None, "w2": None,
                "board": 0, "ride_adj": 0, "deps": []}
        # σ=(19-14)/1.28≈3.90625；z=(20-14)/σ≈1.536 → ≈0.938
        self.assertAlmostEqual(rp.walk_prob(cand, 0, 20), 0.938, places=2)
        cand0 = {"is_walk": True, "walk": {"mu": 14, "p90": 14}, "w1": None, "w2": None,
                 "board": 0, "ride_adj": 0, "deps": []}
        self.assertEqual(rp.walk_prob(cand0, 0, 20), 1.0)
        self.assertEqual(rp.walk_prob(cand0, 0, 13), 0.0)
        # sigma=max((p90-mu)/1.28,0)：p90<mu 时按 0 处理
        cand_neg = {"is_walk": True, "walk": {"mu": 10, "p90": 8}, "w1": None, "w2": None,
                    "board": 0, "ride_adj": 0, "deps": []}
        self.assertEqual(rp.walk_prob(cand_neg, 0, 10), 1.0)
        self.assertEqual(rp.walk_prob(cand_neg, 0, 9), 0.0)

    def _bus_cand(self):
        # w1 μ=4 p90=6 → σ1=1.5625；w2 μ=2 p90=3 → σ2=0.78125；ride=8；board=3
        base = rp.parse_iso("2026-12-21T07:20:00+08:00")
        return {
            "is_walk": False, "walk": None,
            "w1": {"mu": 4, "p90": 6}, "w2": {"mu": 2, "p90": 3},
            "ride_adj": 8, "board": 3,
            "deps": [base + 10, base + 25, base + 40],  # 07:30 / 07:45 / 08:00
        }, base

    def test_bus_ontime_analytic(self):
        cand, now = self._bus_cand()
        # deadline 08:10：三班都能赶上，P → ≈0.95
        self.assertAlmostEqual(rp.bus_prob(cand, now, now + 50, 0.95), 0.95, places=2)
        # deadline 07:50：只有 07:30 一班能到（08:00 班 08:00+8+2=08:10 太晚）→ ≈0.924
        self.assertAlmostEqual(rp.bus_prob(cand, now, now + 30, 0.95), 0.924, places=2)
        # deadline 07:35：可行班次（p90_2 判）为空 → 0（late）
        self.assertEqual(rp.bus_prob(cand, now, now + 15, 0.95), 0.0)

    def test_bus_prob_no_feasible_by_p90_even_if_mu_would_make_it(self):
        """可行班次用 p90_2 判；无可行班次 → P=0（即使 mu2 能赶上）。"""
        cand, now = self._bus_cand()
        # deadline 07:40：07:30 班 d+8+mu2(2)=07:40 ≤ 07:40（making 非空），
        # 但 d+8+p90_2(3)=07:41 > 07:40 → 无可行班次 → 0。
        self.assertEqual(rp.bus_prob(cand, now, now + 20, 0.95), 0.0)

    def test_bus_prob_reliability_scales(self):
        cand, now = self._bus_cand()
        p95 = rp.bus_prob(cand, now, now + 30, 0.95)
        p9025 = rp.bus_prob(cand, now, now + 30, 0.9025)
        self.assertAlmostEqual(p9025 / p95, 0.95, places=9)
        # 大雨下班次充裕时 P→0.9025（safe，不再被 safe 优先规则误杀）
        p_heavy = rp.bus_prob(cand, now, now + 50, 0.9025)
        self.assertAlmostEqual(p_heavy, 0.9025, places=3)
        self.assertGreaterEqual(rp.round_to(p_heavy, 1000.0), 0.90)

    def test_leave_by(self):
        walk = {"is_walk": True, "walk": {"mu": 14, "p90": 19}}
        self.assertEqual(rp.walk_latest(walk, 490), 490 - 19 - 3)
        cand, now = self._bus_cand()
        # 可行班次：07:30、07:45（08:00 + 8 + 3 = 08:11 > 08:10）
        # latest = max(07:30-3-6-3, 07:45-3-6-3) = 07:33 → now+13
        self.assertEqual(rp.bus_latest(cand, now + 50), now + 13)
        # 无可行班次 → None
        self.assertIsNone(rp.bus_latest(cand, now + 15))

    def test_levels(self):
        self.assertEqual(rp.level_of(0.95), "safe")
        self.assertEqual(rp.level_of(0.90), "safe")
        self.assertEqual(rp.level_of(0.899), "tight")
        self.assertEqual(rp.level_of(0.60), "tight")
        self.assertEqual(rp.level_of(0.50), "tight")
        self.assertEqual(rp.level_of(0.499), "late")
        self.assertEqual(rp.level_of(0.10), "late")


# =====================================================================
# 三、fixture 图上的端到端行为
# =====================================================================

class FixtureBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = rp.load_graph(str(FIXTURE))
        cls._orig_now = rp.now_minutes
        rp.now_minutes = lambda: MON_NOW

    @classmethod
    def tearDownClass(cls):
        rp.now_minutes = cls._orig_now

    def run_at(self, now, request):
        rp.now_minutes = lambda: now
        try:
            return rp.run(request, self.graph)
        finally:
            rp.now_minutes = lambda: MON_NOW

    def run_req(self, origin, dest, mode, value, **kw):
        return rp.run(_req(origin, dest, mode, value, **kw), self.graph)


class TestWalkJourneys(FixtureBase):
    def test_walk_aite_xuehai_fields(self):
        resp = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00")
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(resp["schema_version"], "0.2")
        j = resp["journeys"][0]
        self.assertEqual(j["journey_id"], "j-001")
        self.assertEqual(j["label"], "recommended")
        self.assertTrue(j["is_best"])
        self.assertEqual(resp["best_journey_id"], "j-001")
        self.assertEqual(j["title"], "步行 · 经工大路")
        self.assertEqual(j["modes"], ["walk"])
        sm = j["summary"]
        self.assertEqual(sm["depart_at"], "2026-12-21T07:20:00+08:00")
        self.assertEqual(sm["arrive_at"], "2026-12-21T07:26:00+08:00")
        self.assertEqual(sm["total_minutes"], 6)
        self.assertEqual(sm["walk_minutes"], 6)
        self.assertEqual(sm["wait_minutes"], 0)
        self.assertEqual(sm["ride_minutes"], 0)
        self.assertEqual(sm["walk_meters"], 430)
        self.assertEqual(sm["boardings"], 0)
        self.assertEqual(sm["transfers"], 0)
        self.assertIsNone(sm["cost_cny"])
        # 无 deadline：P=null / level=unknown / deadline=null / latest=null
        ot = j["on_time"]
        self.assertIsNone(ot["probability"])
        self.assertEqual(ot["level"], "unknown")
        self.assertIsNone(ot["deadline"])
        self.assertIsNone(ot["latest_depart_at"])
        self.assertGreaterEqual(len(ot["assumptions"]), 1)
        # 新 balanced 权重：time 1.0 / walk 0.6
        self.assertEqual(j["score"]["total"], 9.6)
        self.assertEqual(j["score"]["breakdown"],
                         {"time": 6.0, "walk": 3.6, "wait": 0.0, "boarding": 0.0, "weather": 0.0})
        self.assertEqual(j["score"]["reasons"], ["全程步行约 6 分钟，步行约 430 米"])
        # path
        self.assertEqual(j["path"]["nodes"], ["a", "b"])
        self.assertEqual(j["path"]["waypoints"], ["爱特楼", "工大路", "学海楼"])
        self.assertEqual(j["path"]["road_names"], ["校内步道", "工大路"])
        # a→b 是一条 walk_edge（含 3 个 steps）→ 1 个 walk leg；steps 原样透传、minutes 为缩放后值
        self.assertEqual([l["mode"] for l in j["legs"]], ["walk"])
        self.assertEqual([l["minutes"] for l in j["legs"]], [6])
        self.assertEqual([l["distance_m"] for l in j["legs"]], [430])
        self.assertEqual([l["end_at"][11:16] for l in j["legs"]], ["07:26"])
        l0 = j["legs"][0]
        self.assertEqual(l0["from"], {"node_id": "a", "name": "爱特楼",
                                      "lon": 114.33838, "lat": 30.51529})
        self.assertEqual(l0["to"], {"node_id": "b", "name": "学海楼",
                                    "lon": 114.34041, "lat": 30.51711})
        self.assertEqual(l0["from"]["name"], "爱特楼")
        st = l0["steps"]
        self.assertEqual(len(st), 3)
        self.assertEqual([s["index"] for s in st], [1, 2, 3])
        self.assertEqual([s["turn"] for s in st], ["start", "left", "right"])
        self.assertEqual([s["direction"] for s in st], ["东", "北", "东"])
        self.assertEqual([s["road_name"] for s in st], ["校内步道", "工大路", "校内步道"])
        self.assertEqual([s["distance_m"] for s in st], [80, 220, 130])
        self.assertEqual([s["minutes"] for s in st], [2, 3, 1])
        self.assertIn("从爱特楼出发", st[0]["instruction"])
        self.assertEqual(l0["road_names"], ["校内步道", "工大路"])
        self.assertEqual(l0["geometry"],
                         [[114.33838, 30.51529], [114.3389, 30.5154], [114.34041, 30.51711]])
        self.assertEqual(l0["confidence"], "L1")
        self.assertEqual(l0["source"], {"type": "openstreetmap", "updated_at": "2026-12-19"})
        self.assertEqual(l0["notes"], "")
        self.assertEqual(j["confidence"], "L1")
        self.assertEqual(j["unverified_conditions"], ["步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测"])
        self.assertEqual(j["weather_adjustment"],
                         {"applied": False, "walk_speed_factor": 1.0,
                          "bus_ride_delay_minutes": 0, "notes": []})
        # 无天气
        w = resp["weather"]
        self.assertFalse(w["provided"])
        self.assertEqual(w["label"], "未提供（按晴好天气）")
        self.assertEqual(w["walk_speed_factor"], 1.0)
        self.assertEqual(w["bus_ride_delay_minutes"], 0)
        self.assertEqual(w["bus_reliability"], 0.95)
        self.assertEqual(w["exposure_weights"], {"walk": 0.0, "wait": 0.0})
        self.assertEqual(w["impacts"], ["未提供天气数据，按晴好天气估算"])
        echo = resp["request_echo"]
        self.assertEqual(echo["origin"], {"node_id": "a", "name": "爱特楼"})
        self.assertEqual(echo["destination"], {"node_id": "b", "name": "学海楼"})
        self.assertEqual(echo["time_mode"], "depart_at")
        self.assertIsNone(echo["deadline"])
        self.assertFalse(echo["weather_used"])
        self.assertEqual(resp["data_freshness"]["graph_version"], "campus-mm-fixture-0.3")
        self.assertEqual(resp["data_freshness"]["graph_updated_at"], "2026-12-20T00:00:00+08:00")
        self.assertFalse(resp["data_freshness"]["realtime_available"])
        self.assertIsNone(resp["data_freshness"]["weather_source"])
        self.assertIsNone(resp["data_freshness"]["weather_valid_at"])
        self.assertIsInstance(resp["warnings"], list)
        self.assertTrue(resp["warnings"])
        # 07:20 出发时 bus 候选 total=19 ≤ 6+15 → 保留为备选（fixture 里公交步行 5min < 步行 6min，不被支配）
        self.assertEqual(len(resp["journeys"]), 2)
        self.assertEqual(resp["journeys"][1]["title"], "叮叮车 · 鉴湖线（回行）")
        self.assertEqual(resp["journeys"][1]["label"], "alternative")
        self.assertFalse(resp["journeys"][1]["is_best"])

    def test_generic_road_fallback_and_title(self):
        # a→s1 只有“校内步道”：waypoints 退回包含通用名；title 无有名路名 → “步行”
        resp = self.run_req("a", "s1", "depart_at", "2026-12-21T07:20:00+08:00")
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        j = resp["journeys"][0]
        self.assertEqual(j["title"], "步行")
        self.assertEqual(j["path"]["waypoints"], ["爱特楼", "校内步道", "爱特楼站"])
        self.assertEqual(j["path"]["road_names"], ["校内步道"])
        self.assertEqual(j["path"]["nodes"], ["a", "s1"])
        self.assertEqual(j["legs"][0]["from"]["name"], "爱特楼")
        self.assertEqual(j["legs"][0]["to"]["name"], "爱特楼站")  # short_name 优先
        self.assertEqual(j["summary"]["walk_minutes"], 2)

    def test_walk_dominates_and_waypoints_skip_generic(self):
        # a→d：步行 20min（a→b→c→d）vs 三校区环线 26min；步行 walk_min=20 > 公交 4 → 都在。
        # 另 鉴湖线回行 27min (walk 13, wait 8) 未被环线（wait 10）支配 → 3 条。
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00")
        self.assertEqual(resp["status"], "OK")
        self.assertEqual([j["title"] for j in resp["journeys"]],
                         ["步行 · 经工大路", "校园巴士 · 三校区环线（去行）", "叮叮车 · 鉴湖线（回行）"])
        self.assertEqual([j["score"]["total"] for j in resp["journeys"]], [32.0, 34.4, 40.0])
        w = resp["journeys"][0]
        self.assertEqual(w["summary"]["total_minutes"], 20)
        self.assertEqual(w["summary"]["walk_meters"], 1480)
        self.assertEqual(w["path"]["waypoints"],
                         ["爱特楼", "工大路", "珞狮路", "马房山大道", "马房山图书馆"])
        # road_names 含通用名、保序去重
        self.assertEqual(w["path"]["road_names"], ["校内步道", "工大路", "珞狮路", "马房山大道"])
        self.assertEqual([l["minutes"] for l in w["legs"]], [6, 5, 9])
        self.assertEqual([len(l["steps"]) for l in w["legs"]], [3, 2, 2])

    def test_depart_now_probability_unknown(self):
        resp = self.run_req("a", "b", "depart_now", None)
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(resp["request_echo"]["time_mode"], "depart_now")
        self.assertIsNone(resp["request_echo"]["deadline"])
        for j in resp["journeys"]:
            ot = j["on_time"]
            self.assertIsNone(ot["probability"])
            self.assertEqual(ot["level"], "unknown")
            self.assertIsNone(ot["deadline"])
            self.assertIsNone(ot["latest_depart_at"])
        best = resp["journeys"][0]
        self.assertEqual(best["summary"]["depart_at"], "2026-12-21T07:20:00+08:00")
        self.assertEqual(best["summary"]["arrive_at"], "2026-12-21T07:26:00+08:00")

    def test_request_name_echo_and_deadline_normalized(self):
        req = {
            "origin": {"node_id": "a", "name": "我的起点"},
            "destination": {"node_id": "d", "name": "我的终点"},
            "time": {"mode": "arrive_by", "value": "2026-12-21T00:10:00Z"},  # = 08:10 +08:00
        }
        resp = self.run_req_payload(req)
        self.assertEqual(resp["status"], "OK")
        echo = resp["request_echo"]
        self.assertEqual(echo["origin"], {"node_id": "a", "name": "我的起点"})
        self.assertEqual(echo["destination"], {"node_id": "d", "name": "我的终点"})
        self.assertEqual(echo["time_mode"], "arrive_by")
        self.assertEqual(echo["deadline"], "2026-12-21T08:10:00+08:00")
        # 无 name 时回退图节点 short_name
        resp2 = self.run_req("a", "d", "arrive_by", "2026-12-21T08:10:00+08:00")
        self.assertEqual(resp2["request_echo"]["origin"], {"node_id": "a", "name": "爱特楼"})

    def run_req_payload(self, request):
        return rp.run(request, self.graph)


class TestPruningAndDomination(FixtureBase):
    def test_walk_le_15_prunes_slow_bus(self):
        # 08:00 出发 a→b：公交最早 08:15 班 → wait 13，total 24 > 6+15 → 丢弃，只剩步行
        resp = self.run_req("a", "b", "depart_at", "2026-12-21T08:00:00+08:00")
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        self.assertEqual(resp["journeys"][0]["title"], "步行 · 经工大路")

    def test_bus_dominated_by_better_bus(self):
        # a→d 仅公交：三校区环线 (26,4,10,1) 支配 鉴湖线回行(27,13,8,1)? wait 10>8 → 不支配。
        # 马房山线(38,15,17,1) 与 鉴湖线去行(54,31,17,1) 被环线严格支配 → 只剩环线+回行。
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00",
                            options={"include_modes": ["campus_bus"]})
        self.assertEqual(resp["status"], "OK")
        self.assertEqual([j["title"] for j in resp["journeys"]],
                         ["校园巴士 · 三校区环线（去行）", "叮叮车 · 鉴湖线（回行）"])
        self.assertTrue(all(j["summary"]["boardings"] == 1 for j in resp["journeys"]))
        self.assertTrue(all("campus_bus" in j["modes"] for j in resp["journeys"]))

    def test_include_modes_walk_only(self):
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00",
                            options={"include_modes": ["walk"]})
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        self.assertEqual(resp["journeys"][0]["modes"], ["walk"])
        self.assertEqual(resp["journeys"][0]["summary"]["boardings"], 0)

    def test_max_candidates_truncates_after_best(self):
        # a→d 07:20 有 3 条；max_candidates=2 → 取前 2（best 第一）
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00",
                            options={"max_candidates": 2})
        self.assertEqual(len(resp["journeys"]), 2)
        self.assertEqual([j["journey_id"] for j in resp["journeys"]], ["j-001", "j-002"])
        self.assertEqual(resp["best_journey_id"], "j-001")
        self.assertEqual([j["title"] for j in resp["journeys"]],
                         ["步行 · 经工大路", "校园巴士 · 三校区环线（去行）"])

    def test_service_days_weekday_only(self):
        # c→d 依赖“马房山线”（service_days=[1..5]）：周一有，周日无。
        mon = self.run_at(MON_NOW, _req("c", "d", "depart_at", "2026-12-21T07:20:00+08:00"))
        self.assertEqual([j["title"] for j in mon["journeys"]],
                         ["步行 · 经珞狮路", "校园巴士 · 马房山线（去行）"])
        sun = self.run_at(SUN_NOW, _req("c", "d", "depart_at", "2026-12-20T07:20:00+08:00"))
        self.assertEqual([j["title"] for j in sun["journeys"]], ["步行 · 经珞狮路"])
        # 鉴湖线（每天）在周日仍运行：a→b 07:20 周日仍有公交备选
        sun2 = self.run_at(SUN_NOW, _req("a", "b", "depart_at", "2026-12-20T07:20:00+08:00"))
        self.assertEqual([j["title"] for j in sun2["journeys"]],
                         ["步行 · 经工大路", "叮叮车 · 鉴湖线（回行）"])


class TestBusTimeline(FixtureBase):
    def test_bus_journey_shape_and_timeline(self):
        # c→d 07:20 周一，马房山线：步行2 → 等10（07:32）→ 乘6 → 步行2
        resp = self.run_req("c", "d", "depart_at", "2026-12-21T07:20:00+08:00")
        self.assertEqual(resp["status"], "OK")
        j = resp["journeys"][1]
        self.assertEqual(j["label"], "alternative")
        self.assertFalse(j["is_best"])
        self.assertEqual(j["journey_id"], "j-002")
        self.assertEqual(j["title"], "校园巴士 · 马房山线（去行）")
        self.assertEqual(j["modes"], ["walk", "campus_bus"])
        sm = j["summary"]
        self.assertEqual(sm["depart_at"], "2026-12-21T07:20:00+08:00")
        self.assertEqual(sm["arrive_at"], "2026-12-21T07:40:00+08:00")
        self.assertEqual(sm["total_minutes"], 20)
        self.assertEqual(sm["walk_minutes"], 4)
        self.assertEqual(sm["wait_minutes"], 10)
        self.assertEqual(sm["ride_minutes"], 6)
        self.assertEqual(sm["walk_meters"], 310)
        self.assertEqual(sm["boardings"], 1)
        self.assertEqual(sm["transfers"], 0)
        self.assertIsNone(sm["cost_cny"])
        self.assertEqual(j["score"]["total"], 28.4)
        self.assertEqual(j["score"]["breakdown"],
                         {"time": 20.0, "walk": 2.4, "wait": 4.0, "boarding": 2.0, "weather": 0.0})
        self.assertEqual(j["score"]["reasons"],
                         ["乘 马房山线（去行）约 6 分钟；全程约 20 分钟，其中步行 4 分钟、候车 10 分钟"])
        self.assertEqual(j["path"]["nodes"], ["c", "s2", "s3", "d"])
        self.assertEqual(j["path"]["waypoints"], ["博学主楼", "博学东楼站", "马房山站", "马房山图书馆"])
        self.assertEqual(j["path"]["road_names"], [])
        self.assertEqual(j["confidence"], "L0")
        self.assertEqual(j["unverified_conditions"], [
            "步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测",
            "叮叮车/校园巴士乘车时长与发班间隔含估算假设，未含满载拒载",
        ])
        legs = j["legs"]
        self.assertEqual([l["mode"] for l in legs], ["walk", "wait", "campus_bus", "walk"])
        # 接驳步行
        self.assertEqual(legs[0]["from"]["name"], "博学主楼")
        self.assertEqual(legs[0]["to"]["name"], "博学东楼站")
        self.assertEqual(legs[0]["minutes"], 2)
        self.assertEqual(legs[0]["distance_m"], 150)
        self.assertEqual(legs[0]["start_at"], "2026-12-21T07:20:00+08:00")
        self.assertEqual(legs[0]["end_at"], "2026-12-21T07:22:00+08:00")
        self.assertEqual(legs[0]["steps"][0]["road_name"], "校内步道")
        # 候车
        wl = legs[1]
        self.assertEqual(wl["from"], wl["to"])
        self.assertEqual(wl["from"]["node_id"], "s2")
        self.assertEqual(wl["from"]["name"], "博学东楼站")
        self.assertEqual((wl["start_at"], wl["end_at"]), ("2026-12-21T07:22:00+08:00",
                                                          "2026-12-21T07:32:00+08:00"))
        self.assertEqual(wl["minutes"], 10)
        self.assertEqual(wl["distance_m"], 0)
        self.assertEqual(wl["notes"], "在博学东楼站等 10 分钟，乘 07:32 马房山线（去行）")
        self.assertEqual(wl["confidence"], "L0")
        self.assertEqual(wl["source"], {"type": "official", "updated_at": "2026-12-09"})
        # 乘车
        bl = legs[2]
        self.assertEqual(bl["line_id"], "mfs")
        self.assertEqual(bl["line_name"], "马房山线")
        self.assertEqual(bl["vehicle"], "校园巴士")
        self.assertEqual(bl["direction"], "去行")
        self.assertEqual(bl["from"]["name"], "博学东楼站")
        self.assertEqual(bl["to"]["name"], "马房山站")
        self.assertEqual((bl["start_at"], bl["end_at"]), ("2026-12-21T07:32:00+08:00",
                                                          "2026-12-21T07:38:00+08:00"))
        self.assertEqual(bl["minutes"], 6)
        self.assertIsNone(bl["distance_m"])
        self.assertEqual(bl["stops"], ["博学东楼站", "马房山站"])  # stops 映射成 short_name
        self.assertEqual(bl["notes"], "马房山线去行；乘车时长为估算")
        # 末端步行
        self.assertEqual(legs[3]["from"]["name"], "马房山站")
        self.assertEqual(legs[3]["to"]["name"], "马房山图书馆")
        self.assertEqual(legs[3]["minutes"], 2)
        self.assertEqual(legs[3]["distance_m"], 160)

    def test_title_vehicle_equals_line_name(self):
        # 三校区环线：vehicle=校园巴士, line_name=三校区环线 → 带分隔符
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00")
        self.assertEqual(resp["journeys"][1]["title"], "校园巴士 · 三校区环线（去行）")
        # 构造一个 vehicle == line_name 的候选标题规则（真实图里校园巴士即如此）
        g2 = rp.load_graph(str(FIXTURE))
        for r in g2.bus_rides:
            if r["line_id"] == "huan":
                r["line_name"] = "校园巴士"
        resp2 = rp.run(_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00"), g2)
        self.assertEqual(resp2["journeys"][1]["title"], "校园巴士（去行）")


class TestWeatherJourneys(FixtureBase):
    def test_rain_scales_steps_and_adds_delay(self):
        resp = self.run_req("a", "d", "depart_at", "2026-12-21T07:20:00+08:00", weather=_rain())
        w = resp["weather"]
        self.assertTrue(w["provided"])
        self.assertEqual(w["condition"], "rain")
        self.assertEqual(w["label"], "小雨")
        self.assertEqual(w["valid_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(w["walk_speed_factor"], 0.85)
        self.assertEqual(w["bus_ride_delay_minutes"], 1)
        self.assertEqual(w["bus_reliability"], 0.9215)
        self.assertEqual(w["exposure_weights"], {"walk": 1.0, "wait": 0.5})
        self.assertEqual(w["impacts"], ["小雨：步行速度 ×0.85",
                                        "小雨：上车后乘车时间 +1 分钟",
                                        "小雨：步行/候车计入舒适度惩罚"])
        # 雨天平局：环线 46.2 反超步行 47.6
        self.assertEqual([j["title"] for j in resp["journeys"]],
                         ["校园巴士 · 三校区环线（去行）", "步行 · 经工大路", "叮叮车 · 鉴湖线（回行）"])
        self.assertEqual([j["score"]["total"] for j in resp["journeys"]], [46.2, 47.6, 55.8])
        bus = resp["journeys"][0]
        sm = bus["summary"]
        self.assertEqual(sm["total_minutes"], 27)
        self.assertEqual(sm["walk_minutes"], 4)
        self.assertEqual(sm["wait_minutes"], 10)
        self.assertEqual(sm["ride_minutes"], 13)  # 12 + 1 天气延误
        self.assertEqual(sm["walk_meters"], 280)
        self.assertEqual(bus["score"]["breakdown"],
                         {"time": 27.0, "walk": 2.4, "wait": 4.0, "boarding": 2.0, "weather": 10.8})
        bus_leg = next(l for l in bus["legs"] if l["mode"] == "campus_bus")
        self.assertEqual(bus_leg["minutes"], 13)
        self.assertEqual(bus_leg["notes"], "三校区环线去行；乘车时长为估算（含小雨 +1 分钟）")
        wait_leg = next(l for l in bus["legs"] if l["mode"] == "wait")
        self.assertEqual(wait_leg["notes"], "在爱特楼站等 10 分钟，乘 07:32 三校区环线（去行）")
        self.assertIn("已按小雨折算：步行速度 ×0.85，并计入步行/候车舒适度",
                      bus["score"]["reasons"])
        self.assertEqual(bus["weather_adjustment"]["applied"], True)
        self.assertEqual(bus["weather_adjustment"]["notes"], w["impacts"])
        # 步行备选：steps 按 0.85 重新取整
        walk = resp["journeys"][1]
        self.assertEqual(walk["summary"]["total_minutes"], 17)
        self.assertEqual(walk["summary"]["walk_minutes"], 17)
        self.assertEqual(walk["summary"]["walk_meters"], 1430)  # 距离不折算
        # 雨天缩放后最短路变了：a→s1(2) + s1→b(3) + b→c(5) + c→d(7) = 17（比晴天的 a→b 6 更短）
        self.assertEqual([l["minutes"] for l in walk["legs"]], [2, 3, 5, 7])
        self.assertEqual([s["minutes"] for l in walk["legs"] for s in l["steps"]],
                         [2, 3, 2, 3, 3, 4])
        self.assertEqual(walk["path"]["waypoints"],
                         ["爱特楼", "工大路", "珞狮路", "马房山大道", "马房山图书馆"])
        self.assertEqual(walk["path"]["road_names"], ["校内步道", "工大路", "珞狮路", "马房山大道"])
        self.assertEqual(walk["score"]["breakdown"],
                         {"time": 17.0, "walk": 10.2, "wait": 0.0,
                          "boarding": 0.0, "weather": 20.4})
        self.assertEqual(walk["score"]["total"], 47.6)
        self.assertIn("已按小雨折算：步行速度 ×0.85，并计入步行/候车舒适度",
                      walk["score"]["reasons"])
        self.assertTrue(walk["weather_adjustment"]["applied"])
        self.assertEqual(resp["request_echo"]["weather_used"], True)
        self.assertEqual(resp["data_freshness"]["weather_source"], "open-meteo")
        self.assertEqual(resp["data_freshness"]["weather_valid_at"], "2026-12-21T08:00:00+08:00")

    def test_weather_no_effect_reports_not_applied(self):
        w = {"valid_at": "2026-12-21T08:00:00+08:00", "condition": "clear", "label": "晴",
             "temperature_c": 20.0, "feels_like_c": 20.0, "wind_speed_kmh": 5.0,
             "uv_index": 2.0, "precipitation_probability": 0}
        resp = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00", weather=w)
        self.assertTrue(resp["weather"]["provided"])
        self.assertEqual(resp["weather"]["impacts"], ["无天气调整"])
        j = resp["journeys"][0]
        self.assertEqual(j["weather_adjustment"]["applied"], False)
        self.assertEqual(j["weather_adjustment"]["notes"], [])
        self.assertEqual(j["summary"]["total_minutes"], 6)
        self.assertEqual(j["score"]["breakdown"]["weather"], 0.0)
        self.assertEqual(j["score"]["reasons"], ["全程步行约 6 分钟，步行约 430 米"])
        self.assertTrue(resp["request_echo"]["weather_used"])

    def test_heavy_hot_weather(self):
        w = {"valid_at": "2026-12-21T07:20:00+08:00", "condition": "heavy_rain", "label": "大雨",
             "temperature_c": 34.0, "feels_like_c": 36.0, "wind_speed_kmh": 33.0,
             "uv_index": 8.0, "precipitation_probability": 95}
        wd = rp.derive_weather({"weather": w})
        self.assertAlmostEqual(wd["walk_factor"], 0.75 * 0.92 * 0.95)
        self.assertEqual(wd["delay"], 2)
        self.assertEqual(wd["impacts"][0], "大雨：步行速度 ×0.66")
        self.assertEqual(wd["impacts"][1], "大雨：上车后乘车时间 +2 分钟")
        self.assertEqual(wd["impacts"][2], "大雨：步行/候车计入舒适度惩罚")
        resp = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00", weather=w)
        j = resp["journeys"][0]
        self.assertEqual(j["summary"]["walk_minutes"], 4)  # a→b: [1,2,1]
        self.assertEqual(j["on_time"]["level"], "unknown")
        self.assertIsNone(j["on_time"]["probability"])
        self.assertIn("步行速度 ×0.66", j["score"]["reasons"][1])


class TestPreferences(FixtureBase):
    """a→d 07:27 出发：环线 total 19（等 3 分）vs 步行 20 → 不同偏好会翻转 best。"""

    AT = "2026-12-21T07:27:00+08:00"

    def _score(self, pref):
        resp = self.run_req("a", "d", "depart_at", self.AT, preferences=[pref])
        return resp

    def test_balanced_weights(self):
        resp = self._score("balanced")
        # 环线 total 19 / walk 4 / wait 3 / boarding 1：19 + 2.4 + 1.2 + 2 = 24.6
        bus = resp["journeys"][0]
        self.assertEqual(bus["title"], "校园巴士 · 三校区环线（去行）")
        self.assertEqual(bus["summary"]["wait_minutes"], 3)
        self.assertEqual(bus["score"]["total"], 24.6)
        self.assertEqual(bus["score"]["breakdown"],
                         {"time": 19.0, "walk": 2.4, "wait": 1.2, "boarding": 2.0, "weather": 0.0})
        walk = resp["journeys"][1]
        self.assertEqual(walk["score"]["total"], 32.0)
        self.assertFalse(any("偏好排序" in r for j in resp["journeys"] for r in j["score"]["reasons"]))

    def test_fastest_weights_and_reason(self):
        resp = self._score("fastest")
        # a→d：最快是环线 19min（含 wait 3），score = 19 + 4*.15 + 3*.15 + 1 = 21.05
        best = resp["journeys"][0]
        self.assertIn("三校区环线", best["title"])
        self.assertEqual(best["summary"]["total_minutes"], 19)
        self.assertAlmostEqual(best["score"]["total"], 21.05, places=9)
        self.assertEqual(best["score"]["breakdown"],
                         {"time": 19.0, "walk": 0.6, "wait": 0.45, "boarding": 1.0, "weather": 0.0})
        self.assertIn("按“最快”偏好排序", best["score"]["reasons"])
        walk = next(j for j in resp["journeys"] if j["modes"] == ["walk"])
        self.assertEqual(walk["score"]["total"], 23.0)
        # 其余候选也带偏好 reason
        for j in resp["journeys"]:
            self.assertIn("按“最快”偏好排序", j["score"]["reasons"])

    def test_least_walk_weights_and_reason(self):
        resp = self._score("least_walk")
        best = resp["journeys"][0]
        self.assertIn("三校区环线", best["title"])
        # 19*.8 + 4*2.0 + 3*.2 + 1*1.5 = 15.2+8+0.6+1.5 = 25.3
        self.assertEqual(best["score"]["total"], 25.3)
        self.assertEqual(best["score"]["breakdown"],
                         {"time": 15.2, "walk": 8.0, "wait": 0.6, "boarding": 1.5, "weather": 0.0})
        self.assertIn("按“少走路”偏好排序", best["score"]["reasons"])
        # 步行 20min 在 least_walk 下掉到最后：56.0
        walk = next(j for j in resp["journeys"] if j["modes"] == ["walk"])
        self.assertEqual(walk["score"]["total"], 56.0)

    def test_least_transfer_weights_and_reason(self):
        resp = self._score("least_transfer")
        # least_transfer 会翻转：步行 20 + 20*0.4 = 28.0 < 环线 19 + 1.6 + 0.6 + 8 = 29.2
        best = resp["journeys"][0]
        self.assertEqual(best["title"], "步行 · 经工大路")
        self.assertEqual(best["score"]["total"], 28.0)
        self.assertEqual(best["score"]["breakdown"],
                         {"time": 20.0, "walk": 8.0, "wait": 0.0, "boarding": 0.0, "weather": 0.0})
        bus = resp["journeys"][1]
        self.assertIn("三校区环线", bus["title"])
        self.assertAlmostEqual(bus["score"]["total"], 29.2, places=9)
        self.assertIn("按“少换乘”偏好排序", best["score"]["reasons"])
        self.assertIn("按“少换乘”偏好排序", bus["score"]["reasons"])

    def test_preferences_empty_and_null_are_balanced(self):
        a = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00", preferences=[])
        b = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00")
        c = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00", preferences=None)
        self.assertEqual(a["journeys"][0]["score"], b["journeys"][0]["score"])
        self.assertEqual(a["journeys"][0]["score"], c["journeys"][0]["score"])
        self.assertFalse(any("偏好排序" in r for j in a["journeys"] for r in j["score"]["reasons"]))


class TestArriveBy(FixtureBase):
    def test_arrive_by_clear_bus_best(self):
        # 周一 07:20 查 08:10 前到 a→d：环线 latest 07:23，步行 latest 07:40；两条都 safe。
        resp = self.run_req("a", "d", "arrive_by", "2026-12-21T08:10:00+08:00",
                            weather=_clear_arrive())
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(resp["request_echo"]["deadline"], "2026-12-21T08:10:00+08:00")
        self.assertEqual(resp["request_echo"]["time_mode"], "arrive_by")
        self.assertEqual(len(resp["journeys"]), 2)
        bus, walk = resp["journeys"]
        # 环线：depart=max(now, latest)=07:23 → 等 7 分（07:32 班）→ 07:46 到，总 23 分
        self.assertEqual(bus["label"], "recommended")
        self.assertTrue(bus["is_best"])
        self.assertEqual(bus["title"], "校园巴士 · 三校区环线（去行）")
        self.assertEqual(bus["summary"]["depart_at"], "2026-12-21T07:23:00+08:00")
        self.assertEqual(bus["summary"]["arrive_at"], "2026-12-21T07:46:00+08:00")
        self.assertEqual(bus["summary"]["total_minutes"], 23)
        self.assertEqual(bus["summary"]["wait_minutes"], 7)
        self.assertEqual(bus["on_time"]["probability"], 0.95)
        self.assertEqual(bus["on_time"]["level"], "safe")
        self.assertEqual(bus["on_time"]["deadline"], "2026-12-21T08:10:00+08:00")
        self.assertEqual(bus["on_time"]["latest_depart_at"], "2026-12-21T07:23:00+08:00")
        self.assertEqual(bus["score"]["total"], 30.2)
        # 步行：latest=08:10-p90(27)-3=07:40，depart=07:40，08:00 到，P≈0.966 safe
        self.assertEqual(walk["label"], "alternative")
        self.assertFalse(walk["is_best"])
        self.assertEqual(walk["summary"]["depart_at"], "2026-12-21T07:40:00+08:00")
        self.assertEqual(walk["summary"]["arrive_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(walk["summary"]["total_minutes"], 20)
        self.assertEqual(walk["on_time"]["latest_depart_at"], "2026-12-21T07:40:00+08:00")
        self.assertEqual(walk["on_time"]["probability"], 0.966)
        self.assertEqual(walk["on_time"]["level"], "safe")
        self.assertEqual(walk["score"]["total"], 32.0)

    def test_arrive_by_rain_bus_best(self):
        resp = self.run_req("a", "d", "arrive_by", "2026-12-21T08:10:00+08:00", weather=_rain())
        self.assertEqual(resp["status"], "OK")
        bus, walk = resp["journeys"]
        self.assertEqual(bus["title"], "校园巴士 · 三校区环线（去行）")
        self.assertEqual(bus["summary"]["depart_at"], "2026-12-21T07:23:00+08:00")
        self.assertEqual(bus["summary"]["arrive_at"], "2026-12-21T07:47:00+08:00")
        self.assertEqual(bus["summary"]["total_minutes"], 24)
        self.assertEqual(bus["summary"]["walk_minutes"], 4)
        self.assertEqual(bus["summary"]["wait_minutes"], 7)
        self.assertEqual(bus["summary"]["ride_minutes"], 13)
        self.assertEqual(bus["on_time"]["probability"], 0.921)
        self.assertEqual(bus["on_time"]["level"], "safe")
        self.assertEqual(bus["on_time"]["latest_depart_at"], "2026-12-21T07:23:00+08:00")
        self.assertEqual(bus["score"]["total"], 40.2)
        # 步行：17min（雨折后）score 47.6 仍 safe，但分数更高 → 备选
        self.assertEqual(walk["title"], "步行 · 经工大路")
        self.assertEqual(walk["summary"]["total_minutes"], 17)
        self.assertEqual(walk["on_time"]["probability"], 0.961)
        self.assertEqual(walk["on_time"]["level"], "safe")
        self.assertEqual(walk["score"]["total"], 47.6)
        self.assertEqual(walk["on_time"]["latest_depart_at"], "2026-12-21T07:42:00+08:00")

    def test_arrive_by_heavy_rain_bus_safe(self):
        resp = self.run_req("a", "d", "arrive_by", "2026-12-21T08:10:00+08:00",
                            weather=_heavy_arrive())
        self.assertEqual(resp["status"], "OK")
        bus, walk = resp["journeys"]
        self.assertEqual(bus["title"], "校园巴士 · 三校区环线（去行）")
        self.assertEqual(bus["summary"]["total_minutes"], 25)
        self.assertEqual(bus["summary"]["ride_minutes"], 14)
        self.assertEqual(bus["on_time"]["level"], "safe")
        self.assertGreaterEqual(bus["on_time"]["probability"], 0.90)
        self.assertEqual(bus["score"]["total"], 50.2)
        self.assertEqual(walk["score"]["total"], 64.0)
        self.assertEqual(walk["on_time"]["level"], "safe")
        self.assertFalse(walk["is_best"])
        # 严重天气下公交 safe 不应被 safe 优先规则挡掉
        self.assertEqual(bus["label"], "recommended")

    def test_latest_past_still_ok_when_p_recomputed_safe(self):
        # now=07:52，deadline=08:00：walk latest=07:49 已过；depart=now → P=Φ(1.28)=0.9 → safe，仍 OK。
        now = rp.parse_iso("2026-12-21T07:52:00+08:00")
        resp = self.run_at(now, _req("a", "b", "arrive_by", "2026-12-21T08:00:00+08:00"))
        self.assertEqual(resp["status"], "OK")
        j = resp["journeys"][0]
        self.assertEqual(j["title"], "步行 · 经工大路")
        self.assertEqual(j["summary"]["depart_at"], "2026-12-21T07:52:00+08:00")
        self.assertEqual(j["summary"]["arrive_at"], "2026-12-21T07:58:00+08:00")
        self.assertEqual(j["on_time"]["probability"], 0.9)
        self.assertEqual(j["on_time"]["level"], "safe")
        # latest 输出算出的值（即使早于 now）
        self.assertEqual(j["on_time"]["latest_depart_at"], "2026-12-21T07:49:00+08:00")
        self.assertEqual(j["on_time"]["deadline"], "2026-12-21T08:00:00+08:00")
        # 公交候选 latest 已过、从 now 重算 making 为空 → P=0/late，仍作为备选（不被 latest 直接丢）
        bus = next(j for j in resp["journeys"] if "鉴湖线" in j["title"])
        self.assertEqual(bus["on_time"]["probability"], 0.0)
        self.assertEqual(bus["on_time"]["level"], "late")
        self.assertEqual(bus["on_time"]["latest_depart_at"], "2026-12-21T07:36:00+08:00")

    def test_deadline_infeasible_fastest_partial(self):
        # now=07:56，deadline=08:00：walk 6min → P=Φ(-1.28)≈0.1 late → NO_ROUTE + fastest_partial
        now = rp.parse_iso("2026-12-21T07:56:00+08:00")
        resp = self.run_at(now, _req("a", "b", "arrive_by", "2026-12-21T08:00:00+08:00"))
        self.assertEqual(resp["status"], "NO_ROUTE")
        self.assertEqual(resp["error"]["code"], "DEADLINE_INFEASIBLE")
        self.assertIn("fastest_partial", resp)
        self.assertEqual(resp["journeys"], [])
        self.assertIsNone(resp["best_journey_id"])
        fp = resp["fastest_partial"]
        self.assertEqual(fp["journey_id"], "j-001")
        self.assertEqual(fp["label"], "fastest")
        self.assertFalse(fp["is_best"])
        self.assertEqual(fp["title"], "步行 · 经工大路")
        self.assertEqual(fp["summary"]["depart_at"], "2026-12-21T07:56:00+08:00")
        self.assertEqual(fp["summary"]["arrive_at"], "2026-12-21T08:02:00+08:00")
        self.assertEqual(fp["summary"]["total_minutes"], 6)
        self.assertEqual(fp["on_time"]["deadline"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(fp["on_time"]["probability"], 0.1)
        self.assertEqual(fp["on_time"]["level"], "late")
        # 即使 latest 早于 now 也输出算出的值
        self.assertEqual(fp["on_time"]["latest_depart_at"], "2026-12-21T07:49:00+08:00")
        self.assertIn("无法在 2026-12-21T08:00:00+08:00 前到达", resp["error"]["message"])
        self.assertIn("08:02:00+08:00", resp["error"]["message"])
        self.assertIn("hint", resp["error"])

    def test_arrive_by_drops_latest_null_bus_candidates(self):
        # a→b arrive_by 08:00（now=07:20）：公交多数班次赶不上 deadline 的 p90_2 → 丢弃，
        # 不得出现“次日上午班次/477min 等待”的垃圾候选。
        resp = self.run_req("a", "b", "arrive_by", "2026-12-21T08:00:00+08:00")
        self.assertEqual(resp["status"], "OK")
        for j in resp["journeys"]:
            self.assertLessEqual(j["summary"]["wait_minutes"], 15)
            self.assertLessEqual(j["summary"]["total_minutes"], 40)
        # 07:20 时 a→b 的鉴湖线：latest=07:36 > now → 保留为备选（P at latest = .95 safe）
        titles = [j["title"] for j in resp["journeys"]]
        self.assertEqual(titles[0], "步行 · 经工大路")
        self.assertTrue(all(j["summary"]["total_minutes"] <= 25 for j in resp["journeys"]))

    def test_arrive_by_rain_best_flips_vs_clear(self):
        # 真实图的调参回归在 RealGraph 里；fixture 上 a→b 雨天仍步行最优（短距离），但 P 会变。
        clear = self.run_req("a", "b", "arrive_by", "2026-12-21T08:10:00+08:00",
                             weather=_clear_arrive())
        rain = self.run_req("a", "b", "arrive_by", "2026-12-21T08:10:00+08:00", weather=_rain())
        self.assertEqual(clear["journeys"][0]["title"], "步行 · 经工大路")
        self.assertEqual(rain["status"], "OK")
        self.assertEqual(rain["journeys"][0]["title"], "步行 · 经工大路")
        self.assertEqual(rain["journeys"][0]["on_time"]["level"], "safe")
        self.assertLess(rain["journeys"][0]["summary"]["total_minutes"],
                        clear["journeys"][0]["summary"]["total_minutes"])


class TestErrorsAndValidation(FixtureBase):
    def assertInvalid(self, resp):
        self.assertEqual(resp["status"], "INVALID_REQUEST")
        self.assertEqual(resp["error"]["code"], "BAD_REQUEST")
        self.assertEqual(resp["schema_version"], "0.2")
        self.assertIn("generated_at", resp)
        self.assertEqual(resp["journeys"], [])
        self.assertIsNone(resp["best_journey_id"])

    def test_same_origin_destination(self):
        self.assertInvalid(self.run_req("a", "a", "depart_now", None))

    def test_unknown_node(self):
        resp = self.run_req("no_such", "a", "depart_now", None)
        self.assertEqual(resp["status"], "NO_ROUTE")
        self.assertEqual(resp["error"]["code"], "NO_EDGE")
        self.assertIn("请核对 node_id（三校区地点表见 data/graph.campus-mm.json）", resp["error"]["hint"])
        self.assertEqual(resp["journeys"], [])

    def test_bad_mode(self):
        self.assertInvalid(self.run_req("a", "b", "later", None))

    def test_bad_time_value(self):
        for bad in ("not-a-time", "2026-12-21 07:20", "2026-13-40T00:00:00+08:00",
                    "2026-12-21T25:00:00+08:00", "2026-02-30T08:00:00+08:00", ""):
            with self.subTest(value=bad):
                self.assertInvalid(self.run_req("a", "b", "depart_at", bad))

    def test_depart_now_value_must_be_null(self):
        self.assertInvalid(self.run_req("a", "b", "depart_now", "2026-12-21T07:20:00+08:00"))

    def test_missing_time_value(self):
        self.assertInvalid(rp.run({"origin": {"node_id": "a"}, "destination": {"node_id": "b"},
                                   "time": {"mode": "arrive_by"}}, self.graph))

    def test_missing_required_fields(self):
        self.assertInvalid(rp.run({"destination": {"node_id": "b"},
                                   "time": {"mode": "depart_now", "value": None}}, self.graph))
        self.assertInvalid(rp.run({"origin": {"node_id": "a"}, "destination": {"node_id": "b"}},
                                  self.graph))
        self.assertInvalid(rp.run({"origin": {"node_id": 123}, "destination": {"node_id": "b"},
                                   "time": {"mode": "depart_now", "value": None}}, self.graph))
        self.assertInvalid(rp.run([], self.graph))

    def test_deadline_past(self):
        resp = self.run_req("a", "b", "arrive_by", "2026-12-21T07:10:00+08:00")
        self.assertInvalid(resp)
        self.assertEqual(resp["error"]["message"], "最晚到达时间已过去")
        self.assertIn("hint", resp["error"])

    def test_window_72h(self):
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-24T08:00:00+08:00"))
        self.assertInvalid(self.run_req("a", "b", "arrive_by", "2026-12-24T08:00:00+08:00"))
        # 刚好 72h 内允许
        ok = self.run_req("a", "b", "depart_at", "2026-12-24T07:19:00+08:00")
        self.assertEqual(ok["status"], "OK")

    def test_bad_preferences(self):
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        preferences=["comfortable"]))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        preferences=["fastest", "least_walk"]))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        preferences="fastest"))

    def test_bad_options(self):
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options={"include_modes": ["walk", "bike"]}))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options={"include_modes": []}))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options={"include_modes": ["walk", "walk"]}))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options={"max_candidates": 0}))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options={"max_candidates": 9}))
        self.assertInvalid(self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00",
                                        options="nope"))

    def test_weather_garbage_does_not_error(self):
        w = {"condition": 1, "temperature_c": "x", "wind_speed_kmh": None,
             "feels_like_c": [], "uv_index": {}, "precipitation_probability": "p"}
        resp = self.run_req("a", "b", "depart_at", "2026-12-21T07:20:00+08:00", weather=w)
        self.assertEqual(resp["status"], "OK")
        self.assertTrue(resp["weather"]["provided"])
        self.assertEqual(resp["weather"]["walk_speed_factor"], 1.0)

    def test_origin_equals_destination_even_with_valid_graph(self):
        self.assertInvalid(self.run_req("d", "d", "depart_at", "2026-12-21T07:20:00+08:00"))


# =====================================================================
# 四、真实图回归（存在 data/graph.campus-mm.json 时运行）
# =====================================================================

@unittest.skipUnless(REAL_GRAPH.exists(), "真实图 data/graph.campus-mm.json 尚未生成")
class TestRealGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = rp.load_graph(str(REAL_GRAPH))
        cls.raw = json.loads(REAL_GRAPH.read_text(encoding="utf-8"))
        cls.real_now = rp.now_minutes()

    def run_real(self, origin, dest, mode, value, **kw):
        return rp.run(_req(origin, dest, mode, value, **kw), self.graph)

    def dep_at(self):
        return rp.format_iso(_next_clock(self.real_now, "09:10", 20))

    def ddl_08(self):
        return rp.format_iso(_next_clock(self.real_now, "08:00", 150))

    def ddl_weekend_evening(self):
        """72h 内最近的周六/周日 19:00（周末校园巴士/慧园专线停运，用于步行 vs 鉴湖线对照）。"""
        day = (self.real_now + 8 * 60) // 1440
        for add in range(0, 4):
            d = day + add
            cand = d * 1440 + 19 * 60 - 8 * 60
            if cand > self.real_now + 5 and rp.iso_weekday(d) >= 6 and cand <= self.real_now + 72 * 60:
                return rp.format_iso(cand)
        return None

    def test_graph_shape(self):
        # 2026-12-23：v0.5 加入教学通勤班车（3 线 6 方向）与余区/徐东停靠点（69 → 78 节点）
        self.assertEqual(self.raw.get("version"), "campus-mm-0.5")
        self.assertEqual(len(self.raw["nodes"]), 78)
        self.assertEqual(len(self.raw["walk_edges"]), 6006)
        self.assertEqual(len(self.raw["bus_rides"]), 220)
        # 短名是展示名：爱特楼（鉴湖主楼）→ 爱特楼；东院教四楼（弘毅楼）已更新
        self.assertEqual(self.graph.display("jh_aite"), "爱特楼")
        self.assertEqual(self.graph.display("mfs_hongyi"), "东院教四楼（弘毅楼）")
        # 站点 stops 映射成 short_name
        ride = next(r for r in self.graph.bus_rides if r["line_id"] == "jianhu" and r["from"] == "jh_dingding_stop" and r["to"] == "nh_dingding_stop")
        self.assertEqual(ride["stops"], ["鉴湖站", "博学东楼站"])

    def test_walk_aite_xuehai(self):
        resp = self.run_real("jh_aite", "jh_xuehai", "depart_at", self.dep_at())
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        j = resp["journeys"][0]
        self.assertEqual(j["title"], "步行 · 经工大路")
        self.assertEqual(j["modes"], ["walk"])
        self.assertEqual(j["path"]["waypoints"], ["爱特楼", "工大路", "学海楼"])
        self.assertEqual(j["path"]["road_names"], ["校内道路", "工大路"])
        self.assertEqual(j["summary"]["total_minutes"], 5)
        self.assertEqual(j["summary"]["walk_minutes"], 5)
        self.assertEqual(j["summary"]["walk_meters"], 404)
        self.assertEqual(sum(s["minutes"] for s in j["legs"][0]["steps"]), 5)
        self.assertEqual(j["legs"][0]["steps"][0]["road_name"], "校内道路")
        self.assertEqual(j["legs"][0]["steps"][1]["road_name"], "工大路")
        self.assertEqual(j["legs"][0]["steps"][1]["distance_m"], 248)
        self.assertEqual(j["confidence"], "L1")
        self.assertEqual(j["on_time"]["level"], "unknown")
        self.assertIsNone(j["on_time"]["probability"])
        # 新 balanced 权重：5 + 5*0.6 = 8.0
        self.assertEqual(j["score"]["total"], 8.0)

    def test_aite_bohu_weather_compare(self):
        ddl = self.ddl_weekend_evening()
        if ddl is None:
            self.skipTest("72 小时内没有周末 19:00；工作日早高峰校园巴士会参与竞争，跳过步行 vs 鉴湖线对照")
        clear = self.run_real("jh_aite", "nh_bohu_zhu", "arrive_by", ddl, weather=_clear_arrive())
        rain = self.run_real("jh_aite", "nh_bohu_zhu", "arrive_by", ddl, weather=_rain())
        heavy = self.run_real("jh_aite", "nh_bohu_zhu", "arrive_by", ddl, weather=_heavy_arrive())

        # 晴：步行 18min score 28.8 < 鉴湖线 30.8 → 步行 best
        self.assertEqual(clear["status"], "OK")
        cbest = clear["journeys"][0]
        self.assertEqual(cbest["title"], "步行 · 经地下通道")
        self.assertEqual(cbest["summary"]["total_minutes"], 18)
        self.assertEqual(cbest["score"]["total"], 28.8)
        self.assertEqual(cbest["on_time"]["level"], "safe")
        self.assertEqual(cbest["path"]["waypoints"],
                         ["爱特楼", "地下通道", "南湖地下通道", "博学路", "博学主楼"])
        self.assertEqual(cbest["path"]["road_names"],
                         ["校内道路", "地下通道", "南湖地下通道", "博学路", "校内步道"])
        self.assertEqual([l["minutes"] for l in cbest["legs"]], [18])
        self.assertEqual(sum(s["minutes"] for s in cbest["legs"][0]["steps"]), 18)
        cwalk = next(j for j in clear["journeys"] if j["modes"] == ["walk"])
        self.assertEqual(cwalk["score"]["total"], 28.8)
        # 晴：鉴湖线 30.8 为备选；西院线被支配剔除（或至多保留非支配者）
        self.assertIn("鉴湖线", clear["journeys"][1]["title"])
        self.assertEqual(clear["journeys"][1]["score"]["total"], 30.8)

        # 小雨：鉴湖线 43.8 反超步行 44.8 → 公交 best，P=0.921 safe，walk 为备选
        self.assertEqual(rain["status"], "OK")
        rbest = rain["journeys"][0]
        self.assertIn("鉴湖线", rbest["title"])
        self.assertEqual(rbest["title"], "叮叮车 · 鉴湖线（去行）")
        self.assertEqual(rbest["score"]["total"], 43.8)
        self.assertEqual(rbest["summary"]["total_minutes"], 23)
        self.assertEqual(rbest["summary"]["walk_minutes"], 6)
        self.assertEqual(rbest["summary"]["wait_minutes"], 8)
        self.assertEqual(rbest["summary"]["ride_minutes"], 9)
        self.assertEqual(rbest["on_time"]["level"], "safe")
        self.assertEqual(rbest["on_time"]["probability"], 0.921)
        rwalk = next(j for j in rain["journeys"] if j["modes"] == ["walk"])
        self.assertEqual(rwalk["summary"]["total_minutes"], 16)
        self.assertEqual(rwalk["score"]["total"], 44.8)
        self.assertEqual(rwalk["on_time"]["level"], "safe")
        self.assertFalse(rwalk["is_best"])
        self.assertIn("小", rain["weather"]["label"])

        # 大雨：鉴湖线 50.2 safe（P≈0.902）→ best；步行 60.0 备选
        self.assertEqual(heavy["status"], "OK")
        hbest = heavy["journeys"][0]
        self.assertIn("鉴湖线", hbest["title"])
        self.assertEqual(hbest["score"]["total"], 50.2)
        self.assertEqual(hbest["on_time"]["level"], "safe")
        self.assertGreaterEqual(hbest["on_time"]["probability"], 0.90)
        hwalk = next(j for j in heavy["journeys"] if j["modes"] == ["walk"])
        self.assertEqual(hwalk["score"]["total"], 60.0)
        self.assertEqual(hwalk["summary"]["total_minutes"], 15)
        self.assertFalse(hwalk["is_best"])
        # 大雨天气块
        self.assertEqual(heavy["weather"]["condition"], "heavy_rain")
        self.assertEqual(heavy["weather"]["walk_speed_factor"], 0.75)
        self.assertEqual(heavy["weather"]["bus_ride_delay_minutes"], 2)
        self.assertEqual(heavy["weather"]["bus_reliability"], 0.9025)
        self.assertEqual(heavy["weather"]["exposure_weights"], {"walk": 2.0, "wait": 1.0})

    def test_aite_to_mfsshan_walk(self):
        resp = self.run_real("jh_aite", "mfs_library", "depart_at", self.dep_at(),
                             options={"include_modes": ["walk"]})
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        j = resp["journeys"][0]
        self.assertEqual(j["title"], "步行 · 经工大路")
        self.assertEqual(j["summary"]["total_minutes"], 30)
        self.assertEqual(j["summary"]["walk_meters"], 2161)
        self.assertEqual(j["path"]["waypoints"][0], "爱特楼")
        self.assertEqual(j["path"]["waypoints"][-1], "马房山图书馆")
        self.assertIn("工大路", j["path"]["waypoints"])
        self.assertIn("校内道路", j["path"]["road_names"])
        self.assertLessEqual(len(j["path"]["road_names"]), 8)
        self.assertEqual(j["confidence"], "L1")
        self.assertEqual(j["on_time"]["level"], "unknown")

    def test_manual_estimate_bohu_group(self):
        resp = self.run_real("nh_bohu_zhu", "nh_bohu_e", "depart_at", self.dep_at(),
                             options={"include_modes": ["walk"]})
        self.assertEqual(resp["status"], "OK")
        j = resp["journeys"][0]
        self.assertEqual(j["title"], "步行 · 经博学楼群步道")
        self.assertEqual(j["summary"]["total_minutes"], 2)
        self.assertEqual(j["summary"]["walk_meters"], 157)
        self.assertEqual(j["confidence"], "L0")
        self.assertEqual(j["path"]["waypoints"], ["博学主楼", "博学楼群步道", "博学东楼"])
        self.assertEqual(j["legs"][0]["steps"][0]["road_name"], "博学楼群步道")
        self.assertEqual(j["legs"][0]["confidence"], "L0")
        self.assertEqual(j["unverified_conditions"], [
            "步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测",
            "含校内人工估算步道（博学楼群步道/站前步道，OSM 未画连廊/入口）",
        ])

    def test_include_modes_walk_arrive_by(self):
        resp = self.run_real("jh_aite", "nh_bohu_zhu", "arrive_by", self.ddl_08(),
                             weather=_clear_arrive(), options={"include_modes": ["walk"]})
        self.assertEqual(resp["status"], "OK")
        self.assertEqual(len(resp["journeys"]), 1)
        j = resp["journeys"][0]
        self.assertEqual(j["modes"], ["walk"])
        self.assertEqual(j["title"], "步行 · 经地下通道")
        self.assertEqual(j["summary"]["total_minutes"], 18)
        self.assertEqual(j["on_time"]["level"], "safe")
        self.assertEqual(j["on_time"]["probability"], 0.987)
        self.assertEqual(j["on_time"]["latest_depart_at"][11:16], "07:35")

    def test_include_modes_bus_only(self):
        resp = self.run_real("jh_aite", "nh_bohu_zhu", "depart_at", self.dep_at(),
                             options={"include_modes": ["campus_bus"]})
        self.assertEqual(resp["status"], "OK")
        self.assertGreaterEqual(len(resp["journeys"]), 1)
        for j in resp["journeys"]:
            self.assertIn("campus_bus", j["modes"])
            self.assertNotEqual(j["modes"], ["walk"])
            self.assertEqual(j["summary"]["boardings"], 1)
            self.assertEqual(j["path"]["road_names"], [])

    def test_school_bus_title_weekday_only(self):
        mon = _next_weekday_clock(self.real_now, 1, "07:20", 30)
        if mon > self.real_now + 72 * 60:
            self.skipTest("距下一个周一 07:20 超过 72h 请求窗口")
        resp = self.run_real("mfs_hongyi", "nh_glxy", "depart_at", rp.format_iso(mon))
        self.assertEqual(resp["status"], "OK")
        best = resp["journeys"][0]
        self.assertEqual(best["title"], "校园巴士（去行）")  # vehicle == line_name → 不重复
        self.assertIn("campus_bus", best["modes"])
        self.assertEqual(best["path"]["waypoints"][0], "东院教四楼（弘毅楼）")
        bus_leg = next(l for l in best["legs"] if l["mode"] == "campus_bus")
        self.assertEqual(bus_leg["vehicle"], "校园巴士")
        self.assertEqual(bus_leg["line_name"], "校园巴士")
        # 周日：校园巴士停运
        sun = _next_weekday_clock(self.real_now, 7, "07:20", 30)
        if sun <= self.real_now + 72 * 60:
            resp_sun = self.run_real("mfs_hongyi", "nh_glxy", "depart_at", rp.format_iso(sun))
            self.assertEqual(resp_sun["status"], "OK")
            for j in resp_sun["journeys"]:
                self.assertNotIn("校园巴士", j["title"])
                for l in j["legs"]:
                    self.assertNotEqual(l.get("vehicle"), "校园巴士")
            # 周日仍有纯步行备选
            walk = next(j for j in resp_sun["journeys"] if j["modes"] == ["walk"])
            self.assertGreaterEqual(walk["summary"]["total_minutes"], 50)
            self.assertLessEqual(walk["summary"]["total_minutes"], 55)

    def test_arrive_by_infeasible_real(self):
        now = rp.now_minutes()
        ddl = now + 10
        resp = self.run_real("jh_aite", "nh_bohu_zhu", "arrive_by", rp.format_iso(ddl))
        self.assertEqual(resp["status"], "NO_ROUTE")
        self.assertEqual(resp["error"]["code"], "DEADLINE_INFEASIBLE")
        self.assertEqual(resp["journeys"], [])
        self.assertIsNone(resp["best_journey_id"])
        fp = resp["fastest_partial"]
        self.assertEqual(fp["label"], "fastest")
        self.assertFalse(fp["is_best"])
        self.assertEqual(fp["journey_id"], "j-001")
        self.assertEqual(fp["on_time"]["deadline"], rp.format_iso(ddl))
        self.assertEqual(fp["on_time"]["level"], "late")
        self.assertLess(fp["on_time"]["probability"], 0.5)
        self.assertIn(fp["summary"]["depart_at"],
                      (rp.format_iso(now), rp.format_iso(now + 1)))
        # 不得出现“等次日班次”的垃圾：总时长应 ≤ 步行 18 + 少量余量
        self.assertLessEqual(fp["summary"]["total_minutes"], 40)
        # latest_depart_at 即使早于 now 也输出算出的值（fastest 为步行）
        if fp["modes"] == ["walk"]:
            self.assertIsNotNone(fp["on_time"]["latest_depart_at"])
            self.assertLess(rp.parse_iso(fp["on_time"]["latest_depart_at"]), now)
        self.assertIn("error", resp)
        self.assertIn("hint", resp["error"])

    def test_unknown_node_hint(self):
        resp = self.run_real("no_such_node_xyz", "jh_aite", "depart_now", None)
        self.assertEqual(resp["status"], "NO_ROUTE")
        self.assertEqual(resp["error"]["code"], "NO_EDGE")
        self.assertIn("请核对 node_id（三校区地点表见 data/graph.campus-mm.json）", resp["error"]["hint"])


if __name__ == "__main__":
    unittest.main()
