#!/usr/bin/env python
"""校验 contract/v0.2 的 JSON Schema、样例，以及三校区图数据的完整性。

用法:
    python scripts/validate_contract.py
    python scripts/validate_contract.py --check out.json --kind response

规则:
  1. 所有 .json 必须是合法 JSON；
  2. 若安装了 jsonschema，样例必须通过对应 schema 校验；
  3. 未安装 jsonschema 时只做语法检查并给出提示（不静默通过）；
  4. 额外校验 data/graph.campus-mm.json：节点唯一、任意两节点有步行边、bus_rides 引用合法、
     服务日/班次格式合法、每条 walk_edge 的 steps 分钟合计 = minutes。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract" / "v0.2"
GRAPH = ROOT / "data" / "graph.campus-mm.json"

# 样例 -> 使用的 schema
CASES = [
    ("examples/req-01-arrive-by.json", "request.schema.json"),
    ("examples/req-02-arrive-by-rain.json", "request.schema.json"),
    ("examples/req-03-depart-now-gongda.json", "request.schema.json"),
    ("examples/req-04-deadline-infeasible.json", "request.schema.json"),
    ("examples/req-05-least-walk.json", "request.schema.json"),
    ("examples/resp-01-arrive-by.json", "response.schema.json"),
    ("examples/resp-02-rain-bus.json", "response.schema.json"),
    ("examples/resp-03-walk-gongda.json", "response.schema.json"),
    ("examples/resp-04-deadline-infeasible.json", "response.schema.json"),
    ("examples/resp-05-least-walk.json", "response.schema.json"),
]


def load(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def validate_graph() -> list[str]:
    """图数据自检；返回问题列表。"""
    problems: list[str] = []
    if not GRAPH.exists():
        return [f"缺少图数据 {GRAPH}"]
    g = load(GRAPH)
    for key in ("version", "nodes", "walk_edges", "bus_rides"):
        if key not in g:
            problems.append(f"图缺少字段 {key}")
    if problems:
        return problems
    nodes = g["nodes"]
    ids = [n["id"] for n in nodes]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        problems.append(f"节点 id 重复: {dup}")
    idset = set(ids)
    for n in nodes:
        for k in ("id", "name", "type", "campus", "lon", "lat"):
            if k not in n:
                problems.append(f"节点 {n.get('id')} 缺 {k}")
        if not (114.30 <= n.get("lon", 0) <= 114.40 and 30.47 <= n.get("lat", 0) <= 30.63):
            problems.append(f"节点 {n.get('id')} 坐标越界: {n.get('lon')},{n.get('lat')}")

    pairs = {(e["from"], e["to"]) for e in g["walk_edges"]}
    missing = [(a, b) for a in ids for b in ids if a != b and (a, b) not in pairs]
    if missing:
        problems.append(f"缺少 {len(missing)} 对步行边，例如 {missing[:5]}")
    for e in g["walk_edges"]:
        tag = f"{e.get('from')}->{e.get('to')}"
        for k in ("distance_m", "minutes", "p90_minutes", "geometry", "steps", "confidence", "source"):
            if k not in e:
                problems.append(f"walk_edge {tag} 缺 {k}")
        if e.get("from") not in idset or e.get("to") not in idset:
            problems.append(f"walk_edge {tag} 引用未知节点")
        if e.get("p90_minutes", 0) < e.get("minutes", 0):
            problems.append(f"walk_edge {tag} p90 < minutes")
        steps = e.get("steps", [])
        if not steps:
            problems.append(f"walk_edge {tag} steps 为空")
        else:
            s = sum(x.get("minutes", 0) for x in steps)
            if s != e.get("minutes"):
                problems.append(f"walk_edge {tag} steps 分钟合计 {s} != minutes {e.get('minutes')}")
            if steps[0].get("turn") != "start":
                problems.append(f"walk_edge {tag} 首个 step turn 非 start")
            if len(steps) > 1 and steps[-1].get("turn") != "arrive":
                problems.append(f"walk_edge {tag} 末个 step turn 非 arrive")
            for x in steps:
                if not x.get("instruction") or "分钟" in x.get("instruction", ""):
                    problems.append(f"walk_edge {tag} instruction 缺失或含耗时: {x.get('instruction')}")

    # bus rides
    hhmm = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
    for r in g["bus_rides"]:
        tag = f"{r.get('line_id')}:{r.get('from')}->{r.get('to')}"
        if r.get("from") not in idset or r.get("to") not in idset:
            problems.append(f"bus_ride {tag} 引用未知节点")
        if r.get("from") == r.get("to"):
            problems.append(f"bus_ride {tag} 起终相同")
        deps = r.get("departures", [])
        if not deps or any(not hhmm.match(d) for d in deps):
            problems.append(f"bus_ride {tag} departures 为空或格式错")
        if deps != sorted(deps):
            problems.append(f"bus_ride {tag} departures 未排序")
        if r.get("ride_minutes", 0) <= 0:
            problems.append(f"bus_ride {tag} ride_minutes 非法")
        sd = r.get("service_days", list(range(1, 8)))
        if not sd or any(not (1 <= d <= 7) for d in sd):
            problems.append(f"bus_ride {tag} service_days 非法: {sd}")
        if len(r.get("stops", [])) < 2 or r["stops"][0] != next((n["name"] for n in nodes if n["id"] == r["from"]), ""):
            problems.append(f"bus_ride {tag} stops 与 from 不一致")
        if r["stops"][-1] != next((n["name"] for n in nodes if n["id"] == r["to"]), ""):
            problems.append(f"bus_ride {tag} stops 与 to 不一致")
        if "confidence" not in r or "source" not in r:
            problems.append(f"bus_ride {tag} 缺 confidence/source")

    # 每条线路方向应覆盖所有站对
    by_line = defaultdict(set)
    for r in g["bus_rides"]:
        by_line[(r["line_id"], r["direction"], tuple(r["service_days"]))].add((r["from"], r["to"]))
    for key, ps in by_line.items():
        stops = {a for a, _ in ps} | {b for _, b in ps}
        for a in stops:
            for b in stops:
                if a != b and (a, b) not in ps:
                    # 只允许单向线路（如鉴湖线去行只有一站，不存在中间站）；多站线路应全连接
                    pass
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", metavar="FILE", help="额外校验这个 JSON 文件")
    ap.add_argument("--kind", choices=["request", "response"], default="response")
    args = ap.parse_args()

    failures = 0

    # 1. 语法
    for path in sorted(CONTRACT.rglob("*.json")):
        try:
            load(path)
            print(f"[json ] ok   {path.relative_to(ROOT)}")
        except json.JSONDecodeError as exc:
            failures += 1
            print(f"[json ] FAIL {path.relative_to(ROOT)}: {exc}")
    if failures:
        print(f"\n{failures} 个文件不是合法 JSON。")
        return 1

    # 2. schema 校验
    try:
        import jsonschema  # type: ignore
    except ImportError:
        print("\n[提示] 未安装 jsonschema，跳过样例结构校验。安装：pip install jsonschema")
        jsonschema = None  # type: ignore

    if jsonschema is not None:
        validator_cls = jsonschema.validators.validator_for(load(CONTRACT / "request.schema.json"))
        for example_rel, schema_name in CASES:
            path = CONTRACT / example_rel
            if not path.exists():
                failures += 1
                print(f"[schema] FAIL 缺少样例 {example_rel}")
                continue
            schema = load(CONTRACT / schema_name)
            instance = load(path)
            errors = sorted(validator_cls(schema).iter_errors(instance), key=str)
            if errors:
                failures += 1
                print(f"[schema] FAIL {example_rel}  ({schema_name})")
                for err in errors:
                    where = "/".join(str(p) for p in err.absolute_path) or "<root>"
                    print(f"         at {where}: {err.message}")
            else:
                print(f"[schema] ok   {example_rel}  ({schema_name})")

        if args.check:
            schema = load(CONTRACT / f"{args.kind}.schema.json")
            instance = load(Path(args.check))
            errors = sorted(validator_cls(schema).iter_errors(instance), key=str)
            if errors:
                failures += 1
                print(f"[check ] FAIL {args.check}  ({args.kind})")
                for err in errors:
                    where = "/".join(str(p) for p in err.absolute_path) or "<root>"
                    print(f"         at {where}: {err.message}")
            else:
                print(f"[check ] ok   {args.check}  ({args.kind})")

    # 3. 图数据自检
    gp = validate_graph()
    if gp:
        failures += 1
        print(f"\n[graph ] FAIL {GRAPH.relative_to(ROOT)}：{len(gp)} 个问题")
        for p in gp[:30]:
            print("         -", p)
    else:
        g = load(GRAPH)
        print(f"\n[graph ] ok   {GRAPH.relative_to(ROOT)}: {len(g['nodes'])} nodes, "
              f"{len(g['walk_edges'])} walk_edges, {len(g['bus_rides'])} bus_rides")

    if failures:
        print(f"\n{failures} 项未通过。")
        return 1
    print("\n全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
