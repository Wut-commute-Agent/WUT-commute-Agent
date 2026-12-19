"""实体与别名表（三校区 v0.3）。

设计原则：**别名表是 NLU 与图之间的唯一实体来源，模型不许自己发明地名。**

v0.2 起不再硬编码地点：运行时从 `data/graph.campus-mm.json` 的
`nodes[].aliases`（外加 `name` / `short_name`）构建别名表，并读取顶层的
`ambiguous_aliases`（博学楼 / 图书馆 / 教学楼）作为歧义组。图更新后无需改代码，
下次调用自动生效。

对外仍保留旧函数签名：`display_name(node_id)`、`resolve(text)`、
`Resolution`（node_id / matched / confidence / candidates / ambiguous）。
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_GRAPH = ROOT / "data" / "graph.campus-mm.json"


class PlacesError(RuntimeError):
    """图数据不可用（缺失 / 非法）。"""


@dataclass(frozen=True)
class Place:
    node_id: str
    name: str
    kind: str = "building"  # building / landmark / canteen / stop / gate / dock
    short_name: str = ""
    campus: str = ""
    lon: float | None = None
    lat: float | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Alias:
    text: str
    node_id: str
    weight: int = 0  # 越大越优先；同长度时使用
    candidates: tuple[str, ...] = ()

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1


@dataclass
class Resolution:
    node_id: str | None = None
    matched: str = ""
    confidence: float = 0.0
    candidates: list[str] = field(default_factory=list)  # 歧义时的候选 node_id
    start: int = 0
    end: int = 0

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1


# 兼容旧名字：别名表按长度降序（运行时重建）
ALIASES: list[Alias] = []
PLACES: dict[str, Place] = {}
AMBIGUOUS_GROUPS: dict[str, list[str]] = {}

_LOCK = threading.RLock()
_CACHE: dict = {"key": None, "graph": None, "aliases": None, "places": None, "ambiguous": None}


def graph_path(explicit: str | os.PathLike | None = None) -> Path:
    """默认图路径；可用 AGENT_GRAPH 环境变量覆盖（不依赖 PLANNER_GRAPH）。"""
    if explicit:
        return Path(explicit)
    env = os.environ.get("AGENT_GRAPH")
    if env:
        return Path(env)
    return DEFAULT_GRAPH


def _read_graph(path: Path) -> dict:
    if not path.exists():
        raise PlacesError(
            f"找不到图数据文件 {path}。请确认 data/graph.campus-mm.json 已生成"
            "（或用 AGENT_GRAPH 指定图路径）。"
        )
    try:
        with path.open("r", encoding="utf-8") as fh:
            graph = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise PlacesError(f"读取图数据 {path} 失败：{exc}") from exc
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        raise PlacesError(f"图数据 {path} 格式不正确：缺少 nodes 列表")
    return graph


def _build(graph: dict) -> tuple[list[Alias], dict[str, Place], dict[str, list[str]]]:
    nodes = graph.get("nodes") or []
    places: dict[str, Place] = {}
    alias_nodes: dict[str, list[str]] = {}
    weights: dict[str, int] = {}

    for node in nodes:
        if not isinstance(node, dict) or not node.get("id"):
            continue
        nid = str(node["id"])
        aliases = [str(a) for a in (node.get("aliases") or []) if a]
        name = str(node.get("name") or nid)
        short = str(node.get("short_name") or name)
        place = Place(
            node_id=nid,
            name=name,
            kind=str(node.get("type") or "building"),
            short_name=short,
            campus=str(node.get("campus") or ""),
            lon=node.get("lon"),
            lat=node.get("lat"),
            aliases=tuple(aliases),
        )
        places[nid] = place
        for text, weight in [(short, 10), (name, 9)] + [(a, 5) for a in aliases]:
            if not text:
                continue
            bucket = alias_nodes.setdefault(text, [])
            if nid not in bucket:
                bucket.append(nid)
            weights[text] = max(weights.get(text, 0), weight)

    ambiguous_raw = graph.get("ambiguous_aliases") or {}
    ambiguous: dict[str, list[str]] = {}
    for text, cands in ambiguous_raw.items():
        if not isinstance(cands, list):
            continue
        ids = [str(c) for c in cands if str(c) in places]
        if len(ids) > 1:
            ambiguous[str(text)] = ids
            alias_nodes.setdefault(str(text), [])
            weights.setdefault(str(text), 3)

    aliases: list[Alias] = []
    for text, nids in alias_nodes.items():
        cands = ambiguous.get(text)
        if cands:
            aliases.append(Alias(text=text, node_id=cands[0], weight=weights.get(text, 3), candidates=tuple(cands)))
        elif len(nids) > 1:
            # 图内别名意外重复：按歧义处理，不替用户猜
            aliases.append(Alias(text=text, node_id=nids[0], weight=weights.get(text, 3), candidates=tuple(nids)))
            ambiguous[text] = list(nids)
        elif nids:
            aliases.append(Alias(text=text, node_id=nids[0], weight=weights.get(text, 5)))

    aliases.sort(key=lambda a: (-len(a.text), -a.weight, a.text))
    return aliases, places, ambiguous


def _ensure_loaded() -> dict:
    path = graph_path()
    try:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = (str(path), None, None)
    with _LOCK:
        if _CACHE["key"] == key and _CACHE["graph"] is not None:
            return _CACHE
        graph = _read_graph(path)
        aliases, places, ambiguous = _build(graph)
        _CACHE.update(
            {
                "key": key,
                "graph": graph,
                "aliases": aliases,
                "places": places,
                "ambiguous": ambiguous,
                "roads": None,  # 图更新后路名缓存必须失效
            }
        )
        ALIASES[:] = aliases
        PLACES.clear()
        PLACES.update(places)
        AMBIGUOUS_GROUPS.clear()
        AMBIGUOUS_GROUPS.update(ambiguous)
        return _CACHE


def reload() -> None:
    """强制丢弃缓存（测试 / 图更新后使用）。"""
    with _LOCK:
        _CACHE.update({"key": None, "graph": None, "aliases": None, "places": None, "ambiguous": None, "roads": None})


def load_graph() -> dict:
    """返回已加载的图数据（只读；不要修改）。"""
    return _ensure_loaded()["graph"]


def graph_version() -> str:
    try:
        return str(load_graph().get("version") or "")
    except PlacesError:
        return ""


def nodes() -> dict[str, Place]:
    return dict(_ensure_loaded()["places"])


def node_info(node_id: str) -> Place | None:
    return _ensure_loaded()["places"].get(node_id)


def display_name(node_id: str, *, full: bool = False) -> str:
    """节点展示名。默认用 short_name（如 爱特楼 / 南湖图书馆），与规划器一致。"""
    place = _ensure_loaded()["places"].get(node_id)
    if not place:
        return node_id
    if full:
        return place.name
    return place.short_name or place.name


def all_aliases() -> list[str]:
    """全部别名（含 short_name / name），供事实校验判断是否提到了图上的地名。"""
    return [a.text for a in _ensure_loaded()["aliases"]]


def ambiguous_groups() -> dict[str, list[str]]:
    return {k: list(v) for k, v in _ensure_loaded()["ambiguous"].items()}


def all_road_names() -> list[str]:
    """图里出现过的全部路名（step.road_name / edge.road_names），供事实校验判断是否编造路名。"""
    cache = _ensure_loaded()
    with _LOCK:
        roads = cache.get("roads")
        if roads is None:
            names: set[str] = set()
            for edge in cache["graph"].get("walk_edges") or []:
                if not isinstance(edge, dict):
                    continue
                for rn in edge.get("road_names") or []:
                    if rn:
                        names.add(str(rn))
                for step in edge.get("steps") or []:
                    if isinstance(step, dict) and step.get("road_name"):
                        names.add(str(step["road_name"]))
            roads = sorted(names)
            cache["roads"] = roads
        return list(roads)


PREFIX_NOISE = ("我在", "我现在在", "从", "由", "自", "去", "到", "回", "往")


def resolve(text: str) -> list[Resolution]:
    """在文本里找出所有地名的出现（可多个），长别名优先，不重叠。

    返回按在文本中出现位置排序的 `Resolution` 列表；歧义别名的
    `candidates` 为全部候选，`ambiguous` 为 True。
    """
    if not text:
        return []
    cache = _ensure_loaded()
    aliases: list[Alias] = cache["aliases"]
    hay = text.casefold()
    hits: list[Resolution] = []
    taken: list[tuple[int, int]] = []

    for alias in aliases:
        needle = alias.text.casefold()
        if not needle:
            continue
        start = 0
        while True:
            idx = hay.find(needle, start)
            if idx < 0:
                break
            end = idx + len(needle)
            if any(not (end <= s or idx >= e) for s, e in taken):
                start = idx + 1
                continue
            taken.append((idx, end))
            cands = list(alias.candidates) if alias.candidates else [alias.node_id]
            conf = 0.55 if len(cands) > 1 else min(0.99, 0.70 + 0.03 * len(alias.text))
            hits.append(
                Resolution(
                    node_id=alias.node_id,
                    matched=text[idx:end],
                    confidence=round(conf, 2),
                    candidates=cands,
                    start=idx,
                    end=end,
                )
            )
            start = end

    hits.sort(key=lambda r: r.start)
    return hits
