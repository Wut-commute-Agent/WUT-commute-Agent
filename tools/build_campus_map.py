# -*- coding: utf-8 -*-
"""生成武汉理工大学三校区校园地图（不调用高德/百度任何 API key）。

输入（均已入库，可离线重建）：
  data/sources/gis_whut_snapshot.json   官方校园地图服务系统公开数据：校区边界/功能区/学院/食堂/校门/建筑热点（OCN→WGS84 仿射）
  data/sources/osm_campus_map_extract.json  OpenStreetMap 建筑轮廓 + 道路（2026-12-19，ODbL）
  data/graph.campus-mm.json              三校区多模式图（地点/站点）——用于 POI 图层与标注

输出（data/map/）：
  whut_campus_zones.geojson      校区边界 + 功能区（教学科研区/生活服务区/文体活动区）
  whut_campus_roads.geojson      OSM 道路
  whut_campus_buildings.geojson  OSM 建筑轮廓
  whut_campus_pois.geojson       图中 69 个地点/站点 + 7 个校门（含类型/校园/别名）
  whut_official_hotspots.geojson 官方 385 个建筑热点（纯点，可作为地图搜索底库）
  whut_campus_map.png            静态地图（答辩/PPT/README 直接用）
  manifest.json                  图层索引、bounds、署名、坐标说明（agent 的 /map 端点直接返回它）

用法：
    python tools/build_campus_map.py                 # 需要 pillow 才画 PNG（没有则跳过 PNG）
    python tools/build_campus_map.py --no-png
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT = os.path.join(ROOT, "data", "sources", "gis_whut_snapshot.json")
OSM_MAP = os.path.join(ROOT, "data", "sources", "osm_campus_map_extract.json")
GRAPH = os.path.join(ROOT, "data", "graph.campus-mm.json")
OUT_DIR = os.path.join(ROOT, "data", "map")
TZ = timezone(timedelta(hours=8))

BOUNDS = {"west": 114.3205, "south": 30.5030, "east": 114.3565, "north": 30.5295}

TYPE_COLOR = {
    "building": "#B03A2E", "college": "#7B2D8E", "canteen": "#E67E22",
    "dormitory": "#2471A3", "stop": "#1E8449", "landmark": "#566573", "gate": "#8E5B2E",
}
TYPE_LABEL = {
    "building": "教学楼/建筑", "college": "学院/教学科研单位", "canteen": "食堂",
    "dormitory": "学生宿舍", "stop": "叮叮车/校园巴士站", "landmark": "地标",
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def feat(geom_type, coords, props):
    return {"type": "Feature", "properties": props, "geometry": {"type": geom_type, "coordinates": coords}}


def dump_geojson(name, features, extra=None):
    obj = {"type": "FeatureCollection", "name": name, "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
           "features": features}
    if extra:
        obj.update(extra)
    path = os.path.join(OUT_DIR, name + ".geojson")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    return path, os.path.getsize(path)


def build_layers(snap, osm, graph):
    zones = []
    for z in snap["zones"]:
        kind = "campus" if z["layer"] == "campus_boundary" else "zone"
        zones.append(feat("Polygon", [z["ring"]], {
            "kind": kind, "name": z["name"], "campus": z["campus"], "color": z["color"],
            "layer": z["layer"], "source": "gis.whut.edu.cn",
        }))
    roads = [feat("LineString", r["geom"], {"name": r["name"], "highway": r["highway"], "osm_id": r["id"], "source": "openstreetmap"}) for r in osm["roads"]]
    buildings = [feat("Polygon", [b["geom"]], {"name": b["name"], "building": b["building"], "osm_id": b["id"], "source": "openstreetmap"}) for b in osm["buildings"]]
    pois = []
    for n in graph["nodes"]:
        pois.append(feat("Point", [n["lon"], n["lat"]], {
            "id": n["id"], "name": n["name"], "short_name": n.get("short_name", n["name"]),
            "type": n["type"], "campus": n["campus"], "confidence": n.get("confidence", ""),
            "aliases": n.get("aliases", []), "source": "graph",
        }))
    for g in snap["gates"]:
        pois.append(feat("Point", [g["lon"], g["lat"]], {"id": "gate:" + g["name"], "name": g["name"], "short_name": g["name"],
                                                           "type": "gate", "campus": "", "confidence": "L0", "source": "gis.whut.edu.cn"}))
    hotspots = [feat("Point", [h["lon"], h["lat"]], {"name": h["name"], "source": "gis.whut.edu.cn"}) for h in snap["hotspots"]]
    return zones, roads, buildings, pois, hotspots


def render_png(snap, osm, graph, path):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 2000, 1500
    lon0, lon1 = BOUNDS["west"], BOUNDS["east"]
    lat0, lat1 = BOUNDS["south"], BOUNDS["north"]
    coslat = math.cos(math.radians((lat0 + lat1) / 2))

    def xy(lon, lat):
        return ((lon - lon0) / (lon1 - lon0) * W, (lat1 - lat) / (lat1 - lat0) * H)

    img = Image.new("RGB", (W, H), (247, 245, 239))
    dr = ImageDraw.Draw(img, "RGBA")
    try:
        f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 34)
        f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 18)
        f_lab = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
        f_small = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 12)
    except Exception:
        f_title = f_sub = f_lab = f_small = ImageFont.load_default()

    # 功能区
    zfill = {"教学科研区": (220, 235, 250, 175), "生活服务区": (252, 235, 210, 175), "文体活动区": (221, 242, 216, 175)}
    for z in snap["zones"]:
        if z["layer"] == "campus_boundary":
            continue
        pts = [xy(p[0], p[1]) for p in z["ring"]]
        if len(pts) >= 3:
            dr.polygon(pts, fill=zfill.get(z["name"], (235, 235, 235, 150)))
    # 校区边界
    for z in snap["zones"]:
        if z["layer"] != "campus_boundary":
            continue
        pts = [xy(p[0], p[1]) for p in z["ring"]]
        if len(pts) >= 3:
            dr.line(pts + [pts[0]], fill=(138, 107, 190, 235), width=4)
    # 道路
    style = {
        "footway": (170, 192, 170, 150), "pedestrian": (160, 188, 160, 150), "steps": (170, 170, 170, 160),
        "path": (170, 192, 170, 140), "cycleway": (130, 175, 175, 160), "service": (215, 208, 194, 255),
        "residential": (208, 200, 182, 255), "unclassified": (218, 210, 192, 255), "living_street": (208, 200, 182, 255),
        "tertiary": (244, 196, 128, 255), "secondary": (236, 156, 88, 255), "primary": (219, 108, 76, 255),
        "trunk": (186, 78, 78, 255),
    }
    widths = {"footway": 2, "pedestrian": 2, "steps": 2, "path": 2, "cycleway": 2, "service": 3, "residential": 3,
              "unclassified": 3, "living_street": 3, "tertiary": 6, "secondary": 8, "primary": 10, "trunk": 12}
    order = ["footway", "pedestrian", "steps", "path", "cycleway", "service", "residential", "unclassified",
             "living_street", "tertiary", "secondary", "primary", "trunk"]
    for hw in order:
        for r in osm["roads"]:
            if r["highway"] != hw:
                continue
            pts = [xy(p[0], p[1]) for p in r["geom"]]
            if len(pts) >= 2:
                dr.line(pts, fill=style.get(hw, (200, 200, 200, 255)), width=widths.get(hw, 2), joint="curve")
    # 建筑
    for b in osm["buildings"]:
        pts = [xy(p[0], p[1]) for p in b["geom"]]
        if len(pts) >= 3:
            dr.polygon(pts, fill=(231, 225, 214, 235), outline=(198, 188, 174, 255))
    # 文字标注：先画道路名（大路）
    for r in osm["roads"]:
        if r["name"] and r["highway"] in ("primary", "secondary", "tertiary"):
            pts = [xy(p[0], p[1]) for p in r["geom"]]
            if len(pts) >= 2:
                mxp = pts[len(pts) // 2]
                dr.text((mxp[0] + 4, mxp[1] + 2), r["name"], fill=(110, 100, 90, 230), font=f_small)
    # POI 标注（避免过度重叠：只在范围内，带浅色底）
    # 关键地标优先，避免被食堂/宿舍标签挤掉（如 爱特楼）
    priority = ["jh_aite", "jh_xuehai", "nh_bohu_zhu", "nh_bohu_e", "nh_bohu_w", "nh_bohu_n",
                "nh_library", "mfs_library", "mfs_w_library", "mfs_feima", "nh_glxy", "jh_econ",
                "mfs_automation", "mfs_material", "mfs_jidian", "mfs_qiche", "mfs_hongyi",
                "nh_zhiyuan_canteen", "nh_huiyuan_canteen", "mfs_xinziyuan_canteen", "mfs_tianyuan_canteen",
                "jh_dorm_xuehai", "nh_dorm_yueyuan", "nh_dorm_zhiyuan", "nh_dorm_huiyuan", "jh_yunyuan_canteen"]
    prio_index = {k: i for i, k in enumerate(priority)}
    placed = []
    for n in sorted(graph["nodes"], key=lambda x: (prio_index.get(x["id"], 100),
                                                     {"college": 0, "canteen": 1, "dormitory": 2, "building": 3, "landmark": 4, "stop": 5}.get(x["type"], 9))):
        if not (lon0 <= n["lon"] <= lon1 and lat0 <= n["lat"] <= lat1):
            continue
        x, y = xy(n["lon"], n["lat"])
        col = TYPE_COLOR.get(n["type"], "#333333")
        # 简单避让：若与已放标签过近则只画点
        label = n.get("short_name") or n["name"]
        tw = dr.textlength(label, font=f_lab)
        box = (x + 6, y - 8, x + 10 + tw, y + 10)
        overlap = any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in placed)
        if not overlap:
            dr.rounded_rectangle(box, radius=3, fill=(255, 255, 255, 205))
            dr.text((x + 8, y - 8), label, fill=(30, 30, 30, 255), font=f_lab)
            placed.append(box)
        dr.ellipse([x - 4, y - 4, x + 4, y + 4], fill=col, outline=(255, 255, 255, 255))
    # 标题/图例
    dr.rectangle([0, 0, W, 86], fill=(255, 255, 255, 238))
    dr.text((36, 18), "武汉理工大学三校区校园地图", fill=(25, 35, 45, 255), font=f_title)
    dr.text((38, 62), "鉴湖（南湖校区北院） · 南湖（南院） · 马房山（东院/西院）｜底图：官方校园 GIS + OpenStreetMap（无需高德 API key）", fill=(90, 95, 100, 255), font=f_sub)
    # 图例（左下）
    lx, ly = 30, H - 195
    dr.rounded_rectangle([lx, ly, lx + 330, ly + 165], radius=8, fill=(255, 255, 255, 232), outline=(200, 195, 185, 255))
    dr.text((lx + 12, ly + 8), "图例", fill=(30, 30, 30, 255), font=f_sub)
    items = [("building", "教学楼/建筑"), ("college", "学院/教学科研单位"), ("canteen", "食堂"), ("dormitory", "学生宿舍"), ("stop", "班车站/停靠点"), ("landmark", "地标"), ("gate", "校门")]
    for i, (tp, lab) in enumerate(items):
        yy = ly + 40 + i * 16
        dr.ellipse([lx + 14, yy + 3, lx + 22, yy + 11], fill=TYPE_COLOR[tp])
        dr.text((lx + 30, yy - 1), lab, fill=(40, 40, 40, 255), font=f_small)
    # 功能区图例
    for i, (nm, col) in enumerate([("教学科研区", (220, 235, 250, 255)), ("生活服务区", (252, 235, 210, 255)), ("文体活动区", (221, 242, 216, 255))]):
        yy = ly + 40 + i * 16
        dr.rectangle([lx + 190, yy + 2, lx + 206, yy + 12], fill=col)
        dr.text((lx + 212, yy - 1), nm, fill=(40, 40, 40, 255), font=f_small)
    # 署名
    dr.text((W - 1010, H - 26), "数据：武汉理工大学校园地图服务系统 gis.whut.edu.cn（2026-12-20，OCN→WGS84 约 10–50m 误差） + © OpenStreetMap contributors (ODbL)", fill=(110, 110, 110, 255), font=f_small)
    img.save(path, "PNG", optimize=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-png", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(OUT_DIR, exist_ok=True)
    snap = load(SNAPSHOT)
    osm = load(OSM_MAP)
    graph = load(GRAPH)
    zones, roads, buildings, pois, hotspots = build_layers(snap, osm, graph)
    sizes = {}
    for name, feats in [("whut_campus_zones", zones), ("whut_campus_roads", roads), ("whut_campus_buildings", buildings),
                        ("whut_campus_pois", pois), ("whut_official_hotspots", hotspots)]:
        _, sz = dump_geojson(name, feats)
        sizes[name] = sz
        print(f"wrote {name}.geojson: {len(feats)} features, {sz/1024:.0f} KB")

    png = os.path.join(OUT_DIR, "whut_campus_map.png")
    png_ok = False
    if not args.no_png:
        try:
            render_png(snap, osm, graph, png)
            png_ok = True
            print(f"wrote {os.path.basename(png)}: {os.path.getsize(png)/1024:.0f} KB")
        except ImportError:
            print("[skip] 没有 pillow，未生成 PNG（用 DSH 自带 Python 或 pip install pillow 后重跑）")

    manifest = {
        "version": "whut-campus-map-0.1",
        "generated_at": datetime.now(TZ).replace(microsecond=0).isoformat(timespec="seconds"),
        "graph_version": graph["version"],
        "coordinate_system": "WGS84 (EPSG:4326)",
        "bounds": BOUNDS,
        "static_bounds_note": "whut_campus_map.png 与 zones/roads/buildings 图层聚焦三校区（鉴湖/南湖/马房山）；pois 另含余家头/徐东 5 个教学班车停靠点（static_outside_ids），本轮未重绘余区 OSM 底图。",
        "static_outside_ids": [n["id"] for n in graph["nodes"] if not (BOUNDS["west"] <= n["lon"] <= BOUNDS["east"] and BOUNDS["south"] <= n["lat"] <= BOUNDS["north"])],
        "layers": [
            {"id": "zones", "name": "校区边界与功能区", "file": "whut_campus_zones.geojson", "geometry": "Polygon", "count": len(zones),
             "description": "官方校区边界 + 教学科研区/生活服务区/文体活动区；属性 kind=campus|zone"},
            {"id": "roads", "name": "道路", "file": "whut_campus_roads.geojson", "geometry": "LineString", "count": len(roads),
             "description": "OpenStreetMap 道路（name/highway/osm_id）"},
            {"id": "buildings", "name": "建筑轮廓", "file": "whut_campus_buildings.geojson", "geometry": "Polygon", "count": len(buildings),
             "description": "OpenStreetMap 建筑轮廓（name/building/osm_id）"},
            {"id": "pois", "name": "地点清单（%d 节点 + 校门）" % len(graph["nodes"]), "file": "whut_campus_pois.geojson", "geometry": "Point", "count": len(pois),
             "description": "规划器图中地点/站点（type/campus/aliases）+ 官方校门；含 2026-12-23 新增的余家头/徐东教学班车停靠点（在静态图视野之外）"},
            {"id": "hotspots", "name": "官方建筑热点", "file": "whut_official_hotspots.geojson", "geometry": "Point", "count": len(hotspots),
             "description": "官方校园 GIS 385 个建筑热点（仅点，无路网信息；不能用于规划）"},
            {"id": "preview", "name": "静态地图（PNG）", "file": "whut_campus_map.png", "geometry": "Raster", "available": png_ok},
        ],
        "static_image": "whut_campus_map.png" if png_ok else None,
        "attribution": [
            "校园边界/功能区/学院/食堂/校门/建筑热点：武汉理工大学校园地图服务系统 https://gis.whut.edu.cn/index.shtml（公开页面数据，2026-12-20 抓取；版权归学校）",
            "建筑轮廓/道路：© OpenStreetMap contributors，ODbL（2026-12-19 湖北 extract 快照）",
        ],
        "coordinate_note": "官方 GIS 使用站点本地 OCN 坐标；以 6 个已知同名建筑为锚点做仿射拟合转 WGS84（约 10–50m 误差，L0，不是实测）；OSM 为 WGS84。高德/腾讯底图是 GCJ-02，混用需转换。",
        "no_api_key": "本图完全离线生成：官方校园 GIS 公开数据 + OpenStreetMap；不需要高德/百度 API key，也不请求高德瓦片。",
        "serve": {"manifest": "/map", "layer": "/map/{id}", "preview": "/map/preview"},
        "files": {k: f"{k}.geojson" for k in ["whut_campus_zones", "whut_campus_roads", "whut_campus_buildings", "whut_campus_pois", "whut_official_hotspots"]},
        "sizes_kb": {k: round(v / 1024) for k, v in sizes.items()},
    }
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("wrote manifest.json")


if __name__ == "__main__":
    main()
