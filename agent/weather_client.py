"""Open-Meteo 天气客户端（天气感知出行的数据来源）。

- 数据：武汉理工大学（30.514, 114.336），时区 Asia/Shanghai。
- 主接口：`https://api.open-meteo.com/v1/forecast`（current + hourly + daily，4 天）。
- 空气质量：`https://air-quality-api.open-meteo.com/v1/air-quality`（可选；失败不影响主流程，aqi=null）。
- 超时 8s；内存缓存 10 分钟；只用标准库 urllib，不引入新依赖。
- 测试注入 `fetcher(url, timeout) -> dict` + `now_fn`，全程离线；不联网也能跑。

对外：
    client = WeatherClient()
    client.snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00") -> 契约 weather 对象
    client.get_day_report("2026-12-20") -> 当天天气摘要（min/max、降水、风、UV、AQI、早中晚）
    WeatherError：网络 / 非 200 / 格式错 / 日期超出预报范围 时抛出。

模块级便捷函数（共享默认客户端）：
    snapshot_for(date, at_iso, client=None)
    get_day_report(date, client=None)
"""

from __future__ import annotations

import json
import math
import threading
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

TZ = timezone(timedelta(hours=8))

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
LATITUDE = 30.514
LONGITUDE = 114.336
TIMEZONE = "Asia/Shanghai"

CACHE_TTL_SECONDS = 600
TIMEOUT_SECONDS = 8.0

# Open-Meteo 的请求参数（字段名：current/hourly 都是 weather_code；旧版是 weathercode）
CURRENT_FIELDS = (
    "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,"
    "weather_code,wind_speed_10m,wind_direction_10m"
)
HOURLY_FIELDS = (
    "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation_probability,"
    "precipitation,weather_code,wind_speed_10m,wind_direction_10m,uv_index"
)
DAILY_FIELDS = (
    "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
    "wind_speed_10m_max,uv_index_max,sunrise,sunset"
)
FORECAST_DAYS = 4


class WeatherError(RuntimeError):
    """天气数据不可用（超时 / DNS / 非 200 / 格式错 / 日期超范围）。"""


# ---------------------------------------------------------------------------
# WMO weather code -> condition / 中文 label（规范 §5.1 的映射，照抄）
# ---------------------------------------------------------------------------

WMO_CONDITION: dict[int, str] = {
    0: "clear",
    1: "clear",
    2: "cloudy",
    3: "overcast",
    45: "fog",
    48: "fog",
    51: "drizzle",
    53: "drizzle",
    55: "drizzle",
    56: "drizzle",
    57: "drizzle",
    61: "rain",
    63: "rain",
    65: "heavy_rain",
    66: "rain",
    67: "rain",
    71: "snow",
    73: "snow",
    75: "snow",
    77: "snow",
    80: "rain",
    81: "heavy_rain",
    82: "heavy_rain",
    85: "snow",
    86: "snow",
    95: "thunderstorm",
    96: "thunderstorm",
    99: "thunderstorm",
}

WMO_LABEL: dict[int, str] = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾",
    51: "毛毛雨",
    53: "毛毛雨",
    55: "毛毛雨",
    56: "冻雨",
    57: "冻雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "阵雪",
    86: "阵雪",
    95: "雷阵雨",
    96: "雷暴冰雹",
    99: "雷暴冰雹",
}

# 天气"严重程度"排序，仅用于给时段挑选主导天气（不是概率）
_CONDITION_RANK = {
    "clear": 0,
    "cloudy": 1,
    "overcast": 2,
    "fog": 3,
    "drizzle": 4,
    "rain": 5,
    "snow": 6,
    "heavy_rain": 7,
    "thunderstorm": 8,
}

CONDITIONS = ("clear", "cloudy", "overcast", "fog", "drizzle", "rain", "heavy_rain", "thunderstorm", "snow")

_WIND_16 = (
    "北", "北东北", "东北", "东东北", "东", "东东南", "东南", "南东南",
    "南", "南西南", "西南", "西西南", "西", "西西北", "西北", "北西北",
)
_WIND_8 = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")


def _code_int(code: Any) -> int | None:
    try:
        if code is None or isinstance(code, bool):
            return None
        return int(round(float(code)))
    except (TypeError, ValueError):
        return None


def condition_for_code(code: Any) -> str:
    """WMO code → 契约 condition（未知 code 回落 cloudy，不丢数据也不 500）。"""
    c = _code_int(code)
    if c is None:
        return "cloudy"
    return WMO_CONDITION.get(c, "cloudy")


def label_for_code(code: Any) -> str:
    """WMO code → 中文 label；未知 code 返回 '未知天气'（仍带 condition=cloudy）。"""
    c = _code_int(code)
    if c is None:
        return "未知天气"
    return WMO_LABEL.get(c, "未知天气")


def wmo_info(code: Any) -> tuple[str, str]:
    return condition_for_code(code), label_for_code(code)


# ---------------------------------------------------------------------------
# 小工具：数字清洗 / 风向 / 风力等级 / AQI 分级
# ---------------------------------------------------------------------------


def _num(value: Any, digits: int | None = None, *, lo: float | None = None, hi: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    if digits is not None:
        out = round(out, digits)
    return out


def _int(value: Any, *, lo: int | None = None, hi: int | None = None) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def wind_direction_label(deg: float | int | None) -> str | None:
    """风向角度 → 八方位中文（东北风/西南风…）；None → None。"""
    d = _num(deg)
    if d is None:
        return None
    idx = int(((d % 360) + 22.5) // 45) % 8
    return _WIND_8[idx] + "风"


def wind_level_kmh(speed_kmh: float | int | None) -> int | None:
    """蒲福风级（按 km/h 近似）：<1 0级, 1-5 1级, 6-11 2级, 12-19 3级, 20-28 4级 ..."""
    s = _num(speed_kmh)
    if s is None:
        return None
    thresholds = [1, 6, 12, 20, 29, 39, 50, 62, 75, 89, 103, 118]
    for level, upper in enumerate(thresholds):
        if s < upper:
            return level
    return 12


def aqi_label(aqi: float | int | None) -> str | None:
    """AQI 等级（中国标准分档；美国 AQI 数值仅作近似展示）。"""
    a = _num(aqi)
    if a is None:
        return None
    if a <= 50:
        return "优"
    if a <= 100:
        return "良"
    if a <= 150:
        return "轻度污染"
    if a <= 200:
        return "中度污染"
    if a <= 300:
        return "重度污染"
    return "严重污染"


def _parse_iso(value: str | datetime | None, *, default_tz: timezone = TZ) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return dt.astimezone(TZ)


def _iso(dt: datetime) -> str:
    return dt.astimezone(TZ).replace(microsecond=0).isoformat(timespec="seconds")


def _coerce_date(value: str | _date | datetime | None, now: datetime) -> _date:
    if value is None:
        return now.date()
    if isinstance(value, datetime):
        return value.astimezone(TZ).date() if value.tzinfo else value.date()
    if isinstance(value, _date):
        return value
    text = str(value).strip()
    try:
        return _date.fromisoformat(text[:10])
    except ValueError as exc:
        raise WeatherError(f"日期格式不正确：{value!r}（应为 YYYY-MM-DD）") from exc


def _default_fetcher(url: str, timeout: float = TIMEOUT_SECONDS) -> dict:
    """默认 fetcher：标准库 urllib，带 User-Agent，超时 8s。"""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "WUT-commute-agent/0.3 (weather fetch; Open-Meteo)",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        raise WeatherError(f"天气接口请求失败：{type(exc).__name__}: {exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WeatherError(f"天气接口返回的不是合法 JSON：{raw[:120]!r}") from exc
    if not isinstance(payload, dict):
        raise WeatherError("天气接口返回格式异常（不是 JSON 对象）")
    if payload.get("error"):
        raise WeatherError(f"天气接口返回错误：{payload.get('reason') or payload.get('error')}")
    return payload


# ---------------------------------------------------------------------------
# 数据规范化
# ---------------------------------------------------------------------------


def _build_hourly(payload: dict) -> tuple[list[dict], dict[str, dict]]:
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        raise WeatherError("天气数据缺少 hourly 字段")
    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise WeatherError("天气数据缺少逐小时时间轴（hourly.time）")

    def col(name: str) -> list:
        v = hourly.get(name)
        return v if isinstance(v, list) else []

    cols = {
        "temperature_2m": col("temperature_2m"),
        "apparent_temperature": col("apparent_temperature"),
        "relative_humidity_2m": col("relative_humidity_2m"),
        "precipitation_probability": col("precipitation_probability"),
        "precipitation": col("precipitation"),
        "weather_code": col("weather_code"),
        "wind_speed_10m": col("wind_speed_10m"),
        "wind_direction_10m": col("wind_direction_10m"),
        "uv_index": col("uv_index"),
    }

    def at(name: str, i: int) -> Any:
        arr = cols[name]
        return arr[i] if i < len(arr) else None

    out: list[dict] = []
    by_time: dict[str, dict] = {}
    for i, raw_time in enumerate(times):
        code = at("weather_code", i)
        condition, label = wmo_info(code)
        entry = {
            "time": str(raw_time),
            "temperature_c": _num(at("temperature_2m", i), 1),
            "feels_like_c": _num(at("apparent_temperature", i), 1),
            "humidity": _int(at("relative_humidity_2m", i), lo=0, hi=100),
            "precipitation_probability": _int(at("precipitation_probability", i), lo=0, hi=100),
            "precipitation_mm": _num(at("precipitation", i), 2, lo=0),
            "weather_code": _code_int(code),
            "condition": condition,
            "label": label,
            "wind_speed_kmh": _num(at("wind_speed_10m", i), 1, lo=0),
            "wind_direction_deg": _num(at("wind_direction_10m", i)) % 360 if _num(at("wind_direction_10m", i)) is not None else None,
            "uv_index": _num(at("uv_index", i), 1, lo=0),
        }
        out.append(entry)
        by_time[entry["time"]] = entry
    return out, by_time


def _build_current(payload: dict) -> dict | None:
    current = payload.get("current")
    if not isinstance(current, dict):
        return None
    code = current.get("weather_code", current.get("weathercode"))
    condition, label = wmo_info(code)
    return {
        "time": str(current.get("time") or ""),
        "temperature_c": _num(current.get("temperature_2m"), 1),
        "feels_like_c": _num(current.get("apparent_temperature"), 1),
        "humidity": _int(current.get("relative_humidity_2m"), lo=0, hi=100),
        "precipitation_mm": _num(current.get("precipitation"), 2, lo=0),
        "weather_code": _code_int(code),
        "condition": condition,
        "label": label,
        "wind_speed_kmh": _num(current.get("wind_speed_10m"), 1, lo=0),
        "wind_direction_deg": _num(current.get("wind_direction_10m")),
        "uv_index": None,
        "precipitation_probability": None,
    }


def _derive_daily_from_hourly(hourly: list[dict]) -> list[dict]:
    by_date: dict[str, list[dict]] = {}
    for h in hourly:
        by_date.setdefault(h["time"][:10], []).append(h)
    out: list[dict] = []
    for day, hs in sorted(by_date.items()):
        temps = [h["temperature_c"] for h in hs if h["temperature_c"] is not None]
        feels = [h["feels_like_c"] for h in hs if h["feels_like_c"] is not None]
        probs = [h["precipitation_probability"] for h in hs if h["precipitation_probability"] is not None]
        winds = [h["wind_speed_kmh"] for h in hs if h["wind_speed_kmh"] is not None]
        uvs = [h["uv_index"] for h in hs if h["uv_index"] is not None]
        # 代表天气：当天最"重"的 code（并列时取先出现的）
        rep = max(hs, key=lambda h: _CONDITION_RANK.get(h["condition"], 0))
        out.append(
            {
                "date": day,
                "weather_code": rep["weather_code"],
                "condition": rep["condition"],
                "label": rep["label"],
                "temperature_max_c": max(temps) if temps else None,
                "temperature_min_c": min(temps) if temps else None,
                "precipitation_probability_max": max(probs) if probs else None,
                "wind_speed_max_kmh": max(winds) if winds else None,
                "uv_index_max": max(uvs) if uvs else None,
                "sunrise": None,
                "sunset": None,
                "feels_like_min_c": min(feels) if feels else None,
                "feels_like_max_c": max(feels) if feels else None,
            }
        )
    return out


def _build_daily(payload: dict, hourly: list[dict]) -> list[dict]:
    daily = payload.get("daily")
    derived = {d["date"]: d for d in _derive_daily_from_hourly(hourly)}
    if not isinstance(daily, dict) or not isinstance(daily.get("time"), list):
        return list(derived.values())

    def col(name: str) -> list:
        v = daily.get(name)
        return v if isinstance(v, list) else []

    times = daily["time"]
    codes = col("weather_code") or col("weathercode")
    tmax = col("temperature_2m_max")
    tmin = col("temperature_2m_min")
    pmax = col("precipitation_probability_max")
    wmax = col("wind_speed_10m_max")
    uvmax = col("uv_index_max")
    sunrise = col("sunrise")
    sunset = col("sunset")

    def at(arr: list, i: int) -> Any:
        return arr[i] if i < len(arr) else None

    out: list[dict] = []
    for i, raw_day in enumerate(times):
        day = str(raw_day)[:10]
        base = derived.get(day, {})
        code = at(codes, i)
        if code is None:
            condition = base.get("condition", "cloudy")
            label = base.get("label", "未知天气")
            code = base.get("weather_code")
        else:
            condition, label = wmo_info(code)
        out.append(
            {
                "date": day,
                "weather_code": _code_int(code),
                "condition": condition,
                "label": label,
                "temperature_max_c": _num(at(tmax, i), 1),
                "temperature_min_c": _num(at(tmin, i), 1),
                "precipitation_probability_max": _int(at(pmax, i), lo=0, hi=100),
                "wind_speed_max_kmh": _num(at(wmax, i), 1, lo=0),
                "uv_index_max": _num(at(uvmax, i), 1, lo=0),
                "sunrise": str(at(sunrise, i)) if at(sunrise, i) else None,
                "sunset": str(at(sunset, i)) if at(sunset, i) else None,
                "feels_like_min_c": base.get("feels_like_min_c"),
                "feels_like_max_c": base.get("feels_like_max_c"),
            }
        )
    # daily 里缺的日期用 hourly 派生补齐
    have = {d["date"] for d in out}
    for day, extra in derived.items():
        if day not in have:
            out.append(extra)
    out.sort(key=lambda d: d["date"])
    return out


def _normalise_forecast(payload: dict, fetched_at: str) -> dict:
    if not isinstance(payload, dict):
        raise WeatherError("天气接口返回格式异常（不是 JSON 对象）")
    hourly, hourly_by_time = _build_hourly(payload)
    current = _build_current(payload)
    daily = _build_daily(payload, hourly)
    daily_by_date = {d["date"]: d for d in daily}
    if current is not None and not current.get("time"):
        current["time"] = ""
    return {
        "fetched_at": fetched_at,
        "timezone": str(payload.get("timezone") or TIMEZONE),
        "hourly": hourly,
        "hourly_by_time": hourly_by_time,
        "current": current,
        "daily": daily,
        "daily_by_date": daily_by_date,
    }


def _normalise_aqi(payload: dict, fetched_at: str) -> dict | None:
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    out: dict = {"fetched_at": fetched_at, "hourly_by_time": {}, "current": None}
    hourly = payload.get("hourly")
    if isinstance(hourly, dict) and isinstance(hourly.get("time"), list):
        times = hourly["time"]
        aqis = hourly.get("us_aqi") if isinstance(hourly.get("us_aqi"), list) else []
        pm25s = hourly.get("pm2_5") if isinstance(hourly.get("pm2_5"), list) else []
        for i, raw_time in enumerate(times):
            aqi = _int(aqis[i], lo=0) if i < len(aqis) else None
            pm = _num(pm25s[i], 1, lo=0) if i < len(pm25s) else None
            if aqi is None and pm is None:
                continue
            out["hourly_by_time"][str(raw_time)] = {"us_aqi": aqi, "pm2_5": pm}
    current = payload.get("current")
    if isinstance(current, dict):
        out["current"] = {
            "time": str(current.get("time") or ""),
            "us_aqi": _int(current.get("us_aqi"), lo=0),
            "pm2_5": _num(current.get("pm2_5"), 1, lo=0),
        }
    if not out["hourly_by_time"] and not out["current"]:
        return None
    return out


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------


class WeatherClient:
    """Open-Meteo 客户端：取数、缓存、按时刻取快照、按天出报告。"""

    def __init__(
        self,
        *,
        fetcher: Callable[[str, float], dict] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
        cache_ttl: float = CACHE_TTL_SECONDS,
        timeout: float = TIMEOUT_SECONDS,
        latitude: float = LATITUDE,
        longitude: float = LONGITUDE,
        enable_air_quality: bool = True,
    ) -> None:
        self._fetcher = fetcher or _default_fetcher
        self._now_fn = now_fn or (lambda: datetime.now(TZ))
        self._monotonic = monotonic_fn or _time.monotonic
        self.cache_ttl = float(cache_ttl)
        self.timeout = float(timeout)
        self.latitude = float(latitude)
        self.longitude = float(longitude)
        self.enable_air_quality = bool(enable_air_quality)
        self._lock = threading.RLock()
        self._forecast_cache: dict | None = None  # {"at": monotonic, "data": ...}
        self._aqi_cache: dict | None = None       # {"at": monotonic, "data": ...|None}
        self.last_fetch_error: str | None = None

    # -- 时间 ---------------------------------------------------------------

    def _now(self) -> datetime:
        now = self._now_fn()
        if now.tzinfo is None:
            now = now.replace(tzinfo=TZ)
        return now.astimezone(TZ)

    def now(self) -> datetime:
        """当前时间（+08:00；可注入 now_fn，测试可复现）。"""
        return self._now()

    def clear_cache(self) -> None:
        with self._lock:
            self._forecast_cache = None
            self._aqi_cache = None
            self.last_fetch_error = None

    # -- URL / 取数 ---------------------------------------------------------

    def forecast_url(self) -> str:
        params = {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "current": CURRENT_FIELDS,
            "hourly": HOURLY_FIELDS,
            "daily": DAILY_FIELDS,
            "forecast_days": FORECAST_DAYS,
            "timezone": TIMEZONE,
        }
        return FORECAST_URL + "?" + urllib.parse.urlencode(params)

    def air_quality_url(self) -> str:
        params = {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "current": "pm2_5,us_aqi",
            "hourly": "us_aqi,pm2_5",
            "forecast_days": FORECAST_DAYS,
            "timezone": TIMEZONE,
        }
        return AIR_QUALITY_URL + "?" + urllib.parse.urlencode(params)

    def _fetch(self, url: str, *, what: str) -> dict:
        try:
            payload = self._fetcher(url, self.timeout)
        except WeatherError:
            raise
        except Exception as exc:  # noqa: BLE001 - 天气失败一律转成 WeatherError，不阻断路线
            raise WeatherError(f"{what}请求失败：{type(exc).__name__}: {exc}") from exc
        if not isinstance(payload, dict):
            raise WeatherError(f"{what}接口返回格式异常（不是 JSON 对象）")
        if payload.get("error"):
            raise WeatherError(f"{what}接口返回错误：{payload.get('reason') or payload.get('error')}")
        return payload

    def _get_forecast(self) -> dict:
        now_mono = self._monotonic()
        with self._lock:
            cached = self._forecast_cache
            if cached is not None and now_mono - cached["at"] < self.cache_ttl:
                return cached["data"]
        fetched_at = _iso(self._now())
        payload = self._fetch(self.forecast_url(), what="天气")
        data = _normalise_forecast(payload, fetched_at)
        with self._lock:
            self._forecast_cache = {"at": now_mono, "data": data}
            self.last_fetch_error = None
        return data

    def _get_aqi(self) -> dict | None:
        """空气质量是可选增强：任何失败都只返回 None，不影响主流程。"""
        if not self.enable_air_quality:
            return None
        now_mono = self._monotonic()
        with self._lock:
            cached = self._aqi_cache
            if cached is not None and now_mono - cached["at"] < self.cache_ttl:
                return cached["data"]
        try:
            fetched_at = _iso(self._now())
            payload = self._fetcher(self.air_quality_url(), self.timeout)
            data = _normalise_aqi(payload, fetched_at) if isinstance(payload, dict) else None
        except Exception:  # noqa: BLE001 - AQI 失败不能影响主流程
            data = None
        with self._lock:
            self._aqi_cache = {"at": now_mono, "data": data}
        return data

    # -- 内部匹配 -----------------------------------------------------------

    @staticmethod
    def _nearest_hour_entry(hourly: list[dict], at: datetime) -> dict | None:
        """同日期内离 at 最近的小时条目（at 所在小时优先）。"""
        day = at.strftime("%Y-%m-%d")
        same_day = [h for h in hourly if h["time"][:10] == day]
        if not same_day:
            return None
        key = at.strftime("%Y-%m-%dT%H:00")
        for h in same_day:
            if h["time"] == key:
                return h
        try:
            target_hour = at.hour
            return min(same_day, key=lambda h: abs(int(h["time"][11:13]) - target_hour))
        except (ValueError, IndexError):
            return same_day[0]

    @staticmethod
    def _aqi_for(aqi: dict | None, *, hour_key: str | None, day: str | None, now_day: str,
                 prefer_current: bool = False) -> int | None:
        if not aqi:
            return None
        current = aqi.get("current") or {}
        by_time = aqi.get("hourly_by_time") or {}
        if prefer_current and current.get("us_aqi") is not None:
            return _int(current.get("us_aqi"), lo=0)
        if hour_key and hour_key in by_time and by_time[hour_key].get("us_aqi") is not None:
            return _int(by_time[hour_key]["us_aqi"], lo=0)
        if day and by_time:
            vals = [v["us_aqi"] for k, v in by_time.items() if k[:10] == day and v.get("us_aqi") is not None]
            if vals:
                # 取该日最大值，偏保守；报告里 AQI 是"当天空气质量"
                return _int(max(vals), lo=0)
        if day == now_day and current.get("us_aqi") is not None:
            return _int(current.get("us_aqi"), lo=0)
        return None

    # -- 快照 ---------------------------------------------------------------

    def snapshot_for(self, date: str | _date | datetime | None = None, at_iso: str | datetime | None = None) -> dict:
        """返回契约 v0.2 的 `weather` 对象（字段完整，可直接塞进 request.weather）。

        选源规则（规范 §5.1）：
        - date 是今天 且 at 不晚于 现在+30 分钟 → 用 `current` 实况（is_forecast=False）；
        - 否则 → 用当天对应整点小时预报（hourly.time == YYYY-MM-DDTHH:00，is_forecast=True）。
        valid_at 取用户问的那个时刻（at_iso），不是接口 current.time。
        """
        now = self._now()
        target_date = _coerce_date(date, now)
        if isinstance(at_iso, datetime):
            at = at_iso
            if at.tzinfo is None:
                at = at.replace(tzinfo=TZ)
            at = at.astimezone(TZ)
        elif at_iso:
            parsed = _parse_iso(at_iso)
            if parsed is None:
                raise WeatherError(f"天气时刻格式不正确：{at_iso!r}（应为 ISO 8601）")
            at = parsed
        else:
            if target_date == now.date():
                at = now
            else:
                at = datetime.combine(target_date, now.timetz().replace(tzinfo=None), tzinfo=TZ)
        at = at.replace(microsecond=0)

        forecast = self._get_forecast()
        aqi = self._get_aqi()
        hourly = forecast["hourly"]
        current = forecast.get("current")
        use_current = target_date == now.date() and at <= now + timedelta(minutes=30)

        if use_current and current:
            base = current
            is_forecast = False
            # 实况里没有降水概率 / UV → 从同小时预报借
            hour_entry = self._nearest_hour_entry(hourly, at) or self._nearest_hour_entry(hourly, now)
            code = base.get("weather_code")
            if code is None and hour_entry:
                code = hour_entry.get("weather_code")
            condition, label = wmo_info(code)
            temp = base.get("temperature_c")
            feels = base.get("feels_like_c")
            precip_prob = hour_entry.get("precipitation_probability") if hour_entry else None
            uv = hour_entry.get("uv_index") if hour_entry else None
            precip_mm = base.get("precipitation_mm")
            wind = base.get("wind_speed_kmh")
            wind_dir = base.get("wind_direction_deg")
            humidity = base.get("humidity")
            aqi_val = self._aqi_for(
                aqi,
                hour_key=hour_entry["time"] if hour_entry else None,
                day=target_date.isoformat(),
                now_day=now.date().isoformat(),
                prefer_current=True,
            )
        else:
            key = at.strftime("%Y-%m-%dT%H:00")
            entry = forecast["hourly_by_time"].get(key)
            if entry is None:
                entry = self._nearest_hour_entry(hourly, at)
            if entry is None:
                days = ", ".join(sorted(forecast["daily_by_date"])) or "无"
                raise WeatherError(
                    f"{target_date.isoformat()} 的逐小时天气预报不可用（可用日期：{days}；预报 4 天）"
                )
            base = entry
            is_forecast = True
            condition, label = base["condition"], base["label"]
            temp = base.get("temperature_c")
            feels = base.get("feels_like_c")
            precip_prob = base.get("precipitation_probability")
            precip_mm = base.get("precipitation_mm")
            wind = base.get("wind_speed_kmh")
            wind_dir = base.get("wind_direction_deg")
            humidity = base.get("humidity")
            uv = base.get("uv_index")
            aqi_val = self._aqi_for(
                aqi,
                hour_key=base["time"],
                day=target_date.isoformat(),
                now_day=now.date().isoformat(),
                prefer_current=False,
            )

        if temp is None:
            raise WeatherError("天气数据缺少温度字段，无法生成快照")

        snapshot = {
            "valid_at": _iso(at),
            "condition": condition if condition in CONDITIONS else "cloudy",
            "label": label,
            "temperature_c": _num(temp, 1),
            "feels_like_c": _num(feels, 1),
            "precipitation_probability": _int(precip_prob, lo=0, hi=100),
            "precipitation_mm": _num(precip_mm, 2, lo=0),
            "wind_speed_kmh": _num(wind, 1, lo=0),
            "wind_direction_deg": (_num(wind_dir) % 360) if _num(wind_dir) is not None else None,
            "humidity": _int(humidity, lo=0, hi=100),
            "uv_index": _num(uv, 1, lo=0),
            "aqi": _int(aqi_val, lo=0),
            "source": "open-meteo",
            "fetched_at": forecast["fetched_at"],
            "is_forecast": bool(is_forecast),
        }
        return snapshot

    # -- 当天报告 -----------------------------------------------------------

    def get_day_report(self, date: str | _date | datetime | None = None) -> dict:
        """当天天气摘要：condition/label、min/max、体感、降水、风、湿度、UV、AQI、早/中/晚。"""
        now = self._now()
        target_date = _coerce_date(date, now)
        day = target_date.isoformat()
        forecast = self._get_forecast()
        hours = [h for h in forecast["hourly"] if h["time"][:10] == day]
        daily = forecast["daily_by_date"].get(day)
        if daily is None and not hours:
            days = ", ".join(sorted(forecast["daily_by_date"])) or "无"
            raise WeatherError(f"{day} 的天气预报不可用（可用日期：{days}；预报 4 天）")

        aqi_data = self._get_aqi()

        if daily is None:
            derived = _derive_daily_from_hourly(hours)[0] if hours else {}
            daily = derived

        cond = daily.get("condition") or "cloudy"
        label = daily.get("label") or label_for_code(daily.get("weather_code"))
        temps = [h["temperature_c"] for h in hours if h["temperature_c"] is not None]
        tmin = daily.get("temperature_min_c")
        tmax = daily.get("temperature_max_c")
        if tmin is None and temps:
            tmin = min(temps)
        if tmax is None and temps:
            tmax = max(temps)

        feels = [h["feels_like_c"] for h in hours if h["feels_like_c"] is not None]
        feels_min = daily.get("feels_like_min_c")
        feels_max = daily.get("feels_like_max_c")
        if feels_min is None and feels:
            feels_min = min(feels)
        if feels_max is None and feels:
            feels_max = max(feels)

        probs = [h["precipitation_probability"] for h in hours if h["precipitation_probability"] is not None]
        precip_prob = daily.get("precipitation_probability_max")
        if precip_prob is None and probs:
            precip_prob = max(probs)

        precs = [h["precipitation_mm"] for h in hours if h["precipitation_mm"] is not None]
        precip_sum = round(sum(precs), 2) if precs else None

        winds = [h["wind_speed_kmh"] for h in hours if h["wind_speed_kmh"] is not None]
        wind_max = daily.get("wind_speed_max_kmh")
        if wind_max is None and winds:
            wind_max = max(winds)

        # 风向取正午附近的小时值（比单点更稳）
        noonish = None
        for h in hours:
            if h["time"][11:13] in ("12", "13", "11", "14"):
                noonish = h
                if h["time"][11:13] == "12":
                    break
        wind_dir = noonish.get("wind_direction_deg") if noonish else None
        if wind_dir is None:
            dirs = [h["wind_direction_deg"] for h in hours if h["wind_direction_deg"] is not None]
            wind_dir = dirs[0] if dirs else None

        hums = [h["humidity"] for h in hours if h["humidity"] is not None]
        humidity = _int(sum(hums) / len(hums)) if hums else None

        uvs = [h["uv_index"] for h in hours if h["uv_index"] is not None]
        uv_max = daily.get("uv_index_max")
        if uv_max is None and uvs:
            uv_max = max(uvs)

        aqi_val = self._aqi_for(
            aqi_data,
            hour_key=None,
            day=day,
            now_day=now.date().isoformat(),
            prefer_current=(target_date == now.date()),
        )

        # 早 / 中 / 晚（06–11、12–17、18–21）
        periods = _build_periods(hours)

        # 当天当前实况（仅今天）
        current_view = None
        current = forecast.get("current")
        if target_date == now.date() and current:
            hour_entry = self._nearest_hour_entry(hours, now)
            current_view = {
                "time": (current.get("time") or "")[11:16] or now.strftime("%H:%M"),
                "label": current.get("label"),
                "condition": current.get("condition"),
                "temperature_c": current.get("temperature_c"),
                "feels_like_c": current.get("feels_like_c"),
                "humidity": current.get("humidity"),
                "wind_speed_kmh": current.get("wind_speed_kmh"),
                "wind_direction_deg": current.get("wind_direction_deg"),
                "precipitation_probability": hour_entry.get("precipitation_probability") if hour_entry else None,
                "precipitation_mm": current.get("precipitation_mm"),
                "uv_index": hour_entry.get("uv_index") if hour_entry else None,
            }

        diff = (target_date - now.date()).days
        weekday_iso = target_date.isoweekday()
        weekday_label = "周" + "一二三四五六日"[weekday_iso - 1]
        day_label = {0: "今天", 1: "明天", 2: "后天"}.get(diff, weekday_label)

        return {
            "date": day,
            "day_label": day_label,
            "weekday": weekday_iso,
            "weekday_label": weekday_label,
            "condition": cond,
            "label": label,
            "temperature_min_c": _num(tmin, 1),
            "temperature_max_c": _num(tmax, 1),
            "feels_like_c": _num(feels_min, 1),
            "feels_like_min_c": _num(feels_min, 1),
            "feels_like_max_c": _num(feels_max, 1),
            "precipitation_probability": _int(precip_prob, lo=0, hi=100),
            "precipitation_mm": precip_sum,
            "wind_speed_kmh": _num(wind_max, 1, lo=0),
            "wind_direction_deg": (_num(wind_dir) % 360) if _num(wind_dir) is not None else None,
            "wind_direction_label": wind_direction_label(wind_dir),
            "wind_level": wind_level_kmh(wind_max if wind_max is not None else (max(winds) if winds else None)),
            "humidity": humidity,
            "uv_index": _num(uv_max, 1, lo=0),
            "aqi": _int(aqi_val, lo=0),
            "aqi_label": aqi_label(aqi_val),
            "sunrise": _hhmm_from_daily(daily.get("sunrise")),
            "sunset": _hhmm_from_daily(daily.get("sunset")),
            "periods": periods,
            "hourly": [
                {
                    "time": h["time"][11:16],
                    "label": h["label"],
                    "condition": h["condition"],
                    "temperature_c": h["temperature_c"],
                    "feels_like_c": h["feels_like_c"],
                    "precipitation_probability": h["precipitation_probability"],
                    "precipitation_mm": h["precipitation_mm"],
                    "wind_speed_kmh": h["wind_speed_kmh"],
                    "uv_index": h["uv_index"],
                }
                for h in hours
            ],
            "current": current_view,
            "source": "open-meteo",
            "fetched_at": forecast["fetched_at"],
            "is_forecast": target_date != now.date(),
            "location": {"name": "武汉理工大学", "latitude": self.latitude, "longitude": self.longitude},
        }


def _hhmm_from_daily(value: Any) -> str | None:
    if not value:
        return None
    text = str(value)
    if "T" in text:
        return text.split("T", 1)[1][:5]
    if len(text) >= 5 and ":" in text:
        return text[-5:]
    return None


def _build_periods(hours: list[dict]) -> list[dict]:
    """早（06–11）/ 中（12–17）/ 晚（18–21）三段摘要。缺小时数据的段省略。"""
    buckets = (
        ("morning", "早上", "06–11时", range(6, 12)),
        ("noon", "下午", "12–17时", range(12, 18)),
        ("evening", "晚上", "18–21时", range(18, 22)),
    )
    out: list[dict] = []
    for key, name, hours_label, rng in buckets:
        hs = [h for h in hours if h["time"][11:13].isdigit() and int(h["time"][11:13]) in rng]
        if not hs:
            continue
        temps = [h["temperature_c"] for h in hs if h["temperature_c"] is not None]
        feels = [h["feels_like_c"] for h in hs if h["feels_like_c"] is not None]
        probs = [h["precipitation_probability"] for h in hs if h["precipitation_probability"] is not None]
        winds = [h["wind_speed_kmh"] for h in hs if h["wind_speed_kmh"] is not None]
        rep = max(hs, key=lambda h: _CONDITION_RANK.get(h["condition"], 0))
        out.append(
            {
                "key": key,
                "name": name,
                "hours_label": hours_label,
                "condition": rep["condition"],
                "label": rep["label"],
                "temperature_min_c": min(temps) if temps else None,
                "temperature_max_c": max(temps) if temps else None,
                "feels_like_min_c": min(feels) if feels else None,
                "feels_like_max_c": max(feels) if feels else None,
                "precipitation_probability": max(probs) if probs else None,
                "wind_speed_kmh": max(winds) if winds else None,
            }
        )
    return out


# ---------------------------------------------------------------------------
# 模块级便捷函数（共享默认客户端）
# ---------------------------------------------------------------------------

_DEFAULT_CLIENT: WeatherClient | None = None
_DEFAULT_LOCK = threading.Lock()


def get_default_client() -> WeatherClient:
    global _DEFAULT_CLIENT
    with _DEFAULT_LOCK:
        if _DEFAULT_CLIENT is None:
            _DEFAULT_CLIENT = WeatherClient()
        return _DEFAULT_CLIENT


def set_default_client(client: WeatherClient | None) -> None:
    """替换默认客户端（测试 / 服务注入用）；传 None 表示下次重建。"""
    global _DEFAULT_CLIENT
    with _DEFAULT_LOCK:
        _DEFAULT_CLIENT = client


def snapshot_for(date: str | _date | datetime | None = None, at_iso: str | datetime | None = None, *, client: WeatherClient | None = None) -> dict:
    return (client or get_default_client()).snapshot_for(date, at_iso)


def get_day_report(date: str | _date | datetime | None = None, *, client: WeatherClient | None = None) -> dict:
    return (client or get_default_client()).get_day_report(date)
