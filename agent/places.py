"""实体与别名表。

设计原则（见 docs/02 §2.4）：**别名表是 NLU 与图之间的唯一实体来源，模型不许自己发明地名。**
所以这里只有一张表 + 一个解析函数，没有别的魔法。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Place:
    node_id: str
    name: str
    kind: str = "building"  # building / gate / stop / dock


# 与 data/graph.jianhu-bohu.json 里的 node id 一一对应
PLACES: dict[str, Place] = {
    "jh_main": Place("jh_main", "鉴湖主楼", "building"),
    "jh_dingding_stop": Place("jh_dingding_stop", "叮叮车·鉴湖站", "stop"),
    "jh_aite_stop": Place("jh_aite_stop", "叮叮车·爱特楼站", "stop"),
    "jh_tunnel_n": Place("jh_tunnel_n", "地下通道北口（鉴湖侧）", "gate"),
    "jh_tunnel_s": Place("jh_tunnel_s", "地下通道南口（南院侧）", "gate"),
    "nh_bohu_zhu": Place("nh_bohu_zhu", "博学主楼（新1）", "building"),
    "nh_bohu_e": Place("nh_bohu_e", "博学东楼（新2）", "building"),
    "nh_bohu_w": Place("nh_bohu_w", "博学西楼（新3）", "building"),
    "nh_dingding_stop": Place("nh_dingding_stop", "叮叮车·博学东楼站", "stop"),
    "nh_xiaota_dock": Place("nh_xiaota_dock", "小塔·博学楼停放点", "dock"),
}


@dataclass(frozen=True)
class Alias:
    text: str
    node_id: str
    weight: int = 0  # 越大越优先；用于同长度歧义时的取舍


# 关键：长别名优先匹配。短而含糊的说法（如"鉴湖"）保留，但会被标为低置信。
_RAW_ALIASES: list[Alias] = [
    # 鉴湖侧
    Alias("鉴湖主楼", "jh_main", 10),
    Alias("鉴湖的主楼", "jh_main", 10),
    Alias("鉴主楼", "jh_main", 9),
    Alias("鉴主教学楼", "jh_main", 9),
    Alias("爱特楼", "jh_main", 9),
    Alias("IT楼", "jh_main", 8),
    Alias("鉴湖教学楼", "jh_main", 8),
    Alias("鉴湖", "jh_main", 3),          # 含糊：鉴湖是整个北院，默认落到主楼但要提示
    Alias("北院主楼", "jh_main", 8),
    Alias("地下通道北口", "jh_tunnel_n", 10),
    Alias("通道北口", "jh_tunnel_n", 8),
    Alias("地道北口", "jh_tunnel_n", 8),
    Alias("地下通道", "jh_tunnel_n", 4),   # 只说通道，按入口处理
    Alias("地道", "jh_tunnel_n", 3),
    # 南院侧
    Alias("南湖博学主楼", "nh_bohu_zhu", 10),
    Alias("博学主楼", "nh_bohu_zhu", 10),
    Alias("新一教学楼", "nh_bohu_zhu", 10),
    Alias("新1教学楼", "nh_bohu_zhu", 10),
    Alias("新一", "nh_bohu_zhu", 6),
    Alias("新1", "nh_bohu_zhu", 6),
    Alias("博学楼", "nh_bohu_zhu", 5),     # 含糊：博学是楼群
    Alias("南湖博学", "nh_bohu_zhu", 7),
    Alias("博学东楼", "nh_bohu_e", 10),
    Alias("新二教学楼", "nh_bohu_e", 10),
    Alias("新2", "nh_bohu_e", 6),
    Alias("博学西楼", "nh_bohu_w", 10),
    Alias("新三教学楼", "nh_bohu_w", 10),
    Alias("新3", "nh_bohu_w", 6),
    Alias("地下通道南口", "jh_tunnel_s", 10),
    Alias("通道南口", "jh_tunnel_s", 8),
    # 叮叮车站点（按《武理出行-叮叮车最新运营方案》的正式站名）
    Alias("叮叮车鉴湖站", "jh_dingding_stop", 9),
    Alias("鉴湖站", "jh_dingding_stop", 7),
    Alias("叮叮车爱特楼站", "jh_aite_stop", 9),
    Alias("爱特楼站", "jh_aite_stop", 8),
    Alias("叮叮车博学东楼站", "nh_dingding_stop", 9),
    Alias("博学东楼站", "nh_dingding_stop", 8),
    Alias("小塔停放点", "nh_xiaota_dock", 8),
    Alias("小塔", "nh_xiaota_dock", 4),
]

# 按长度降序，保证"南湖博学主楼"不会被"博学楼"先吃掉
ALIASES: list[Alias] = sorted(_RAW_ALIASES, key=lambda a: (-len(a.text), -a.weight))


@dataclass
class Resolution:
    node_id: str | None = None
    matched: str = ""
    confidence: float = 0.0
    candidates: list[str] = field(default_factory=list)  # 歧义时的候选 node_id

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1


# 含糊说法 -> 需要反问的候选
AMBIGUOUS_GROUPS: dict[str, list[str]] = {
    "鉴湖": ["jh_main"],
    "博学楼": ["nh_bohu_zhu", "nh_bohu_e", "nh_bohu_w"],
    "通道": ["jh_tunnel_n", "jh_tunnel_s"],
}

PREFIX_NOISE = ("我在", "我现在在", "从", "由", "自", "去", "到", "回", "往")


def display_name(node_id: str) -> str:
    place = PLACES.get(node_id)
    return place.name if place else node_id


def resolve(text: str) -> list[Resolution]:
    """在文本里找出所有地名的出现（可多个），长别名优先，不重叠。"""
    hits: list[Resolution] = []
    taken: list[tuple[int, int]] = []

    for alias in ALIASES:
        start = 0
        while True:
            idx = text.find(alias.text, start)
            if idx < 0:
                break
            end = idx + len(alias.text)
            if any(not (end <= s or idx >= e) for s, e in taken):
                start = idx + 1
                continue
            taken.append((idx, end))
            cands = AMBIGUOUS_GROUPS.get(alias.text)
            conf = min(0.99, 0.55 + 0.05 * len(alias.text) + 0.02 * alias.weight)
            if cands:
                conf = min(conf, 0.55)
            hits.append(
                Resolution(
                    node_id=alias.node_id,
                    matched=alias.text,
                    confidence=round(conf, 2),
                    candidates=list(cands) if cands else [alias.node_id],
                )
            )
            start = end

    hits.sort(key=lambda r: text.find(r.matched))
    return hits
