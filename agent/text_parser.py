"""自然语言 → 契约 v0.2 QueryRequest / 天气查询目标（三校区 v0.3）。

三条硬规则：
1. **只做理解，不做计算**：不猜路线、不估时间（时间是"理解用户说的时刻"，不是估算）。
2. **解析失败比解析错好**：拿不准就放进 `missing` / `ambiguous` / `time_in_past_today`，交给上层澄清。
3. **没有大模型也能跑**：规则解析；地点/别名全部来自 `data/graph.campus-mm.json`（places.py）。

输出 dict 主要字段：
    intent           route | weather | clarify
    query            契约 v0.2 request（不含 weather）；天气意图时为 {}
    weather_target   {"date": "YYYY-MM-DD", "at": ISO, "is_today": bool, "at_specified": bool}
    missing          缺失槽位（"origin"/"destination"）
    ambiguous        [{"slot","matched","candidates":[{"node_id","name"}]}]
    notes            解析说明（如"八点已过，按明天理解"）
    confidence       0–1
    raw_text         原文
    time_in_past_today  明确说"今天"且时刻已过 → 上层应澄清，不要悄悄改成明天
    same_place       起点 == 终点
    time             {"mode", "value"}（调试用副本）

兼容旧用法：`parse(text, now=...)` 返回 dict；`parsed["query"]` 仍是契约 request；
`needs_confirmation(parsed)` 判定是否需要澄清。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime, time as dtime, timedelta, timezone

from .places import display_name, resolve

TZ = timezone(timedelta(hours=8))

# 全角 -> 半角（数字、冒号、逗号、句点）
_FULLWIDTH = str.maketrans("０１２３４５６７８９：，．", "0123456789:,.")

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def _cn_to_int(text: str) -> int | None:
    """解析 0–99 的中文数字：八、十、十二、二十、二十三、零五。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text[0] in ("零", "〇"):
        if len(text) == 1:
            return 0
        return _cn_to_int(text[1:])
    if text == "十":
        return 10
    if "十" in text:
        left, _, right = text.partition("十")
        if right.startswith("十"):
            return None
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        if left and left not in _CN_DIGITS:
            return None
        if right and right not in _CN_DIGITS:
            return None
        return tens * 10 + ones
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    return None


_NUM = r"[0-9零〇一二两三四五六七八九十]{1,3}"

# 相对时间
_RE_IN_MINUTES = re.compile(rf"({_NUM})\s*分钟(?:之)?后")
_RE_HALF_HOUR = re.compile(r"半(?:个)?小时(?:之)?后")
_RE_IN_HOURS = re.compile(rf"({_NUM})\s*(?:个)?小时(?:之)?后")

# 绝对时刻："八点" / "8:30" / "8点15分" / "八点半" / "下午3点" / "晚上8点"
_RE_CLOCK = re.compile(
    r"(?P<period>凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|晚间)?\s*"
    rf"(?P<hour>{_NUM})\s*(?P<sep>[点时:])\s*"
    rf"(?:(?P<half>半)|(?P<minute>{_NUM})\s*分?)?"
)

# 日期词（长词优先；"今晚/明晚/明早"隐含时段）
_RE_DAY = re.compile(r"今天|今日|今晚|今早|今晨|明天|明日|明早|明晚|后天")
_RE_PERIOD = re.compile(r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|晚间")
_RE_NOW = re.compile(r"现在|马上|立刻|这就|即刻|当前|立马")

_DAY_OFFSET = {
    "今天": 0, "今日": 0, "今晚": 0, "今早": 0, "今晨": 0,
    "明天": 1, "明日": 1, "明早": 1, "明晚": 1,
    "后天": 2,
}
_DAY_IMPLICIT_PERIOD = {
    "今晚": "晚上", "明晚": "晚上",
    "今早": "早上", "今晨": "早上", "明早": "早上",
}
_DAY_CN = {"今天": "今天", "今日": "今天", "明天": "明天", "明日": "明天", "后天": "后天"}
_PERIOD_DEFAULT_HOUR = {
    "凌晨": 5, "清晨": 6, "早上": 8, "早晨": 8, "上午": 9, "中午": 12,
    "下午": 14, "傍晚": 18, "晚上": 19, "夜里": 21, "晚间": 19,
}

# 天气关键词（无起终点 + 命中 → weather；有起终点优先 route）
_WEATHER_RE = re.compile(
    r"天气|气温|温度|下雨|下雪|刮风|风大|冷不冷|热不热|带伞|空气质量|AQI|雾霾|"
    r"紫外线|晒不晒|适合出门|降雨|会不会下雨|有雨吗|降温|穿什么|冷吗|热吗|雨大不大|"
    r"雪大不大|风大不大",
    re.IGNORECASE,
)

# 偏好
_RE_FAST = re.compile(r"最快|快一点|快些|赶紧|赶时间|时间最短|用时最短|越快越好")
_RE_LEAST_WALK = re.compile(r"少走|少走路|少步行|近一点|近点|不想走|腿脚|别走太远|走最少|步行最少|少走点")
_RE_LEAST_TRANSFER = re.compile(r"不换乘|少换乘|直达|别换乘|换乘最少|不用换乘|少转车")

# 出行方式限制
_RE_WALK_ONLY = re.compile(
    r"只走路|只步行|纯步行|全程步行|步行过去|步行去|步行到|走过去|"
    r"不坐车|不坐叮叮车|不坐校车|不坐校园巴士|不想坐车|不想坐叮叮车|不要坐叮叮车|别坐叮叮车|"
    r"只用走的|走路过去|不乘叮叮车|不乘校车"
)
_RE_BUS_ONLY = re.compile(
    r"只坐车|只坐叮叮车|只坐校车|只坐校园巴士|只坐公交|只乘|只搭|"
    r"坐叮叮车|坐校车|坐校园巴士|想坐叮叮车|要坐叮叮车|要坐校车|乘叮叮车|乘校车|乘校园巴士|"
    r"坐车过去|坐车去|坐公交"
)

# 时段换算
_PERIOD_ORDINARY = {"清晨", "早上", "早晨", "上午"}
_PERIOD_AFTERNOON = {"下午", "傍晚"}


def normalize(text: str) -> str:
    text = text.translate(_FULLWIDTH)
    return re.sub(r"\s+", " ", text).strip()


def _iso(dt: datetime) -> str:
    return dt.astimezone(TZ).replace(microsecond=0).isoformat(timespec="seconds")


def _local_now(now: datetime | None) -> datetime:
    """统一成 +08:00 的 aware datetime；naive 视为北京时间（不依赖运行机器时区）。"""
    if now is None:
        return datetime.now(TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ)
    return now.astimezone(TZ)


def _apply_period(hour: int, period: str | None) -> int | None:
    """把 "下午3点" → 15、"晚上8点" → 20；不合法返回 None。"""
    if period is None:
        return hour if 0 <= hour <= 23 else None
    if period == "凌晨":
        if hour == 12:
            return 0
        return hour if 0 <= hour <= 11 else None
    if period in _PERIOD_ORDINARY:
        return hour if 0 <= hour <= 12 else None
    if period == "中午":
        if 1 <= hour <= 5:
            return hour + 12
        return hour if 6 <= hour <= 14 else None
    if period == "下午":
        if 1 <= hour <= 11:
            return hour + 12
        if hour == 12:
            return 12
        return hour if 13 <= hour <= 23 else None
    if period == "傍晚":
        if 1 <= hour <= 11:
            return hour + 12
        if hour == 12:
            return 12
        return hour if 13 <= hour <= 23 else None
    if period in ("晚上", "夜里", "晚间"):
        if hour == 12:
            return 0
        if 1 <= hour <= 11:
            return hour + 12
        return hour if hour == 0 or 13 <= hour <= 23 else None
    return hour if 0 <= hour <= 23 else None


@dataclass
class TimeInfo:
    at: datetime
    at_specified: bool = False           # 用户是否明确给了时刻 / "现在" / "N分钟后"
    relation: str | None = None          # arrive_by / depart_at / None
    clock_present: bool = False
    day_token: str = ""
    day_offset: int | None = None        # 0=今天 1=明天 2=后天；None=未说日期
    rolled: bool = False                 # 无日期且时刻已过 → 顺延明天
    time_in_past_today: bool = False     # 明确"今天"且时刻已过
    mode: str = "depart_now"
    value: str | None = None
    notes: list[str] = field(default_factory=list)


def _relation_after(text: str, end: int) -> str | None:
    """看时刻后面的词判断是"前到"（arrive_by）还是"出发"（depart_at）。"""
    suffix = text[end : end + 14]
    # "8点前到 / 8点之前要到达 / 8点前赶到"
    if re.match(r"\s*(?:之前|以前|前)\s*(?:(?:要|得|必须|需要|需|务必)\s*)?(?:到|到达|赶到|抵达|赶赴)", suffix):
        return "arrive_by"
    # "8点前出发" → 出发（不当作 arrive_by）
    if re.match(r"\s*(?:之前|以前|前)\s*(?:出发|动身|走|出门|启程)", suffix):
        return "depart_at"
    # "8点前" 后面直接结束/标点 → 按到达截止理解
    if re.match(r"\s*(?:之前|以前|前)\s*(?:[，,。.!！?？;；]|$)", suffix):
        return "arrive_by"
    # "8点出发 / 8点动身 / 8点走"
    if re.match(r"\s*(?:出发|动身|走|出门|启程)", suffix):
        return "depart_at"
    # "8点到 / 8点要到达 / 8点赶到"
    if re.match(r"\s*(?:(?:要|得|必须|需要|需)\s*)?(?:到|到达|赶到|抵达|赶赴)", suffix):
        return "arrive_by"
    return None


def _parse_time(norm: str, now: datetime) -> TimeInfo:
    """解析日期 / 时段 / 时刻 / 相对时间 / 现在；时间语义统一在这里。"""
    notes: list[str] = []
    day_match = _RE_DAY.search(norm)
    day_token = day_match.group(0) if day_match else ""
    day_offset = _DAY_OFFSET.get(day_token) if day_token else None
    explicit_day = day_offset is not None

    def combine(day: _date, hour: int, minute: int) -> datetime:
        return datetime.combine(day, dtime(hour=hour, minute=minute, second=0), tzinfo=TZ)

    # ---- 1) 相对时间：N分钟后 / 半小时后 / N小时后 ----
    m = _RE_IN_MINUTES.search(norm)
    if m:
        minutes = _cn_to_int(m.group(1))
        if minutes is not None and 0 <= minutes <= 24 * 60:
            at = (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
            notes.append(f"按 {minutes} 分钟后出发理解")
            return TimeInfo(
                at=at, at_specified=True, relation="depart_at", mode="depart_at",
                value=_iso(at), notes=notes, day_offset=day_offset, day_token=day_token,
            )
        notes.append("分钟数没说清楚")
    if _RE_HALF_HOUR.search(norm):
        at = (now + timedelta(minutes=30)).replace(second=0, microsecond=0)
        notes.append("按半小时后出发理解")
        return TimeInfo(
            at=at, at_specified=True, relation="depart_at", mode="depart_at",
            value=_iso(at), notes=notes, day_offset=day_offset, day_token=day_token,
        )
    m = _RE_IN_HOURS.search(norm)
    if m:
        hours = _cn_to_int(m.group(1))
        if hours is not None and 0 <= hours <= 24:
            at = (now + timedelta(hours=hours)).replace(second=0, microsecond=0)
            notes.append(f"按 {hours} 小时后出发理解")
            return TimeInfo(
                at=at, at_specified=True, relation="depart_at", mode="depart_at",
                value=_iso(at), notes=notes, day_offset=day_offset, day_token=day_token,
            )
        notes.append("小时数没说清楚")

    # ---- 2) 绝对时刻 ----
    clock = _RE_CLOCK.search(norm)
    clock_hour: int | None = None
    clock_minute = 0
    clock_end = 0
    if clock:
        raw_hour = _cn_to_int(clock.group("hour"))
        if clock.group("half"):
            minute = 30
        elif clock.group("minute") is not None:
            minute = _cn_to_int(clock.group("minute"))
        else:
            minute = 0
        period = clock.group("period")
        if period is None:
            period = _DAY_IMPLICIT_PERIOD.get(day_token)
        hour = _apply_period(raw_hour, period) if raw_hour is not None else None
        if hour is not None and minute is not None and 0 <= minute <= 59:
            clock_hour = hour
            clock_minute = minute
            clock_end = clock.end()
        else:
            notes.append("时间没说清楚（小时/分钟不合法）")

    explicit_period_match = _RE_PERIOD.search(norm)
    explicit_period = explicit_period_match.group(0) if explicit_period_match else None
    implicit_period = _DAY_IMPLICIT_PERIOD.get(day_token)
    period_for_default = explicit_period or implicit_period
    now_match = _RE_NOW.search(norm)

    # ---- 3) 有时刻：按"前到 / 出发 / 裸时刻"决定语义 ----
    if clock_hour is not None:
        relation = _relation_after(norm, clock_end)
        base_day = now.date() + timedelta(days=day_offset or 0)
        target = combine(base_day, clock_hour, clock_minute)
        hhmm = f"{clock_hour:02d}:{clock_minute:02d}"
        past_today = False
        rolled = False
        if explicit_day:
            if day_offset == 0 and target <= now:
                past_today = True
                notes.append(f"今天 {hhmm} 已经过了")
        else:
            if target <= now:
                target += timedelta(days=1)
                rolled = True
                notes.append(f"{hhmm} 今天已经过了，按明天 {hhmm} 理解，请确认")
        if relation == "arrive_by":
            mode = "arrive_by"
            if not explicit_day and rolled:
                notes.append(f"按明天 {hhmm} 前到达理解")
        elif relation == "depart_at":
            mode = "depart_at"
        else:
            mode = "depart_at"
            notes.append(f"没说明出发还是到达，按 {hhmm} 出发理解")
        return TimeInfo(
            at=target, at_specified=True, relation=relation or "depart_at",
            clock_present=True, day_token=day_token, day_offset=day_offset,
            rolled=rolled, time_in_past_today=past_today, mode=mode,
            value=_iso(target), notes=notes,
        )

    # ---- 4) 没有时刻：现在 / 仅日期 / 仅时段 / 什么都没说 ----
    if now_match and not explicit_day:
        at = now.replace(second=0, microsecond=0)
        return TimeInfo(
            at=at, at_specified=True, relation=None, mode="depart_now", value=None,
            notes=notes + ["按现在出发理解"], day_token=day_token, day_offset=day_offset,
        )

    if explicit_day or period_for_default:
        base_day = now.date() + timedelta(days=day_offset or 0)
        if explicit_day and day_offset == 0 and not period_for_default:
            # "今天"（无时刻/无时段）→ 现在出发
            at = now.replace(second=0, microsecond=0)
            return TimeInfo(
                at=at, at_specified=False, relation=None, mode="depart_now", value=None,
                notes=notes + ["只说了今天，没给具体时刻，按现在出发理解"],
                day_token=day_token, day_offset=0,
            )
        target: datetime
        if period_for_default:
            hour = _PERIOD_DEFAULT_HOUR.get(period_for_default, 8)
            target = combine(base_day, hour, 0)
        else:
            target = combine(base_day, now.hour, now.minute)
        if explicit_day and day_offset == 0 and target <= now:
            # "今天早上/今晚" 已过 → 今天已过（不自动顺延）
            return TimeInfo(
                at=target, at_specified=False, relation="depart_at", clock_present=False,
                day_token=day_token, day_offset=day_offset, rolled=False,
                time_in_past_today=True, mode="depart_at", value=_iso(target),
                notes=notes + [f"今天 {target.strftime('%H:%M')} 已经过了"],
            )
        hhmm = target.strftime("%H:%M")
        label = _DAY_CN.get(day_token, "明天" if day_offset == 1 else "后天" if day_offset == 2 else day_token)
        notes.append(f"没给具体时刻，按{label} {hhmm} 出发理解")
        return TimeInfo(
            at=target, at_specified=False, relation="depart_at", clock_present=False,
            day_token=day_token, day_offset=day_offset, mode="depart_at",
            value=_iso(target), notes=notes,
        )

    if now_match:
        at = now.replace(second=0, microsecond=0)
        return TimeInfo(
            at=at, at_specified=True, relation=None, mode="depart_now", value=None,
            notes=notes + ["按现在出发理解"],
        )

    # 什么都没说：默认现在出发
    at = now.replace(second=0, microsecond=0)
    return TimeInfo(
        at=at, at_specified=False, relation=None, mode="depart_now", value=None,
        notes=notes + ["没提到时间，默认按现在出发"],
    )


@dataclass
class ParseResult:
    text: str
    now: datetime = field(default_factory=lambda: datetime.now(TZ))
    intent: str = "clarify"
    origin: str | None = None
    destination: str | None = None
    time_mode: str = "depart_now"
    time_value: str | None = None
    preferences: list[str] = field(default_factory=list)
    include_modes: list[str] = field(default_factory=lambda: ["walk", "campus_bus"])
    weather_target: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    confidence: float = 0.0
    time_in_past_today: bool = False
    same_place: bool = False

    def to_query(self) -> dict:
        """契约 v0.2 request（不含 weather）。天气意图无路线请求 → {}。"""
        if self.intent == "weather":
            return {}
        query: dict = {
            "time": {"mode": self.time_mode, "value": self.time_value},
            "preferences": list(self.preferences),
            "options": {
                "max_candidates": 5,
                "include_modes": list(self.include_modes),
                "locale": "zh-CN",
            },
        }
        if self.origin:
            query["origin"] = {"node_id": self.origin, "name": display_name(self.origin)}
        if self.destination:
            query["destination"] = {"node_id": self.destination, "name": display_name(self.destination)}
        return query

    def to_weather_query(self) -> dict:
        """天气意图的查询目标（date / at / is_today / at_specified）。"""
        return dict(self.weather_target)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "query": self.to_query(),
            "weather_target": self.to_weather_query(),
            "missing": self.missing,
            "ambiguous": self.ambiguous,
            "confidence": self.confidence,
            "notes": self.notes,
            "raw_text": self.text,
            "time_in_past_today": bool(self.time_in_past_today),
            "same_place": bool(self.same_place),
            "time": {"mode": self.time_mode, "value": self.time_value},
            "time_mode": self.time_mode,
            "time_value": self.time_value,
        }


def _slot_hint(norm: str, hit) -> tuple[bool, bool, bool, bool]:
    """返回 (origin_strong, origin_loose, dest_strong, dest_loose)。"""
    before = norm[max(0, hit.start - 6) : hit.start]
    after = norm[hit.end : hit.end + 7]
    origin_strong = bool(re.search(r"(?:从|由|自)\s*$", before)) or bool(
        re.match(r"\s*(?:出发|动身|启程|起点)", after)
    )
    origin_loose = origin_strong or bool(re.search(r"(?:我在|我现在在|现在在|在|于)\s*$", before))
    dest_strong = bool(
        re.search(r"(?:到|去|往|回|至|抵达|到达|前往|想去|要去|回到|赶来|赶到)\s*$", before)
    ) or bool(re.match(r"\s*(?:怎么走|怎么去|怎么到|怎么回|如何走|如何到|路线|终点|目的地)", after))
    return origin_strong, origin_loose, dest_strong, dest_strong


def _assign_slots(norm: str, hits: list, result: ParseResult) -> None:
    """按"从/到/去/回/我在/怎么走…"把地名出现分到起点/终点，不靠出现顺序硬猜。"""
    hints = [_slot_hint(norm, h) for h in hits]
    origin_idx: int | None = None
    dest_idx: int | None = None

    for i, h in enumerate(hints):
        if h[0]:
            origin_idx = i
            break
    for i, h in enumerate(hints):
        if h[2]:
            dest_idx = i  # 多个"到/去"取最后一个（"从A到B再到C"→终点 C）

    if origin_idx is None and dest_idx is None:
        if len(hits) >= 2:
            origin_idx, dest_idx = 0, 1
            result.notes.append("起终点顺序按“先起点后终点”理解")
        else:
            # 单地点：有"我在/在"→起点，否则按起点处理（缺终点）
            origin_idx = 0
    elif origin_idx is None:
        for i in range(len(hits)):
            if i != dest_idx and hints[i][1]:
                origin_idx = i
                break
        if origin_idx is None:
            origin_idx = next((i for i in range(len(hits)) if i != dest_idx), None)
    elif dest_idx is None:
        for i in range(len(hits)):
            if i != origin_idx and hints[i][3]:
                dest_idx = i
                break
        if dest_idx is None:
            dest_idx = next((i for i in range(len(hits)) if i != origin_idx), None)

    origin_hit = hits[origin_idx] if origin_idx is not None else None
    dest_hit = hits[dest_idx] if dest_idx is not None else None
    used = {origin_idx, dest_idx}

    def add_ambiguity(slot: str, hit) -> None:
        if hit is None or not hit.ambiguous:
            return
        result.ambiguous.append(
            {
                "slot": slot,
                "matched": hit.matched,
                "candidates": [{"node_id": c, "name": display_name(c)} for c in hit.candidates],
            }
        )

    if origin_hit is not None:
        result.origin = origin_hit.node_id
        add_ambiguity("origin", origin_hit)
    if dest_hit is not None:
        result.destination = dest_hit.node_id
        add_ambiguity("destination", dest_hit)

    if len(hits) - len(used) > 0:
        extras = [h.matched for i, h in enumerate(hits) if i not in used]
        result.notes.append("识别到多个地点，只取起点和终点；未采用：" + "、".join(extras))
    if origin_hit is not None and dest_hit is not None and origin_hit.node_id == dest_hit.node_id:
        result.same_place = True
        result.notes.append("起点和终点相同")


def parse(text: str, now: datetime | None = None) -> dict:
    """自然语言 → 意图 + 契约 request / 天气目标。固定时间请传 `now`。"""
    local_now = _local_now(now)
    norm = normalize(text)
    result = ParseResult(text=text, now=local_now, weather_target={})

    hits = resolve(norm)
    has_weather_kw = bool(_WEATHER_RE.search(norm))
    hints = [_slot_hint(norm, h) for h in hits]
    any_strong_route = any(h[0] or h[2] for h in hints)

    # ---- 意图 ----
    if len(hits) >= 2:
        intent = "route"
    elif has_weather_kw and not any_strong_route:
        intent = "weather"
    elif hits:
        intent = "route"
    elif has_weather_kw:
        intent = "weather"
    else:
        intent = "clarify"
    result.intent = intent

    # ---- 时间（所有意图都解析；天气意图用它定 weather_target）----
    info = _parse_time(norm, local_now)
    result.notes.extend(n for n in info.notes if n not in result.notes)

    is_today = info.at.date() == local_now.date()
    result.weather_target = {
        "date": info.at.date().isoformat(),
        "at": _iso(info.at),
        "is_today": bool(is_today),
        "at_specified": bool(info.at_specified),
    }

    # ---- 天气意图：不做路线槽位；问句里的单个地点不当作起终点 ----
    if intent == "weather":
        # 未指定时刻的未来日期天气问句（"明天会下雨吗"）：at 取当天 08:00 这个“白天代表时刻”，
        # 不用“现在几点就明天几点”的出发时刻语义；at_specified=False，渲染仍以日报为主。
        period_present = bool(_RE_PERIOD.search(norm)) or info.day_token in _DAY_IMPLICIT_PERIOD
        if not info.at_specified and info.day_offset and info.day_offset > 0 and not period_present:
            canonical = info.at.replace(hour=8, minute=0, second=0, microsecond=0)
            result.weather_target = {
                "date": canonical.date().isoformat(),
                "at": _iso(canonical),
                "is_today": bool(canonical.date() == local_now.date()),
                "at_specified": False,
            }
        result.missing = []
        result.ambiguous = []
        result.time_mode = "depart_now"
        result.time_value = None
        result.time_in_past_today = False
        result.same_place = False
        # 天气问句不关心"出发/到达"，去掉路线语义的时间说明，保留日期/时刻含义
        result.notes = [n for n in result.notes if ("出发" not in n and "到达" not in n and "已过" not in n)]
        result.notes.append("识别为天气查询（未提供起点和终点）")
        result.confidence = 0.95 if has_weather_kw else 0.8
        # 偏好/方式对天气问题无意义，保持默认
        return result.to_dict()

    # ---- 路线 / 澄清：分配起终点 ----
    if hits:
        _assign_slots(norm, hits, result)
        if intent == "clarify" and result.origin is None and result.destination is None:
            intent = "route"
            result.intent = "route"
    if result.origin is None:
        result.missing.append("origin")
    if result.destination is None:
        result.missing.append("destination")
    if intent == "clarify":
        result.notes.append("没听出起点和终点，请按“从A到B”告诉我")

    # ---- 时间落槽位 ----
    result.time_mode = info.mode
    result.time_value = info.value
    result.time_in_past_today = bool(info.time_in_past_today) if intent == "route" else False
    if intent == "route":
        if result.time_in_past_today:
            result.notes.append("今天该时刻已过：不会自动改成明天，请确认")
        if info.mode == "depart_now":
            result.time_value = None

    # ---- 偏好（契约只接受 1 项）----
    prefs: list[str] = []
    if _RE_FAST.search(norm):
        prefs.append("fastest")
    if _RE_LEAST_WALK.search(norm):
        prefs.append("least_walk")
    if _RE_LEAST_TRANSFER.search(norm):
        prefs.append("least_transfer")
    result.preferences = prefs[:1]
    if len(prefs) > 1:
        result.notes.append("检测到多个偏好，按契约只取第一个：" + prefs[0])

    # ---- 出行方式限制（先判断"只走路"，避免"不坐叮叮车"被"坐叮叮车"误判）----
    if _RE_WALK_ONLY.search(norm):
        result.include_modes = ["walk"]
        result.notes.append("按只步行理解（不坐车）")
    elif _RE_BUS_ONLY.search(norm):
        result.include_modes = ["campus_bus"]
        result.notes.append("按只乘叮叮车/校园巴士理解")

    # ---- 置信度 ----
    if intent == "clarify":
        conf = 0.4
    else:
        conf = 0.35
        if result.origin and result.destination:
            conf += 0.35
        if result.time_value:
            conf += 0.15
        if not result.ambiguous:
            conf += 0.10
        if not result.missing:
            conf += 0.05
        if result.same_place:
            conf = min(conf, 0.6)
    result.confidence = round(min(conf, 0.98), 2)
    return result.to_dict()


def needs_confirmation(parsed: dict, threshold: float = 0.6) -> bool:
    """是否需要先向用户澄清：缺槽位 / 歧义 / 低置信 / 今天已过 / 起终点相同。"""
    if parsed.get("intent") == "weather":
        return False
    return (
        bool(parsed.get("missing"))
        or bool(parsed.get("ambiguous"))
        or parsed.get("confidence", 0.0) < threshold
        or bool(parsed.get("time_in_past_today"))
        or bool(parsed.get("same_place"))
    )
