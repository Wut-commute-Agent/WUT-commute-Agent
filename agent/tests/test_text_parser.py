"""自然语言解析（text_parser，v0.3 三校区）离线回归测试。

固定 now 注入；地点/别名来自 data/graph.campus-mm.json（真实图）。
覆盖 §5.3 验收问句里的 NLU 部分 + 时间/偏好/方式/天气意图/歧义/今天已过。

    python -m unittest discover -s agent/tests -v
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # 仓库根目录

from agent.text_parser import needs_confirmation, normalize, parse  # noqa: E402

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 20, 7, 0, 0, tzinfo=TZ)          # 周日 07:00
LATE_SAT = datetime(2026, 12, 19, 23, 30, 0, tzinfo=TZ)   # 周六 23:30
EVENING = datetime(2026, 12, 19, 20, 26, 0, tzinfo=TZ)


class TestAcceptanceNLU(unittest.TestCase):
    def p(self, text: str, now: datetime = NOW) -> dict:
        return parse(text, now=now)

    # ---- §5.3 验收问句 ----
    def test_aite_to_xuehai(self):
        r = self.p("从鉴湖爱特楼到学海楼怎么走")
        q = r["query"]
        self.assertEqual(r["intent"], "route")
        self.assertEqual(q["origin"]["node_id"], "jh_aite")
        self.assertEqual(q["origin"]["name"], "爱特楼")
        self.assertEqual(q["destination"]["node_id"], "jh_xuehai")
        self.assertEqual(q["destination"]["name"], "学海楼")
        self.assertEqual(q["time"], {"mode": "depart_now", "value": None})
        self.assertEqual(q["preferences"], [])
        self.assertEqual(q["options"]["include_modes"], ["walk", "campus_bus"])
        self.assertEqual(q["options"]["max_candidates"], 5)
        self.assertEqual(q["options"]["locale"], "zh-CN")
        self.assertNotIn("weather", q)
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["ambiguous"], [])
        self.assertFalse(needs_confirmation(r))
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")
        self.assertTrue(r["weather_target"]["is_today"])
        self.assertEqual(r["weather_target"]["at"], "2026-12-20T07:00:00+08:00")

    def test_aite_to_bohu_before_8(self):
        r = self.p("从爱特楼到博学主楼，八点前到")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(q["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        self.assertFalse(needs_confirmation(r))
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")
        self.assertEqual(r["weather_target"]["at"], "2026-12-20T08:00:00+08:00")
        self.assertTrue(r["weather_target"]["is_today"])
        self.assertTrue(r["weather_target"]["at_specified"])

    def test_jianhu_to_mafangshan_library(self):
        r = self.p("从鉴湖到马房山图书馆怎么走")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")       # 鉴湖 → 爱特楼（图别名）
        self.assertEqual(q["destination"]["node_id"], "mfs_library")
        self.assertEqual(q["destination"]["name"], "马房山图书馆")
        self.assertFalse(r["ambiguous"])                          # "马房山图书馆" 不是歧义 "图书馆"
        self.assertEqual(r["intent"], "route")

    def test_nanhu_library_to_xiyuan_library_now(self):
        r = self.p("从南湖图书馆到西院图书馆，现在出发")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "nh_library")
        self.assertEqual(q["destination"]["node_id"], "mfs_w_library")
        self.assertEqual(q["time"], {"mode": "depart_now", "value": None})
        self.assertTrue(r["weather_target"]["at_specified"])
        self.assertFalse(r["ambiguous"])

    def test_hongyi_to_glxy_before_8(self):
        r = self.p("从东院教四楼到管理学院，8点前到")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "mfs_hongyi")
        self.assertEqual(q["destination"]["node_id"], "nh_glxy")
        self.assertEqual(q["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        self.assertIn("东院教四楼", q["origin"]["name"])          # 图 short_name 可能带（弘毅楼）

    def test_rainy_day_with_places_is_still_route(self):
        r = self.p("下雨天从爱特楼到博学主楼怎么走")
        self.assertEqual(r["intent"], "route")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertNotIn("weather", q)                            # weather 由 chat 注入
        self.assertFalse(needs_confirmation(r))

    def test_today_weather(self):
        r = self.p("今天天气怎么样")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["query"], {})
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["ambiguous"], [])
        self.assertFalse(needs_confirmation(r))
        self.assertEqual(
            r["weather_target"],
            {"date": "2026-12-20", "at": "2026-12-20T07:00:00+08:00", "is_today": True, "at_specified": False},
        )

    def test_tomorrow_will_it_rain(self):
        r = self.p("明天会下雨吗")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["query"], {})
        wt = r["weather_target"]
        self.assertEqual(wt["date"], "2026-12-21")
        self.assertEqual(wt["at"], "2026-12-21T08:00:00+08:00")   # 未指定时刻 → 当天 08:00，不是"出发时刻"
        self.assertFalse(wt["is_today"])
        self.assertFalse(wt["at_specified"])
        self.assertFalse(needs_confirmation(r))

    def test_ambiguous_bohu_building(self):
        r = self.p("博学楼怎么走")
        self.assertEqual(r["intent"], "route")
        self.assertIn("origin", r["missing"])
        self.assertEqual(len(r["ambiguous"]), 1)
        amb = r["ambiguous"][0]
        self.assertEqual(amb["slot"], "destination")
        self.assertEqual(amb["matched"], "博学楼")
        self.assertEqual(
            [c["node_id"] for c in amb["candidates"]],
            ["nh_bohu_zhu", "nh_bohu_e", "nh_bohu_w", "nh_bohu_n"],
        )
        self.assertEqual([c["name"] for c in amb["candidates"]][0], "博学主楼")
        self.assertTrue(needs_confirmation(r))

    def test_ambiguous_library(self):
        r = self.p("从图书馆到爱特楼")
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["missing"], [])
        self.assertEqual(len(r["ambiguous"]), 1)
        amb = r["ambiguous"][0]
        self.assertEqual(amb["slot"], "origin")
        self.assertEqual(
            [c["node_id"] for c in amb["candidates"]],
            ["nh_library", "mfs_library", "mfs_w_library"],
        )
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_aite")
        self.assertTrue(needs_confirmation(r))

    def test_same_place(self):
        r = self.p("从爱特楼到爱特楼")
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_aite")
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_aite")
        self.assertTrue(r["same_place"])
        self.assertFalse(r["time_in_past_today"])
        self.assertTrue(needs_confirmation(r))

    def test_tomorrow_morning_8_to_xuehai_from_aite(self):
        r = self.p("明天早上8点前到学海楼，从爱特楼出发")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")        # 顺序颠倒也能按 从/到 分槽位
        self.assertEqual(q["destination"]["node_id"], "jh_xuehai")
        self.assertEqual(q["time"], {"mode": "arrive_by", "value": "2026-12-21T08:00:00+08:00"})
        self.assertFalse(needs_confirmation(r))
        wt = r["weather_target"]
        self.assertEqual(wt["date"], "2026-12-21")
        self.assertEqual(wt["at"], "2026-12-21T08:00:00+08:00")
        self.assertFalse(wt["is_today"])


class TestTime(unittest.TestCase):
    def p(self, text: str, now: datetime = NOW) -> dict:
        return parse(text, now=now)

    def test_depart_at(self):
        r = self.p("从鉴湖到学海楼 8点出发")
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T08:00:00+08:00"})

    def test_afternoon_before(self):
        r = self.p("从爱特楼到学海楼，下午3点前到")
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T15:00:00+08:00"})

    def test_half_hour(self):
        r = self.p("从爱特楼到学海楼，8点半出发")
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T08:30:00+08:00"})
        r2 = self.p("从爱特楼到学海楼，八点半")
        self.assertEqual(r2["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T08:30:00+08:00"})
        self.assertIn("没说明出发还是到达", "；".join(r2["notes"]))

    def test_colon_time_before(self):
        r = self.p("从鉴湖到博学东楼 8:30之前要到")
        self.assertEqual(r["query"]["destination"]["node_id"], "nh_bohu_e")
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:30:00+08:00"})
        r2 = self.p("从爱特楼到学海楼，8:00 之前到")
        self.assertEqual(r2["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})

    def test_minutes_and_hours_after(self):
        r = self.p("十分钟后从鉴湖主楼到博学主楼")
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T07:10:00+08:00"})
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_aite")
        r2 = self.p("从爱特楼到学海楼，半小时后出发")
        self.assertEqual(r2["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T07:30:00+08:00"})
        r3 = self.p("从爱特楼到学海楼，2小时后出发")
        self.assertEqual(r3["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T09:00:00+08:00"})

    def test_now(self):
        r = self.p("从爱特楼到学海楼，现在出发")
        self.assertEqual(r["query"]["time"], {"mode": "depart_now", "value": None})
        self.assertTrue(r["weather_target"]["at_specified"])
        self.assertEqual(r["weather_target"]["at"], "2026-12-20T07:00:00+08:00")

    def test_no_time_defaults_depart_now_and_notes(self):
        r = self.p("从爱特楼到学海楼")
        self.assertEqual(r["query"]["time"], {"mode": "depart_now", "value": None})
        self.assertIn("没提到时间", "；".join(r["notes"]))
        self.assertFalse(needs_confirmation(r))

    def test_no_day_and_time_passed_rolls_to_tomorrow(self):
        r = self.p("从鉴湖到学海楼，八点前到", now=EVENING)
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        self.assertFalse(r["time_in_past_today"])
        self.assertIn("按明天", "；".join(r["notes"]))
        self.assertFalse(needs_confirmation(r))
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")
        self.assertFalse(r["weather_target"]["is_today"])

    def test_explicit_today_passed_is_flagged_not_rolled(self):
        r = self.p("从爱特楼到学海楼，今天7点出发")
        self.assertTrue(r["time_in_past_today"])
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-20T07:00:00+08:00"})
        self.assertEqual(r["query"]["time"]["value"][:10], "2026-12-20")   # 没有悄悄改明天
        self.assertTrue(needs_confirmation(r))
        joined = "；".join(r["notes"])
        self.assertIn("今天 07:00 已经过了", joined)
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")

    def test_explicit_today_future_is_ok(self):
        r = self.p("从爱特楼到学海楼，今天8点前到")
        self.assertFalse(r["time_in_past_today"])
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"})
        self.assertFalse(needs_confirmation(r))

    def test_tomorrow_uses_local_date_not_utc(self):
        # 本地 2026-12-20 00:30（UTC 仍是 12-19 16:30）→ 明天应是本地 12-21
        local_midnight = datetime(2026, 12, 20, 0, 30, 0, tzinfo=TZ)
        r = self.p("明天早上8点前到学海楼，从爱特楼出发", now=local_midnight)
        self.assertEqual(r["query"]["time"]["value"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(r["weather_target"]["date"], "2026-12-21")

    def test_day_after_tomorrow(self):
        r = self.p("从东院教四楼到管理学院，后天早上8点前到", now=LATE_SAT)
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-21T08:00:00+08:00"})
        self.assertEqual(r["weather_target"]["date"], "2026-12-21")
        self.assertFalse(r["weather_target"]["is_today"])
        self.assertTrue(r["weather_target"]["at_specified"])
        # 2026-12-21 是周一（校园巴士运营日）
        self.assertEqual(datetime(2026, 12, 21).isoweekday(), 1)

    def test_tomorrow_evening_implicit_period(self):
        r = self.p("从爱特楼到学海楼，明晚8点出发")
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-21T20:00:00+08:00"})

    def test_evening_words(self):
        r = self.p("从爱特楼到学海楼，晚上8点出发")
        self.assertEqual(r["query"]["time"]["value"], "2026-12-20T20:00:00+08:00")
        r2 = self.p("从爱特楼到学海楼，中午12点前到")
        self.assertEqual(r2["query"]["time"]["value"], "2026-12-20T12:00:00+08:00")
        r3 = self.p("从爱特楼到学海楼，中午1点前到")
        self.assertEqual(r3["query"]["time"]["value"], "2026-12-20T13:00:00+08:00")

    def test_tomorrow_only_defaults_to_same_clock_and_notes(self):
        r = self.p("明天去学海楼，从爱特楼出发")
        self.assertEqual(r["query"]["time"], {"mode": "depart_at", "value": "2026-12-21T07:00:00+08:00"})
        self.assertIn("没给具体时刻", "；".join(r["notes"]))
        self.assertEqual(r["weather_target"]["at"], "2026-12-21T07:00:00+08:00")

    def test_today_only_is_depart_now(self):
        r = self.p("今天从爱特楼去学海楼")
        self.assertEqual(r["query"]["time"], {"mode": "depart_now", "value": None})
        self.assertFalse(r["time_in_past_today"])
        self.assertFalse(needs_confirmation(r))

    def test_today_morning_passed_flagged(self):
        r = self.p("今天早上从爱特楼去学海楼", now=datetime(2026, 12, 20, 10, 0, tzinfo=TZ))
        self.assertTrue(r["time_in_past_today"])
        self.assertTrue(needs_confirmation(r))


class TestWeatherIntent(unittest.TestCase):
    def p(self, text: str, now: datetime = NOW) -> dict:
        return parse(text, now=now)

    def test_now_cold(self):
        r = self.p("现在冷不冷")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["query"], {})
        self.assertEqual(r["missing"], [])
        self.assertFalse(needs_confirmation(r))
        wt = r["weather_target"]
        self.assertEqual(wt["date"], "2026-12-20")
        self.assertEqual(wt["at"], "2026-12-20T07:00:00+08:00")
        self.assertTrue(wt["at_specified"])
        self.assertTrue(wt["is_today"])

    def test_need_umbrella(self):
        r = self.p("需要带伞吗")
        self.assertEqual(r["intent"], "weather")
        self.assertFalse(needs_confirmation(r))
        self.assertEqual(r["weather_target"]["date"], "2026-12-20")
        self.assertFalse(r["weather_target"]["at_specified"])

    def test_air_quality(self):
        r = self.p("空气质量怎么样")
        self.assertEqual(r["intent"], "weather")
        self.assertFalse(needs_confirmation(r))

    def test_wind_and_uv_keywords(self):
        for text in ("今天风大吗", "紫外线强不强", "明天下雪吗", "现在热不热", "今天适合出门吗"):
            with self.subTest(text=text):
                r = self.p(text)
                self.assertEqual(r["intent"], "weather")
                self.assertEqual(r["missing"], [])
                self.assertFalse(needs_confirmation(r))

    def test_tomorrow_morning_8_point_target(self):
        r = self.p("明天早上8点会下雨吗")
        self.assertEqual(r["intent"], "weather")
        wt = r["weather_target"]
        self.assertEqual(wt["date"], "2026-12-21")
        self.assertEqual(wt["at"], "2026-12-21T08:00:00+08:00")
        self.assertTrue(wt["at_specified"])
        self.assertFalse(wt["is_today"])

    def test_tomorrow_afternoon_period_target(self):
        r = self.p("明天下午会下雨吗")
        self.assertEqual(r["intent"], "weather")
        wt = r["weather_target"]
        self.assertEqual(wt["date"], "2026-12-21")
        self.assertEqual(wt["at"], "2026-12-21T14:00:00+08:00")
        self.assertFalse(wt["at_specified"])

    def test_day_after_tomorrow_weather(self):
        r = self.p("后天天气怎么样")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["weather_target"]["date"], "2026-12-22")

    def test_library_weather_without_route_marker_is_weather(self):
        r = self.p("图书馆天气怎么样")
        self.assertEqual(r["intent"], "weather")
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["ambiguous"], [])

    def test_route_with_weather_words_still_route(self):
        r = self.p("从爱特楼到学海楼，明天会下雨吗")
        self.assertEqual(r["intent"], "route")
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_aite")
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_xuehai")
        self.assertEqual(r["query"]["time"]["mode"], "depart_at")

    def test_fit_to_go_library_is_route_clarify(self):
        r = self.p("今天适合去图书馆吗")
        self.assertEqual(r["intent"], "route")
        self.assertIn("origin", r["missing"])
        self.assertEqual(r["ambiguous"][0]["matched"], "图书馆")
        self.assertFalse(r["time_in_past_today"])
        self.assertTrue(needs_confirmation(r))

    def test_weather_ignore_single_place_without_role(self):
        r = self.p("在爱特楼附近下雨吗")
        self.assertEqual(r["intent"], "weather")
        self.assertFalse(needs_confirmation(r))


class TestPreferencesAndModes(unittest.TestCase):
    def p(self, text: str) -> dict:
        return parse(text, now=NOW)

    def test_preferences(self):
        cases = [
            ("从爱特楼到学海楼，最快", ["fastest"]),
            ("从爱特楼到学海楼，少走路", ["least_walk"]),
            ("从爱特楼到学海楼，直达", ["least_transfer"]),
            ("从爱特楼到学海楼，不想走", ["least_walk"]),
            ("从爱特楼到学海楼，少换乘", ["least_transfer"]),
            ("从爱特楼到学海楼", []),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.p(text)["query"]["preferences"], expected)

    def test_only_one_preference_kept(self):
        r = self.p("从爱特楼到学海楼，最快，少走路")
        self.assertEqual(r["query"]["preferences"], ["fastest"])
        self.assertIn("多个偏好", "；".join(r["notes"]))

    def test_walk_only_modes(self):
        for text in ("从爱特楼到学海楼，只走路", "从爱特楼到学海楼，步行过去", "从爱特楼到学海楼，不坐车",
                     "从爱特楼到学海楼，不坐叮叮车", "从爱特楼到学海楼，纯步行", "从爱特楼到学海楼，不想坐叮叮车"):
            with self.subTest(text=text):
                self.assertEqual(self.p(text)["query"]["options"]["include_modes"], ["walk"])

    def test_bus_only_modes(self):
        for text in ("从爱特楼到学海楼，只坐车", "从爱特楼到学海楼，坐叮叮车", "从爱特楼到学海楼，坐校车",
                     "从爱特楼到学海楼，只坐校园巴士"):
            with self.subTest(text=text):
                self.assertEqual(self.p(text)["query"]["options"]["include_modes"], ["campus_bus"])

    def test_negated_bus_is_walk_not_bus(self):
        r = self.p("从爱特楼到学海楼，不坐叮叮车")
        self.assertEqual(r["query"]["options"]["include_modes"], ["walk"])
        self.assertNotIn("只乘叮叮车", "；".join(r["notes"]))


class TestSlotsAndContractShape(unittest.TestCase):
    def p(self, text: str, now: datetime = NOW) -> dict:
        return parse(text, now=now)

    def test_single_destination_missing_origin(self):
        r = self.p("去学海楼")
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_xuehai")
        self.assertEqual(r["missing"], ["origin"])
        self.assertTrue(needs_confirmation(r))
        self.assertNotIn("origin", r["query"])

    def test_how_to_get_there_single_place_is_destination(self):
        r = self.p("学海楼怎么走")
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_xuehai")
        self.assertEqual(r["missing"], ["origin"])

    def test_origin_only_missing_destination(self):
        r = self.p("我在爱特楼")
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_aite")
        self.assertEqual(r["missing"], ["destination"])
        self.assertTrue(needs_confirmation(r))

    def test_from_origin_depart_destination_role(self):
        r = self.p("从学海楼出发去爱特楼")
        self.assertEqual(r["query"]["origin"]["node_id"], "jh_xuehai")
        self.assertEqual(r["query"]["destination"]["node_id"], "jh_aite")

    def test_i_am_at_origin_then_want_to_go(self):
        r = self.p("我在鉴湖，想去新一教学楼，最快")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(q["preferences"], ["fastest"])
        self.assertFalse(needs_confirmation(r))

    def test_unknown_places_clarify(self):
        r = self.p("从食堂到宿舍")
        self.assertEqual(r["intent"], "clarify")
        self.assertEqual(r["missing"], ["origin", "destination"])
        self.assertTrue(needs_confirmation(r))
        self.assertEqual(r["query"].get("origin"), None)
        self.assertEqual(r["query"].get("destination"), None)

    def test_greeting_clarify(self):
        r = self.p("你好")
        self.assertEqual(r["intent"], "clarify")
        self.assertEqual(r["missing"], ["origin", "destination"])
        self.assertTrue(needs_confirmation(r))

    def test_ambiguous_teaching_building_group(self):
        r = self.p("从教学楼到爱特楼")
        self.assertEqual(r["intent"], "route")
        self.assertEqual(len(r["ambiguous"]), 1)
        self.assertEqual(len(r["ambiguous"][0]["candidates"]), 6)
        self.assertTrue(needs_confirmation(r))

    def test_query_is_contract_shape_without_weather(self):
        r = self.p("从爱特楼到博学主楼，八点前到")
        q = r["query"]
        self.assertEqual(set(q.keys()), {"origin", "destination", "time", "preferences", "options"})
        self.assertEqual(set(q["options"].keys()), {"max_candidates", "include_modes", "locale"})
        self.assertNotIn("allow_unverified", q["options"])
        self.assertEqual(set(q["time"].keys()), {"mode", "value"})
        self.assertEqual(set(q["origin"].keys()), {"node_id", "name"})
        json.dumps(q, ensure_ascii=False)   # 可序列化

    def test_top_level_keys(self):
        r = self.p("从爱特楼到学海楼")
        for key in ("intent", "query", "weather_target", "missing", "ambiguous", "notes",
                    "confidence", "raw_text", "time_in_past_today", "same_place"):
            self.assertIn(key, r)
        self.assertEqual(r["raw_text"], "从爱特楼到学海楼")
        self.assertGreaterEqual(r["confidence"], 0.6)

    def test_old_style_aliases_still_work(self):
        r = self.p("从鉴湖主楼到博学主楼，八点前到")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_aite")        # 鉴湖主楼 = 爱特楼
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(q["time"]["mode"], "arrive_by")
        self.assertFalse(needs_confirmation(r))

    def test_fullwidth_and_spaces_normalized(self):
        r = self.p("从爱特楼到学海楼，８：３０之前到")
        self.assertEqual(r["query"]["time"], {"mode": "arrive_by", "value": "2026-12-20T08:30:00+08:00"})
        self.assertIn("爱特楼", normalize("  从爱特楼　到学海楼 "))

    def test_confidence_lower_for_ambiguous(self):
        good = self.p("从爱特楼到学海楼，八点前到")["confidence"]
        bad = self.p("博学楼怎么走")["confidence"]
        self.assertGreater(good, bad)


if __name__ == "__main__":
    unittest.main()
