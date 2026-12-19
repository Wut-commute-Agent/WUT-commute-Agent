"""reply_renderer 离线测试：完整回复结构 / 雨天与晴天 / 备选差异 / 事实校验 / 失败态。

覆盖验收要点：路线节点、分步导航、最晚出发+概率、备选及差异、为什么推荐、天气建议、
诚实声明、天气缺失话术、禁用词、时间/地名/数字不编造、概率不四舍五入成 100%。
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import reply_renderer as rr  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402


class TestRainyBusReply(unittest.TestCase):
    """雨天推荐公交（best 不是步行）：所有段落都要读得通。"""

    @classmethod
    def setUpClass(cls):
        cls.snap = fx.rain_snapshot()
        cls.out = rr.render(fx.rainy_response(), weather=cls.snap, weather_status="ok")
        cls.text = cls.out["text"]

    def test_mode_and_no_warnings(self):
        self.assertEqual(self.out["mode"], "template")
        self.assertEqual(self.out["warnings"], [])

    def test_weather_sentence_and_impacts(self):
        self.assertIn("天气：小雨（12月20日 08:00），8.4℃，体感 5.6℃，降水概率 80%。", self.text)
        self.assertIn(
            "对行程的影响：小雨：步行速度 ×0.85；小雨：上车后乘车时间 +1 分钟；小雨：步行/候车计入舒适度惩罚。",
            self.text,
        )

    def test_best_route_line(self):
        self.assertIn(
            "【推荐】叮叮车 · 鉴湖线（去行）：07:29 出发 → 07:52 到，全程 23 分钟"
            "（步行 6 分钟 / 候车 8 分钟 / 乘车 9 分钟），步行 501 米。",
            self.text,
        )

    def test_waypoints(self):
        self.assertIn("路线节点：爱特楼 → 鉴湖站 → 博学东楼站 → 博学主楼。", self.text)

    def test_walking_steps_are_all_printed(self):
        # walk leg 1 的两条 steps + walk leg 2 的一条 step
        self.assertIn("从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东南步行约 145 米", self.text)
        self.assertIn("左转进入鉴湖路，向东步行约 79 米到达叮叮车·鉴湖站", self.text)
        self.assertIn("从叮叮车·博学东楼站出发，沿博学楼群步道向西步行约 250 米到达博学主楼（新1）", self.text)
        self.assertIn("步行段 1：爱特楼（鉴湖主楼） → 叮叮车·鉴湖站，约 3 分钟、251 米。", self.text)
        self.assertIn("步行段 2：叮叮车·博学东楼站 → 博学主楼（新1），约 3 分钟、250 米。", self.text)

    def test_wait_and_ride_navigation(self):
        self.assertIn("候车：在叮叮车·鉴湖站等 8 分钟，乘 07:40 鉴湖线（去行）。", self.text)
        self.assertIn("乘车：乘叮叮车 鉴湖线（去行） 9 分钟，从叮叮车·鉴湖站到叮叮车·博学东楼站。", self.text)
        self.assertIn("说明：鉴湖线去行；乘车时长为估算（含小雨 +1 分钟）。", self.text)

    def test_on_time_line_has_latest_and_decimal_probability(self):
        self.assertIn("准时信息：最晚 07:29 出发，按 p90 估算能赶上（准时概率 92.2%；截止 08:00）。", self.text)
        self.assertIn("估算假设：", self.text)
        self.assertNotIn("准时概率 92%", self.text)

    def test_three_alternatives_with_data_driven_diffs(self):
        self.assertEqual(self.text.count("- 备选："), 3)
        self.assertIn(
            "- 备选：步行 · 经地下通道，07:35→07:53，18 分钟，步行 1179 米；"
            "与推荐相比：比推荐快 5 分钟、多步行 678 米、少候车 8 分钟、少乘车 1 次。",
            self.text,
        )
        self.assertIn(
            "- 备选：叮叮车 · 西院线（去行），07:26→07:49，23 分钟，步行 698 米；"
            "与推荐相比：用时与推荐相同、多步行 197 米、多候车 1 分钟。",
            self.text,
        )
        self.assertIn(
            "- 备选：叮叮车 · 鉴湖线（回行），07:17→07:49，32 分钟，步行 1407 米；"
            "与推荐相比：比推荐慢 9 分钟、多步行 906 米、少候车 1 分钟。",
            self.text,
        )
        self.assertIn("（另有 1 条备选未列出。）", self.text)
        self.assertNotIn("步行 · 经工大路", self.text)   # 未提供的候选不能出现

    def test_why_recommended_is_data_driven(self):
        self.assertIn("为什么推荐：", self.text)
        self.assertIn("- 综合评分 41.2，分项：时间 23、步行 3、候车 3.2、乘车 2、天气 10，在 5 条候选中排第 1。", self.text)
        self.assertIn("- 乘 鉴湖线（去行）约 9 分钟；全程约 23 分钟，其中步行 6 分钟、候车 8 分钟。", self.text)
        self.assertIn("- 已按小雨折算：步行速度 ×0.85，并计入步行/候车舒适度。", self.text)
        # 推荐公交时不能写"步行更省时"之类的固定话术
        self.assertNotIn("更省时", self.text)
        self.assertNotIn("更划算", self.text)

    def test_weather_advice_and_honesty(self):
        self.assertIn("天气建议：", self.text)
        self.assertIn("带伞", self.text)
        self.assertIn("数据说明：", self.text)
        for must in (
            "步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测",
            "含博学楼群内部步道人工估算（OSM 未画连廊）",
            "乘车时长与发班间隔含估算假设，未含满载拒载",
            "当前无实时车辆到站数据，结论基于时刻表与估算",
            "路线置信度 L0",
            "天气数据来自 open-meteo",
            "获取于 12月20日 07:00",
        ):
            self.assertIn(must, self.text)

    def test_no_forbidden_words(self):
        for word in rr.FORBIDDEN:
            self.assertNotIn(word, self.text)


class TestWalkOnlyReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = rr.render(fx.walk_only_response(), weather_status="disabled")
        cls.text = cls.out["text"]

    def test_mode_no_warnings(self):
        self.assertEqual(self.out["mode"], "template")
        self.assertEqual(self.out["warnings"], [])

    def test_weather_missing_phrase_and_disabled_reason(self):
        self.assertIn("天气：未获取到天气，按晴好天气估算（未启用天气查询）。", self.text)
        self.assertIn("天气建议：出行前请自行确认天气；本回复按晴好天气估算步行与候车。", self.text)
        self.assertNotIn("已关闭天气查询", self.text)

    def test_walk_only_route_fields(self):
        self.assertIn(
            "【推荐】步行 · 经工大路：07:00 出发 → 07:05 到，全程 5 分钟"
            "（步行 5 分钟 / 候车 0 分钟 / 乘车 0 分钟），步行 404 米。",
            self.text,
        )
        self.assertIn("路线节点：爱特楼 → 工大路 → 学海楼。", self.text)
        self.assertIn("从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东步行约 129 米", self.text)
        self.assertIn("左转进入工大路，向北步行约 248 米到达学海楼（鉴4）", self.text)
        self.assertIn("预计 07:05 到达。", self.text)
        self.assertNotIn("准时概率", self.text)
        self.assertIn("备选路线：当前只找到这一条可行路线（纯步行），没有其他备选。", self.text)
        self.assertIn("路线置信度 L1", self.text)

    def test_two_steps_numbered(self):
        self.assertIn("分步导航：\n步行段 1：", self.text)
        self.assertIn("  1. 从爱特楼（鉴湖主楼）出发", self.text)
        self.assertIn("  2. 左转进入工大路", self.text)

    def test_weather_failed_reason(self):
        out = rr.render(fx.walk_only_response(), weather_status="failed")
        self.assertIn("天气：未获取到天气，按晴好天气估算（实时天气获取失败）。", out["text"])
        self.assertEqual(out["warnings"], [])

    def test_no_weather_status_default(self):
        out = rr.render(fx.walk_only_response())
        self.assertIn("天气：未获取到天气，按晴好天气估算。", out["text"])
        self.assertEqual(out["warnings"], [])


class TestProbabilityAndWording(unittest.TestCase):
    def test_pct_helper(self):
        self.assertEqual(rr._pct(0.995), "99.5%")
        self.assertEqual(rr._pct(0.999), "99.9%")
        self.assertEqual(rr._pct(1.0), "100%")
        self.assertEqual(rr._pct(0.949), "94.9%")
        self.assertEqual(rr._pct(0.9215), "92.2%")
        self.assertEqual(rr._pct(0.0), "0.0%")
        self.assertEqual(rr._pct(None), "未知")

    def test_probability_0995_never_rounds_to_100(self):
        resp = fx.rainy_response()
        resp["journeys"][0]["on_time"]["probability"] = 0.995
        out = rr.render(resp, weather=fx.rain_snapshot(), weather_status="ok")
        self.assertEqual(out["warnings"], [])
        self.assertIn("准时概率 99.5%", out["text"])
        self.assertNotIn("准时概率 100%", out["text"])

    def test_probability_1_0_shows_100(self):
        resp = fx.rainy_response()
        resp["journeys"][0]["on_time"]["probability"] = 1.0
        out = rr.render(resp, weather=fx.rain_snapshot(), weather_status="ok")
        self.assertEqual(out["warnings"], [])
        self.assertIn("准时概率 100%", out["text"])

    def test_tight_wording_differs_from_safe(self):
        resp = fx.rainy_response()
        ot = resp["journeys"][0]["on_time"]
        ot["level"] = "tight"
        ot["probability"] = 0.72
        ot["latest_depart_at"] = "2026-12-20T07:35:00+08:00"
        out = rr.render(resp, weather=fx.rain_snapshot(), weather_status="ok")
        self.assertEqual(out["warnings"], [])
        self.assertIn("准时信息：时间偏紧，最晚 07:35 出发，按 p90 估算准时概率 72.0%（截止 08:00），建议尽早出发。", out["text"])
        self.assertNotIn("按 p90 估算能赶上（准时概率 72.0%", out["text"])

    def test_impacts_missing_factor_is_backfilled_from_response_field(self):
        resp = fx.walk_only_response()
        resp["weather"].update(
            {
                "provided": True,
                "valid_at": "2026-12-21T08:00:00+08:00",
                "condition": "clear",
                "label": "晴",
                "walk_speed_factor": 0.95,
                "bus_ride_delay_minutes": 0,
                "impacts": ["晴：步行/候车计入舒适度惩罚"],   # 模拟 planner 漏了速度因子
            }
        )
        resp["request_echo"]["weather_used"] = True
        snap = fx.make_client().snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        out = rr.render(resp, weather=snap, weather_status="ok")
        self.assertEqual(out["warnings"], [])
        self.assertIn("对行程的影响：晴：步行速度 ×0.95；晴：步行/候车计入舒适度惩罚。", out["text"])

    def test_impacts_factor_not_duplicated(self):
        out = rr.render(fx.rainy_response(), weather=fx.rain_snapshot(), weather_status="ok")
        self.assertEqual(out["text"].count("步行速度 ×0.85"), 2)  # 1 次 impacts + 1 次 reasons，不重复补
        self.assertNotIn("对行程的影响：小雨：步行速度 ×0.85；小雨：步行速度 ×0.85", out["text"])

    def test_empty_impacts_shows_no_adjustment(self):
        resp = fx.walk_only_response()
        resp["weather"].update({"provided": True, "label": "晴", "condition": "clear", "walk_speed_factor": 1.0,
                                "valid_at": "2026-12-20T07:00:00+08:00", "impacts": []})
        resp["request_echo"]["weather_used"] = True
        snap = fx.make_client().snapshot_for("2026-12-20", "2026-12-20T07:00:00+08:00")
        out = rr.render(resp, weather=snap, weather_status="ok")
        self.assertEqual(out["warnings"], [])
        self.assertIn("对行程的影响：无天气调整。", out["text"])


class TestValidateText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = fx.rain_snapshot()
        cls.facts = rr.facts_from_response(fx.rainy_response(), weather=cls.snap, weather_status="ok")
        cls.text = rr.render(fx.rainy_response(), weather=cls.snap, weather_status="ok")["text"]

    def problems(self, extra: str) -> list[str]:
        return rr.validate_text(self.text + "\n" + extra, self.facts)

    def test_valid_text_passes(self):
        self.assertEqual(rr.validate_text(self.text, self.facts), [])

    def test_forbidden_words(self):
        for word in ("保证", "绝对", "肯定能", "准时到达", "一定能"):
            with self.subTest(word=word):
                self.assertTrue(any(word in p for p in self.problems(f"我们{word}准时。")))
        for word in rr.FORBIDDEN:
            self.assertTrue(rr.validate_text(f"x{word}x", self.facts))

    def test_fabricated_time(self):
        probs = self.problems("预计 08:45 到达。")
        self.assertTrue(any("08:45" in p for p in probs))

    def test_fabricated_date(self):
        probs = self.problems("12月23日 有雨。")
        self.assertTrue(any("12月23日" in p for p in probs))

    def test_fabricated_minutes(self):
        probs = self.problems("全程 25 分钟。")
        self.assertTrue(any("25" in p for p in probs))

    def test_fabricated_meters(self):
        probs = self.problems("步行约 999 米。")
        self.assertTrue(any("999" in p for p in probs))

    def test_fabricated_temperature(self):
        probs = self.problems("体感 12.3℃。")
        self.assertTrue(any("12.3" in p for p in probs))

    def test_fabricated_percent(self):
        probs = self.problems("降水概率 55%。")
        self.assertTrue(any("55" in p for p in probs))

    def test_fabricated_aqi(self):
        probs = self.problems("空气质量优（AQI 30）。")
        self.assertTrue(any("30" in p for p in probs))

    def test_fabricated_uv(self):
        probs = self.problems("紫外线指数 9.9。")
        self.assertTrue(any("9.9" in p for p in probs))

    def test_fabricated_wind_level(self):
        probs = self.problems("阵风 8 级。")
        self.assertTrue(any("8" in p for p in probs))

    def test_fabricated_place(self):
        probs = self.problems("途经马房山图书馆。")
        self.assertTrue(any("马房山图书馆" in p for p in probs))

    def test_fabricated_road(self):
        probs = self.problems("途经珞樱路。")
        self.assertTrue(any("珞樱路" in p for p in probs))

    def test_weather_numbers_are_allowed(self):
        text = (
            "天气：小雨（12月20日 08:00），8.4℃，体感 5.6℃，降水概率 80%，湿度 88%，"
            "AQI 62，紫外线指数 1.2，东北风 3 级。"
        )
        self.assertEqual(rr.validate_text(text, self.facts), [])

    def test_report_numbers_are_allowed_when_report_given(self):
        report = fx.make_client().get_day_report("2026-12-21")
        facts = rr.facts_from_response(fx.walk_only_response(), weather_report=report, weather_status="failed")
        text = "武汉 · 明天（12月21日）晴，0～12℃，体感 -3～10℃，降水概率 0%，AQI 80，南风 2 级。"
        self.assertEqual(rr.validate_text(text, facts), [])

    def test_accepts_response_dict(self):
        # 传原始 response 时，只有 response 自带的信息算事实（天气快照不在 response 里 → 温度不白名单）
        self.assertTrue(rr.validate_text("预计 08:45 到达。", fx.rainy_response()))
        self.assertEqual(rr.validate_text("天气：小雨。", fx.rainy_response()), [])
        self.assertTrue(rr.validate_text("天气：小雨，8.4℃。", fx.rainy_response()))

    def test_empty_text_problem(self):
        self.assertTrue(rr.validate_text("", self.facts))


class TestFailuresAndEdgeCases(unittest.TestCase):
    def test_deadline_infeasible_late(self):
        out = rr.render(fx.deadline_infeasible_response(), weather_status="disabled")
        self.assertEqual(out["mode"], "template")
        self.assertEqual(out["warnings"], [])
        t = out["text"]
        self.assertIn("未能按时到达：按当前条件无法在 07:00 前到达（最快 07:20 到达）。", t)
        self.assertIn("最快方案：步行 · 经工大路，07:00 出发 → 07:20 到，全程 20 分钟", t)
        self.assertIn("路线节点：爱特楼 → 工大路 → 博学主楼。", t)
        self.assertIn("分步导航：", t)
        self.assertIn("预计会迟到", t)
        self.assertIn("准时概率 0.0%", t)
        self.assertIn("最晚 06:42 出发才可能赶上 07:00 前到达", t)
        self.assertIn("建议：提前出发或改乘更早的班次", t)
        self.assertIn("未获取到天气，按晴好天气估算", t)
        self.assertIn("当前无实时车辆到站数据", t)

    def test_no_route_no_edge(self):
        out = rr.render(fx.no_edge_response(), weather_status="disabled")
        self.assertEqual(out["warnings"], [])
        t = out["text"]
        self.assertIn("没有找到可行路线：没有找到从爱特楼到学海楼的候选路线。", t)
        self.assertIn("提示：请核对 node_id。", t)
        self.assertIn("建议：请检查起点和终点名称", t)
        self.assertIn("未获取到天气，按晴好天气估算", t)

    def test_invalid_request(self):
        out = rr.render(fx.invalid_request_response(), weather_status="disabled")
        self.assertEqual(out["warnings"], [])
        t = out["text"]
        self.assertIn("无法规划这条路线：deadline 早于当前时间。", t)
        self.assertIn("提示：请把到达时间改到当前时间之后。", t)
        self.assertIn("到达时间不能早于当前时间", t)

    def test_planner_error(self):
        out = rr.render(fx.planner_error_response(), weather_status="disabled")
        self.assertEqual(out["warnings"], [])
        self.assertIn("路线规划服务暂时不可用：图加载失败。", out["text"])
        self.assertIn("请稍后重试", out["text"])

    def test_next_day_arrival_marked(self):
        out = rr.render(fx.next_day_response(), weather_status="disabled")
        self.assertEqual(out["warnings"], [])
        self.assertIn("23:55 出发 → 次日 00:10 到", out["text"])
        self.assertIn("预计 次日 00:10 到达。", out["text"])

    def test_fallback_when_validation_fails(self):
        with mock.patch.object(rr, "_best_line", return_value="【推荐】伪造路线：08:45 出发 → 09:00 到，全程 9 分钟。"):
            out = rr.render(fx.rainy_response(), weather=fx.rain_snapshot(), weather_status="ok")
        self.assertEqual(out["mode"], "template-fallback")
        self.assertTrue(out["warnings"])
        self.assertTrue(any("08:45" in w for w in out["warnings"]))
        self.assertNotIn("08:45", out["text"])
        # 退路模板仍保留核心事实
        self.assertIn("叮叮车 · 鉴湖线（去行）", out["text"])
        self.assertIn("路线节点：爱特楼 → 鉴湖站 → 博学东楼站 → 博学主楼。", out["text"])
        self.assertIn("天气：小雨。", out["text"])

    def test_empty_response_does_not_crash(self):
        out = rr.render({}, weather_status="disabled")
        self.assertIn("没有找到可行路线", out["text"])
        self.assertEqual(out["mode"], "template")

    def test_facts_from_response_no_journey(self):
        facts = rr.facts_from_response(fx.no_edge_response())
        self.assertIsNone(facts.best)
        self.assertEqual(facts.journeys, [])
        self.assertEqual(facts.status, "NO_ROUTE")
        self.assertFalse(facts.weather_used)

    def test_fastest_partial_used_for_validation(self):
        facts = rr.facts_from_response(fx.deadline_infeasible_response())
        self.assertIsNotNone(facts.fastest_partial)
        self.assertIs(facts.route_journey, facts.fastest_partial)
        self.assertIn("07:20", facts.allowed_times)
        self.assertIn("06:42", facts.allowed_times)


if __name__ == "__main__":
    unittest.main()
