"""事实包 → 人话（v0.3 天气感知 · 三校区 · 多候选）。

输入是契约 v0.2 的 PlannerResponse（+ 可选 weather 快照 / 天气日报），输出：
    {"text", "mode": "template"|"template-fallback", "warnings": [...]}

回复结构（规范 §5.1）：
  1. 天气一句 + 对行程的影响（用 response.weather.impacts/label，不编造）
  2. 【推荐】{title}：{depart} 出发 → {arrive} 到，全程…，步行…米
  3. 路线节点（path.waypoints）
  4. 分步导航（walk leg 的 steps.instruction；候车/乘车描述）
  5. 准时信息（deadline → 最晚出发 + 准时概率；无 deadline → 预计到达）
  6. 备选路线 1–3 条 + 差异
  7. 为什么推荐（score breakdown / reasons）
  8. 天气建议与数据说明
  9. 诚实声明（unverified_conditions / 时刻表 L0 / 无实时；不写死"纯步行 L1"）

渲染后必须过 `validate_text()`：禁用词、时间、日期、分钟/米/℃/%/AQI/风速等级、
地名与路名都要能在事实包里找到出处；不通过就退回极简模板（模板同样只复述事实）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from . import places
from .weather_reply import weather_advice

FORBIDDEN = (
    "保证", "一定能", "肯定能", "准时到达", "绝对方", "绝对", "必定", "百分百", "包准", "铁定",
)

_MODE_TXT = {"walk": "步行", "campus_bus": "乘车", "wait": "候车"}


# ---------------------------------------------------------------------------
# 格式化小工具
# ---------------------------------------------------------------------------


def _hhmm(iso: Any) -> str:
    if not iso:
        return "—"
    text = str(iso)
    if len(text) >= 16 and text[10] in ("T", " "):
        return text[11:16]
    return text


def _date_cn(iso: Any) -> str:
    text = str(iso or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if not m:
        return ""
    return f"{int(m.group(2))}月{int(m.group(3))}日"


def _when(iso: Any) -> str:
    """ISO 时间 → '12月20日 08:00'；不可解析返回 ''。"""
    text = str(iso or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", text)
    if not m:
        return ""
    return f"{int(m.group(2))}月{int(m.group(3))}日 {m.group(4)}:{m.group(5)}"


def _arrive_txt(summary: dict) -> str:
    """到达时刻；跨天时加"次日"，避免 23:29 → 00:10 看起来像倒流。"""
    arr = _hhmm(summary.get("arrive_at"))
    dep_raw = str(summary.get("depart_at") or "")
    arr_raw = str(summary.get("arrive_at") or "")
    if len(dep_raw) >= 10 and len(arr_raw) >= 10 and arr_raw[:10] > dep_raw[:10]:
        return f"次日 {arr}"
    return arr


def _num_txt(value: Any, digits: int = 2) -> str:
    if value is None or isinstance(value, bool):
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:.{digits}f}".rstrip("0").rstrip(".")


def _pct(prob: Any) -> str:
    """准时概率 → 百分比文本：至少 1 位小数；0.995→99.5%，只有 1.0 才显示 100%。"""
    try:
        p = float(prob)
    except (TypeError, ValueError):
        return "未知"
    if p >= 1.0:
        return "100%"
    if p <= 0.0:
        return "0.0%"
    return f"{p * 100:.1f}%"


def _pct_num(prob: Any) -> float | None:
    """与 _pct 完全一致的概率数值（供事实校验白名单使用）。"""
    try:
        p = float(prob)
    except (TypeError, ValueError):
        return None
    if p >= 1.0:
        return 100.0
    return round(max(p, 0.0) * 100, 1)


def _sentence(text: Any) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    return s if s[-1] in "。！？!?" else s + "。"


def _name(place: Any) -> str:
    if not isinstance(place, dict):
        return ""
    return str(place.get("name") or place.get("node_id") or "")


# ---------------------------------------------------------------------------
# 事实包 + 校验白名单
# ---------------------------------------------------------------------------


@dataclass
class Facts:
    response: dict
    journeys: list[dict] = field(default_factory=list)
    best: dict | None = None
    fastest_partial: dict | None = None
    weather: dict | None = None
    weather_report: dict | None = None
    weather_status: str = "ok"
    error: dict | None = None
    status: str = "OK"
    allowed_text: str = ""
    allowed_times: set = field(default_factory=set)
    allowed_dates: set = field(default_factory=set)       # {(month, day)}
    allowed_iso_dates: set = field(default_factory=set)
    allowed_minutes: set = field(default_factory=set)
    allowed_meters: set = field(default_factory=set)
    allowed_temps: set = field(default_factory=set)
    allowed_percents: set = field(default_factory=set)
    allowed_aqi: set = field(default_factory=set)
    allowed_uv: set = field(default_factory=set)
    allowed_wind_levels: set = field(default_factory=set)
    allowed_mm: set = field(default_factory=set)
    known_places: list[str] = field(default_factory=list)
    known_roads: list[str] = field(default_factory=list)

    @property
    def data_freshness(self) -> dict:
        return self.response.get("data_freshness") or {}

    @property
    def route_journey(self) -> dict | None:
        return self.best or self.fastest_partial

    @property
    def weather_used(self) -> bool:
        derived = self.response.get("weather") or {}
        return bool(self.weather) and bool(derived.get("provided"))


def _add_num(target: set, value: Any) -> None:
    if value is None or isinstance(value, bool):
        return
    try:
        num = float(value)
    except (TypeError, ValueError):
        return
    if num == num and num not in (float("inf"), float("-inf")):
        target.add(round(num, 4))


def _nums(pattern: str, text: str) -> set:
    out: set = set()
    for raw in re.findall(pattern, text):
        _add_num(out, raw)
    return out


def _walk_all(node: Any, visit) -> None:
    if isinstance(node, dict):
        for v in node.values():
            _walk_all(v, visit)
    elif isinstance(node, list):
        for v in node:
            _walk_all(v, visit)
    else:
        visit(node)


def _prepare_validation(facts: Facts) -> None:
    response = facts.response or {}
    all_journeys = list(facts.journeys)
    if facts.fastest_partial is not None and facts.fastest_partial not in all_journeys:
        all_journeys.append(facts.fastest_partial)

    extra = [facts.weather or {}, facts.weather_report or {}]
    allowed_text = json.dumps(response, ensure_ascii=False, default=str)
    for item in extra:
        allowed_text += "\n" + json.dumps(item, ensure_ascii=False, default=str)
    facts.allowed_text = allowed_text

    # --- 时间（HH:MM）---
    times = set(re.findall(r"(?<!\d)(\d{1,2}:\d{2})(?!\d)", allowed_text))
    for j in all_journeys:
        s = j.get("summary") or {}
        for key in ("depart_at", "arrive_at"):
            h = _hhmm(s.get(key))
            if h and h != "—":
                times.add(h)
        ot = j.get("on_time") or {}
        for key in ("deadline", "latest_depart_at"):
            h = _hhmm(ot.get(key))
            if h and h != "—":
                times.add(h)
        for leg in j.get("legs") or []:
            for key in ("start_at", "end_at"):
                h = _hhmm(leg.get(key))
                if h and h != "—":
                    times.add(h)
    facts.allowed_times = times

    # --- 日期 ---
    iso_dates = set(re.findall(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", allowed_text))
    monthdays = {(int(m), int(d)) for m, d in re.findall(r"(\d{1,2})月(\d{1,2})[日号]", allowed_text)}
    for ymd in list(iso_dates):
        try:
            _, m, d = ymd.split("-")
            monthdays.add((int(m), int(d)))
        except ValueError:
            pass
    if facts.weather and facts.weather.get("valid_at"):
        v = str(facts.weather["valid_at"])
        iso_dates.add(v[:10])
    report = facts.weather_report or {}
    if report.get("date"):
        iso_dates.add(str(report["date"]))
        try:
            _, m, d = str(report["date"]).split("-")
            monthdays.add((int(m), int(d)))
        except ValueError:
            pass
    facts.allowed_iso_dates = iso_dates
    facts.allowed_dates = monthdays

    # --- 分钟 / 米 ---
    minutes = _nums(r"(\d+(?:\.\d+)?)\s*分钟", allowed_text)
    meters = _nums(r"(\d+(?:\.\d+)?)\s*米", allowed_text)
    for j in all_journeys:
        s = j.get("summary") or {}
        for key in ("total_minutes", "walk_minutes", "wait_minutes", "ride_minutes"):
            _add_num(minutes, s.get(key))
        _add_num(meters, s.get("walk_meters"))
        for leg in j.get("legs") or []:
            _add_num(minutes, leg.get("minutes"))
            _add_num(meters, leg.get("distance_m"))
            for st in leg.get("steps") or []:
                _add_num(minutes, st.get("minutes"))
                _add_num(meters, st.get("distance_m"))
    # 备选差异句里的差值也必须有出处（由事实包里的数字相减得到）
    if facts.best is not None:
        bs = facts.best.get("summary") or {}
        for alt in facts.journeys:
            if alt is facts.best:
                continue
            s = alt.get("summary") or {}
            for key in ("total_minutes", "walk_minutes", "wait_minutes", "ride_minutes"):
                a, b = s.get(key), bs.get(key)
                if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                    _add_num(minutes, abs(a - b))
            a, b = s.get("walk_meters"), bs.get("walk_meters")
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                _add_num(meters, abs(a - b))
    facts.allowed_minutes = minutes
    facts.allowed_meters = meters

    # --- 天气相关数字（温度 / 百分比 / AQI / UV / 风级 / 毫米）---
    temps = _nums(r"(-?\d+(?:\.\d+)?)\s*(?:℃|°C|度)", allowed_text)
    percents = _nums(r"(\d+(?:\.\d+)?)\s*%", allowed_text)
    aqi = _nums(r"AQI\s*(\d+)", allowed_text)
    uv = _nums(r"紫外线(?:指数)?\s*(\d+(?:\.\d+)?)", allowed_text)
    mm = _nums(r"(\d+(?:\.\d+)?)\s*毫米", allowed_text)
    wind_levels: set = set()

    w = facts.weather or {}
    for key in ("temperature_c", "feels_like_c"):
        _add_num(temps, w.get(key))
    for key in ("precipitation_probability", "humidity"):
        _add_num(percents, w.get(key))
    _add_num(aqi, w.get("aqi"))
    _add_num(uv, w.get("uv_index"))
    _add_num(mm, w.get("precipitation_mm"))
    if w.get("wind_speed_kmh") is not None:
        try:
            from .weather_client import wind_level_kmh

            _add_num(wind_levels, wind_level_kmh(w.get("wind_speed_kmh")))
        except Exception:  # pragma: no cover - 校验辅助，失败不影响渲染
            pass

    if report:
        for key in ("temperature_min_c", "temperature_max_c", "feels_like_c", "feels_like_min_c",
                    "feels_like_max_c", "temperature_c", "temperature_min_c"):
            _add_num(temps, report.get(key))
        for key in ("precipitation_probability", "humidity"):
            _add_num(percents, report.get(key))
        _add_num(aqi, report.get("aqi"))
        _add_num(uv, report.get("uv_index"))
        _add_num(mm, report.get("precipitation_mm"))
        _add_num(wind_levels, report.get("wind_level"))
        for period in report.get("periods") or []:
            for key in ("temperature_min_c", "temperature_max_c", "feels_like_min_c", "feels_like_max_c"):
                _add_num(temps, period.get(key))
            _add_num(percents, period.get("precipitation_probability"))
            if period.get("wind_speed_kmh") is not None:
                try:
                    from .weather_client import wind_level_kmh

                    _add_num(wind_levels, wind_level_kmh(period.get("wind_speed_kmh")))
                except Exception:  # pragma: no cover
                    pass
        for h in report.get("hourly") or []:
            for key in ("temperature_c", "feels_like_c"):
                _add_num(temps, h.get(key))
            _add_num(percents, h.get("precipitation_probability"))
            _add_num(uv, h.get("uv_index"))
        cur = report.get("current") or {}
        for key in ("temperature_c", "feels_like_c"):
            _add_num(temps, cur.get(key))
        for key in ("precipitation_probability", "humidity"):
            _add_num(percents, cur.get(key))
        if cur.get("wind_speed_kmh") is not None:
            try:
                from .weather_client import wind_level_kmh

                _add_num(wind_levels, wind_level_kmh(cur.get("wind_speed_kmh")))
            except Exception:  # pragma: no cover
                pass

    # 准时概率（百分比整数）也属于天气/事实数字
    for j in all_journeys:
        p = (j.get("on_time") or {}).get("probability")
        if isinstance(p, (int, float)):
            pv = _pct_num(p)
            if pv is not None:
                _add_num(percents, pv)

    facts.allowed_temps = temps
    facts.allowed_percents = percents
    facts.allowed_aqi = aqi
    facts.allowed_uv = uv
    facts.allowed_wind_levels = wind_levels
    facts.allowed_mm = mm

    # --- 地名 / 路名 ---
    try:
        facts.known_places = [a for a in places.all_aliases() if len(a) >= 3]
        facts.known_roads = [r for r in places.all_road_names() if len(r) >= 2]
    except places.PlacesError:
        facts.known_places = []
        facts.known_roads = []


def facts_from_response(
    response: dict,
    *,
    weather: dict | None = None,
    weather_report: dict | None = None,
    weather_status: str = "ok",
) -> Facts:
    """从 PlannerResponse（+ 天气）构建事实包；任何状态都返回 Facts（可能没有路线）。"""
    response = response if isinstance(response, dict) else {}
    journeys = [j for j in (response.get("journeys") or []) if isinstance(j, dict)]
    best: dict | None = None
    if journeys:
        best = next((j for j in journeys if j.get("is_best")), journeys[0])
    fp = response.get("fastest_partial")
    fastest_partial = fp if isinstance(fp, dict) else None

    facts = Facts(
        response=response,
        journeys=journeys,
        best=best,
        fastest_partial=fastest_partial,
        weather=weather if isinstance(weather, dict) else None,
        weather_report=weather_report if isinstance(weather_report, dict) else None,
        weather_status=weather_status or "ok",
        error=response.get("error") if isinstance(response.get("error"), dict) else None,
        status=str(response.get("status") or "OK"),
    )
    _prepare_validation(facts)
    return facts


# ---------------------------------------------------------------------------
# 天气 / 建议
# ---------------------------------------------------------------------------


def _weather_block(facts: Facts) -> tuple[str, list[str]]:
    """返回 (天气一句+影响, 天气建议列表)。"""
    derived = facts.response.get("weather") or {}
    if facts.weather_used:
        w = facts.weather or {}
        label = derived.get("label") or w.get("label") or "未知天气"
        valid_at = derived.get("valid_at") or w.get("valid_at") or ""
        when = _when(valid_at)
        head = f"天气：{label}" + (f"（{when}）" if when else "")
        if w.get("temperature_c") is not None:
            head += f"，{_num_txt(w.get('temperature_c'))}℃"
        if w.get("feels_like_c") is not None:
            head += f"，体感 {_num_txt(w.get('feels_like_c'))}℃"
        if w.get("precipitation_probability") is not None:
            head += f"，降水概率 {_num_txt(w.get('precipitation_probability'))}%"
        line = head + "。"
        impacts = [str(x) for x in (derived.get("impacts") or []) if str(x).strip()]
        # 兜底：planner 的 impacts 若漏了速度因子（factor≠1），用 response.weather 字段补一句，不编造
        factor = derived.get("walk_speed_factor")
        try:
            factor_num = float(factor) if factor is not None else None
        except (TypeError, ValueError):
            factor_num = None
        if factor_num is not None and abs(factor_num - 1.0) > 1e-9:
            if not any(("步行速度" in x) or ("×" in x) for x in impacts):
                impacts = [f"{label}：步行速度 ×{_num_txt(factor_num)}"] + [x for x in impacts if x != "无天气调整"]
        if not impacts:
            impacts = ["无天气调整"]
        line += "对行程的影响：" + "；".join(impacts) + "。"
        advice = weather_advice(w)
        return line, advice

    reason = {
        "failed": "实时天气获取失败",
        "disabled": "未启用天气查询",
    }.get(facts.weather_status, "")
    line = "天气：未获取到天气，按晴好天气估算" + (f"（{reason}）" if reason else "") + "。"
    return line, []


def _advice_line(facts: Facts, advice: list[str]) -> str:
    if advice:
        return "天气建议：" + "；".join(advice) + "。"
    if facts.weather_used:
        return ""
    return "天气建议：出行前请自行确认天气；本回复按晴好天气估算步行与候车。"


# ---------------------------------------------------------------------------
# 路线渲染
# ---------------------------------------------------------------------------


def _waypoints(journey: dict) -> list[str]:
    path = journey.get("path") or {}
    wps = [str(x) for x in (path.get("waypoints") or []) if str(x).strip()]
    if wps:
        return wps
    # 兜底：从 legs 的 from/to 名称拼（相邻去重）
    names: list[str] = []
    for leg in journey.get("legs") or []:
        for place in (leg.get("from"), leg.get("to")):
            nm = _name(place)
            if nm and (not names or names[-1] != nm):
                names.append(nm)
    return names


def _best_line(journey: dict) -> str:
    s = journey.get("summary") or {}
    title = journey.get("title") or "推荐路线"
    return (
        f"【推荐】{title}：{_hhmm(s.get('depart_at'))} 出发 → {_arrive_txt(s)} 到，"
        f"全程 {s.get('total_minutes', 0)} 分钟"
        f"（步行 {s.get('walk_minutes', 0)} 分钟 / 候车 {s.get('wait_minutes', 0)} 分钟 / 乘车 {s.get('ride_minutes', 0)} 分钟），"
        f"步行 {s.get('walk_meters', 0)} 米。"
    )


def _navigation_lines(journey: dict) -> list[str]:
    lines: list[str] = []
    step_no = 0
    leg_no = 0
    for leg in journey.get("legs") or []:
        if not isinstance(leg, dict):
            continue
        mode = leg.get("mode")
        frm = _name(leg.get("from"))
        to = _name(leg.get("to"))
        minutes = leg.get("minutes")
        if mode == "walk":
            leg_no += 1
            dist = leg.get("distance_m")
            head = f"步行段 {leg_no}：{frm} → {to}，约 {minutes} 分钟"
            if dist is not None:
                head += f"、{dist} 米"
            lines.append(head + "。")
            steps = [s for s in (leg.get("steps") or []) if isinstance(s, dict)]
            if steps:
                for st in steps:
                    step_no += 1
                    inst = str(st.get("instruction") or "").strip()
                    if not inst:
                        road = str(st.get("road_name") or "道路")
                        direction = str(st.get("direction") or "")
                        inst = (
                            f"沿{road}{('向' + direction) if direction else ''}步行约 "
                            f"{st.get('distance_m', 0)} 米"
                        )
                    lines.append(f"  {step_no}. {inst}")
            else:
                step_no += 1
                lines.append(f"  {step_no}. 从{frm}步行到{to}，约 {minutes} 分钟。")
        elif mode == "wait":
            note = str(leg.get("notes") or "").strip()
            if note:
                lines.append("候车：" + _sentence(note))
            else:
                lines.append(f"候车：在{frm}等 {minutes} 分钟，准备乘车。")
        elif mode == "campus_bus":
            vehicle = str(leg.get("vehicle") or "").strip()
            line_name = str(leg.get("line_name") or "校园巴士").strip()
            direction = str(leg.get("direction") or "").strip()
            prefix = line_name if (not vehicle or vehicle in line_name) else f"{vehicle} {line_name}"
            dir_txt = f"（{direction}）" if direction else ""
            lines.append(f"乘车：乘{prefix}{dir_txt} {minutes} 分钟，从{frm}到{to}。")
            note = str(leg.get("notes") or "").strip()
            if note:
                lines.append("  说明：" + _sentence(note))
        else:
            note = str(leg.get("notes") or "").strip()
            lines.append(_sentence(f"其他路段（{mode}）：{note}" if note else f"其他路段（{mode}）"))
    return lines


def _on_time_lines(journey: dict) -> list[str]:
    ot = journey.get("on_time") or {}
    s = journey.get("summary") or {}
    level = ot.get("level") or "unknown"
    p = ot.get("probability")
    deadline = ot.get("deadline")
    latest = ot.get("latest_depart_at")
    p_txt = _pct(p) if p is not None else "未知"
    lines: list[str] = []

    if deadline:
        dl = _hhmm(deadline)
        if level == "safe":
            if latest:
                lines.append(
                    f"准时信息：最晚 {_hhmm(latest)} 出发，按 p90 估算能赶上（准时概率 {p_txt}；截止 {dl}）。"
                )
            else:
                lines.append(f"准时信息：按 p90 估算能赶上 {dl} 前到达（准时概率 {p_txt}）。")
        elif level == "tight":
            if latest:
                lines.append(
                    f"准时信息：时间偏紧，最晚 {_hhmm(latest)} 出发，按 p90 估算准时概率 {p_txt}（截止 {dl}），建议尽早出发。"
                )
            else:
                lines.append(f"准时信息：时间偏紧，按 p90 估算准时概率 {p_txt}（截止 {dl}），建议尽早出发。")
        elif level == "late":
            if latest:
                lines.append(
                    f"准时信息：按当前条件预计会迟到（准时概率 {p_txt}）；最晚 {_hhmm(latest)} 出发才可能赶上 {dl} 前到达。"
                )
            else:
                lines.append(f"准时信息：按当前条件预计会迟到（准时概率 {p_txt}），无法在 {dl} 前到达。")
        else:
            lines.append(f"准时信息：按 p90 估算（准时概率 {p_txt}；截止 {dl}）。")
    else:
        lines.append(f"预计 {_arrive_txt(s)} 到达。")

    assumptions = [str(a) for a in (ot.get("assumptions") or []) if str(a).strip()]
    if assumptions:
        lines.append("估算假设：" + "；".join(assumptions[:3]) + "。")
    return lines


def _diff_sentence(alt: dict, best: dict) -> str:
    a = alt.get("summary") or {}
    b = best.get("summary") or {}
    parts: list[str] = []

    def _int(v: Any, default: int = 0) -> int:
        try:
            return int(v)
        except (TypeError, ValueError):
            return default

    dt = _int(a.get("total_minutes")) - _int(b.get("total_minutes"))
    if dt < 0:
        parts.append(f"比推荐快 {-dt} 分钟")
    elif dt > 0:
        parts.append(f"比推荐慢 {dt} 分钟")
    else:
        parts.append("用时与推荐相同")

    dw = _int(a.get("walk_meters")) - _int(b.get("walk_meters"))
    if dw > 0:
        parts.append(f"多步行 {dw} 米")
    elif dw < 0:
        parts.append(f"少步行 {-dw} 米")
    else:
        parts.append("步行距离相同")

    dwait = _int(a.get("wait_minutes")) - _int(b.get("wait_minutes"))
    if dwait > 0:
        parts.append(f"多候车 {dwait} 分钟")
    elif dwait < 0 and _int(b.get("wait_minutes")) > 0:
        parts.append(f"少候车 {-dwait} 分钟")

    db = _int(a.get("boardings")) - _int(b.get("boardings"))
    if db != 0:
        parts.append(("多" if db > 0 else "少") + f"乘车 {abs(db)} 次")

    return "、".join(parts)


def _why_lines(facts: Facts) -> list[str]:
    best = facts.best
    if best is None:
        return []
    score = best.get("score") or {}
    reasons = [str(r).strip() for r in (score.get("reasons") or []) if str(r).strip()]
    lines = ["为什么推荐："]
    bd = score.get("breakdown") or {}
    total = score.get("total")
    n = len(facts.journeys)
    bits: list[str] = []
    if total is not None:
        bits.append(f"综合评分 {_num_txt(total)}")
    if bd:
        labels = (("time", "时间"), ("walk", "步行"), ("wait", "候车"), ("boarding", "乘车"), ("weather", "天气"))
        bits.append("分项：" + "、".join(f"{label} {_num_txt(bd.get(key))}" for key, label in labels if key in bd))
    if bits:
        tail = f"在 {n} 条候选中排第 1" if n > 1 else "是当前唯一的可行路线"
        lines.append(f"- {'，'.join(bits)}，{tail}。")
    for reason in reasons[:3]:
        lines.append(f"- {_sentence(reason)}")
    if not reasons:
        s = best.get("summary") or {}
        lines.append(
            f"- 全程 {s.get('total_minutes', 0)} 分钟，步行 {s.get('walk_minutes', 0)} 分钟、约 {s.get('walk_meters', 0)} 米。"
        )
    return lines


def _data_lines(facts: Facts) -> list[str]:
    journey = facts.route_journey
    parts: list[str] = []
    unverified = [str(x) for x in ((journey or {}).get("unverified_conditions") or []) if str(x).strip()]
    if unverified:
        parts.extend(unverified)
    else:
        parts.append("步行耗时与公交班次按 OSM 距离/时刻表估算，未经实地实测")
    parts.append("当前无实时车辆到站数据，结论基于时刻表与估算")
    gv = facts.data_freshness.get("graph_version")
    if gv:
        parts.append(f"路线与路名基于 OpenStreetMap 数据（图版本 {gv}）")
    conf = (journey or {}).get("confidence")
    if conf:
        parts.append(f"路线置信度 {conf}")
    if facts.weather_used:
        w = facts.weather or {}
        src = w.get("source") or facts.data_freshness.get("weather_source") or "open-meteo"
        fetched = _when(w.get("fetched_at"))
        parts.append(f"天气数据来自 {src}" + (f"，获取于 {fetched}" if fetched else "") + "，预报可能变化")
    else:
        parts.append("天气按晴好天气估算")
    return ["数据说明：" + "；".join(parts) + "。"]


def _render_ok(facts: Facts) -> str:
    best = facts.best or {}
    weather_line, advice = _weather_block(facts)
    lines: list[str] = [weather_line, _best_line(best)]

    wps = _waypoints(best)
    lines.append("路线节点：" + (" → ".join(wps) if wps else "暂无") + "。")

    lines.append("分步导航：")
    nav = _navigation_lines(best)
    lines.extend(nav if nav else ["  暂无分步导航信息。"])

    lines.extend(_on_time_lines(best))

    alts = [j for j in facts.journeys if j is not best][:3]
    if alts:
        lines.append("备选路线：")
        for alt in alts:
            s = alt.get("summary") or {}
            lines.append(
                f"- 备选：{alt.get('title') or '备选路线'}，{_hhmm(s.get('depart_at'))}→{_arrive_txt(s)}，"
                f"{s.get('total_minutes', 0)} 分钟，步行 {s.get('walk_meters', 0)} 米；"
                f"与推荐相比：{_diff_sentence(alt, best)}。"
            )
        if len(facts.journeys) - 1 > 3:
            lines.append(f"（另有 {len(facts.journeys) - 4} 条备选未列出。）")
    else:
        modes = best.get("modes") or []
        mode_txt = "纯步行" if modes == ["walk"] else ("含乘车" if "campus_bus" in modes else "")
        lines.append(
            "备选路线：当前只找到这一条可行路线" + (f"（{mode_txt}）" if mode_txt else "") + "，没有其他备选。"
        )

    lines.extend(_why_lines(facts))

    advice_line = _advice_line(facts, advice)
    if advice_line:
        lines.append(advice_line)

    lines.extend(_data_lines(facts))
    return "\n".join(lines)


def _render_failure(facts: Facts) -> str:
    weather_line, advice = _weather_block(facts)
    err = facts.error or {}
    status = facts.status
    message = str(err.get("message") or "").strip().rstrip("。")
    hint = str(err.get("hint") or "").strip().rstrip("。")
    fp = facts.fastest_partial
    lines: list[str] = [weather_line]

    if fp is not None:
        lines.append("未能按时到达：" + _sentence(message or "截止时间前没有可行路线"))
        s = fp.get("summary") or {}
        lines.append(
            f"最快方案：{fp.get('title') or '最快路线'}，{_hhmm(s.get('depart_at'))} 出发 → {_arrive_txt(s)} 到，"
            f"全程 {s.get('total_minutes', 0)} 分钟（步行 {s.get('walk_minutes', 0)} 分钟 / 候车 {s.get('wait_minutes', 0)} 分钟 / 乘车 {s.get('ride_minutes', 0)} 分钟），"
            f"步行 {s.get('walk_meters', 0)} 米。"
        )
        wps = _waypoints(fp)
        if wps:
            lines.append("路线节点：" + " → ".join(wps) + "。")
        lines.append("分步导航：")
        nav = _navigation_lines(fp)
        lines.extend(nav if nav else ["  暂无分步导航信息。"])
        lines.extend(_on_time_lines(fp))
        lines.append("建议：提前出发或改乘更早的班次；如果时间无法调整，可考虑其他出行方式或放宽到达时间。")
    elif status == "INVALID_REQUEST":
        lines.append("无法规划这条路线：" + _sentence(message or "请求不合法"))
        if hint:
            lines.append("提示：" + _sentence(hint))
        lines.append("建议：请检查到达时间、起点和终点后重试（到达时间不能早于当前时间，起终点不能相同）。")
    elif status == "NO_ROUTE" or (status == "OK" and not facts.journeys):
        lines.append("没有找到可行路线：" + _sentence(message or "当前条件下没有候选路线"))
        if hint:
            lines.append("提示：" + _sentence(hint))
        lines.append("建议：请检查起点和终点名称，或换一种出行方式（如允许步行/乘车）后再试。")
    else:
        lines.append("路线规划服务暂时不可用：" + _sentence(message or "规划器内部错误"))
        if hint:
            lines.append("提示：" + _sentence(hint))
        lines.append("建议：请稍后重试。")

    advice_line = _advice_line(facts, advice)
    if advice_line:
        lines.append(advice_line)
    if facts.route_journey is not None or status in ("NO_ROUTE", "INVALID_REQUEST"):
        lines.extend(_data_lines(facts))
    return "\n".join(lines)


def _fallback(facts: Facts) -> str:
    """极简事实模板：校验不通过时的退路，只复述事实包里的字段。"""
    lines: list[str] = []
    j = facts.route_journey
    if j:
        s = j.get("summary") or {}
        lines.append(
            f"{j.get('title') or '路线'}：{_hhmm(s.get('depart_at'))} 出发 → {_hhmm(s.get('arrive_at'))} 到，"
            f"全程 {s.get('total_minutes', 0)} 分钟，步行 {s.get('walk_meters', 0)} 米。"
        )
        wps = _waypoints(j)
        if wps:
            lines.append("路线节点：" + " → ".join(wps) + "。")
    err = facts.error or {}
    if facts.status != "OK" and err.get("message"):
        lines.append(_sentence(err.get("message")))
    if facts.weather_used:
        derived = facts.response.get("weather") or {}
        lines.append(f"天气：{derived.get('label') or (facts.weather or {}).get('label') or '未知天气'}。")
    else:
        lines.append("天气：未获取到天气，按晴好天气估算。")
    lines.append("当前无实时车辆到站数据，结论基于时刻表与估算。")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 对外：render / validate_text
# ---------------------------------------------------------------------------


def render(
    response: dict,
    *,
    weather: dict | None = None,
    weather_report: dict | None = None,
    weather_status: str = "ok",
) -> dict:
    """渲染完整回复。输入 PlannerResponse（+ 可选天气快照/日报）。"""
    facts = facts_from_response(
        response, weather=weather, weather_report=weather_report, weather_status=weather_status
    )
    if facts.status == "OK" and facts.journeys:
        text = _render_ok(facts)
    else:
        text = _render_failure(facts)
    problems = validate_text(text, facts)
    if problems:
        fallback = _fallback(facts)
        fb_problems = validate_text(fallback, facts)
        return {
            "text": fallback,
            "mode": "template-fallback",
            "warnings": problems + [f"fallback:{p}" for p in fb_problems],
        }
    return {"text": text, "mode": "template", "warnings": []}


def _in_numeric(raw: Any, allowed: set, tol: float = 0.06) -> bool:
    try:
        num = float(raw)
    except (TypeError, ValueError):
        return False
    for a in allowed:
        try:
            if abs(float(a) - num) <= tol:
                return True
        except (TypeError, ValueError):
            continue
    return False


def validate_text(text: str, facts: Facts | dict) -> list[str]:
    """校验文本里的事实是否都有出处。返回问题列表（空 = 通过）。

    检查项：禁用词；HH:MM；日期；分钟/米/℃/%/AQI/紫外线/风级/毫米 的数字；
    图上的地名与路名（出现即必须在事实包里出现过）。
    允许 weather 里的温度、降水概率、AQI、湿度、UV 等数字（它们属于事实包）。
    """
    if isinstance(facts, dict):
        facts = facts_from_response(facts)
    if not isinstance(facts, Facts):  # pragma: no cover - 防御
        return ["事实包类型不正确"]
    problems: list[str] = []
    if not text:
        return ["回复为空"]

    for word in FORBIDDEN:
        if word in text:
            problems.append(f"出现禁用词「{word}」")

    for hhmm in sorted(set(re.findall(r"(?<!\d)(\d{1,2}:\d{2})(?!\d)", text))):
        if hhmm not in facts.allowed_times:
            problems.append(f"出现事实包之外的时间 {hhmm}")

    for m, d in re.findall(r"(\d{1,2})月(\d{1,2})[日号]", text):
        if (int(m), int(d)) not in facts.allowed_dates:
            problems.append(f"出现事实包之外的日期 {m}月{d}日")

    for iso in re.findall(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", text):
        if iso not in facts.allowed_iso_dates:
            problems.append(f"出现事实包之外的日期 {iso}")

    unit_checks = (
        (r"(\d+(?:\.\d+)?)\s*分钟", facts.allowed_minutes, "分钟"),
        (r"(\d+(?:\.\d+)?)\s*米", facts.allowed_meters, "米"),
        (r"(-?\d+(?:\.\d+)?)\s*(?:℃|°C|度)", facts.allowed_temps, "温度"),
        (r"(\d+(?:\.\d+)?)\s*%", facts.allowed_percents, "%"),
        (r"AQI\s*(\d+)", facts.allowed_aqi, "AQI"),
        (r"紫外线(?:指数)?\s*(\d+(?:\.\d+)?)", facts.allowed_uv, "紫外线指数"),
        (r"(\d+(?:\.\d+)?)\s*级", facts.allowed_wind_levels, "风力等级"),
        (r"(\d+(?:\.\d+)?)\s*毫米", facts.allowed_mm, "毫米"),
    )
    for pattern, allowed, label in unit_checks:
        seen: set[str] = set()
        for raw in re.findall(pattern, text):
            if raw in seen:
                continue
            seen.add(raw)
            if not _in_numeric(raw, allowed):
                problems.append(f"出现事实包之外的{label}数字 {raw}")

    allowed_text = facts.allowed_text
    for name in facts.known_places:
        if name in text and name not in allowed_text:
            problems.append(f"出现事实包之外的地名「{name}」")
    for road in facts.known_roads:
        if road in text and road not in allowed_text:
            problems.append(f"出现事实包之外的路名「{road}」")

    return problems


__all__ = ["Facts", "FORBIDDEN", "facts_from_response", "render", "validate_text"]
