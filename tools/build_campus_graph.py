# -*- coding: utf-8 -*-
"""从 OpenStreetMap 湖北 extract 构建多校区多模式图 `data/graph.campus-mm.json`。

用途：把 OSM 步行路网压成「任意两个地点/站点之间的最短步行路径」（带逐步导航、路名、
      几何折线），再叠加叮叮车 / 校园巴士 / 教学通勤班车班次（docs/07 官方运营方案）。

用法（仓库根目录）：
    pip install osmium
    # 1) 下载湖北 extract（约 60MB）:
    #    https://download.openstreetmap.fr/extracts/asia/china/hubei.osm.pbf
    python tools/build_campus_graph.py --pbf D:/data/hubei.osm.pbf
    # 可选：先缓存成小 extract，后续离线重建
    python tools/build_campus_graph.py --pbf D:/data/hubei.osm.pbf --save-extract data/osm_campus_extract.json
    python tools/build_campus_graph.py --extract data/osm_campus_extract.json

数据来源：
- OpenStreetMap 湖北 extract（ODbL），下载日 2026-12-19；路网/建筑坐标与路名。
- 武汉理工大学校园命名方案、官方公众号《武理出行-叮叮车最新运营方案》（见 docs/07）。
- 注意：高德/百度 Web 均反爬（无开放平台 key），故未直接采用；坐标为 WGS84。

生成物：data/graph.campus-mm.json
- nodes: 91 个地点 + 15 个站点（鉴湖/南湖/马房山 + 余家头校区；2026-12-26 按官方 GIS 385 标注补齐 28 个：宿舍/校门/体育/服务/医院/教学科研簇）
- walk_edges: 任意两节点间有向最短步行路径（106×105=11130 条，含 steps/geometry/way_ids）；
  OSM extract 范围扩到 30.494–30.622°N / 114.300–114.385°E，覆盖余区与徐东停靠点
- bus_rides: 每条线路每个可上车站→可下车站一条（含该上车站的班次时刻、乘车分钟、站序）
- 路线规划（C++）只读这个 JSON，不依赖 OSM/网络。
"""
from __future__ import annotations

import argparse
import collections
import heapq
import json
import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from campus_places import AMBIGUOUS_ALIASES, BUS_SCHEDULES, MANUAL_WALK_OVERRIDES, POIS  # noqa: E402

BBOX = (30.494, 114.300, 30.622, 114.385)  # lat0, lon0, lat1, lon1（3 校区 + 余家头 + 徐东停靠点）
EXPAND = 0.004
WALK_HW = {
    "footway", "pedestrian", "steps", "path", "living_street", "residential", "service",
    "unclassified", "tertiary", "secondary", "primary", "cycleway", "track", "road", "corridor",
}
ROAD_FACTOR = {"primary": 2.2, "secondary": 1.6, "tertiary": 1.15, "steps": 1.15}
ROAD_RENAME = {
    "武汉理工大学南湖地下通道": "南湖地下通道",
    "武汉理工大学地下通道": "地下通道",
    "雄楚大道地面道": "雄楚大道辅路",
}
WALK_M_PER_MIN = 72.0       # 1.2 m/s
P90_M_PER_MIN = 55.0        # 0.92 m/s
UPDATED_AT = "2026-12-26T18:10:00+08:00"
OSM_URL = "https://download.openstreetmap.fr/extracts/asia/china/hubei.osm.pbf"


# --------------------------------------------------------------------------- #
# OSM 读取
# --------------------------------------------------------------------------- #
def load_from_pbf(pbf_path: str):
    try:
        import osmium
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("需要 pyosmium：pip install osmium（或改用 --extract 读取已缓存 extract）") from exc

    lat0, lon0, lat1, lon1 = BBOX
    nodes = {}

    class NodeReader(osmium.SimpleHandler):
        def node(self, n):
            lon, lat = n.location.lon, n.location.lat
            if lat0 - EXPAND <= lat <= lat1 + EXPAND and lon0 - EXPAND <= lon <= lon1 + EXPAND:
                nodes[n.id] = (round(lon, 7), round(lat, 7))

    nr = NodeReader()
    nr.apply_file(pbf_path)
    ways = []

    class WayReader(osmium.SimpleHandler):
        def way(self, w):
            t = w.tags
            hw = t.get("highway", "")
            if hw not in WALK_HW:
                return
            refs = [nr.ref for nr in w.nodes]
            if not any(r in nodes for r in refs):
                return
            ways.append({
                "id": w.id,
                "tags": {"name": t.get("name", ""), "highway": hw},
                "refs": refs,
            })

    wr = WayReader()
    wr.apply_file(pbf_path)
    return {"nodes": {str(k): list(v) for k, v in nodes.items()}, "ways": ways}


def load_extract(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------- #
# 步行图：raw edges + 虚拟吸附节点 + Dijkstra
# --------------------------------------------------------------------------- #
def haversine(a, b):
    lon1, lat1 = a
    lon2, lat2 = b
    dx = (lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2.0)) * 111320.0
    dy = (lat2 - lat1) * 110540.0
    return math.hypot(dx, dy)


def road_label(nm: str, hw: str) -> str:
    nm = (nm or "").strip()
    nm = ROAD_RENAME.get(nm, nm)
    if nm:
        return nm
    if hw in ("footway", "pedestrian", "steps", "path", "corridor", "cycleway"):
        return "校内步道"
    return "校内道路"


class WalkNet:
    def __init__(self, extract):
        self.nc = extract["nodes"]
        self.ways = extract["ways"]
        self.adj = collections.defaultdict(list)
        self.edges = []
        self._build_raw()

    def _build_raw(self):
        lat0, lon0, lat1, lon1 = BBOX
        nc = self.nc
        seen = set()
        for w in self.ways:
            hw = w["tags"].get("highway", "")
            if hw not in WALK_HW:
                continue
            road = road_label(w["tags"].get("name", ""), hw)
            refs = [r for r in w["refs"] if str(r) in nc]
            for i in range(len(refs) - 1):
                a, b = str(refs[i]), str(refs[i + 1])
                if a == b:
                    continue
                pa, pb = nc[a], nc[b]
                if not (lat0 <= pa[1] <= lat1 and lon0 <= pa[0] <= lon1 and lat0 <= pb[1] <= lat1 and lon0 <= pb[0] <= lon1):
                    continue
                d = haversine(pa, pb)
                if d < 0.5:
                    continue
                key = (min(a, b), max(a, b), w["id"])
                if key in seen:
                    continue
                seen.add(key)
                self.edges.append((a, b, d, road, hw, w["id"]))
                f = ROAD_FACTOR.get(hw, 1.0)
                self.adj[a].append(dict(to=b, dist=d, w=d * f, road=road, hw=hw, way=w["id"], access=False))
                self.adj[b].append(dict(to=a, dist=d, w=d * f, road=road, hw=hw, way=w["id"], access=False))

    def _project(self, lon, lat):
        """把地点投影到最近步行边上，返回 (距离m, 投影lon, 投影lat, 边信息, t)。"""
        coslat = math.cos(math.radians((BBOX[0] + BBOX[2]) / 2.0))
        px, py = lon * coslat * 111320.0, lat * 110540.0
        best = None
        for (a, b, d, road, hw, way) in self.edges:
            ax, ay = self.nc[a][0] * coslat * 111320.0, self.nc[a][1] * 110540.0
            bx, by = self.nc[b][0] * coslat * 111320.0, self.nc[b][1] * 110540.0
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            if l2 < 1.0:
                continue
            t = ((px - ax) * dx + (py - ay) * dy) / l2
            t = max(0.03, min(0.97, t))
            cx, cy = ax + t * dx, ay + t * dy
            dd = math.hypot(px - cx, py - cy)
            pen = 22.0 if hw == "primary" else 10.0 if hw == "secondary" else 4.0 if hw == "tertiary" else 0.0
            score = dd + pen
            if best is None or score < best[0]:
                best = (score, dd, cx / (coslat * 111320.0), cy / 110540.0, a, b, d, road, hw, way, t)
        return best

    def add_places(self, places):
        self.snaps = {}
        for p in places:
            # snap_lon / snap_lat：可选“入口/吸附提示”，只影响投影，不改变地点展示坐标
            _, dd, lonp, latp, a, b, d, road, hw, way, t = self._project(
                p.get("snap_lon", p["lon"]), p.get("snap_lat", p["lat"]))
            vid = "@" + p["id"]
            self.nc[vid] = [round(lonp, 7), round(latp, 7)]
            self.snaps[p["id"]] = dict(vid=vid, lon=lonp, lat=latp, access_m=dd,
                                       edge=(a, b, d, road, hw, way), t=t)
            f = ROAD_FACTOR.get(hw, 1.0)
            d1, d2 = d * t, d * (1 - t)
            for other, dd2 in ((a, d1), (b, d2)):
                self.adj[vid].append(dict(to=other, dist=dd2, w=dd2 * f, road=road, hw=hw, way=way, access=True))
                self.adj[other].append(dict(to=vid, dist=dd2, w=dd2 * f, road=road, hw=hw, way=way, access=True))

    def dijkstra(self, src):
        dist = {src: 0.0}
        prev = {}
        pq = [(0.0, src)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, 1e18):
                continue
            for e in self.adj.get(u, []):
                v = e["to"]
                nd = d + e["w"]
                if nd < dist.get(v, 1e18) - 1e-12:
                    dist[v] = nd
                    prev[v] = (u, e)
                    heapq.heappush(pq, (nd, v))
        return dist, prev


# --------------------------------------------------------------------------- #
# 路径 → 导航步骤
# --------------------------------------------------------------------------- #
DIR8 = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]


def bearing(a, b):
    """a,b = (lon,lat)；返回 0..360（正北=0，顺时针）。"""
    dx = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2.0))
    dy = b[1] - a[1]
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0


def dir_name(b):
    return DIR8[int((b + 22.5) // 45) % 8]


def turn_name(prev_b, cur_b):
    d = ((cur_b - prev_b + 540.0) % 360.0) - 180.0
    if abs(d) < 25.0:
        return "straight"
    return "right" if d > 0 else "left"


def build_route(net, from_p, to_p, seq):
    """seq: [(u, v, edge)]，从 from 虚拟节点到 to 虚拟节点。返回 walk_edge 的核心字段。"""
    snaps = net.snaps
    nc = net.nc
    sf, st = snaps[from_p["id"]], snaps[to_p["id"]]
    origin, dest = from_p["name"], to_p["name"]

    # 几何：从地点出发 → 起点投影 → 路网节点…… → 终点投影 → 地点
    geom = [[from_p["lon"], from_p["lat"]], list(nc["@" + from_p["id"]])]
    for (u, v, e) in seq:
        if v.startswith("@"):
            geom.append(list(nc[v]))
        else:
            pt = list(nc[v])
            if pt != geom[-1]:
                geom.append(pt)
    if [to_p["lon"], to_p["lat"]] != geom[-1]:
        geom.append([to_p["lon"], to_p["lat"]])

    # 合并连续同名道路；记录每段起止坐标
    groups = []  # {road, base_dist, hw, way_ids, start_pt, end_pt}
    cur_pt = geom[0]
    gi = 0
    edge_pts = geom[1:]  # geom 顺序对应线路
    # 用 seq 逐边重建每段坐标：更稳妥地从 geom 切片通过坐标匹配不可靠，改为重新走边收集坐标
    groups = []
    pos = 1  # geom[1] 是起点投影
    # 每个 seq 边对应 geom 中新增的 1 个点（重复点已去重，但一般不会重复）
    for (u, v, e) in seq:
        # 下一个点就是 v 的坐标（在 geom 中的下一个位置）
        nxt_idx = pos + 1
        if nxt_idx >= len(geom):
            nxt_idx = len(geom) - 1
        a_pt, b_pt = geom[pos], geom[nxt_idx]
        if groups and groups[-1]["road"] == e["road"]:
            groups[-1]["base_dist"] += e["dist"]
            groups[-1]["way_ids"].append(e["way"])
            groups[-1]["end_pt"] = b_pt
        else:
            groups.append(dict(road=e["road"], base_dist=e["dist"], hw=e["hw"],
                               way_ids=[e["way"]], start_pt=a_pt, end_pt=b_pt))
        pos = nxt_idx

    # 加上楼→路 的接入距离（第一段/最后一段）
    n = len(groups)
    for i, g in enumerate(groups):
        add_s = sf["access_m"] if i == 0 else 0.0
        add_e = st["access_m"] if i == n - 1 else 0.0
        g["seg_dist"] = g["base_dist"] + add_s + add_e
        g["full_start_pt"] = geom[0] if i == 0 else g["start_pt"]
        g["full_end_pt"] = geom[-1] if i == n - 1 else g["end_pt"]
        g["add_s"] = add_s
        g["add_e"] = add_e

    total_dist = sum(g["seg_dist"] for g in groups)
    step_minutes = [max(1, int(round(g["seg_dist"] / WALK_M_PER_MIN))) for g in groups]
    total_min = sum(step_minutes)
    p90 = max(total_min + 1, int(math.ceil(total_dist / P90_M_PER_MIN)))

    steps = []
    prev_b = None
    for i, g in enumerate(groups):
        b = bearing(g["full_start_pt"], g["full_end_pt"])
        dname = dir_name(b)
        dist_i = int(round(g["seg_dist"]))
        m = step_minutes[i]
        road = g["road"]
        if i == 0:
            turn = "start"
            if n == 1:
                instr = f"从{origin}出发，沿{road}向{dname}步行约 {dist_i} 米到达{dest}"
            else:
                instr = f"从{origin}出发，沿{road}向{dname}步行约 {dist_i} 米"
        elif i == n - 1:
            turn = "arrive"
            tn = {"left": "左转", "right": "右转", "straight": "直行"}[turn_name(prev_b, b)]
            instr = f"{tn}进入{road}，向{dname}步行约 {dist_i} 米到达{dest}"
        else:
            turn = turn_name(prev_b, b)
            tn = {"left": "左转", "right": "右转", "straight": "直行"}[turn]
            instr = f"{tn}进入{road}，向{dname}步行约 {dist_i} 米"
        # 若第一段含较长“楼→路”接入，说明一下
        if i == 0 and g["add_s"] >= 12 and n > 1:
            instr = (f"从{origin}出发，步行约 {int(round(g['add_s']))} 米到{road}，"
                     f"沿{road}向{dname}步行约 {int(round(g['base_dist'] + (st['access_m'] if n == 1 else 0)))} 米")
        steps.append(dict(index=i + 1, turn=turn, direction=dname, road_name=road,
                          distance_m=dist_i, minutes=m, instruction=instr))
        prev_b = b

    road_names = []
    for g in groups:
        if g["road"] not in road_names:
            road_names.append(g["road"])
    way_ids = []
    for g in groups:
        for wid in g["way_ids"]:
            if wid and wid not in way_ids:
                way_ids.append(wid)

    manual = any(e.get("way") == 0 for _, _, e in seq)
    note = ("OSM 路网最短路；步行耗时按距离 / 1.2 m/s 估算；未经实地实测")
    if manual:
        note += "；含「博学楼群步道」人工估算段（OSM 未画楼群连廊，按直线×1.2）"
    return dict(
        from_=from_p["id"], to_=to_p["id"],
        distance_m=int(round(total_dist)), minutes=total_min, p90_minutes=p90,
        geometry=[[round(p[0], 6), round(p[1], 6)] for p in geom],
        steps=steps, way_ids=way_ids, road_names=road_names,
        confidence="L0" if manual else "L1",
        source={"type": "openstreetmap" if not manual else "osm+manual-estimate", "updated_at": "2026-12-19"},
        note=note,
    )


def make_manual_override(a, b, dist=None):
    """博学楼群人工估算步行段（单 step，L0）。dist=None → 直线×1.2；否则用给定米数。"""
    pa = next(p for p in POIS if p["id"] == a)
    pb = next(p for p in POIS if p["id"] == b)
    if dist is None:
        dist = haversine((pa["lon"], pa["lat"]), (pb["lon"], pb["lat"])) * 1.2
    dist = int(round(max(dist, 30.0)))
    bdeg = bearing((pa["lon"], pa["lat"]), (pb["lon"], pb["lat"]))
    dname = dir_name(bdeg)
    minutes = max(1, int(round(dist / WALK_M_PER_MIN)))
    p90 = max(minutes + 1, int(math.ceil(dist / P90_M_PER_MIN)))
    # 站点接驳（站↔楼/广场）叫「站前步道」；楼群内部叫「博学楼群步道」
    road = "站前步道" if (a.endswith("_stop") or b.endswith("_stop")) else "博学楼群步道"
    instr = f"从{pa['name']}出发，沿{road}向{dname}步行约 {dist} 米到达{pb['name']}"
    edge = dict(
        from_=a, to_=b, distance_m=dist, minutes=minutes, p90_minutes=p90,
        geometry=[[pa["lon"], pa["lat"]], [pb["lon"], pb["lat"]]],
        steps=[dict(index=1, turn="start", direction=dname, road_name=road,
                    distance_m=dist, minutes=minutes, instruction=instr)],
        way_ids=[], road_names=[road], confidence="L0",
        source={"type": "manual-estimate", "updated_at": "2026-12-19"},
        note="校内地标/站点接驳为人工估算（OSM 未画楼群连廊/入口）：楼间按直线×1.2，站点接驳按站到楼估算；待实测",
    )
    edge["from"] = edge.pop("from_")
    edge["to"] = edge.pop("to_")
    return edge


# --------------------------------------------------------------------------- #
# 班次
# --------------------------------------------------------------------------- #
def hhmm_to_min(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def min_to_hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def gen_departures(first, last, headway):
    a, b = hhmm_to_min(first), hhmm_to_min(last)
    out = list(range(a, b + 1, headway))
    if out[-1] != b and b - out[-1] >= 5:
        out.append(b)
    return out


def build_bus_rides(places):
    names = {p["id"]: p["name"] for p in places}
    rides = []
    for sch in BUS_SCHEDULES:
        if sch.get("departures"):
            # 固定时刻表（教学通勤班车：官方通知原表，逐班次）
            base = sorted(set(hhmm_to_min(t) for t in sch["departures"]))
        else:
            base = []
            for (w0, w1) in sch["windows"]:
                base += gen_departures(w0, w1, sch["headway_min"])
            base = sorted(set(base))
        stops = sch["stops"]
        for i in range(len(stops) - 1):
            for j in range(i + 1, len(stops)):
                sid_i, cum_i = stops[i]
                sid_j, cum_j = stops[j]
                deps = [min_to_hhmm(t + cum_i) for t in base]
                rides.append(dict(
                    from_=sid_i, to_=sid_j,
                    line_id=sch["line_id"], line_name=sch["line_name"],
                    vehicle=sch["vehicle"], direction=sch["direction"],
                    departures=deps,
                    ride_minutes=cum_j - cum_i,
                    board_buffer_minutes=sch.get("board_buffer_minutes", 3),
                    service_days=sch["service_days"],
                    stops=[names[stops[k][0]] for k in range(i, j + 1)],
                    confidence="L0",
                    source={"type": "official", "updated_at": sch.get("source_updated_at", "2026-12-09")},
                    note=sch["note"],
                ))
    rides.sort(key=lambda r: (r["line_id"], r["direction"], r["from_"], r["to_"]))
    return rides


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="构建三校区多模式通勤图")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--pbf", help="Hubei OSM PBF path")
    src.add_argument("--extract", help="已缓存的 campus extract JSON")
    ap.add_argument("--save-extract", default=None, help="把裁剪后的 OSM extract 存到该路径")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "graph.campus-mm.json"))
    args = ap.parse_args(argv)

    if args.extract:
        extract = load_extract(args.extract)
    else:
        print("reading PBF:", args.pbf)
        extract = load_from_pbf(args.pbf)
        if args.save_extract:
            with open(args.save_extract, "w", encoding="utf-8") as f:
                json.dump(extract, f, ensure_ascii=False)
            print("saved extract:", args.save_extract)
    print("extract: nodes", len(extract["nodes"]), "walk ways", len(extract["ways"]))

    # 只把 walk 相关 ways 留进 extract（若源 extract 含全部 named ways，也没关系）
    net = WalkNet(extract)
    net.add_places(POIS)
    print("walk graph: nodes", len(net.adj), "edges", sum(len(v) for v in net.adj.values()) // 2)

    places_by_id = {p["id"]: p for p in POIS}
    # 保证 name/short_name 也是别名
    for p in POIS:
        al = list(p.get("aliases", []))
        for x in (p["name"], p["short_name"]):
            if x and x not in al:
                al.append(x)
        p["aliases"] = al

    walk_edges = []
    vids = [net.snaps[p["id"]]["vid"] for p in POIS]
    for src_i, p in enumerate(POIS):
        dist, prev = net.dijkstra(net.snaps[p["id"]]["vid"])
        for dst_i, q in enumerate(POIS):
            if src_i == dst_i:
                continue
            dst_v = net.snaps[q["id"]]["vid"]
            if dst_v not in dist:
                print("  WARN unreachable:", p["id"], "->", q["id"])
                continue
            seq = []
            cur = dst_v
            while cur != net.snaps[p["id"]]["vid"]:
                u, e = prev[cur]
                seq.append((u, cur, e))
                cur = u
            seq.reverse()
            r = build_route(net, p, q, seq)
            r["from"] = r.pop("from_")
            r["to"] = r.pop("to_")
            walk_edges.append(r)

    # 人工覆盖：博学楼群内部步道（OSM 此处绕行严重）
    override = {}
    for item in MANUAL_WALK_OVERRIDES:
        a, b = item["a"], item["b"]
        override[(a, b)] = make_manual_override(a, b, item.get("distance_m"))
        override[(b, a)] = make_manual_override(b, a, item.get("distance_m"))
    walk_edges = [override.get((e["from"], e["to"]), e) for e in walk_edges]
    print("manual overrides applied:", len(override), "directed edges")

    bus_rides = build_bus_rides(POIS)
    for r in bus_rides:
        r["from"] = r.pop("from_")
        r["to"] = r.pop("to_")

    nodes = []
    for p in POIS:
        nodes.append({
            "id": p["id"], "name": p["name"], "short_name": p["short_name"],
            "type": p["type"], "campus": p["campus"],
            "lon": p["lon"], "lat": p["lat"],
            "aliases": p["aliases"],
            "confidence": p["confidence"],
        })

    graph = {
        "version": "campus-mm-0.6",
        "updated_at": UPDATED_AT,
        "name": "武汉理工大学多校区多模式通勤图（鉴湖 / 南湖 / 马房山 / 余家头 + 徐东停靠点）",
        "coordinate_system": "WGS84",
        "sources": [
            {"type": "openstreetmap", "name": "OpenStreetMap 湖北 extract",
             "url": OSM_URL, "snapshot": "2026-12-19", "license": "ODbL"},
            {"type": "official", "name": "武汉理工大学校园命名方案",
             "url": "http://fgb.whut.edu.cn/xygh/202007/P020200922369097337364.pdf"},
            {"type": "official", "name": "武理出行-叮叮车最新运营方案（微信公众号）",
             "url": "https://mp.weixin.qq.com/s/dm-enRsdnDsZhuUR1wpFgQ", "snapshot": "2026-12-09"},
            {"type": "official", "name": "关于2026年秋季学期教学通勤班车安排的通知（后勤集团，2026-11-09）",
             "url": "http://hq.whut.edu.cn/xwzx/xwdt/202611/t20261124_1431212.shtml", "snapshot": "2026-11-09"},
        ],
        "notes": [
            "步行路网、建筑坐标与路名来自 OpenStreetMap（WGS84）；任意两节点间的步行边是 OSM 步行网络最短路。",
            "地点坐标取 OSM 建筑/节点中心，再投影到最近步行边；楼到路的接入段按直线计。",
            "叮叮车/校园巴士班次依据 docs/07 官方运营方案；乘车时长、校园巴士 20 分钟间隔、慧园专线 10 分钟间隔、工作日假设均为估算（L0）。",
            "教学通勤班车 1/2/3 号线依据后勤集团《2026年秋季学期教学通勤班车安排的通知》（2026-11-09）；发车时刻为原表逐班次，周一至周五、周末及节假日停运、提前5分钟候车；乘车时长为估算（L0）；2026-12-23 团队确认：学生可乘坐。",
            "大环线因原文未附固定时刻表，未建模。",
            "步行耗时 = 距离/1.2 m/s，p90 = 距离/0.92 m/s；未经实地实测（L1=公开地图推算）。",
        ],
        "ambiguous_aliases": AMBIGUOUS_ALIASES,
        "nodes": nodes,
        "walk_edges": walk_edges,
        "bus_rides": bus_rides,
    }

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        # 图是生成物、体积大（~5MB），用紧凑 JSON；需要看内容用 python -m json.tool 或脚本
        json.dump(graph, f, ensure_ascii=False, separators=(",", ":"))
    size_mb = os.path.getsize(args.out) / 1e6
    print(f"wrote {args.out}: nodes={len(nodes)} walk_edges={len(walk_edges)} bus_rides={len(bus_rides)} size={size_mb:.1f}MB")

    # 自检：关键 OD
    def find(a, b):
        return next(e for e in walk_edges if e["from"] == a and e["to"] == b)

    for a, b in [("jh_aite", "jh_xuehai"), ("jh_aite", "nh_bohu_zhu"), ("jh_aite", "mfs_library"),
                 ("nh_bohu_zhu", "mfs_library"), ("mfs_library", "nh_bohu_e"), ("jh_aite", "nh_bohu_e")]:
        e = find(a, b)
        print(f"  {a} -> {b}: {e['distance_m']}m {e['minutes']}min | " +
              " → ".join(s["road_name"] for s in e["steps"]))


if __name__ == "__main__":
    main()
