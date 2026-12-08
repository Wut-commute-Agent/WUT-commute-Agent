"""自然语言解析（text_parser）的回归测试（只用标准库，不需要 pytest）。

    python -m unittest discover -s agent/tests -v
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # 仓库根目录

from agent.text_parser import needs_confirmation, parse  # noqa: E402

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 8, 20, 26, tzinfo=TZ)  # 晚上，用来验证"明天"的回滚逻辑


class TestNLU(unittest.TestCase):
    def p(self, text: str) -> dict:
        return parse(text, now=NOW)

    def test_full_sentence_arrive_by(self):
        r = self.p("从鉴湖主楼到南湖博学主楼，八点前到")
        q = r["query"]
        self.assertEqual(q["origin"]["node_id"], "jh_main")
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")
        self.assertEqual(q["time"]["mode"], "arrive_by")
        # 20:26 说"八点前到"，指明天
        self.assertEqual(q["time"]["value"], "2026-12-09T08:00:00+08:00")
        self.assertFalse(needs_confirmation(r))

    def test_colon_time(self):
        r = self.p("从鉴湖到博学东楼 8:30之前要到")
        q = r["query"]
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_e")
        self.assertEqual(q["time"]["value"], "2026-12-09T08:30:00+08:00")

    def test_relative_minutes(self):
        r = self.p("十分钟后从鉴湖主楼到博学主楼")
        q = r["query"]
        self.assertEqual(q["time"]["mode"], "depart_at")
        self.assertEqual(q["time"]["value"], "2026-12-08T20:36:00+08:00")

    def test_missing_origin(self):
        r = self.p("去博学楼")
        self.assertIn("origin", r["missing"])
        self.assertTrue(needs_confirmation(r))

    def test_ambiguous_place(self):
        r = self.p("去博学楼")
        self.assertTrue(r["ambiguous"])
        cands = r["ambiguous"][0]["candidates"]
        self.assertGreaterEqual(len(cands), 2)

    def test_preference_fastest(self):
        r = self.p("我现在在鉴湖，想去新一教学楼，最快")
        q = r["query"]
        self.assertEqual(q["preferences"], ["fastest"])
        self.assertEqual(q["destination"]["node_id"], "nh_bohu_zhu")

    def test_long_alias_wins(self):
        # "鉴湖主楼" 不能被 "鉴湖" 抢先匹配
        r = self.p("鉴湖主楼到博学主楼")
        self.assertEqual(r["query"]["origin"]["name"], "鉴湖主楼")

    def test_unknown_place(self):
        r = self.p("从图书馆到食堂")
        self.assertEqual(len(r["missing"]), 2)


if __name__ == "__main__":
    unittest.main()
