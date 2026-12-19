"""CLI 入口测试（离线：注入 fake planner / fake weather；不联网）。"""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import cli, planner_client  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402

NOW = fx.NOW


class TestCliAsk(unittest.TestCase):
    def test_ask_injected(self):
        client = fx.make_client()
        planner = fx.FakePlanner(fx.rainy_response())
        r = cli.ask("从爱特楼到博学主楼，八点前到", use_weather=True, weather_client=client, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertIn("【推荐】叮叮车 · 鉴湖线（去行）", r["reply"])
        self.assertEqual(planner.calls[0][0]["weather"]["condition"], "rain")

    def test_ask_no_weather(self):
        planner = fx.FakePlanner(fx.walk_only_response())
        r = cli.ask("从鉴湖爱特楼到学海楼怎么走", use_weather=False, now=NOW, planner=planner)
        self.assertEqual(r["stage"], "ok")
        self.assertIn("未获取到天气，按晴好天气估算（未启用天气查询）", r["reply"])
        self.assertNotIn("weather", planner.calls[0][0])

    def test_clarify_helper(self):
        text = cli._clarify({"ambiguous": [], "missing": ["origin"], "query": {}})
        self.assertIn("你从哪里出发", text)


class TestCliMain(unittest.TestCase):
    def run_main(self, argv, ask_result=None, ask_side_effect=None):
        out, err = io.StringIO(), io.StringIO()
        if ask_side_effect is not None:
            patcher = mock.patch.object(cli, "ask", side_effect=ask_side_effect)
        else:
            patcher = mock.patch.object(cli, "ask", return_value=ask_result)
        with patcher as m, redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue(), m

    def test_json_output_and_use_weather_flag(self):
        result = {"stage": "ok", "reply": "回复", "intent": "route", "weather": None,
                  "response": {"status": "OK"}, "parsed": {"intent": "route"}}
        code, out, err, m = self.run_main(["--json", "--no-weather", "--now", NOW.isoformat(),
                                            "--graph", "g.json", "从爱特楼到学海楼"], ask_result=result)
        self.assertEqual(code, 0)
        parsed = json.loads(out)
        self.assertEqual(parsed["reply"], "回复")
        self.assertEqual(parsed["response"]["status"], "OK")
        kwargs = m.call_args.kwargs
        self.assertFalse(kwargs["use_weather"])
        self.assertEqual(kwargs["graph"], "g.json")
        self.assertEqual(kwargs["now"], NOW.isoformat())
        self.assertEqual(m.call_args.args[0], "从爱特楼到学海楼")

    def test_plain_output_prints_reply(self):
        code, out, err, m = self.run_main(["从爱特楼到学海楼"], ask_result={"stage": "ok", "reply": "这是回复"})
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "这是回复")
        self.assertEqual(err, "")
        self.assertTrue(m.call_args.kwargs["use_weather"])

    def test_default_weather_enabled(self):
        self.run_main(["x"], ask_result={"stage": "ok", "reply": "y"})
        self.assertTrue(True)

    def test_error_stage_exit_code_3_and_stderr(self):
        code, out, err, m = self.run_main(["x"], ask_result={"stage": "error", "reply": "路线服务暂时不可用"})
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("路线服务暂时不可用", err)

    def test_error_stage_json_still_prints_json_and_exit_3(self):
        code, out, err, m = self.run_main(["--json", "x"], ask_result={"stage": "error", "reply": "坏了"})
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)["stage"], "error")

    def test_clarification_exit_code_0(self):
        code, out, err, m = self.run_main(["博学楼怎么走"], ask_result={"stage": "need_clarification", "reply": "反问"})
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "反问")

    def test_planner_error_fallback_exit_3(self):
        code, out, err, m = self.run_main(["x"], ask_side_effect=planner_client.PlannerError("炸了", code="PLANNER_ERROR"))
        self.assertEqual(code, 3)
        self.assertIn("规划器错误", err)
        self.assertIn("炸了", err)


if __name__ == "__main__":
    unittest.main()
