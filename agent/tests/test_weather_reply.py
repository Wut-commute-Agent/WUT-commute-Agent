"""天气回复与天气建议（weather_reply）离线测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import weather_reply as wr  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402

FORBIDDEN = ("保证", "绝对", "一定能", "肯定能", "准时到达", "必定", "百分百")


class TestWeatherReport(unittest.TestCase):
    def setUp(self):
        self.client = fx.make_client()
        self.today = self.client.get_day_report("2026-12-20")
        self.tomorrow = self.client.get_day_report("2026-12-21")
        self.day_after = self.client.get_day_report("2026-12-22")

    def test_today_report_text(self):
        text = wr.render_report(self.today)
        for must in (
            "武汉 · 今天（12月20日）小雨",
            "7～10℃",
            "体感 4～8℃",
            "降水概率 80%",
            "东北风 3 级",
            "湿度 88%",
            "紫外线指数 2",
            "空气质量良（AQI 62）",
            "当前实况（07:00）：小雨，8.6℃",
            "分时：早上 小雨 8.4℃（降水概率 80%）",
            "下午 中雨 10℃（降水概率 70%）",
            "晚上 阵雨 9℃（降水概率 40%）",
            "日出 07:14，日落 17:24",
            "建议：",
            "带伞",
            "体感偏冷",
            "数据来源：Open-Meteo 天气预报与空气质量接口（open-meteo）",
            "获取时间 2026-12-20 07:00",
            "以上为实况与当日预报数据",
        ):
            self.assertIn(must, text)
        self.assertNotIn("当前实况（07:15）", text)
        for word in FORBIDDEN:
            self.assertNotIn(word, text)

    def test_tomorrow_report_text(self):
        text = wr.render_report(self.tomorrow)
        for must in (
            "武汉 · 明天（12月21日）晴",
            "0～12℃",
            "体感 -3～10℃",
            "降水概率 0%",
            "南风 2 级",
            "空气质量良（AQI 80）",
            "分时：早上 晴",
            "天气寒冷，注意保暖",
            "降水概率很低（0%），一般不用特意带伞",
            "以上为预报数据",
        ):
            self.assertIn(must, text)
        self.assertNotIn("当前实况", text)
        self.assertNotIn("所问时刻", text)
        for word in FORBIDDEN:
            self.assertNotIn(word, text)

    def test_day_after_tomorrow_report_text(self):
        text = wr.render_report(self.day_after)
        self.assertIn("武汉 · 后天（12月22日）小雪", text)
        self.assertIn("-1～1℃", text)
        self.assertIn("空气质量中度污染（AQI 160）", text)
        self.assertIn("注意防滑和保暖", text)
        for word in FORBIDDEN:
            self.assertNotIn(word, text)

    def test_report_without_aqi_omits_aqi(self):
        client = fx.make_client(enable_air_quality=False)
        report = client.get_day_report("2026-12-20")
        self.assertIsNone(report["aqi"])
        text = wr.render_report(report)
        self.assertNotIn("AQI", text)
        self.assertNotIn("空气质量", text)
        self.assertIn("湿度 88%", text)

    def test_snapshot_point_line_for_explicit_future_time(self):
        snap = self.client.snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        text = wr.render_report(self.tomorrow, snapshot=snap, at_specified=True)
        self.assertIn("所问时刻（12月21日 08:00）：晴，3℃，体感 4℃，降水概率 0%", text)
        self.assertNotIn("当前实况", text)

    def test_snapshot_point_line_for_now_uses_current(self):
        snap = self.client.snapshot_for("2026-12-20", "2026-12-20T07:00:00+08:00")
        text = wr.render_report(self.today, snapshot=snap, at_specified=True)
        self.assertIn("当前实况（07:00）：小雨，8.6℃", text)
        self.assertNotIn("所问时刻", text)

    def test_report_without_specification_does_not_show_point_line_for_tomorrow(self):
        snap = self.client.snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        text = wr.render_report(self.tomorrow, snapshot=snap, at_specified=False)
        self.assertNotIn("所问时刻", text)
        self.assertNotIn("当前实况", text)

    def test_empty_report_is_graceful(self):
        text = wr.render_report({})
        self.assertIn("未获取到天气数据", text)


class TestWeatherAdvice(unittest.TestCase):
    def test_rain_advice(self):
        advice = wr.weather_advice({"condition": "rain", "label": "小雨", "temperature_c": 8.4, "feels_like_c": 5.6,
                                    "precipitation_probability": 80, "wind_speed_kmh": 18.0})
        self.assertLessEqual(len(advice), 3)
        self.assertGreaterEqual(len(advice), 1)
        self.assertIn("带伞", advice[0])
        self.assertTrue(any("体感偏冷" in a or "保暖" in a for a in advice))

    def test_heavy_rain_and_thunderstorm_advice(self):
        for cond in ("heavy_rain", "thunderstorm"):
            advice = wr.weather_advice({"condition": cond, "feels_like_c": 20, "precipitation_probability": 95})
            self.assertIn("带伞", advice[0])
            self.assertIn("叮叮车", advice[0])

    def test_snow_advice(self):
        advice = wr.weather_advice({"condition": "snow", "feels_like_c": -4, "precipitation_probability": 90})
        joined = "；".join(advice)
        self.assertIn("防滑", joined)
        self.assertIn("保暖", joined)
        self.assertLessEqual(len(advice), 3)

    def test_fog_advice(self):
        advice = wr.weather_advice({"condition": "fog", "feels_like_c": 10})
        self.assertIn("能见度", "；".join(advice))

    def test_hot_advice(self):
        advice = wr.weather_advice({"condition": "clear", "temperature_c": 35, "feels_like_c": 36,
                                    "precipitation_probability": 0, "uv_index": 7})
        joined = "；".join(advice)
        self.assertIn("防晒补水", joined)
        self.assertIn("少走路", joined)
        self.assertIn("紫外线", joined)
        self.assertLessEqual(len(advice), 3)

    def test_cold_advice(self):
        advice = wr.weather_advice({"condition": "clear", "temperature_c": -3, "feels_like_c": -8,
                                    "precipitation_probability": 0})
        self.assertIn("保暖", "；".join(advice))

    def test_uv_advice(self):
        advice = wr.weather_advice({"condition": "clear", "temperature_c": 22, "feels_like_c": 24,
                                    "uv_index": 8, "precipitation_probability": 0})
        self.assertIn("紫外线", "；".join(advice))

    def test_aqi_advice(self):
        heavy = "；".join(wr.weather_advice({"condition": "overcast", "temperature_c": 15, "feels_like_c": 15, "aqi": 180}))
        self.assertIn("减少户外活动", heavy)
        mild = "；".join(wr.weather_advice({"condition": "overcast", "temperature_c": 15, "feels_like_c": 15, "aqi": 120}))
        self.assertIn("敏感人群", mild)

    def test_wind_advice(self):
        advice = wr.weather_advice({"condition": "cloudy", "temperature_c": 15, "feels_like_c": 15, "wind_speed_kmh": 35})
        self.assertIn("防风", "；".join(advice))

    def test_dry_clear_umbrella_hint(self):
        advice = wr.weather_advice({"condition": "clear", "temperature_c": 20, "feels_like_c": 20,
                                    "precipitation_probability": 10})
        self.assertIn("不用特意带伞", "；".join(advice))

    def test_cloudy_with_high_precip_advice(self):
        advice = wr.weather_advice({"condition": "cloudy", "temperature_c": 20, "feels_like_c": 20,
                                    "precipitation_probability": 70})
        self.assertIn("带伞", "；".join(advice))

    def test_advice_from_report_fallback(self):
        client = fx.make_client()
        report = client.get_day_report("2026-12-20")
        joined = "；".join(wr.weather_advice({}, report=report))
        self.assertIn("带伞", joined)
        self.assertIn("保暖", joined)

    def test_advice_max_three_and_nonempty(self):
        advice = wr.weather_advice({"condition": "rain", "feels_like_c": -5, "uv_index": 8, "aqi": 200,
                                    "wind_speed_kmh": 40, "precipitation_probability": 100})
        self.assertLessEqual(len(advice), 3)
        self.assertEqual(len(advice), len(set(advice)))
        plain = wr.weather_advice({"condition": "clear", "temperature_c": 22, "feels_like_c": 22,
                                   "precipitation_probability": 50, "uv_index": 2, "aqi": 40, "wind_speed_kmh": 5})
        self.assertGreaterEqual(len(plain), 1)
        self.assertLessEqual(len(plain), 3)


if __name__ == "__main__":
    unittest.main()
