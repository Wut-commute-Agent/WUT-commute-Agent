"""chat.ask 全链路离线测试（fake 天气 + fake 规划器；不联网、不起子进程）。"""

from __future__ import annotations

import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import chat, planner_client  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402

TZ = timezone(timedelta(hours=8))
NOW = fx.NOW
LATE = datetime(2026, 12, 20, 23, 30, 0, tzinfo=TZ)


class TestRouteFlow(unittest.TestCase):
    def test_route_ok_injects_weather_and_renders(self):
        client = fx.make_client()
        planner = fx.FakePlanner(fx.rainy_response())
        r = chat.ask("从爱特楼到博学主楼，八点前到", weather_client=client, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["intent"], "route")
        self.assertTrue(r["need_confirmation"] is False)
        self.assertEqual(r["weather_status"], "ok")
        self.assertIsNone(r["weather_error"])
        self.assertEqual(len(planner.calls), 1)
        q, graph = planner.calls[0]
        self.assertIsNone(graph)
        # 注入的 weather 是完整契约对象，且 valid_at 对齐 deadline
        self.assertIn("weather", q)
        self.assertEqual(set(q["weather"].keys()), {
            "valid_at", "condition", "label", "temperature_c", "feels_like_c",
            "precipitation_probability", "precipitation_mm", "wind_speed_kmh",
            "wind_direction_deg", "humidity", "uv_index", "aqi", "source",
            "fetched_at", "is_forecast",
        })
        self.assertEqual(q["weather"]["condition"], "rain")
        self.assertEqual(q["weather"]["label"], "小雨")
        self.assertEqual(q["weather"]["valid_at"], "2026-12-20T08:00:00+08:00")
        self.assertEqual(q["weather"]["temperature_c"], 8.4)
        self.assertTrue(q["weather"]["is_forecast"])
        self.assertEqual(q["origin"]["node_id"], "jh_aite")
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(q["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        # 原始 parsed["query"] 不带 weather（注入只发生在发给 planner 的副本上）
        self.assertNotIn("weather", r["parsed"]["query"])
        self.assertEqual(r["weather"], q["weather"])
        self.assertEqual(r["best_journey_id"], "j-001")
        self.assertEqual(len(r["journeys"]), 5)
        self.assertEqual(r["response"]["status"], "OK")
        self.assertTrue(r["weather_used"])
        self.assertEqual(r["render_mode"], "template")
        self.assertEqual(r["render_warnings"], [])
        for must in (
            "天气：小雨（12月20日 08:00），8.4℃，体感 5.6℃，降水概率 80%",
            "对行程的影响：小雨：步行速度 ×0.85",
            "【推荐】叮叮车 · 鉴湖线（去行）：07:29 出发 → 07:52 到",
            "路线节点：爱特楼 → 鉴湖站 → 博学东楼站 → 博学主楼。",
            "分步导航：",
            "候车：在叮叮车·鉴湖站等 8 分钟，乘 07:40 鉴湖线（去行）。",
            "最晚 07:29 出发，按 p90 估算能赶上（准时概率 92.2%；截止 08:00）",
            "备选：步行 · 经地下通道",
            "为什么推荐：",
            "综合评分 41.2",
            "天气建议：",
            "数据说明：",
            "路线置信度 L0",
        ):
            self.assertIn(must, r["reply"])
        self.assertEqual(r["reply"].count("- 备选："), 3)

    def test_weather_failure_degrades_but_route_still_ok(self):
        client = fx.make_client(forecast_error=TimeoutError("timed out"))
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从鉴湖爱特楼到学海楼怎么走", weather_client=client, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["weather_status"], "failed")
        self.assertIn("timed out", r["weather_error"])
        self.assertIsNone(r["weather"])
        self.assertFalse(r["weather_used"])
        q = planner.calls[0][0]
        self.assertNotIn("weather", q)
        self.assertIn("未获取到天气，按晴好天气估算（实时天气获取失败）", r["reply"])
        self.assertIn("【推荐】步行 · 经工大路", r["reply"])
        self.assertEqual(r["render_warnings"], [])
        self.assertEqual(r["response"]["weather"]["provided"], False)

    def test_use_weather_false_skips_weather_completely(self):
        client = fx.make_client(forecast_error=AssertionError("weather must not be fetched"))
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从鉴湖爱特楼到学海楼怎么走", use_weather=False, weather_client=client, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["weather_status"], "disabled")
        self.assertEqual(client.fake_fetcher.calls, [])
        self.assertNotIn("weather", planner.calls[0][0])
        self.assertIn("未获取到天气，按晴好天气估算（未启用天气查询）", r["reply"])
        self.assertIn("天气建议：出行前请自行确认天气", r["reply"])
        self.assertNotIn("已关闭天气查询", r["reply"])
        self.assertEqual(r["render_warnings"], [])

    def test_tomorrow_morning_query_uses_tomorrow_weather(self):
        client = fx.make_client()
        snap = client.snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        response = fx.with_derived_weather(fx.walk_only_response(), snap, impacts=["无天气调整"])
        planner = fx.FakePlanner(response)
        r = chat.ask("明天早上8点前到学海楼，从爱特楼出发", weather_client=client, now=NOW, planner=planner)
        q = planner.calls[0][0]
        self.assertEqual(q["time"], {"mode": "arrive_by", "value": "2026-12-21T08:00:00+08:00"})
        self.assertEqual(q["weather"]["valid_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(q["weather"]["condition"], "clear")
        self.assertEqual(q["weather"]["label"], "晴")
        self.assertTrue(q["weather"]["is_forecast"])
        self.assertEqual(r["parsed"]["weather_target"]["date"], "2026-12-21")
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["render_warnings"], [])
        self.assertIn("天气：晴（12月21日 08:00），3℃，体感 4℃，降水概率 0%。", r["reply"])
        self.assertIn("对行程的影响：无天气调整。", r["reply"])

    def test_rainy_vs_no_weather_best_can_differ(self):
        client = fx.make_client()

        def choose(query):
            return fx.rainy_response() if "weather" in query else fx.walk_only_response()

        planner = fx.FakePlanner(chooser=choose)
        rainy = chat.ask("下雨天从爱特楼到博学主楼，八点前到", weather_client=client, now=NOW, planner=planner)
        sunny = chat.ask("下雨天从爱特楼到博学主楼，八点前到", use_weather=False,
                         weather_client=client, now=NOW, planner=planner)
        self.assertEqual(rainy["stage"], "ok")
        self.assertEqual(sunny["stage"], "ok")
        self.assertNotEqual(rainy["reply"], sunny["reply"])
        self.assertIn("天气：小雨", rainy["reply"])
        self.assertIn("【推荐】叮叮车 · 鉴湖线（去行）", rainy["reply"])
        self.assertIn("未获取到天气，按晴好天气估算", sunny["reply"])
        self.assertIn("【推荐】步行 · 经工大路", sunny["reply"])
        self.assertNotIn("天气：小雨", sunny["reply"])

    def test_planner_timeout_error(self):
        def boom(query, graph=None):
            raise planner_client.PlannerError("规划器超时（>10s）", code="TIMEOUT")

        client = fx.make_client()
        r = chat.ask("从爱特楼到博学主楼，八点前到", weather_client=client, now=NOW, planner=boom)
        self.assertEqual(r["stage"], "error")
        self.assertEqual(r["error"]["code"], "TIMEOUT")
        self.assertIn("路线服务暂时不可用（TIMEOUT）", r["reply"])
        self.assertIn("规划器超时", r["reply"])
        self.assertIsNone(r["response"])
        self.assertEqual(r["journeys"], [])
        self.assertEqual(r["render_warnings"], [])

    def test_planner_unexpected_exception_is_caught(self):
        def boom(query, graph=None):
            raise ValueError("bad response")

        r = chat.ask("从爱特楼到博学主楼，八点前到", use_weather=False, now=NOW, planner=boom)
        self.assertEqual(r["stage"], "error")
        self.assertEqual(r["error"]["code"], "PLANNER_ERROR")
        self.assertIn("ValueError", r["reply"])

    def test_invalid_request_stage(self):
        planner = fx.FakePlanner(fx.invalid_request_response())
        r = chat.ask("从爱特楼到博学主楼，八点前到", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "invalid_request")
        self.assertEqual(r["error"]["code"], "BAD_REQUEST")
        self.assertIn("无法规划这条路线：deadline 早于当前时间", r["reply"])
        self.assertEqual(r["journeys"], [])
        self.assertEqual(r["render_warnings"], [])

    def test_deadline_infeasible_stage_late(self):
        planner = fx.FakePlanner(fx.deadline_infeasible_response())
        r = chat.ask("从爱特楼到博学主楼，八点前到", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "late")
        self.assertEqual(r["error"]["code"], "DEADLINE_INFEASIBLE")
        self.assertEqual(r["journeys"], [])
        self.assertIsNone(r["best_journey_id"])
        self.assertIn("未能按时到达", r["reply"])
        self.assertIn("最快方案：步行 · 经工大路", r["reply"])
        self.assertIn("路线节点：爱特楼 → 工大路 → 博学主楼。", r["reply"])
        self.assertIn("预计会迟到", r["reply"])
        self.assertEqual(r["render_warnings"], [])

    def test_no_route_stage(self):
        planner = fx.FakePlanner(fx.no_edge_response())
        r = chat.ask("从爱特楼到学海楼怎么走", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "no_route")
        self.assertEqual(r["error"]["code"], "NO_EDGE")
        self.assertIn("没有找到可行路线", r["reply"])

    def test_planned_error_status_stage(self):
        planner = fx.FakePlanner(fx.planner_error_response())
        r = chat.ask("从爱特楼到学海楼怎么走", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "error")
        self.assertIn("路线规划服务暂时不可用：图加载失败", r["reply"])

    def test_graph_argument_passed_through(self):
        planner = fx.FakePlanner(fx.walk_only_response())
        chat.ask("从鉴湖爱特楼到学海楼怎么走", graph="some/graph.json", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(planner.calls[0][1], "some/graph.json")


class TestWeatherIntentFlow(unittest.TestCase):
    def test_today_weather_report(self):
        client = fx.make_client()
        planner = fx.FakePlanner(fx.walk_only_response())

        def must_not_plan(query, graph=None):
            raise AssertionError("weather intent must not call planner")

        r = chat.ask("今天天气怎么样", weather_client=client, now=NOW, planner=must_not_plan)
        self.assertEqual(r["stage"], "weather_ok")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["journeys"], [])
        self.assertIsNone(r["query"])
        self.assertIsNone(r["response"])
        self.assertEqual(r["weather_status"], "ok")
        self.assertEqual(r["render_mode"], "weather-template")
        self.assertEqual(r["render_warnings"], [])
        self.assertFalse(r["need_confirmation"])
        self.assertEqual(r["weather_report"]["date"], "2026-12-20")
        self.assertEqual(r["weather"]["valid_at"], "2026-12-20T07:00:00+08:00")
        self.assertTrue(r["weather"]["is_forecast"] is False)
        for must in (
            "武汉 · 今天（12月20日）小雨",
            "当前实况（07:00）：小雨，8.6℃",
            "分时：早上 小雨",
            "建议：",
            "数据来源：Open-Meteo 天气预报与空气质量接口（open-meteo）；获取时间 2026-12-20 07:00（北京时间）。",
            "以上为实况与当日预报数据",
        ):
            self.assertIn(must, r["reply"])
        self.assertNotIn("【推荐】", r["reply"])
        self.assertNotIn("路线节点", r["reply"])

    def test_tomorrow_will_it_rain(self):
        client = fx.make_client()
        r = chat.ask("明天会下雨吗", weather_client=client, now=NOW, planner=None)
        self.assertEqual(r["stage"], "weather_ok")
        self.assertEqual(r["parsed"]["weather_target"]["date"], "2026-12-21")
        self.assertEqual(r["parsed"]["weather_target"]["at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(r["weather"]["valid_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(r["weather"]["condition"], "clear")
        self.assertEqual(r["weather_report"]["day_label"], "明天")
        for must in ("武汉 · 明天（12月21日）晴", "降水概率 0%", "以上为预报数据", "数据来源："):
            self.assertIn(must, r["reply"])
        self.assertNotIn("当前实况", r["reply"])
        self.assertNotIn("【推荐】", r["reply"])

    def test_tomorrow_morning_8_point_fine_grained(self):
        client = fx.make_client()
        r = chat.ask("明天早上8点会下雨吗", weather_client=client, now=NOW)
        self.assertEqual(r["stage"], "weather_ok")
        self.assertIn("所问时刻（12月21日 08:00）：晴，3℃，体感 4℃", r["reply"])
        self.assertIn("武汉 · 明天（12月21日）晴", r["reply"])

    def test_now_cold_uses_current_observation(self):
        client = fx.make_client()
        r = chat.ask("现在冷不冷", weather_client=client, now=NOW)
        self.assertEqual(r["stage"], "weather_ok")
        self.assertIn("当前实况（07:00）：小雨，8.6℃，体感 5.8℃", r["reply"])
        self.assertIn("体感 4～8℃", r["reply"])   # 全天体感范围
        self.assertTrue(r["weather"]["is_forecast"] is False)
        self.assertEqual(r["parsed"]["weather_target"]["at"], "2026-12-20T07:00:00+08:00")

    def test_weather_disabled(self):
        client = fx.make_client(forecast_error=AssertionError("must not fetch"))
        r = chat.ask("今天天气怎么样", use_weather=False, weather_client=client, now=NOW)
        self.assertEqual(r["stage"], "weather_disabled")
        self.assertEqual(r["weather_status"], "disabled")
        self.assertIsNone(r["weather"])
        self.assertIn("已关闭天气查询", r["reply"])
        self.assertIn("use_weather=false", r["reply"])
        self.assertEqual(client.fake_fetcher.calls, [])

    def test_weather_failure(self):
        client = fx.make_client(forecast_error=TimeoutError("timed out"))
        r = chat.ask("明天会下雨吗", weather_client=client, now=NOW)
        self.assertEqual(r["stage"], "weather_error")
        self.assertEqual(r["weather_status"], "failed")
        self.assertIsNone(r["weather"])
        self.assertIsNone(r["weather_report"])
        self.assertIn("timed out", r["weather_error"])
        self.assertIn("未获取到天气数据", r["reply"])
        self.assertIn("请稍后再试", r["reply"])

    def test_weather_without_aqi_omits_aqi(self):
        client = fx.make_client(enable_air_quality=False)
        r = chat.ask("今天天气怎么样", weather_client=client, now=NOW)
        self.assertEqual(r["stage"], "weather_ok")
        self.assertNotIn("AQI", r["reply"])
        self.assertNotIn("空气质量", r["reply"])
        self.assertIsNone(r["weather"]["aqi"])

    def test_weather_intent_never_calls_planner_or_needs_route(self):
        client = fx.make_client()

        def must_not_plan(query, graph=None):
            raise AssertionError("planner called for weather intent")

        for text in ("现在冷不冷", "需要带伞吗", "空气质量怎么样", "今天适合出门吗"):
            with self.subTest(text=text):
                r = chat.ask(text, weather_client=client, now=NOW, planner=must_not_plan)
                self.assertEqual(r["stage"], "weather_ok")
                self.assertEqual(r["intent"], "weather")
                self.assertEqual(r["weather_report"]["date"], "2026-12-20")


class TestClarificationFlow(unittest.TestCase):
    def test_ambiguous_asks_without_planning_or_weather(self):
        client = fx.make_client(forecast_error=AssertionError("must not fetch weather on clarify"))
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("博学楼怎么走", weather_client=client, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "need_clarification")
        self.assertTrue(r["need_confirmation"])
        self.assertEqual(planner.calls, [])
        self.assertEqual(client.fake_fetcher.calls, [])
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["weather_status"], "not_requested")
        self.assertIn("你说的「博学楼」终点是指哪一个：博学主楼、博学东楼、博学西楼、博学北楼？", r["reply"])
        self.assertIn("你从哪里出发？", r["reply"])
        self.assertEqual(r["clarify"]["missing"], ["origin"])
        self.assertEqual(len(r["clarify"]["ambiguous"]), 1)

    def test_ambiguous_library(self):
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从图书馆到爱特楼", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "need_clarification")
        self.assertIn("你说的「图书馆」起点是指哪一个：南湖图书馆、马房山图书馆、西院图书馆？", r["reply"])
        self.assertEqual(planner.calls, [])

    def test_today_time_passed_asks_to_confirm(self):
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从爱特楼到学海楼，今天7点出发", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "need_clarification")
        self.assertTrue(r["parsed"]["time_in_past_today"])
        self.assertTrue(r["clarify"]["time_in_past_today"])
        self.assertIn("今天 07:00 已经过了，要查明天 07:00 吗？", r["reply"])
        self.assertIn("明天07:00出发", r["reply"])
        self.assertEqual(planner.calls, [])

    def test_same_place(self):
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从爱特楼到爱特楼", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "need_clarification")
        self.assertTrue(r["parsed"]["same_place"])
        self.assertEqual(r["clarify"]["same_place"], True)
        self.assertIn("起点和终点都是「爱特楼」，请换一个目的地。", r["reply"])
        self.assertEqual(planner.calls, [])

    def test_missing_both(self):
        r = chat.ask("从食堂到宿舍", use_weather=False, now=NOW, planner=fx.FakePlanner(fx.walk_only_response()))
        self.assertEqual(r["stage"], "need_clarification")
        self.assertIn("你从哪里出发？", r["reply"])
        self.assertIn("你要去哪里？", r["reply"])
        self.assertEqual(r["clarify"]["missing"], ["origin", "destination"])

    def test_missing_origin_only(self):
        r = chat.ask("去学海楼", use_weather=False, now=NOW, planner=fx.FakePlanner(fx.walk_only_response()))
        self.assertEqual(r["stage"], "need_clarification")
        self.assertIn("你从哪里出发？", r["reply"])
        self.assertNotIn("你要去哪里？", r["reply"])


class TestNightHint(unittest.TestCase):
    def test_hint_appended_after_2120_for_depart_now_walk_only(self):
        client = fx.make_client(now=LATE)
        planner = fx.FakePlanner(fx.walk_only_response())
        r = chat.ask("从鉴湖爱特楼到学海楼怎么走", weather_client=client, now=LATE, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["night_hint"], chat.NIGHT_HINT)
        self.assertTrue(r["reply"].endswith(chat.NIGHT_HINT))
        self.assertIn("当前已过班车运营时间（最晚班次 21:20），如需乘车请查明天或更早时段。", r["reply"])
        self.assertEqual(r["render_warnings"], [])

    def test_no_hint_before_2120(self):
        early = datetime(2026, 12, 20, 20, 0, 0, tzinfo=TZ)
        client = fx.make_client(now=early)
        r = chat.ask("从鉴湖爱特楼到学海楼怎么走", weather_client=client, now=early,
                     planner=fx.FakePlanner(fx.walk_only_response()))
        self.assertEqual(r["stage"], "ok")
        self.assertIsNone(r["night_hint"])
        self.assertNotIn("已过班车运营时间", r["reply"])

    def test_no_hint_when_a_bus_candidate_exists(self):
        client = fx.make_client(now=LATE)
        r = chat.ask("从爱特楼到博学主楼，八点前到", weather_client=client, now=LATE,
                     planner=fx.FakePlanner(fx.rainy_response()))
        self.assertEqual(r["stage"], "ok")
        self.assertIsNone(r["night_hint"])
        self.assertNotIn("已过班车运营时间", r["reply"])

    def test_no_hint_for_depart_at_query(self):
        client = fx.make_client(now=LATE)
        r = chat.ask("从鉴湖爱特楼到学海楼，明天早上8点出发", weather_client=client, now=LATE,
                     planner=fx.FakePlanner(fx.walk_only_response()))
        self.assertIsNone(r["night_hint"])
        self.assertNotIn("已过班车运营时间", r["reply"])

    def test_late_night_hint_function(self):
        parsed = {"query": {"time": {"mode": "depart_now", "value": None}}}
        walk = {"journeys": [{"modes": ["walk"]}]}
        mixed = {"journeys": [{"modes": ["walk", "campus_bus"]}]}
        at_2130 = datetime(2026, 12, 20, 21, 30, tzinfo=TZ)
        at_2120 = datetime(2026, 12, 20, 21, 20, tzinfo=TZ)
        self.assertEqual(chat._late_night_hint(parsed, walk, at_2130), chat.NIGHT_HINT)
        self.assertIsNone(chat._late_night_hint(parsed, mixed, at_2130))
        self.assertIsNone(chat._late_night_hint(parsed, walk, at_2120))  # 恰好 21:20 不算"已过"
        self.assertIsNone(chat._late_night_hint(parsed, {"journeys": []}, at_2130))
        self.assertIsNone(chat._late_night_hint({"query": {"time": {"mode": "depart_at"}}}, walk, at_2130))


class TestResultShape(unittest.TestCase):
    def test_route_result_keys(self):
        r = chat.ask("从爱特楼到博学主楼，八点前到", weather_client=fx.make_client(), now=NOW,
                     planner=fx.FakePlanner(fx.rainy_response()))
        for key in ("stage", "intent", "reply", "parsed", "weather", "weather_report", "weather_status",
                    "weather_error", "query", "response", "journeys", "best_journey_id", "error",
                    "render_mode", "render_warnings", "need_confirmation"):
            self.assertIn(key, r)
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["parsed"]["intent"], "route")
        self.assertIsInstance(r["reply"], str)

    def test_clarify_result_keys(self):
        r = chat.ask("博学楼怎么走", use_weather=False, now=NOW)
        for key in ("stage", "intent", "reply", "parsed", "need_confirmation", "clarify", "journeys"):
            self.assertIn(key, r)
        self.assertTrue(r["need_confirmation"])

    def test_weather_result_keys(self):
        r = chat.ask("今天天气怎么样", weather_client=fx.make_client(), now=NOW)
        for key in ("stage", "intent", "reply", "parsed", "weather", "weather_report", "journeys"):
            self.assertIn(key, r)
        self.assertEqual(r["intent"], "weather")

    def test_now_accepts_iso_string(self):
        r = chat.ask("从鉴湖爱特楼到学海楼怎么走", use_weather=False, now="2026-12-20T07:00:00+08:00",
                     planner=fx.FakePlanner(fx.walk_only_response()))
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["parsed"]["weather_target"]["at"], "2026-12-20T07:00:00+08:00")

    def test_empty_text_clarifies(self):
        r = chat.ask("", use_weather=False, now=NOW)
        self.assertEqual(r["stage"], "need_clarification")


if __name__ == "__main__":
    unittest.main()
