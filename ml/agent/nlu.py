"""自然语言 → QueryRequest。

这是"智能体"的入口层。三条硬规则（见 docs/02 §8）：

1. **只做理解，不做计算**：不猜路线、不估时间。
2. **解析失败比解析错好**：拿不准就放进 `ambiguous` / `missing`，交给用户确认。
3. **没有大模型也能跑**：默认走规则解析；配了 LLM 才用 LLM（见 llm.py）。

输出结构对齐 contract/v0.1/request.schema.json。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .entities import display_name, resolve

TZ = timezone(timedelta(hours=8))

# 全角 -> 半角
_FULLWIDTH = str.maketrans(
    "０１２３４５６７８９：，．", "0123456789:,."
)

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def _cn_to_int(text: str) -> int | None:
    """解析 1–24 的中文数字：八、十、十二、二十、二十三。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    return None


_NUM = r"[0-9一二两三四五六七八九十]{1,3}"

# "八点前到" / "8:00 之前要到达" / "8点30前"
_RE_ARRIVE_BY = re.compile(rf"({_NUM})\s*[点时:]\s*(?:({_NUM})\s*分?)?\s*(?:之前|以前|前)?\s*(?:要|得|必须)?\s*(?:到|到达|赶到)")
_RE_ARRIVE_BY_BEFORE = re.compile(rf"({_NUM})\s*[点时:]\s*(?:({_NUM})\s*分?)?\s*(?:之前|以前|前)")
_RE_IN_MINUTES = re.compile(rf"({_NUM})\s*分钟后")
_RE_DEPART_NOW = re.compile(r"现在|马上|立刻|这就|即刻|当前")

_RE_FAST = re.compile(r"最快|快一点|快些|赶紧|赶时间|最快到")
_RE_WALK = re.compile(r"少走|少走路|近一点|不想走|腿脚|别走太远|走最少")
_RE_XFER = re.compile(r"不换乘|少换乘|直达|别换乘|换乘最少")


def normalize(text: str) -> str:
    text = text.translate(_FULLWIDTH)
    return re.sub(r"\s+", " ", text).strip()


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:00+08:00")


@dataclass
class ParseResult:
    text: str
    origin: str | None = None
    destination: str | None = None
    time_mode: str = "depart_now"
    time_value: str | None = None
    preferences: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_query(self) -> dict:
        query: dict = {
            "time": {"mode": self.time_mode, "value": self.time_value},
            "preferences": self.preferences,
            "options": {"max_candidates": 5, "allow_unverified": False},
        }
        if self.origin:
            query["origin"] = {"node_id": self.origin, "name": display_name(self.origin)}
        if self.destination:
            query["destination"] = {
                "node_id": self.destination,
                "name": display_name(self.destination),
            }
        return query

    def to_dict(self) -> dict:
        return {
            "query": self.to_query(),
            "missing": self.missing,
            "ambiguous": self.ambiguous,
            "confidence": self.confidence,
            "notes": self.notes,
            "raw_text": self.text,
        }


def _parse_time(text: str, now: datetime, result: ParseResult) -> None:
    m = _RE_IN_MINUTES.search(text)
    if m:
        minutes = _cn_to_int(m.group(1))
        if minutes is None or minutes < 0:
            result.notes.append("分钟数没说清楚")
        else:
            result.time_mode = "depart_at"
            result.time_value = _iso(now + timedelta(minutes=minutes))
            result.notes.append(f"按 {minutes} 分钟后出发理解")
        return

    m = _RE_ARRIVE_BY.search(text) or _RE_ARRIVE_BY_BEFORE.search(text)
    if m:
        hour = _cn_to_int(m.group(1)) if m.group(1) else None
        minute = _cn_to_int(m.group(2)) if m.group(2) else 0
        if hour is not None and 0 <= hour <= 23 and minute is not None and 0 <= minute <= 59:
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
                result.notes.append("这个时刻今天已经过了，按明天理解，请确认")
            result.time_mode = "arrive_by"
            result.time_value = _iso(target)
            return
        result.notes.append("时间没说清楚，请选择到达时间")

    if _RE_DEPART_NOW.search(text):
        result.time_mode = "depart_now"
        result.time_value = None
        return

    # 没提时间：默认现在出发，但要提示
    result.time_mode = "depart_now"
    result.time_value = None
    result.notes.append("没提到时间，默认按现在出发")


def parse(text: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    result = ParseResult(text=text)
    norm = normalize(text)

    # --- 地名 ---
    hits = resolve(norm)
    if len(hits) >= 2:
        first, second = hits[0], hits[1]
        # 判断顺序：默认第一个是起点、第二个是终点；中间有"到/去/往"或前面有"从"则确认
        between = norm[norm.find(first.matched) + len(first.matched) : norm.find(second.matched)]
        if not (re.search(r"[去到往]", between) or norm.rfind("从", 0, norm.find(first.matched)) >= 0):
            result.notes.append("起终点顺序按“先起点后终点”理解")
        result.origin, result.destination = first.node_id, second.node_id
        for slot, hit in (("origin", first), ("destination", second)):
            if hit.ambiguous:
                result.ambiguous.append(
                    {
                        "slot": slot,
                        "matched": hit.matched,
                        "candidates": [
                            {"node_id": c, "name": display_name(c)} for c in hit.candidates
                        ],
                    }
                )
    elif len(hits) == 1:
        hit = hits[0]
        idx = norm.find(hit.matched)
        head = norm[:idx]
        if re.search(r"[去到往]$", head):
            result.destination = hit.node_id
            result.missing.append("origin")
        else:
            result.origin = hit.node_id
            result.missing.append("destination")
        if hit.ambiguous:
            slot = "destination" if result.destination else "origin"
            result.ambiguous.append(
                {
                    "slot": slot,
                    "matched": hit.matched,
                    "candidates": [
                        {"node_id": c, "name": display_name(c)} for c in hit.candidates
                    ],
                }
            )
    else:
        result.missing.extend(["origin", "destination"])
        result.notes.append("没听出起点和终点")

    # --- 时间 ---
    _parse_time(norm, now, result)

    # --- 偏好 ---
    prefs: list[str] = []
    if _RE_FAST.search(norm):
        prefs.append("fastest")
    if _RE_WALK.search(norm):
        prefs.append("least_walk")
    if _RE_XFER.search(norm):
        prefs.append("least_transfer")
    result.preferences = prefs[:1]  # 契约只接受一个

    # --- 置信度 ---
    conf = 0.35
    if result.origin and result.destination:
        conf += 0.35
    if result.time_value:
        conf += 0.15
    if not result.ambiguous:
        conf += 0.10
    if not result.missing:
        conf += 0.05
    result.confidence = round(min(conf, 0.98), 2)

    return result.to_dict()


def needs_confirmation(parsed: dict, threshold: float = 0.6) -> bool:
    return bool(parsed["missing"]) or bool(parsed["ambiguous"]) or parsed["confidence"] < threshold
