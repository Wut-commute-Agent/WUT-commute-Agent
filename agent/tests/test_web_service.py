"""web_service FastAPI 处理器测试（直接调用 handler，不起 HTTP 服务、不联网）。

若环境没装 fastapi/pydantic，本文件自动跳过（其余 150+ 单测仍可离线跑）。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import planner_client, weather_client  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402

try:  # fastapi 是 agent/requirements.txt 里的运行依赖；缺失时只跳过 web 测试
    from fastapi import HTTPException

    from agent import web_service
    from agent.web_service import QueryIn, TextIn

    WEB_AVAILABLE = True
except Exception as exc:  # pragma: no cover - 依赖缺失时跳过
    web_service = None  # type: ignore[assignment]
    TextIn = QueryIn = None  # type: ignore[assignment]
    HTTPException = Exception  # type: ignore[assignment,misc]
    WEB_AVAILABLE = False
    _IMPORT_ERROR = exc

NOW_ISO = "2026-12-20T07:00:00+08:00"


@unittest.skipUnless(WEB_AVAILABLE, "fastapi/pydantic 未安装")
class TestWebService(unittest.TestCase):
    def setUp(self):
        self.client = fx.make_client()
        weather_client.set_default_client(self.client)

    def tearDown(self):
        weather_client.set_default_client(None)

    # ---- /health ----
    def test_health(self):
        h = web_service.health()
        self.assertEqual(h["status"], "ok")
        self.assertEqual(h["version"], "0.3.0")
        self.assertIsInstance(h["planner_backend"], str)
        self.assertEqual(h["graph"]["version"], "campus-mm-0.5")
        self.assertGreaterEqual(h["graph"]["nodes"], 40)
        self.assertTrue(h["graph"]["aliases_ready"])
        self.assertEqual(h["weather"]["source"], "open-meteo")
        self.assertEqual(h["weather"]["cache_ttl_seconds"], 600)
        self.assertEqual(h["weather"]["timeout_seconds"], 8.0)

    # ---- /nlu/parse ----
    def test_nlu_parse_route(self):
        r = web_service.nlu_parse(TextIn(text="从爱特楼到博学主楼，八点前到", now=NOW_ISO))
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_aite")
        self.assertEqual(r["query"]["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        self.assertFalse(r["need_confirmation"])
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")

    def test_nlu_parse_ambiguous_and_weather(self):
        r = web_service.nlu_parse(TextIn(text="博学楼怎么走", now=NOW_ISO))
        self.assertTrue(r["need_confirmation"])
        self.assertEqual(r["ambiguous"][0]["matched"], "博学楼")
        w = web_service.nlu_parse(TextIn(text="明天会下雨吗", now=NOW_ISO))
        self.assertEqual(w["intent"], "weather")
        self.assertFalse(w["need_confirmation"])
        self.assertEqual(w["weather_target"]["date"], "2026-12-21")

    def test_nlu_parse_bad_now_returns_400(self):
        with self.assertRaises(HTTPException) as ctx:
            web_service.nlu_parse(TextIn(text="今天天气怎么样", now="not-a-date"))
        self.assertEqual(ctx.exception.status_code, 400)

    # ---- /chat ----
    def test_chat_weather_intent(self):
        r = web_service.chat(TextIn(text="今天天气怎么样", now=NOW_ISO))
        self.assertEqual(r["stage"], "weather_ok")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["weather_report"]["date"], "2026-12-20")
        self.assertIn("武汉 · 今天（12月20日）小雨", r["reply"])
        self.assertEqual(r["journeys"], [])

    def test_chat_route_with_weather_and_patched_planner(self):
        with mock.patch.object(planner_client, "plan", return_value=fx.rainy_response()) as m:
            r = web_service.chat(TextIn(text="从爱特楼到博学主楼，八点前到", now=NOW_ISO))
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["intent"], "route")
        self.assertEqual(m.call_count, 1)
        sent_query = m.call_args[0][0]
        self.assertEqual(sent_query["weather"]["condition"], "rain")
        self.assertEqual(sent_query["weather"]["valid_at"], "2026-12-20T08:00:00+08:00")
        self.assertEqual(r["weather"], sent_query["weather"])
        self.assertEqual(r["best_journey_id"], "j-001")
        self.assertEqual(len(r["journeys"]), 5)
        self.assertIn("【推荐】叮叮车 · 鉴湖线（去行）", r["reply"])
        self.assertIn("路线节点：", r["reply"])
        self.assertEqual(r["render_warnings"], [])

    def test_chat_use_weather_false(self):
        with mock.patch.object(planner_client, "plan", return_value=fx.walk_only_response()) as m:
            r = web_service.chat(TextIn(text="从鉴湖爱特楼到学海楼怎么走", now=NOW_ISO, use_weather=False))
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["weather_status"], "disabled")
        self.assertNotIn("weather", m.call_args[0][0])
        self.assertIn("（未启用天气查询）", r["reply"])
        self.assertEqual(self.client.fake_fetcher.calls, [])

    def test_chat_clarification_does_not_call_planner(self):
        with mock.patch.object(planner_client, "plan") as m:
            r = web_service.chat(TextIn(text="博学楼怎么走", now=NOW_ISO))
        self.assertEqual(r["stage"], "need_clarification")
        self.assertTrue(r["need_confirmation"])
        m.assert_not_called()
        self.assertIn("博学主楼、博学东楼、博学西楼、博学北楼", r["reply"])

    def test_chat_today_time_passed_clarification(self):
        with mock.patch.object(planner_client, "plan") as m:
            r = web_service.chat(TextIn(text="从爱特楼到学海楼，今天7点出发", now=NOW_ISO))
        self.assertEqual(r["stage"], "need_clarification")
        self.assertIn("今天 07:00 已经过了，要查明天 07:00 吗？", r["reply"])
        m.assert_not_called()

    def test_chat_weather_failure_degrades(self):
        weather_client.set_default_client(fx.make_client(forecast_error=TimeoutError("timed out")))
        with mock.patch.object(planner_client, "plan", return_value=fx.walk_only_response()) as m:
            r = web_service.chat(TextIn(text="从鉴湖爱特楼到学海楼怎么走", now=NOW_ISO))
        self.assertEqual(r["stage"], "ok")
        self.assertEqual(r["weather_status"], "failed")
        self.assertNotIn("weather", m.call_args[0][0])
        self.assertIn("实时天气获取失败", r["reply"])
        self.assertIn("【推荐】步行 · 经工大路", r["reply"])

    def test_chat_planner_error_returns_stage_error(self):
        with mock.patch.object(planner_client, "plan", side_effect=planner_client.PlannerError("超时", code="TIMEOUT")):
            r = web_service.chat(TextIn(text="从鉴湖爱特楼到学海楼怎么走", now=NOW_ISO, use_weather=False))
        self.assertEqual(r["stage"], "error")
        self.assertEqual(r["error"]["code"], "TIMEOUT")
        self.assertIn("路线服务暂时不可用（TIMEOUT）", r["reply"])

    def test_chat_empty_text_rejected_by_pydantic(self):
        with self.assertRaises(Exception):
            TextIn(text="")

    # ---- /plan ----
    def test_plan_passthrough(self):
        query = {"origin": {"node_id": "jh_aite"}, "destination": {"node_id": "jh_xuehai"},
                 "time": {"mode": "depart_now", "value": None}}
        with mock.patch.object(planner_client, "plan", return_value=fx.walk_only_response()) as m:
            r = web_service.plan(QueryIn(query=query, graph="my-graph.json"))
        self.assertEqual(r["status"], "OK")
        m.assert_called_once_with(query, graph="my-graph.json")

    def test_plan_error_returns_503_json(self):
        with mock.patch.object(planner_client, "plan", side_effect=planner_client.PlannerError("图找不到", code="DATA_MISSING")):
            resp = web_service.plan(QueryIn(query={}))
        self.assertEqual(resp.status_code, 503)
        body = json.loads(resp.body)
        self.assertEqual(body["status"], "PLANNER_ERROR")
        self.assertEqual(body["error"]["code"], "PLANNER_ERROR")
        self.assertIn("图找不到", body["error"]["message"])

    # ---- /weather ----
    def test_weather_today(self):
        r = web_service.weather(date="2026-12-20")
        self.assertEqual(r["stage"], "weather_ok")
        self.assertTrue(r["available"])
        self.assertEqual(r["date"], "2026-12-20")
        self.assertEqual(r["report"]["label"], "小雨")
        self.assertEqual(r["weather"]["condition"], "rain")
        self.assertEqual(r["weather"]["valid_at"], "2026-12-20T07:00:00+08:00")
        self.assertFalse(r["weather"]["is_forecast"])
        self.assertEqual(r["source"], "open-meteo")
        self.assertEqual(r["fetched_at"], "2026-12-20T07:00:00+08:00")

    def test_weather_tomorrow_defaults_to_8am(self):
        r = web_service.weather(date="2026-12-21")
        self.assertTrue(r["available"])
        self.assertEqual(r["weather"]["valid_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(r["weather"]["condition"], "clear")
        self.assertTrue(r["weather"]["is_forecast"])
        self.assertEqual(r["report"]["day_label"], "明天")

    def test_weather_explicit_at(self):
        r = web_service.weather(date="2026-12-20", at="2026-12-20T10:30:00+08:00")
        self.assertTrue(r["available"])
        self.assertEqual(r["weather"]["valid_at"], "2026-12-20T10:30:00+08:00")
        self.assertEqual(r["weather"]["label"], "中雨")
        self.assertTrue(r["weather"]["is_forecast"])

    def test_weather_out_of_range_returns_503(self):
        resp = web_service.weather(date="2026-12-25")
        self.assertEqual(resp.status_code, 503)
        body = json.loads(resp.body)
        self.assertEqual(body["stage"], "weather_error")
        self.assertFalse(body["available"])
        self.assertEqual(body["error"]["code"], "WEATHER_UNAVAILABLE")

    def test_weather_air_quality_failure_still_ok(self):
        weather_client.set_default_client(fx.make_client(aqi_error=OSError("aqi down")))
        r = web_service.weather(date="2026-12-20")
        self.assertTrue(r["available"])
        self.assertIsNone(r["weather"]["aqi"])
        self.assertIsNone(r["report"]["aqi"])


if __name__ == "__main__":
    unittest.main()
