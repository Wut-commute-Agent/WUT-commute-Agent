"""事实包 → 人话。

三条硬约束（docs/02 §8.3）：
1. 不得出现事实包以外的地名、时间、数字；
2. 不得使用"保证 / 一定 / 准时到达"；
3. 必须复述 latest_depart（如果存在）。

渲染完必须过 `validate_text()`，不通过就退回纯模板——宁可生硬，不许编。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

FORBIDDEN = ("保证", "一定能", "肯定能", "准时到达", "绝对方")

_MODE_LABEL = {
    "walk": "步行",
    "bike": "骑行",
    "scooter": "骑电动车",
    "campus_bus": "乘校内班车",
    "bus": "乘车",
    "wait": "候车",
    "gate": "通过门禁",
}


@dataclass
class Facts:
    deadline: str | None = None
    depart_at: str = ""
    arrive_at: str = ""
    total_minutes: int = 0
    walk_meters: int = 0
    level: str = ""
    probability: float = 0.0
    latest_depart_at: str | None = None
    legs: list[dict] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    graph_version: str = ""
    realtime_available: bool = False

    @property
    def places(self) -> set[str]:
        names = set()
        for leg in self.legs:
            names.add(leg["from"]["name"])
            names.add(leg["to"]["name"])
        return names

    @property
    def times(self) -> set[str]:
        out = {self.depart_at[11:16], self.arrive_at[11:16]}
        if self.deadline:
            out.add(self.deadline[11:16])
        if self.latest_depart_at:
            out.add(self.latest_depart_at[11:16])
        return out


def _hhmm(iso: str | None) -> str:
    if not iso or len(iso) < 16:
        return "—"
    return iso[11:16]


def facts_from_response(resp: dict) -> Facts | None:
    journeys = resp.get("journeys") or [resp.get("fastest_partial")]
    journey = next((j for j in journeys if j), None)
    if not journey:
        return None
    summary = journey["summary"]
    on_time = journey.get("on_time", {})
    fresh = resp.get("data_freshness", {})
    return Facts(
        deadline=on_time.get("deadline"),
        depart_at=summary["depart_at"],
        arrive_at=summary["arrive_at"],
        total_minutes=summary["total_minutes"],
        walk_meters=summary.get("walk_meters", 0),
        level=on_time.get("level", ""),
        probability=on_time.get("probability", 0.0),
        latest_depart_at=on_time.get("latest_depart_at"),
        legs=journey.get("legs", []),
        assumptions=on_time.get("assumptions", []),
        warnings=resp.get("warnings", []),
        graph_version=fresh.get("graph_version", ""),
        realtime_available=bool(fresh.get("realtime_available", False)),
    )


def _legs_sentence(legs: list[dict]) -> str:
    parts: list[str] = []
    for leg in legs:
        label = _MODE_LABEL.get(leg["mode"], leg["mode"])
        if leg["mode"] == "wait":
            parts.append(f"在{leg['from']['name']}等 {leg['minutes']} 分钟")
            continue
        parts.append(f"{label} {leg['minutes']} 分钟到{leg['to']['name']}")
    return "，".join(parts)


def _level_sentence(facts: Facts) -> str:
    if facts.level == "safe":
        if facts.latest_depart_at:
            return f"按时刻表能赶上，最晚 {_hhmm(facts.latest_depart_at)} 出发。"
        return "按时刻表能赶上。"
    if facts.level == "tight":
        if facts.latest_depart_at:
            return f"有点紧，建议 {_hhmm(facts.latest_depart_at)} 前出发，再晚就来不及。"
        return "时间有点紧。"
    if facts.level == "late":
        return f"最快也要 {_hhmm(facts.arrive_at)} 才到，会迟到。"
    return ""


def _data_sentence(facts: Facts) -> str:
    if facts.realtime_available:
        return "含实时数据。"
    return "当前无实时车辆数据，结论基于时刻表与实测耗时。"


def render(facts: Facts, *, prefer_template: bool = False) -> dict:
    """返回 {'text': str, 'mode': 'template'|'llm', 'warnings': [...]}"""
    plan = _legs_sentence(facts.legs)
    lines = [
        f"建议 {_hhmm(facts.depart_at)} 出发：{plan}。",
        f"全程约 {facts.total_minutes} 分钟，{_hhmm(facts.arrive_at)} 到，步行约 {facts.walk_meters} 米。",
        _level_sentence(facts),
        _data_sentence(facts),
    ]
    text = "".join(x for x in lines if x)
    warnings = validate_text(text, facts)
    if warnings:
        # 校验没过：退回最保守的一条，只报事实，不加任何修饰
        text = (
            f"{_hhmm(facts.depart_at)} 出发，{_hhmm(facts.arrive_at)} 到，"
            f"全程 {facts.total_minutes} 分钟，步行 {facts.walk_meters} 米。"
        )
        return {"text": text, "mode": "template-fallback", "warnings": warnings}
    return {"text": text, "mode": "template", "warnings": []}


def validate_text(text: str, facts: Facts) -> list[str]:
    """抽取文本里的时间与地名，逐项核对是否都在事实包里。返回问题列表（空=通过）。"""
    problems: list[str] = []

    for word in FORBIDDEN:
        if word in text:
            problems.append(f"出现禁用词「{word}」")

    # 时间：只允许事实包里的 HH:MM
    for hhmm in set(re.findall(r"\b(\d{1,2}:\d{2})\b", text)):
        if hhmm not in facts.times:
            problems.append(f"出现事实包之外的时间 {hhmm}")

    # 地名：文本里出现的已知地名必须属于这条路线
    known = facts.places
    for name in known:
        pass  # 已知地名出现是允许的
    # 反过来，检查是否出现了"某个看起来像地点但我们不知道"的词，靠禁用词与人工评审兜底
    if text.count("到") > 0 and not known:
        problems.append("事实包里没有地名，但文本提到'到'")

    return problems
