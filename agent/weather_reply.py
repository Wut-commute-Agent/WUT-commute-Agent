"""天气报告 → 中文回复 + 天气建议（事实驱动，不编造）。

`render_report(report, snapshot=..., at_specified=...)` 渲染 `weather_client.get_day_report()`
的摘要；`weather_advice(weather, report=...)` 按规则给出 1–3 条建议。
所有数字都来自 report / snapshot，没有额外"合理猜测"（缺字段就不提）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .weather_client import (
    TZ,
    aqi_label as _aqi_label,
    condition_for_code,
    label_for_code,
    wind_direction_label as _wind_dir_label,
    wind_level_kmh,
)

_RAIN = {"drizzle", "rain", "heavy_rain", "thunderstorm"}


def _fmt(value: Any, digits: int = 1) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    text = f"{num:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


def _range(lo: Any, hi: Any, unit: str = "℃") -> str | None:
    a, b = _fmt(lo), _fmt(hi)
    if a is None and b is None:
        return None
    if a is None:
        return f"{b}{unit}"
    if b is None:
        return f"{a}{unit}"
    return f"{a}{unit}" if a == b else f"{a}～{b}{unit}"


def _mm_dd(date: str) -> str:
    try:
        _, m, d = date.split("-")
        return f"{int(m)}月{int(d)}日"
    except (ValueError, AttributeError):
        return str(date)


def _report_weather_view(report: dict) -> dict:
    """把 day report 压成 weather_advice 能吃的"类快照"字段。"""
    return {
        "condition": report.get("condition"),
        "label": report.get("label"),
        "temperature_c": report.get("temperature_max_c"),
        "temperature_min_c": report.get("temperature_min_c"),
        "temperature_max_c": report.get("temperature_max_c"),
        "feels_like_c": report.get("feels_like_c"),
        "feels_like_min_c": report.get("feels_like_min_c"),
        "feels_like_max_c": report.get("feels_like_max_c"),
        "precipitation_probability": report.get("precipitation_probability"),
        "precipitation_mm": report.get("precipitation_mm"),
        "wind_speed_kmh": report.get("wind_speed_kmh"),
        "uv_index": report.get("uv_index"),
        "aqi": report.get("aqi"),
    }


def weather_advice(weather: dict, report: dict | None = None, *, max_items: int = 3) -> list[str]:
    """按天气快照（或当天报告）给 1–3 条出行建议，规则明确、可解释。

    规则：
      rain/heavy_rain/thunderstorm → 带伞、防滑、优先坐车；drizzle → 带伞/防水外套
      snow → 防滑保暖、优先坐车；fog → 能见度低注意安全
      hot（体感/最高温 ≥33）→ 防晒补水少走路；cold（体感 ≤2）→ 保暖
      uv ≥ 6 → 防晒；aqi ≥ 151 → 减少户外；aqi 101–150 → 敏感人群减少户外
      wind ≥ 30 → 注意大风；非雨但降水概率 ≥ 60 → 带伞
    """
    w = dict(weather or {})
    if report:
        # report 提供的是当天范围；快照缺的字段用 report 补
        view = _report_weather_view(report)
        for key, value in view.items():
            if w.get(key) is None and value is not None:
                w[key] = value

    condition = w.get("condition") or "clear"
    label = w.get("label") or ""
    feels = w.get("feels_like_c")
    feels_min = w.get("feels_like_min_c", feels)
    feels_max = w.get("feels_like_max_c", feels)
    temp_min = w.get("temperature_min_c")
    temp_max = w.get("temperature_max_c")
    prob = w.get("precipitation_probability")
    uv = w.get("uv_index")
    aqi = w.get("aqi")
    wind = w.get("wind_speed_kmh")

    candidates: list[str] = []

    # 1) 降水类（最高优先）
    if condition in ("heavy_rain", "thunderstorm"):
        candidates.append("带伞，路面湿滑，尽量选叮叮车或校园巴士，步行预留时间")
    elif condition == "rain":
        candidates.append("建议带伞，路面湿滑，步行预留时间；可优先选叮叮车或校园巴士减少淋雨")
    elif condition == "drizzle":
        candidates.append("建议带伞或防水外套，路面可能湿滑")
    elif condition == "snow":
        candidates.append("注意防滑和保暖，步行放慢；可优先选叮叮车或校园巴士")
    elif condition == "fog":
        candidates.append("有雾，能见度较低，过路口多留意")
    elif condition in ("clear", "cloudy", "overcast") and prob is not None and prob >= 60:
        candidates.append("降水概率较高，建议带伞")

    # 2) 冷 / 热
    hot = any(v is not None and v >= 33 for v in (feels, feels_max, temp_max))
    warm = any(v is not None and v >= 30 for v in (feels, feels_max, temp_max))
    cold = any(v is not None and v <= 2 for v in (feels, feels_min, temp_min))
    cool = any(v is not None and v <= 8 for v in (feels, feels_min, temp_min))
    if hot:
        candidates.append("天气炎热，注意防晒补水，尽量少走路")
    elif warm:
        candidates.append("天气偏热，注意补水，步行别太久")
    elif cold:
        candidates.append("天气寒冷，注意保暖（帽子、手套），步行注意防风")
    elif cool:
        candidates.append("体感偏冷，注意添衣保暖")

    # 3) 紫外线
    if uv is not None and uv >= 6:
        candidates.append("紫外线较强，注意防晒（遮阳伞/防晒霜）")

    # 4) 空气质量
    if aqi is not None and aqi >= 151:
        candidates.append("空气质量较差，减少户外活动，必要时戴口罩")
    elif aqi is not None and aqi >= 101:
        candidates.append("空气质量轻度污染，敏感人群减少户外活动")

    # 5) 大风
    if wind is not None and wind >= 30:
        candidates.append("风力较大，注意防风，打伞和骑行当心")

    # 6) 低降水概率：回答"要不要带伞"这类问题（优先级最低，不挤掉上面的建议）
    if condition not in _RAIN and condition != "snow" and prob is not None and prob < 20:
        candidates.append(f"降水概率很低（{_fmt(prob)}%），一般不用特意带伞")

    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            out.append(item)
    if not out:
        out.append("天气条件平稳，正常出行即可；步行注意补水")
    return out[: max(1, int(max_items))]


def _snapshot_point_line(snapshot: dict) -> str | None:
    """把"所问时刻"的天气快照渲染成一行（明确时刻的天气问句用）。"""
    if not snapshot or snapshot.get("temperature_c") is None:
        return None
    valid_at = str(snapshot.get("valid_at") or "")
    hhmm = valid_at[11:16] if len(valid_at) >= 16 else ""
    date_txt = _mm_dd(valid_at[:10]) if len(valid_at) >= 10 else ""
    cond = snapshot.get("condition") or "clear"
    label = snapshot.get("label") or label_for_code(None)
    parts = [f"{label}，{_fmt(snapshot.get('temperature_c'))}℃"]
    if snapshot.get("feels_like_c") is not None:
        parts.append(f"体感 {_fmt(snapshot.get('feels_like_c'))}℃")
    if snapshot.get("precipitation_probability") is not None:
        parts.append(f"降水概率 {_fmt(snapshot.get('precipitation_probability'))}%")
    if snapshot.get("precipitation_mm") is not None and (snapshot.get("precipitation_mm") or 0) > 0:
        parts.append(f"降水量 {_fmt(snapshot.get('precipitation_mm'), 2)} 毫米")
    if snapshot.get("wind_speed_kmh") is not None:
        wd = _wind_dir_label(snapshot.get("wind_direction_deg"))
        lvl = wind_level_kmh(snapshot.get("wind_speed_kmh"))
        wind_txt = " ".join(x for x in (wd, f"{lvl} 级" if lvl is not None else None) if x)
        if wind_txt:
            parts.append(wind_txt)
    if snapshot.get("humidity") is not None:
        parts.append(f"湿度 {_fmt(snapshot.get('humidity'))}%")
    when = f"{date_txt} {hhmm}".strip() or "所问时刻"
    prefix = "当前实况" if snapshot.get("is_forecast") is False else "所问时刻"
    if snapshot.get("is_forecast") is False:
        suffix = f"（{hhmm}）" if hhmm else ""
        return f"{prefix}{suffix}：{'，'.join(parts)}。"
    return f"{prefix}（{when}）：{'，'.join(parts)}。"


def _current_line(current: dict) -> str | None:
    if not isinstance(current, dict) or current.get("temperature_c") is None:
        return None
    label = current.get("label") or "未知天气"
    parts = [f"{label}，{_fmt(current.get('temperature_c'))}℃"]
    if current.get("feels_like_c") is not None:
        parts.append(f"体感 {_fmt(current.get('feels_like_c'))}℃")
    if current.get("humidity") is not None:
        parts.append(f"湿度 {_fmt(current.get('humidity'))}%")
    if current.get("wind_speed_kmh") is not None:
        wd = _wind_dir_label(current.get("wind_direction_deg"))
        lvl = wind_level_kmh(current.get("wind_speed_kmh"))
        wind_txt = " ".join(x for x in (wd, f"{lvl} 级" if lvl is not None else None) if x)
        if wind_txt:
            parts.append(wind_txt)
    if current.get("precipitation_probability") is not None:
        parts.append(f"降水概率 {_fmt(current.get('precipitation_probability'))}%")
    hhmm = current.get("time") or ""
    suffix = f"（{hhmm}）" if hhmm else ""
    return f"当前实况{suffix}：{'，'.join(parts)}。"


def _period_line(periods: list[dict]) -> str | None:
    if not periods:
        return None
    pieces: list[str] = []
    for p in periods:
        name = p.get("name") or ""
        label = p.get("label") or ""
        rng = _range(p.get("temperature_min_c"), p.get("temperature_max_c"))
        prob = p.get("precipitation_probability")
        seg = f"{name} {label}".strip()
        if rng:
            seg += f" {rng}"
        if prob is not None:
            seg += f"（降水概率 {_fmt(prob)}%）"
        pieces.append(seg)
    return "分时：" + "；".join(pieces) + "。"


def render_report(
    report: dict,
    *,
    snapshot: dict | None = None,
    at_specified: bool = False,
    now: datetime | None = None,
) -> str:
    """把 `get_day_report()` 渲染成一段中文天气回复（含数据来源与获取时间）。"""
    if not isinstance(report, dict) or not report:
        return "未获取到天气数据，请稍后再试。"

    date = str(report.get("date") or "")
    day_label = report.get("day_label") or (report.get("weekday_label") or "")
    label = report.get("label") or label_for_code(report.get("weather_code"))
    temp_rng = _range(report.get("temperature_min_c"), report.get("temperature_max_c"))
    feels_rng = _range(report.get("feels_like_min_c"), report.get("feels_like_max_c"))
    prob = report.get("precipitation_probability")
    wind_txt = ""
    if report.get("wind_direction_label") or report.get("wind_level") is not None:
        pieces = []
        if report.get("wind_direction_label"):
            pieces.append(str(report["wind_direction_label"]))
        if report.get("wind_level") is not None:
            pieces.append(f"{_fmt(report['wind_level'])} 级")
        wind_txt = " ".join(pieces)

    head = [f"武汉 · {day_label}（{_mm_dd(date)}）{label}"]
    if temp_rng:
        head.append(temp_rng)
    if feels_rng:
        head.append(f"体感 {feels_rng}")
    if prob is not None:
        head.append(f"降水概率 {_fmt(prob)}%")
    if wind_txt:
        head.append(wind_txt)
    if report.get("humidity") is not None:
        head.append(f"湿度 {_fmt(report['humidity'])}%")
    if report.get("uv_index") is not None:
        head.append(f"紫外线指数 {_fmt(report['uv_index'])}")
    if report.get("aqi") is not None:
        aq_label = report.get("aqi_label") or _aqi_label(report.get("aqi")) or ""
        head.append(f"空气质量{aq_label}（AQI {_fmt(report['aqi'])}）")

    lines: list[str] = ["，".join(head) + "。"]

    # 明确问"现在/某时刻"时，给出对应时刻的快照；否则今天给当前实况
    point = None
    if snapshot and at_specified:
        point = _snapshot_point_line(snapshot)
    elif report.get("current"):
        point = _current_line(report["current"])
    if point:
        lines.append(point)

    p_line = _period_line(report.get("periods") or [])
    if p_line:
        lines.append(p_line)

    if report.get("sunrise") or report.get("sunset"):
        sun = []
        if report.get("sunrise"):
            sun.append(f"日出 {report['sunrise']}")
        if report.get("sunset"):
            sun.append(f"日落 {report['sunset']}")
        lines.append("，".join(sun) + "。")

    advice = weather_advice(_report_weather_view(report), report)
    if advice:
        lines.append("建议：" + "；".join(advice) + "。")

    source = report.get("source") or "open-meteo"
    fetched_at = str(report.get("fetched_at") or "")
    fetched_txt = ""
    if len(fetched_at) >= 16:
        fetched_txt = f"；获取时间 {fetched_at[:10]} {fetched_at[11:16]}（北京时间）"
    if report.get("aqi") is not None:
        source_name = "Open-Meteo 天气预报与空气质量接口"
    else:
        source_name = "Open-Meteo 天气预报接口"
    lines.append(f"数据来源：{source_name}（{source}）{fetched_txt}。")

    if report.get("is_forecast"):
        lines.append("以上为预报数据，天气可能变化，出行前请以最新信息为准。")
    else:
        lines.append("以上为实况与当日预报数据，天气可能变化，出行前请以最新信息为准。")
    return "\n".join(lines)


__all__ = ["weather_advice", "render_report", "condition_for_code", "label_for_code"]
