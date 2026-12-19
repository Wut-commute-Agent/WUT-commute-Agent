"""weather_client 离线测试：WMO 映射 / 快照选源 / 日报 / 缓存 / 失败降级（不联网）。

    python -m unittest discover -s agent/tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # 仓库根目录

from agent import weather_client as wc  # noqa: E402
from agent.tests import fixtures as fx  # noqa: E402

SNAPSHOT_KEYS = {
    "valid_at", "condition", "label", "temperature_c", "feels_like_c",
    "precipitation_probability", "precipitation_mm", "wind_speed_kmh",
    "wind_direction_deg", "humidity", "uv_index", "aqi", "source",
    "fetched_at", "is_forecast",
}


class TestWmoMapping(unittest.TestCase):
    CASES = [
        (0, "clear", "晴"), (1, "clear", "晴间多云"), (2, "cloudy", "多云"), (3, "overcast", "阴"),
        (45, "fog", "雾"), (48, "fog", "雾"),
        (51, "drizzle", "毛毛雨"), (53, "drizzle", "毛毛雨"), (55, "drizzle", "毛毛雨"),
        (56, "drizzle", "冻雨"), (57, "drizzle", "冻雨"),
        (61, "rain", "小雨"), (63, "rain", "中雨"), (65, "heavy_rain", "大雨"),
        (66, "rain", "冻雨"), (67, "rain", "冻雨"),
        (71, "snow", "小雪"), (73, "snow", "中雪"), (75, "snow", "大雪"), (77, "snow", "雪粒"),
        (80, "rain", "阵雨"), (81, "heavy_rain", "中阵雨"), (82, "heavy_rain", "强阵雨"),
        (85, "snow", "阵雪"), (86, "snow", "阵雪"),
        (95, "thunderstorm", "雷阵雨"), (96, "thunderstorm", "雷暴冰雹"), (99, "thunderstorm", "雷暴冰雹"),
    ]

    def test_wmo_code_condition_and_label(self):
        for code, condition, label in self.CASES:
            with self.subTest(code=code):
                self.assertEqual(wc.condition_for_code(code), condition)
                self.assertEqual(wc.label_for_code(code), label)
                self.assertEqual(wc.wmo_info(code), (condition, label))

    def test_unknown_code_falls_back_without_crashing(self):
        self.assertEqual(wc.condition_for_code(999), "cloudy")
        self.assertEqual(wc.label_for_code(999), "未知天气")
        self.assertEqual(wc.condition_for_code(None), "cloudy")
        self.assertEqual(wc.label_for_code("abc"), "未知天气")

    def test_condition_enum_is_subset_of_contract(self):
        for code in wc.WMO_CONDITION:
            self.assertIn(wc.condition_for_code(code), wc.CONDITIONS)
        for code in (0, 2, 3, 48, 57, 65, 67, 77, 82, 86, 99):
            self.assertIn(wc.label_for_code(code) is not None, (True,))


class TestHelpers(unittest.TestCase):
    def test_wind_direction_and_level(self):
        self.assertEqual(wc.wind_direction_label(0), "北风")
        self.assertEqual(wc.wind_direction_label(45), "东北风")
        self.assertEqual(wc.wind_direction_label(180), "南风")
        self.assertEqual(wc.wind_direction_label(359), "北风")
        self.assertIsNone(wc.wind_direction_label(None))
        self.assertEqual(wc.wind_level_kmh(0), 0)
        self.assertEqual(wc.wind_level_kmh(18.0), 3)
        self.assertEqual(wc.wind_level_kmh(10.0), 2)
        self.assertEqual(wc.wind_level_kmh(35.0), 5)
        self.assertIsNone(wc.wind_level_kmh(None))

    def test_aqi_label(self):
        self.assertEqual(wc.aqi_label(50), "优")
        self.assertEqual(wc.aqi_label(62), "良")
        self.assertEqual(wc.aqi_label(119), "轻度污染")
        self.assertEqual(wc.aqi_label(160), "中度污染")
        self.assertEqual(wc.aqi_label(250), "重度污染")
        self.assertEqual(wc.aqi_label(400), "严重污染")
        self.assertIsNone(wc.aqi_label(None))

    def test_constants_and_url_fields(self):
        self.assertEqual(wc.TIMEOUT_SECONDS, 8.0)
        self.assertEqual(wc.CACHE_TTL_SECONDS, 600)
        self.assertEqual((wc.LATITUDE, wc.LONGITUDE), (30.514, 114.336))
        url = fx.make_client().forecast_url()
        for must in (
            "latitude=30.514", "longitude=114.336", "forecast_days=4",
            "timezone=Asia%2FShanghai", "weather_code",
            "temperature_2m", "apparent_temperature", "precipitation_probability",
            "wind_speed_10m", "uv_index", "weather_code", "wind_speed_10m_max",
            "sunrise", "sunset",
        ):
            self.assertIn(must, url)
        self.assertNotIn("weathercode=", url)  # 旧字段名是坑，必须是 weather_code
        aq_url = fx.make_client().air_quality_url()
        self.assertIn("air-quality", aq_url)
        self.assertIn("us_aqi", aq_url)
        self.assertIn("pm2_5", aq_url)


class TestSnapshot(unittest.TestCase):
    def test_hourly_snapshot_has_full_contract_fields(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(set(snap.keys()), SNAPSHOT_KEYS)
        self.assertEqual(
            snap,
            {
                "valid_at": "2026-12-20T08:00:00+08:00",
                "condition": "rain",
                "label": "小雨",
                "temperature_c": 8.4,
                "feels_like_c": 5.6,
                "precipitation_probability": 80,
                "precipitation_mm": 0.2,
                "wind_speed_kmh": 18.0,
                "wind_direction_deg": 45.0,
                "humidity": 88,
                "uv_index": 1.2,
                "aqi": 62,
                "source": "open-meteo",
                "fetched_at": "2026-12-20T07:00:00+08:00",
                "is_forecast": True,
            },
        )

    def test_current_is_used_for_today_within_30min(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-20", "2026-12-20T07:00:00+08:00")
        self.assertFalse(snap["is_forecast"])
        self.assertEqual(snap["temperature_c"], 8.6)   # current 值（不是 hourly 的 8.4）
        self.assertEqual(snap["feels_like_c"], 5.8)
        self.assertEqual(snap["valid_at"], "2026-12-20T07:00:00+08:00")
        self.assertEqual(snap["condition"], "rain")
        self.assertEqual(snap["label"], "小雨")
        # 实况里没有降水概率/UV → 从同小时预报借
        self.assertEqual(snap["precipitation_probability"], 80)
        self.assertEqual(snap["uv_index"], 1.2)
        self.assertEqual(snap["aqi"], 62)
        self.assertEqual(snap["precipitation_mm"], 0.2)

    def test_current_applies_up_to_now_plus_30min(self):
        c = fx.make_client()
        at_boundary = c.snapshot_for("2026-12-20", "2026-12-20T07:29:59+08:00")
        self.assertFalse(at_boundary["is_forecast"])
        self.assertEqual(at_boundary["temperature_c"], 8.6)
        self.assertEqual(at_boundary["valid_at"], "2026-12-20T07:29:59+08:00")

    def test_hourly_is_used_after_now_plus_30min(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-20", "2026-12-20T07:31:00+08:00")
        self.assertTrue(snap["is_forecast"])
        self.assertEqual(snap["temperature_c"], 8.4)   # hourly 07:00
        self.assertEqual(snap["valid_at"], "2026-12-20T07:31:00+08:00")
        self.assertEqual(snap["uv_index"], 1.2)

    def test_hourly_rounds_down_to_the_hour(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-20", "2026-12-20T10:45:00+08:00")
        self.assertTrue(snap["is_forecast"])
        self.assertEqual(snap["condition"], "rain")
        self.assertEqual(snap["label"], "中雨")       # 10:00 的 code=63
        self.assertEqual(snap["valid_at"], "2026-12-20T10:45:00+08:00")

    def test_tomorrow_clear_snapshot(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        self.assertTrue(snap["is_forecast"])
        self.assertEqual(snap["valid_at"], "2026-12-21T08:00:00+08:00")
        self.assertEqual(snap["condition"], "clear")
        self.assertEqual(snap["label"], "晴")
        self.assertEqual(snap["temperature_c"], 3.0)
        self.assertEqual(snap["feels_like_c"], 4.0)
        self.assertEqual(snap["precipitation_probability"], 0)
        self.assertEqual(snap["precipitation_mm"], 0.0)
        self.assertEqual(snap["wind_speed_kmh"], 10.0)
        self.assertEqual(snap["wind_direction_deg"], 180.0)
        self.assertEqual(snap["humidity"], 60)
        self.assertEqual(snap["uv_index"], 1.5)
        self.assertEqual(snap["aqi"], 80)

    def test_day_after_tomorrow_snow_snapshot(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-22", "2026-12-22T08:00:00+08:00")
        self.assertEqual(snap["condition"], "snow")
        self.assertEqual(snap["label"], "小雪")
        self.assertEqual(snap["temperature_c"], 1.0)
        self.assertEqual(snap["feels_like_c"], -4.0)
        self.assertEqual(snap["precipitation_probability"], 90)
        self.assertEqual(snap["aqi"], 160)
        self.assertTrue(snap["is_forecast"])

    def test_snapshot_out_of_range_raises(self):
        c = fx.make_client()
        with self.assertRaises(wc.WeatherError) as ctx:
            c.snapshot_for("2026-12-25", "2026-12-25T08:00:00+08:00")
        self.assertIn("2026-12-25", str(ctx.exception))

    def test_snapshot_default_at_is_now_for_today(self):
        c = fx.make_client()
        snap = c.snapshot_for("2026-12-20")
        self.assertFalse(snap["is_forecast"])
        self.assertEqual(snap["valid_at"], "2026-12-20T07:00:00+08:00")


class TestDayReport(unittest.TestCase):
    def test_today_report_fields(self):
        c = fx.make_client()
        r = c.get_day_report("2026-12-20")
        self.assertEqual(r["date"], "2026-12-20")
        self.assertEqual(r["day_label"], "今天")
        self.assertEqual(r["weekday"], 7)
        self.assertEqual(r["weekday_label"], "周日")
        self.assertEqual(r["condition"], "rain")
        self.assertEqual(r["label"], "小雨")
        self.assertEqual(r["temperature_min_c"], 7.0)
        self.assertEqual(r["temperature_max_c"], 10.0)
        self.assertEqual(r["feels_like_min_c"], 4.0)
        self.assertEqual(r["feels_like_max_c"], 8.0)
        self.assertEqual(r["precipitation_probability"], 80)
        self.assertEqual(r["precipitation_mm"], 6.0)
        self.assertEqual(r["wind_speed_kmh"], 18.0)
        self.assertEqual(r["wind_direction_label"], "东北风")
        self.assertEqual(r["wind_level"], 3)
        self.assertEqual(r["humidity"], 88)
        self.assertEqual(r["uv_index"], 2.0)
        self.assertEqual(r["aqi"], 62)
        self.assertEqual(r["aqi_label"], "良")
        self.assertEqual(r["sunrise"], "07:14")
        self.assertEqual(r["sunset"], "17:24")
        self.assertEqual(r["source"], "open-meteo")
        self.assertEqual(r["fetched_at"], "2026-12-20T07:00:00+08:00")
        self.assertFalse(r["is_forecast"])
        # 今天有当前实况
        self.assertEqual(r["current"]["time"], "07:00")
        self.assertEqual(r["current"]["temperature_c"], 8.6)
        self.assertEqual(r["current"]["feels_like_c"], 5.8)
        # 早/中/晚
        self.assertEqual([p["name"] for p in r["periods"]], ["早上", "下午", "晚上"])
        self.assertEqual([p["label"] for p in r["periods"]], ["小雨", "中雨", "阵雨"])
        self.assertEqual(r["periods"][0]["precipitation_probability"], 80)
        self.assertEqual(r["periods"][0]["temperature_min_c"], 8.4)
        self.assertEqual(r["periods"][1]["precipitation_probability"], 70)
        # hourly 明细（24 条）
        self.assertEqual(len(r["hourly"]), 24)
        self.assertEqual(r["hourly"][8]["time"], "08:00")
        self.assertEqual(r["hourly"][8]["label"], "小雨")

    def test_tomorrow_report_fields(self):
        c = fx.make_client()
        r = c.get_day_report("2026-12-21")
        self.assertEqual(r["day_label"], "明天")
        self.assertEqual(r["weekday"], 1)
        self.assertEqual(r["weekday_label"], "周一")
        self.assertEqual(r["condition"], "clear")
        self.assertEqual(r["label"], "晴")
        self.assertEqual(r["temperature_min_c"], 0.0)
        self.assertEqual(r["temperature_max_c"], 12.0)
        self.assertEqual(r["precipitation_probability"], 0)
        self.assertEqual(r["aqi"], 80)
        self.assertEqual(r["aqi_label"], "良")
        self.assertEqual(r["wind_direction_label"], "南风")
        self.assertEqual(r["wind_level"], 2)
        self.assertIsNone(r["current"])            # 明天没有"当前实况"
        self.assertTrue(r["is_forecast"])
        self.assertEqual(len(r["periods"]), 3)

    def test_day_after_tomorrow_report(self):
        c = fx.make_client()
        r = c.get_day_report("2026-12-22")
        self.assertEqual(r["day_label"], "后天")
        self.assertEqual(r["condition"], "snow")
        self.assertEqual(r["label"], "小雪")
        self.assertEqual(r["temperature_min_c"], -1.0)
        self.assertEqual(r["temperature_max_c"], 1.0)
        self.assertEqual(r["aqi"], 160)
        self.assertEqual(r["aqi_label"], "中度污染")
        self.assertTrue(r["is_forecast"])

    def test_report_out_of_range_raises(self):
        c = fx.make_client()
        with self.assertRaises(wc.WeatherError):
            c.get_day_report("2026-12-25")

    def test_report_bad_date_raises_weather_error(self):
        c = fx.make_client()
        with self.assertRaises(wc.WeatherError):
            c.get_day_report("not-a-date")


class TestFailureAndCache(unittest.TestCase):
    def test_aqi_failure_degrades_to_none(self):
        c = fx.make_client(aqi_error=OSError("aqi down"))
        snap = c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertIsNone(snap["aqi"])
        self.assertEqual(snap["condition"], "rain")
        self.assertEqual(snap["temperature_c"], 8.4)  # 主流程不受影响
        r = c.get_day_report("2026-12-20")
        self.assertIsNone(r["aqi"])
        self.assertIsNone(r["aqi_label"])
        self.assertEqual(r["label"], "小雨")
        # 一次 forecast + 一次 air-quality，AQI 失败不重试、不抛错
        self.assertEqual(len(c.fake_fetcher.calls), 2)

    def test_air_quality_disabled(self):
        c = fx.make_client(enable_air_quality=False)
        snap = c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertIsNone(snap["aqi"])
        self.assertEqual(len(c.fake_fetcher.calls), 1)

    def test_forecast_timeout_raises_weather_error(self):
        c = fx.make_client(forecast_error=TimeoutError("timed out"))
        with self.assertRaises(wc.WeatherError) as ctx:
            c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertIn("天气请求失败", str(ctx.exception))
        self.assertIn("timed out", str(ctx.exception))
        with self.assertRaises(wc.WeatherError):
            c.get_day_report("2026-12-20")

    def test_os_error_and_http_error_raise_weather_error(self):
        for exc in (OSError("dns fail"), RuntimeError("boom")):
            with self.subTest(exc=type(exc).__name__):
                c = fx.make_client(forecast_error=exc)
                with self.assertRaises(wc.WeatherError):
                    c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")

    def test_non_dict_payload_raises_weather_error(self):
        c = fx.make_client(forecast=[])
        with self.assertRaises(wc.WeatherError) as ctx:
            c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertIn("格式异常", str(ctx.exception))

    def test_error_payload_raises_weather_error(self):
        c = fx.make_client(forecast={"error": True, "reason": "bad request"})
        with self.assertRaises(wc.WeatherError) as ctx:
            c.get_day_report("2026-12-20")
        self.assertIn("bad request", str(ctx.exception))

    def test_missing_hourly_raises_weather_error(self):
        c = fx.make_client(forecast={"current": {"time": "2026-12-20T07:00", "temperature_2m": 1.0}})
        with self.assertRaises(wc.WeatherError) as ctx:
            c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertIn("hourly", str(ctx.exception))

    def test_cache_ttl_10_minutes(self):
        clock = [1000.0]
        c = fx.make_client(clock=clock)
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        c.snapshot_for("2026-12-21", "2026-12-21T08:00:00+08:00")
        c.get_day_report("2026-12-22")
        # forecast + air-quality 各一次
        self.assertEqual([("air-quality" in u) for u, _ in c.fake_fetcher.calls], [False, True])
        clock[0] += 599.0
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(len(c.fake_fetcher.calls), 2)
        clock[0] += 2.0   # 601s > 600s → 过期重取
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(len(c.fake_fetcher.calls), 4)
        self.assertEqual([("air-quality" in u) for u, _ in c.fake_fetcher.calls], [False, True, False, True])

    def test_timeout_is_passed_to_fetcher(self):
        c = fx.make_client()
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(len(c.fake_fetcher.calls), 2)
        for _, timeout in c.fake_fetcher.calls:
            self.assertEqual(timeout, 8.0)
        self.assertIn("api.open-meteo.com/v1/forecast", c.fake_fetcher.calls[0][0])
        self.assertIn("air-quality-api.open-meteo.com", c.fake_fetcher.calls[1][0])

    def test_clear_cache_forces_refetch(self):
        c = fx.make_client()
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(len(c.fake_fetcher.calls), 2)
        c.clear_cache()
        c.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")
        self.assertEqual(len(c.fake_fetcher.calls), 4)

    def test_module_level_helpers_accept_injected_client(self):
        c = fx.make_client()
        snap = wc.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00", client=c)
        self.assertEqual(snap["condition"], "rain")
        r = wc.get_day_report("2026-12-20", client=c)
        self.assertEqual(r["label"], "小雨")


if __name__ == "__main__":
    unittest.main()
