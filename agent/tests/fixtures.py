"""离线测试夹具：Open-Meteo 假响应 + 契约 v0.2 假 PlannerResponse。

全部为内存数据，不联网、不启动规划器子进程。
固定参考时间：2026-12-20 07:00:00 +08:00（周日，便于验证"明天"= 12-21）。
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

from agent.weather_client import WeatherClient

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 20, 7, 0, 0, tzinfo=TZ)


# ---------------------------------------------------------------------------
# Open-Meteo 假数据（字段名与真实接口一致：weather_code 而非 weathercode）
# ---------------------------------------------------------------------------


def _hours():
    start = datetime(2026, 12, 20, 0, 0, tzinfo=TZ)
    return [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(96)]


def make_forecast_payload() -> dict:
    """4 天逐小时 + 逐日 + current。

    - 12-20(今天): 雨（6-9 时 61 小雨，10-15 时 63 中雨，16-20 时 80 阵雨）；7~10℃；降水概率 80%。
    - 12-21(明天): 晴；0~12℃；降水概率 0%；AQI 80。
    - 12-22(后天): 雪（6-20 时 71 小雪）；-1~1℃；降水概率 90%；AQI 160。
    - 12-23: 午后雷阵雨（95）。
    """
    times = _hours()
    days = ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]
    temp, feels, hum, prob, prec, code, wind, wind_dir, uv = ([] for _ in range(9))

    for t in times:
        day = t[:10]
        h = int(t[11:13])
        if day == days[0]:
            temp.append(7.0 if h < 6 else 8.4 if h < 12 else 10.0 if h < 18 else 9.0)
            feels.append(4.0 if h < 6 else 5.6 if h < 12 else 8.0 if h < 18 else 7.0)
            hum.append(88)
            prob.append(60 if h < 6 else 80 if h < 12 else 70 if h < 18 else 40)
            prec.append(0.1 if h < 6 else 0.2 if h < 12 else 0.5 if h < 18 else 0.2)
            code.append(3 if h < 6 else 61 if h < 10 else 63 if h < 16 else 80 if h < 21 else 2)
            wind.append(12.0 if h < 6 else 18.0)
            wind_dir.append(45)
            uv.append(0.0 if h < 7 else 1.2 if h < 10 else 2.0 if h < 16 else 0.2)
        elif day == days[1]:
            temp.append(0.0 if h < 7 else 3.0 if h < 12 else 12.0 if h < 17 else 6.0)
            feels.append(-3.0 if h < 7 else 4.0 if h < 12 else 10.0 if h < 17 else 2.0)
            hum.append(60)
            prob.append(0)
            prec.append(0.0)
            code.append(0)
            wind.append(10.0)
            wind_dir.append(180)
            uv.append(0.0 if h < 7 else 1.5 if h < 10 else 3.75 if h < 16 else 0.5)
        elif day == days[2]:
            temp.append(-1.0 if h < 6 else 1.0 if h < 18 else 0.0)
            feels.append(-5.0 if h < 6 else -4.0 if h < 18 else -3.0)
            hum.append(90)
            prob.append(20 if h < 6 else 90 if h < 21 else 30)
            prec.append(0.0 if h < 6 else 0.4 if h < 21 else 0.0)
            code.append(3 if h < 6 else 71 if h < 21 else 2)
            wind.append(15.0)
            wind_dir.append(90)
            uv.append(0.0 if h < 8 else 0.5 if h < 15 else 0.0)
        else:
            temp.append(3.0 if h < 8 else 9.0 if h < 19 else 5.0)
            feels.append(0.0 if h < 8 else 7.0 if h < 19 else 2.0)
            hum.append(85)
            prob.append(20 if h < 10 else 70 if h < 20 else 30)
            prec.append(0.0 if h < 12 else 1.0 if h < 19 else 0.0)
            code.append(3 if h < 12 else 95 if h < 19 else 2)
            wind.append(28.0)
            wind_dir.append(270)
            uv.append(0.0 if h < 8 else 2.0 if h < 16 else 0.0)

    return {
        "latitude": 30.5,
        "longitude": 114.3,
        "timezone": "Asia/Shanghai",
        "utc_offset_seconds": 28800,
        "current": {
            "time": "2026-12-20T07:00",
            "interval": 900,
            # current 与逐小时 07:00 故意取不同值（8.6 vs 8.4），用于验证"实况/预报"选源
            "temperature_2m": 8.6,
            "apparent_temperature": 5.8,
            "relative_humidity_2m": 88,
            "precipitation": 0.2,
            "weather_code": 61,
            "wind_speed_10m": 18.0,
            "wind_direction_10m": 45,
        },
        "hourly": {
            "time": times,
            "temperature_2m": temp,
            "apparent_temperature": feels,
            "relative_humidity_2m": hum,
            "precipitation_probability": prob,
            "precipitation": prec,
            "weather_code": code,
            "wind_speed_10m": wind,
            "wind_direction_10m": wind_dir,
            "uv_index": uv,
        },
        "daily": {
            "time": days,
            "weather_code": [61, 0, 71, 95],
            "temperature_2m_max": [10.0, 12.0, 1.0, 9.0],
            "temperature_2m_min": [7.0, 0.0, -1.0, 3.0],
            "precipitation_probability_max": [80, 0, 90, 70],
            "wind_speed_10m_max": [18.0, 10.0, 15.0, 28.0],
            "uv_index_max": [2.0, 3.75, 0.5, 2.0],
            "sunrise": ["2026-12-20T07:14", "2026-12-21T07:14", "2026-12-22T07:15", "2026-12-23T07:15"],
            "sunset": ["2026-12-20T17:24", "2026-12-21T17:25", "2026-12-22T17:25", "2026-12-23T17:26"],
        },
    }


def make_aqi_payload() -> dict:
    times = _hours()
    days = ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]
    vals = [62, 80, 160, 120]
    by_day = dict(zip(days, vals))
    return {
        "latitude": 30.5,
        "longitude": 114.3,
        "timezone": "Asia/Shanghai",
        "current": {"time": "2026-12-20T07:00", "interval": 3600, "pm2_5": 30.0, "us_aqi": 62},
        "hourly": {
            "time": times,
            "us_aqi": [by_day[t[:10]] for t in times],
            "pm2_5": [30.0 for _ in times],
        },
    }


class FakeFetcher:
    """注入 WeatherClient 的假 fetcher：记录 URL，返回深拷贝，可注入异常。"""

    def __init__(self, forecast=None, aqi=None, *, forecast_error=None, aqi_error=None):
        self.forecast = forecast if forecast is not None else make_forecast_payload()
        self.aqi = aqi if aqi is not None else make_aqi_payload()
        self.forecast_error = forecast_error
        self.aqi_error = aqi_error
        self.calls: list[tuple[str, float]] = []

    def __call__(self, url: str, timeout: float = 8.0) -> dict:
        self.calls.append((url, timeout))
        if "air-quality" in url:
            if self.aqi_error is not None:
                raise self.aqi_error
            return copy.deepcopy(self.aqi)
        if self.forecast_error is not None:
            raise self.forecast_error
        return copy.deepcopy(self.forecast)


def make_client(
    *,
    forecast=None,
    aqi=None,
    forecast_error=None,
    aqi_error=None,
    now=NOW,
    clock: list[float] | None = None,
    enable_air_quality: bool = True,
) -> WeatherClient:
    """用假 fetcher 构造 WeatherClient（now 固定；monotonic 可注入时钟）。"""
    fetcher = FakeFetcher(forecast=forecast, aqi=aqi, forecast_error=forecast_error, aqi_error=aqi_error)
    client = WeatherClient(
        fetcher=fetcher,
        now_fn=lambda: now,
        monotonic_fn=(lambda: clock[0]) if clock is not None else None,
        enable_air_quality=enable_air_quality,
    )
    client.fake_fetcher = fetcher  # type: ignore[attr-defined]
    return client


def rain_snapshot() -> dict:
    """12-20 08:00（今天，08:00 > now+30min → 逐小时预报）的雨天快照。"""
    return make_client().snapshot_for("2026-12-20", "2026-12-20T08:00:00+08:00")


# ---------------------------------------------------------------------------
# 契约 v0.2 PlannerResponse 假数据
# ---------------------------------------------------------------------------

ASSUMPTIONS = [
    "步行耗时按 p50 估算，σ 由 p90 反推",
    "叮叮车/校园巴士按表列班次与准点率假设估算，未含实时到站",
]


def _place(node_id: str, name: str, lon: float = 114.3384, lat: float = 30.5153) -> dict:
    return {"node_id": node_id, "name": name, "lon": lon, "lat": lat}


def _step(index: int, direction: str, road: str, dist: int, minutes: int, instruction: str, turn: str = "straight") -> dict:
    return {
        "index": index,
        "turn": turn,
        "direction": direction,
        "road_name": road,
        "distance_m": dist,
        "minutes": minutes,
        "instruction": instruction,
    }


def walk_journey(
    *,
    journey_id: str = "j-002",
    label: str = "alternative",
    title: str = "步行 · 经地下通道",
    depart: str = "2026-12-20T07:35:00+08:00",
    arrive: str = "2026-12-20T07:53:00+08:00",
    total: int = 18,
    walk_m: int = 1179,
    probability: float | None = 0.987,
    level: str = "safe",
    latest: str | None = "2026-12-20T07:35:00+08:00",
    deadline: str | None = "2026-12-20T08:00:00+08:00",
    score_total: float = 45.0,
    score_breakdown: dict | None = None,
    reasons: list[str] | None = None,
    dest: str = "博学主楼",
    dest_name_full: str = "博学主楼（新1）",
    dest_id: str = "nh_bohu_zhu",
) -> dict:
    breakdown = score_breakdown if score_breakdown is not None else {"time": 18.0, "walk": 9.0, "wait": 0.0, "boarding": 0.0, "weather": 18.0}
    if reasons is None:
        reasons = ["全程步行约 18 分钟，步行约 1179 米", "已按小雨折算：步行速度 ×0.85，并计入步行/候车舒适度"]
    return {
        "journey_id": journey_id,
        "label": label,
        "title": title,
        "is_best": label == "recommended",
        "modes": ["walk"],
        "summary": {
            "depart_at": depart,
            "arrive_at": arrive,
            "total_minutes": total,
            "walk_minutes": total,
            "wait_minutes": 0,
            "ride_minutes": 0,
            "walk_meters": walk_m,
            "boardings": 0,
            "transfers": 0,
            "cost_cny": None,
        },
        "on_time": {
            "probability": probability,
            "level": level,
            "deadline": deadline,
            "latest_depart_at": latest,
            "assumptions": list(ASSUMPTIONS),
        },
        "score": {"total": score_total, "breakdown": breakdown, "reasons": reasons},
        "legs": [
            {
                "mode": "walk",
                "from": _place("jh_aite", "爱特楼（鉴湖主楼）"),
                "to": _place(dest_id, dest_name_full),
                "start_at": depart,
                "end_at": arrive,
                "minutes": total,
                "distance_m": walk_m,
                "road_names": ["校内道路", "地下通道", "南湖地下通道", "博学路", "校内步道"],
                "steps": [
                    _step(1, "西", "校内道路", 246, 3, "从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向西步行约 246 米", turn="start"),
                    _step(2, "西", "地下通道", 36, 1, "直行进入地下通道，向西步行约 36 米"),
                    _step(3, "西南", "南湖地下通道", 510, 7, "左转进入南湖地下通道，向西南步行约 510 米", turn="left"),
                    _step(4, "西", "博学路", 138, 2, "直行进入博学路，向西步行约 138 米"),
                    _step(5, "西北", "校内步道", 83, 1, f"左转进入校内步道，向西北步行约 83 米到达{dest_name_full}", turn="left"),
                ],
                "geometry": [[114.33838, 30.51529], [114.3386, 30.5154], [114.3298, 30.5143]],
                "confidence": "L1",
                "source": {"type": "openstreetmap", "updated_at": "2026-12-19"},
                "notes": "OSM 路网最短路；步行耗时按距离 / 1.2 m/s 估算；未经实地实测",
            }
        ],
        "path": {
            "nodes": ["jh_aite", dest_id],
            "waypoints": ["爱特楼", "地下通道", "南湖地下通道", "博学路", dest],
            "road_names": ["校内道路", "地下通道", "南湖地下通道", "博学路", "校内步道"],
        },
        "weather_adjustment": {
            "applied": True,
            "walk_speed_factor": 0.85,
            "bus_ride_delay_minutes": 0,
            "notes": ["小雨：步行速度 ×0.85"],
        },
        "confidence": "L1",
        "unverified_conditions": ["步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测"],
    }


def bus_best_journey() -> dict:
    """雨天推荐：叮叮车·鉴湖线（去行）。07:29→07:52，23 分钟，步行 6/候车 8/乘车 9。"""
    return {
        "journey_id": "j-001",
        "label": "recommended",
        "title": "叮叮车 · 鉴湖线（去行）",
        "is_best": True,
        "modes": ["walk", "campus_bus"],
        "summary": {
            "depart_at": "2026-12-20T07:29:00+08:00",
            "arrive_at": "2026-12-20T07:52:00+08:00",
            "total_minutes": 23,
            "walk_minutes": 6,
            "wait_minutes": 8,
            "ride_minutes": 9,
            "walk_meters": 501,
            "boardings": 1,
            "transfers": 0,
            "cost_cny": None,
        },
        "on_time": {
            "probability": 0.9215,
            "level": "safe",
            "deadline": "2026-12-20T08:00:00+08:00",
            "latest_depart_at": "2026-12-20T07:29:00+08:00",
            "assumptions": list(ASSUMPTIONS),
        },
        "score": {
            "total": 41.2,
            "breakdown": {"time": 23.0, "walk": 3.0, "wait": 3.2, "boarding": 2.0, "weather": 10.0},
            "reasons": [
                "乘 鉴湖线（去行）约 9 分钟；全程约 23 分钟，其中步行 6 分钟、候车 8 分钟",
                "已按小雨折算：步行速度 ×0.85，并计入步行/候车舒适度",
            ],
        },
        "legs": [
            {
                "mode": "walk",
                "from": _place("jh_aite", "爱特楼（鉴湖主楼）"),
                "to": _place("jh_dingding_stop", "叮叮车·鉴湖站"),
                "start_at": "2026-12-20T07:29:00+08:00",
                "end_at": "2026-12-20T07:32:00+08:00",
                "minutes": 3,
                "distance_m": 251,
                "road_names": ["校内道路", "鉴湖路"],
                "steps": [
                    _step(1, "东南", "校内道路", 27, 1, "从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东南步行约 145 米", turn="start"),
                    _step(2, "东", "鉴湖路", 79, 2, "左转进入鉴湖路，向东步行约 79 米到达叮叮车·鉴湖站", turn="left"),
                ],
                "geometry": [[114.33838, 30.51529], [114.3386, 30.51525]],
                "confidence": "L1",
                "source": {"type": "openstreetmap", "updated_at": "2026-12-19"},
                "notes": "OSM 路网最短路；步行耗时按距离 / 1.2 m/s 估算；未经实地实测",
            },
            {
                "mode": "wait",
                "from": _place("jh_dingding_stop", "叮叮车·鉴湖站"),
                "to": _place("jh_dingding_stop", "叮叮车·鉴湖站"),
                "start_at": "2026-12-20T07:32:00+08:00",
                "end_at": "2026-12-20T07:40:00+08:00",
                "minutes": 8,
                "distance_m": 0,
                "notes": "在叮叮车·鉴湖站等 8 分钟，乘 07:40 鉴湖线（去行）",
                "confidence": "L0",
                "source": {"type": "official", "updated_at": "2026-12-09"},
            },
            {
                "mode": "campus_bus",
                "line_id": "jianhu",
                "line_name": "鉴湖线",
                "vehicle": "叮叮车",
                "direction": "去行",
                "from": _place("jh_dingding_stop", "叮叮车·鉴湖站"),
                "to": _place("nh_dingding_stop", "叮叮车·博学东楼站"),
                "start_at": "2026-12-20T07:40:00+08:00",
                "end_at": "2026-12-20T07:49:00+08:00",
                "minutes": 9,
                "distance_m": None,
                "stops": ["叮叮车·鉴湖站", "叮叮车·博学东楼站"],
                "notes": "鉴湖线去行；乘车时长为估算（含小雨 +1 分钟）",
                "confidence": "L0",
                "source": {"type": "official", "updated_at": "2026-12-09"},
            },
            {
                "mode": "walk",
                "from": _place("nh_dingding_stop", "叮叮车·博学东楼站"),
                "to": _place("nh_bohu_zhu", "博学主楼（新1）"),
                "start_at": "2026-12-20T07:49:00+08:00",
                "end_at": "2026-12-20T07:52:00+08:00",
                "minutes": 3,
                "distance_m": 250,
                "road_names": ["博学楼群步道"],
                "steps": [
                    _step(1, "西", "博学楼群步道", 250, 3, "从叮叮车·博学东楼站出发，沿博学楼群步道向西步行约 250 米到达博学主楼（新1）")
                ],
                "geometry": [[114.3298, 30.5143], [114.3312, 30.5148]],
                "confidence": "L0",
                "source": {"type": "openstreetmap", "updated_at": "2026-12-19"},
                "notes": "博学楼群内部步道为人工估算（OSM 未画楼群连廊/入口）：楼间按直线×1.2，站点接驳按站到楼估算；待实测",
            },
        ],
        "path": {
            "nodes": ["jh_aite", "jh_dingding_stop", "nh_dingding_stop", "nh_bohu_zhu"],
            "waypoints": ["爱特楼", "鉴湖站", "博学东楼站", "博学主楼"],
            "road_names": [],
        },
        "weather_adjustment": {
            "applied": True,
            "walk_speed_factor": 0.85,
            "bus_ride_delay_minutes": 1,
            "notes": ["小雨：步行速度 ×0.85", "小雨：上车后乘车时间 +1 分钟"],
        },
        "confidence": "L0",
        "unverified_conditions": [
            "步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测",
            "含博学楼群内部步道人工估算（OSM 未画连廊）",
            "叮叮车/校园巴士乘车时长与发班间隔含估算假设，未含满载拒载",
        ],
    }


def west_line_alt() -> dict:
    """备选：叮叮车·西院线（去行）；23 分钟，步行 698 米（比推荐多 197 米、多候车 1 分钟）。"""
    j = bus_best_journey()
    j.update(
        {
            "journey_id": "j-003",
            "label": "alternative",
            "title": "叮叮车 · 西院线（去行）",
            "is_best": False,
        }
    )
    j["summary"] = {
        "depart_at": "2026-12-20T07:26:00+08:00",
        "arrive_at": "2026-12-20T07:49:00+08:00",
        "total_minutes": 23,
        "walk_minutes": 9,
        "wait_minutes": 9,
        "ride_minutes": 5,
        "walk_meters": 698,
        "boardings": 1,
        "transfers": 0,
        "cost_cny": None,
    }
    j["on_time"] = {
        "probability": 0.945,
        "level": "safe",
        "deadline": "2026-12-20T08:00:00+08:00",
        "latest_depart_at": "2026-12-20T07:26:00+08:00",
        "assumptions": list(ASSUMPTIONS),
    }
    j["score"] = {
        "total": 46.6,
        "breakdown": {"time": 23.0, "walk": 4.5, "wait": 3.6, "boarding": 2.0, "weather": 13.5},
        "reasons": ["乘 西院线（去行）约 5 分钟；全程约 23 分钟，其中步行 9 分钟、候车 9 分钟"],
    }
    # 只保留 3 段（walk→wait→bus→walk 最少 4 段，这里复用结构但改时间/名称以保持自洽）
    legs = copy.deepcopy(bus_best_journey()["legs"])
    legs[0]["start_at"] = "2026-12-20T07:26:00+08:00"
    legs[0]["end_at"] = "2026-12-20T07:35:00+08:00"
    legs[0]["minutes"] = 6
    legs[0]["to"] = _place("xy_football_stop", "叮叮车·鉴湖足球场站")
    legs[0]["steps"][0]["instruction"] = "从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东步行约 129 米"
    legs[0]["steps"][1]["instruction"] = "左转进入鉴湖路，向东步行约 79 米到达叮叮车·鉴湖足球场站"
    legs[1]["from"] = _place("xy_football_stop", "叮叮车·鉴湖足球场站")
    legs[1]["to"] = _place("xy_football_stop", "叮叮车·鉴湖足球场站")
    legs[1]["start_at"] = "2026-12-20T07:35:00+08:00"
    legs[1]["end_at"] = "2026-12-20T07:44:00+08:00"
    legs[1]["minutes"] = 9
    legs[1]["notes"] = "在叮叮车·鉴湖足球场站等 9 分钟，乘 07:41 西院线（去行）"
    legs[2].update(
        {
            "line_id": "xiyuan",
            "line_name": "西院线",
            "direction": "去行",
            "from": _place("xy_football_stop", "叮叮车·鉴湖足球场站"),
            "start_at": "2026-12-20T07:44:00+08:00",
            "end_at": "2026-12-20T07:49:00+08:00",
            "minutes": 5,
            "stops": ["叮叮车·鉴湖足球场站", "叮叮车·博学东楼站"],
            "notes": "西院线去行；乘车时长为估算（含小雨 +1 分钟）",
        }
    )
    legs[3]["start_at"] = "2026-12-20T07:49:00+08:00"
    legs[3]["end_at"] = "2026-12-20T07:49:00+08:00"
    legs[3]["minutes"] = 0
    legs[3]["distance_m"] = 0
    legs[3]["steps"] = [
        _step(1, "西", "博学楼群步道", 197, 3, "从叮叮车·博学东楼站出发，沿博学楼群步道向西步行约 197 米到达博学主楼（新1）")
    ]
    j["path"] = {
        "nodes": ["jh_aite", "xy_football_stop", "nh_dingding_stop", "nh_bohu_zhu"],
        "waypoints": ["爱特楼", "鉴湖足球场站", "博学东楼站", "博学主楼"],
        "road_names": [],
    }
    return j


def huixing_alt() -> dict:
    """第 4 条（应被 1–3 条上限截掉）：鉴湖线（回行），32 分钟。"""
    j = west_line_alt()
    j.update({"journey_id": "j-004", "title": "叮叮车 · 鉴湖线（回行）"})
    j["summary"] = {
        "depart_at": "2026-12-20T07:17:00+08:00",
        "arrive_at": "2026-12-20T07:49:00+08:00",
        "total_minutes": 32,
        "walk_minutes": 22,
        "wait_minutes": 7,
        "ride_minutes": 3,
        "walk_meters": 1407,
        "boardings": 1,
        "transfers": 0,
        "cost_cny": None,
    }
    j["on_time"] = {
        "probability": 0.95,
        "level": "safe",
        "deadline": "2026-12-20T08:00:00+08:00",
        "latest_depart_at": "2026-12-20T07:17:00+08:00",
        "assumptions": list(ASSUMPTIONS),
    }
    j["score"] = {
        "total": 73.3,
        "breakdown": {"time": 32.0, "walk": 11.0, "wait": 2.8, "boarding": 2.0, "weather": 25.5},
        "reasons": ["乘 鉴湖线（回行）约 3 分钟；全程约 32 分钟，其中步行 22 分钟、候车 7 分钟"],
    }
    return j


def fifth_alt() -> dict:
    j = west_line_alt()
    j.update({"journey_id": "j-005", "title": "叮叮车 · 西院线（去行）"})
    j["summary"] = {
        "depart_at": "2026-12-20T07:02:00+08:00",
        "arrive_at": "2026-12-20T07:48:00+08:00",
        "total_minutes": 46,
        "walk_minutes": 23,
        "wait_minutes": 13,
        "ride_minutes": 10,
        "walk_meters": 1715,
        "boardings": 1,
        "transfers": 0,
        "cost_cny": None,
    }
    j["on_time"] = {
        "probability": 0.918,
        "level": "safe",
        "deadline": "2026-12-20T08:00:00+08:00",
        "latest_depart_at": "2026-12-20T07:02:00+08:00",
        "assumptions": list(ASSUMPTIONS),
    }
    j["score"] = {
        "total": 94.2,
        "breakdown": {"time": 46.0, "walk": 11.5, "wait": 5.2, "boarding": 2.0, "weather": 29.5},
        "reasons": ["乘 西院线（去行）约 10 分钟；全程约 46 分钟，其中步行 23 分钟、候车 13 分钟"],
    }
    return j


def rainy_response() -> dict:
    """雨天 arrive_by 08:00：5 条候选（best 叮叮车·鉴湖线；含步行/西院线/回行等备选）。"""
    return {
        "schema_version": "0.2",
        "status": "OK",
        "generated_at": "2026-12-20T07:05:00+08:00",
        "request_echo": {
            "origin": {"node_id": "jh_aite", "name": "爱特楼"},
            "destination": {"node_id": "nh_bohu_zhu", "name": "博学主楼"},
            "time_mode": "arrive_by",
            "deadline": "2026-12-20T08:00:00+08:00",
            "weather_used": True,
        },
        "weather": {
            "provided": True,
            "valid_at": "2026-12-20T08:00:00+08:00",
            "condition": "rain",
            "label": "小雨",
            "walk_speed_factor": 0.85,
            "bus_ride_delay_minutes": 1,
            "bus_reliability": 0.9215,
            "exposure_weights": {"walk": 1.0, "wait": 0.5},
            "impacts": [
                "小雨：步行速度 ×0.85",
                "小雨：上车后乘车时间 +1 分钟",
                "小雨：步行/候车计入舒适度惩罚",
            ],
        },
        "best_journey_id": "j-001",
        "journeys": [bus_best_journey(), walk_journey(), west_line_alt(), huixing_alt(), fifth_alt()],
        "data_freshness": {
            "graph_version": "campus-mm-0.5",
            "graph_updated_at": "2026-12-20T00:00:00+08:00",
            "realtime_available": False,
            "weather_source": "open-meteo",
            "weather_valid_at": "2026-12-20T08:00:00+08:00",
        },
        "warnings": ["结果不含实时数据（无实时到站/路况）", "步行耗时与班次均为估算，未经实地实测"],
    }


def walk_only_response() -> dict:
    """无天气、depart_now：爱特楼→学海楼，纯步行 5 分钟 404 米（唯一候选）。"""
    return {
        "schema_version": "0.2",
        "status": "OK",
        "generated_at": "2026-12-20T07:00:00+08:00",
        "request_echo": {
            "origin": {"node_id": "jh_aite", "name": "爱特楼"},
            "destination": {"node_id": "jh_xuehai", "name": "学海楼"},
            "time_mode": "depart_now",
            "deadline": None,
            "weather_used": False,
        },
        "weather": {
            "provided": False,
            "valid_at": None,
            "condition": None,
            "label": "未提供（按晴好天气）",
            "walk_speed_factor": 1.0,
            "bus_ride_delay_minutes": 0,
            "bus_reliability": 0.95,
            "exposure_weights": {"walk": 0.0, "wait": 0.0},
            "impacts": ["未提供天气数据，按晴好天气估算"],
        },
        "best_journey_id": "j-001",
        "journeys": [
            {
                "journey_id": "j-001",
                "label": "recommended",
                "title": "步行 · 经工大路",
                "is_best": True,
                "modes": ["walk"],
                "summary": {
                    "depart_at": "2026-12-20T07:00:00+08:00",
                    "arrive_at": "2026-12-20T07:05:00+08:00",
                    "total_minutes": 5,
                    "walk_minutes": 5,
                    "wait_minutes": 0,
                    "ride_minutes": 0,
                    "walk_meters": 404,
                    "boardings": 0,
                    "transfers": 0,
                    "cost_cny": None,
                },
                "on_time": {
                    "probability": None,
                    "level": "unknown",
                    "deadline": None,
                    "latest_depart_at": None,
                    "assumptions": list(ASSUMPTIONS),
                },
                "score": {
                    "total": 7.5,
                    "breakdown": {"time": 5.0, "walk": 2.5, "wait": 0.0, "boarding": 0.0, "weather": 0.0},
                    "reasons": ["全程步行约 5 分钟，步行约 404 米"],
                },
                "legs": [
                    {
                        "mode": "walk",
                        "from": _place("jh_aite", "爱特楼（鉴湖主楼）"),
                        "to": _place("jh_xuehai", "学海楼（鉴4）"),
                        "start_at": "2026-12-20T07:00:00+08:00",
                        "end_at": "2026-12-20T07:05:00+08:00",
                        "minutes": 5,
                        "distance_m": 404,
                        "road_names": ["校内道路", "工大路"],
                        "steps": [
                            _step(1, "东", "校内道路", 27, 1, "从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东步行约 129 米", turn="start"),
                            _step(2, "北", "工大路", 248, 4, "左转进入工大路，向北步行约 248 米到达学海楼（鉴4）", turn="left"),
                        ],
                        "geometry": [[114.33838, 30.51529], [114.3386, 30.5154], [114.34041, 30.51711]],
                        "confidence": "L1",
                        "source": {"type": "openstreetmap", "updated_at": "2026-12-19"},
                        "notes": "OSM 路网最短路；步行耗时按距离 / 1.2 m/s 估算；未经实地实测",
                    }
                ],
                "path": {
                    "nodes": ["jh_aite", "jh_xuehai"],
                    "waypoints": ["爱特楼", "工大路", "学海楼"],
                    "road_names": ["校内道路", "工大路"],
                },
                "weather_adjustment": {"applied": False, "walk_speed_factor": 1.0, "bus_ride_delay_minutes": 0, "notes": []},
                "confidence": "L1",
                "unverified_conditions": ["步行耗时按 OSM 距离与 1.2 m/s 估算，未经实地实测"],
            }
        ],
        "data_freshness": {
            "graph_version": "campus-mm-0.5",
            "graph_updated_at": "2026-12-20T00:00:00+08:00",
            "realtime_available": False,
            "weather_source": None,
            "weather_valid_at": None,
        },
        "warnings": ["结果不含实时数据（无实时到站/路况）", "步行耗时与班次均为估算，未经实地实测"],
    }


def with_derived_weather(response: dict, snapshot: dict, impacts: list[str] | None = None) -> dict:
    """把无天气响应改写成"规划器使用了该快照"的版本（测试 chat 注入用）。"""
    out = copy.deepcopy(response)
    out["weather"] = {
        "provided": True,
        "valid_at": snapshot.get("valid_at"),
        "condition": snapshot.get("condition"),
        "label": snapshot.get("label"),
        "walk_speed_factor": 0.85 if snapshot.get("condition") in ("rain", "drizzle", "heavy_rain") else 1.0,
        "bus_ride_delay_minutes": 1 if snapshot.get("condition") == "rain" else 0,
        "bus_reliability": 0.9215 if snapshot.get("condition") == "rain" else 0.95,
        "exposure_weights": {"walk": 1.0, "wait": 0.5} if snapshot.get("condition") == "rain" else {"walk": 0.0, "wait": 0.0},
        "impacts": impacts if impacts is not None else (
            ["小雨：步行速度 ×0.85", "小雨：上车后乘车时间 +1 分钟", "小雨：步行/候车计入舒适度惩罚"]
            if snapshot.get("condition") == "rain"
            else ["无天气调整"]
        ),
    }
    out.setdefault("request_echo", {})["weather_used"] = True
    out.setdefault("data_freshness", {})["weather_source"] = "open-meteo"
    out["data_freshness"]["weather_valid_at"] = snapshot.get("valid_at")
    return out


def fastest_partial() -> dict:
    """NO_ROUTE/DEADLINE_INFEASIBLE 的 fastest_partial：按 now 出发重算，07:20 到（deadline 07:00，迟到）。"""
    j = walk_journey(
        journey_id="j-001",
        label="fastest",
        title="步行 · 经工大路",
        depart="2026-12-20T07:00:00+08:00",
        arrive="2026-12-20T07:20:00+08:00",
        total=20,
        walk_m=900,
        probability=0.0,
        level="late",
        latest="2026-12-20T06:42:00+08:00",
        deadline="2026-12-20T07:00:00+08:00",
        score_total=30.0,
        score_breakdown={"time": 20.0, "walk": 10.0, "wait": 0.0, "boarding": 0.0, "weather": 0.0},
        reasons=["全程步行约 20 分钟，步行约 900 米"],
        dest="博学主楼",
        dest_name_full="博学主楼（新1）",
        dest_id="nh_bohu_zhu",
    )
    j["is_best"] = False
    j["path"]["waypoints"] = ["爱特楼", "工大路", "博学主楼"]
    j["legs"][0]["steps"][-1]["instruction"] = "左转进入校内步道，向西北步行约 83 米到达博学主楼（新1）"
    j["weather_adjustment"] = {"applied": False, "walk_speed_factor": 1.0, "bus_ride_delay_minutes": 0, "notes": []}
    return j


def deadline_infeasible_response() -> dict:
    return {
        "schema_version": "0.2",
        "status": "NO_ROUTE",
        "generated_at": "2026-12-20T07:00:00+08:00",
        "request_echo": {
            "origin": {"node_id": "jh_aite", "name": "爱特楼"},
            "destination": {"node_id": "nh_bohu_zhu", "name": "博学主楼"},
            "time_mode": "arrive_by",
            "deadline": "2026-12-20T07:00:00+08:00",
            "weather_used": False,
        },
        "weather": {
            "provided": False,
            "valid_at": None,
            "condition": None,
            "label": "未提供（按晴好天气）",
            "walk_speed_factor": 1.0,
            "bus_ride_delay_minutes": 0,
            "bus_reliability": 0.95,
            "exposure_weights": {"walk": 0.0, "wait": 0.0},
            "impacts": ["未提供天气数据，按晴好天气估算"],
        },
        "best_journey_id": None,
        "journeys": [],
        "fastest_partial": fastest_partial(),
        "error": {
            "code": "DEADLINE_INFEASIBLE",
            "message": "按当前条件无法在 07:00 前到达（最快 07:20 到达）",
            "hint": "建议提前出发或改乘更早班次",
        },
        "data_freshness": {
            "graph_version": "campus-mm-0.5",
            "graph_updated_at": "2026-12-20T00:00:00+08:00",
            "realtime_available": False,
            "weather_source": None,
            "weather_valid_at": None,
        },
        "warnings": ["结果不含实时数据（无实时到站/路况）"],
    }


def no_edge_response() -> dict:
    return {
        "schema_version": "0.2",
        "status": "NO_ROUTE",
        "generated_at": "2026-12-20T07:00:00+08:00",
        "weather": {
            "provided": False,
            "valid_at": None,
            "condition": None,
            "label": "未提供（按晴好天气）",
            "walk_speed_factor": 1.0,
            "bus_ride_delay_minutes": 0,
            "bus_reliability": 0.95,
            "exposure_weights": {"walk": 0.0, "wait": 0.0},
            "impacts": ["未提供天气数据，按晴好天气估算"],
        },
        "journeys": [],
        "error": {"code": "NO_EDGE", "message": "没有找到从爱特楼到学海楼的候选路线", "hint": "请核对 node_id"},
    }


def invalid_request_response() -> dict:
    return {
        "schema_version": "0.2",
        "status": "INVALID_REQUEST",
        "generated_at": "2026-12-20T07:00:00+08:00",
        "journeys": [],
        "error": {"code": "BAD_REQUEST", "message": "deadline 早于当前时间", "hint": "请把到达时间改到当前时间之后"},
    }


def planner_error_response() -> dict:
    return {
        "schema_version": "0.2",
        "status": "PLANNER_ERROR",
        "generated_at": "2026-12-20T07:00:00+08:00",
        "journeys": [],
        "error": {"code": "PLANNER_ERROR", "message": "图加载失败"},
    }


def next_day_response() -> dict:
    """23:55 出发跨天 00:10 到达（验证"次日"显示与事实校验）。"""
    r = walk_only_response()
    j = r["journeys"][0]
    j["summary"].update(
        {
            "depart_at": "2026-12-20T23:55:00+08:00",
            "arrive_at": "2026-12-21T00:10:00+08:00",
            "total_minutes": 15,
            "walk_minutes": 15,
        }
    )
    j["on_time"]["latest_depart_at"] = None
    j["legs"][0]["start_at"] = "2026-12-20T23:55:00+08:00"
    j["legs"][0]["end_at"] = "2026-12-21T00:10:00+08:00"
    j["legs"][0]["minutes"] = 15
    r["request_echo"]["time_mode"] = "depart_at"
    return r


class FakePlanner:
    """可注入 chat.ask 的假规划器：记录 query，按回调/固定响应返回。"""

    def __init__(self, response=None, chooser=None):
        self.response = response
        self.chooser = chooser
        self.calls: list[tuple[dict, str | None]] = []

    def __call__(self, query: dict, graph: str | None = None) -> dict:
        self.calls.append((copy.deepcopy(query), graph))
        if self.chooser is not None:
            return copy.deepcopy(self.chooser(query))
        return copy.deepcopy(self.response)
