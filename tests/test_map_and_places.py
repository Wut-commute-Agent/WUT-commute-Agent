# -*- coding: utf-8 -*-
"""校园地图资产 + 新增地点（宿舍/食堂/学院）的回归测试。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAP = ROOT / "data" / "map"
GRAPH = ROOT / "data" / "graph.campus-mm.json"


class MapAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((MAP / "manifest.json").read_text(encoding="utf-8"))
        cls.graph = json.loads(GRAPH.read_text(encoding="utf-8"))
        cls.layer_files = {
            "zones": "whut_campus_zones.geojson", "roads": "whut_campus_roads.geojson",
            "buildings": "whut_campus_buildings.geojson", "pois": "whut_campus_pois.geojson",
            "hotspots": "whut_official_hotspots.geojson",
        }

    def test_manifest_and_layers_exist(self):
        m = self.manifest
        self.assertEqual(m["coordinate_system"], "WGS84 (EPSG:4326)")
        self.assertEqual(m["graph_version"], self.graph["version"])
        self.assertTrue(m["no_api_key"].startswith("本图完全离线生成"))
        self.assertEqual(m["serve"]["manifest"], "/map")
        ids = {x["id"] for x in m["layers"]}
        for k in ["zones", "roads", "buildings", "pois", "hotspots", "preview"]:
            self.assertIn(k, ids)

    def test_geojson_counts_and_bounds(self):
        counts = {}
        for lid, fname in self.layer_files.items():
            obj = json.loads((MAP / fname).read_text(encoding="utf-8"))
            self.assertEqual(obj["type"], "FeatureCollection")
            counts[lid] = len(obj["features"])
            self.assertGreater(counts[lid], 0)
        layer_by_id = {x["id"]: x for x in self.manifest["layers"]}
        for lid, n in counts.items():
            self.assertEqual(layer_by_id[lid]["count"], n, lid)
        # 官方 385 个建筑热点（三校区快照）；图里 106 节点 + 7 校门 = 113
        self.assertEqual(counts["hotspots"], 385)
        self.assertEqual(counts["pois"], len(self.graph["nodes"]) + 7)
        self.assertEqual(counts["zones"], 88)
        # 坐标必须在三校区范围附近
        pois = json.loads((MAP / self.layer_files["pois"]).read_text(encoding="utf-8"))["features"]
        for f in pois:
            lon, lat = f["geometry"]["coordinates"]
            self.assertTrue(114.30 < lon < 114.37 and 30.49 < lat < 30.62, f["properties"]["name"])
        # 静态图/底图聚焦三校区；余区/徐东 5 个班车停靠点在 pois 里但不在静态图视野
        outside = self.manifest["static_outside_ids"]
        self.assertEqual(set(outside), {"yu_activity_center", "yu_xian_hotel", "yu_wuche_road_w", "yu_cheguan_suo", "yu_youyi_xiaoqu"})

    def test_zones_and_preview(self):
        zones = json.loads((MAP / self.layer_files["zones"]).read_text(encoding="utf-8"))["features"]
        kinds = {f["properties"]["kind"] for f in zones}
        self.assertEqual(kinds, {"campus", "zone"})
        campus_names = {f["properties"]["name"] for f in zones if f["properties"]["kind"] == "campus"}
        self.assertTrue(any("南湖" in n for n in campus_names), campus_names)
        self.assertTrue(any("马房山" in n for n in campus_names), campus_names)
        png = MAP / "whut_campus_map.png"
        self.assertTrue(png.exists())
        self.assertGreater(png.stat().st_size, 100_000)

    def test_graph_nodes_are_all_pois(self):
        pois = json.loads((MAP / self.layer_files["pois"]).read_text(encoding="utf-8"))["features"]
        ids = {f["properties"]["id"] for f in pois if f["properties"].get("source") == "graph"}
        self.assertEqual(ids, {n["id"] for n in self.graph["nodes"]})


class PlaceExpansion(unittest.TestCase):
    """宿舍/食堂/学院名 → 节点：通过真实 NLU 验证别名可被自然语言命中。"""

    @classmethod
    def setUpClass(cls):
        from agent import text_parser
        cls.parser = text_parser

    def _parse(self, text):
        return self.parser.parse(text, now=None)

    def test_dorms(self):
        cases = {
            "从学海3舍到博学主楼怎么走": ("jh_dorm_xuehai", "nh_bohu_zhu"),
            "从越苑5舍到学海楼怎么走": ("nh_dorm_yueyuan", "jh_xuehai"),
            "从智苑10舍到南湖图书馆怎么走": ("nh_dorm_zhiyuan", "nh_library"),
            "从慧园2舍到慧苑餐厅怎么走": ("nh_dorm_huiyuan", "nh_huiyuan_canteen"),
            "从西院14舍到恬苑食堂怎么走": ("mfs_dorm_west", "mfs_tianyuan_canteen"),
            "从东院7舍到莘子苑食堂怎么走": ("mfs_dorm_east", "mfs_xinziyuan_canteen"),
            "从升升公寓到南湖图书馆怎么走": ("ss_dorm", "nh_library"),
        }
        for text, (o, d) in cases.items():
            p = self._parse(text)
            self.assertEqual(p["intent"], "route", text)
            self.assertEqual(p["query"]["origin"]["node_id"], o, text)
            self.assertEqual(p["query"]["destination"]["node_id"], d, text)

    def test_canteens(self):
        cases = {
            "从雅苑食堂到韵苑食堂怎么走": ("jh_yayuan", "jh_yunyuan_canteen"),
            "从智苑食堂到越苑食堂怎么走": ("nh_zhiyuan_canteen", "nh_yueyuan"),
            "从慧苑食堂到博学西楼怎么走": ("nh_huiyuan_canteen", "nh_bohu_w"),
            "从西院食堂到马房山图书馆怎么走": ("mfs_tianyuan_canteen", "mfs_library"),
            "从莘子苑食堂到东院教四楼怎么走": ("mfs_xinziyuan_canteen", "mfs_hongyi"),
            "从临桂园食堂到管理学院怎么走": ("mfs_linguiyuan_canteen", "nh_glxy"),
            "从升升食堂到越苑食堂怎么走": ("ss_canteen", "nh_yueyuan"),
        }
        for text, (o, d) in cases.items():
            p = self._parse(text)
            self.assertEqual(p["intent"], "route", text)
            self.assertEqual(p["query"]["origin"]["node_id"], o, text)
            self.assertEqual(p["query"]["destination"]["node_id"], d, text)

    def test_colleges(self):
        cases = {
            "从经济学院到管理学院怎么走": ("jh_econ", "nh_glxy"),
            "从自动化学院到马房山图书馆怎么走": ("mfs_automation", "mfs_library"),
            "从外国语学院到学海楼怎么走": ("jh_foreign_lang", "jh_xuehai"),
            "从化学化工与生命科学学院到理学院怎么走": ("nh_chem", "nh_science"),
            "从艺术与设计学院到博学主楼怎么走": ("nh_art", "nh_bohu_zhu"),
            "从资源与环境工程学院到材料学院怎么走": ("mfs_zihuan", "mfs_material"),
            "从土木工程与建筑学院到西院图书馆怎么走": ("mfs_civil", "mfs_w_library"),
            "从马克思主义学院到东院教四楼怎么走": ("mfs_marxism", "mfs_hongyi"),
            "从安全科学与应急管理学院到汽车学院怎么走": ("mfs_safety", "mfs_qiche"),
            "从求实楼到飞马广场怎么走": ("mfs_automation", "mfs_feima"),
            "从化学楼到南湖图书馆怎么走": ("nh_chem", "nh_library"),
            "从计算机学院到博学主楼怎么走": ("jh_xuehai", "nh_bohu_zhu"),
            "从信息工程学院到爱特楼怎么走": ("jh_aite", "jh_aite"),  # 同点 → same_place 标志/澄清
        }
        for text, (o, d) in cases.items():
            p = self._parse(text)
            self.assertEqual(p["intent"], "route", text)
            self.assertEqual(p["query"]["origin"]["node_id"], o, text)
            self.assertEqual(p["query"]["destination"]["node_id"], d, text)

    def test_graph_node_counts(self):
        g = json.loads(GRAPH.read_text(encoding="utf-8"))
        from collections import Counter
        c = Counter(n["type"] for n in g["nodes"])
        self.assertEqual(len(g["nodes"]), 106)
        self.assertEqual(c["dormitory"], 11)
        self.assertEqual(c["canteen"], 9)
        self.assertEqual(c["college"], 15)
        self.assertEqual(c["stop"], 15)
        self.assertEqual(c["building"], 33)
        self.assertEqual(c["landmark"], 8)
        self.assertEqual(c["gate"], 15)

    def test_teaching_shuttle_aliases(self):
        """2026-12-23 新增：教学通勤班车停靠点 / 官方站名别名。"""
        cases = {
            "从余区大学生活动中心到马区西院飞马广场怎么走": ("yu_activity_center", "mfs_feima"),
            "从南湖南院南门到东院教四楼怎么走": ("nh_south_gate", "mfs_hongyi"),
            "从希岸酒店门口到马区东院大门口怎么走": ("yu_xian_hotel", "mfs_e_gate"),
            "从数学与统计楼到东院桂竹园南路图书馆怎么走": ("nh_math_stats", "mfs_library"),
            "从江南车管所到友谊小区怎么走": ("yu_cheguan_suo", "yu_youyi_xiaoqu"),
            "从武车路（西）到西院大门口怎么走": ("yu_wuche_road_w", "mfs_w_gate"),
            "从南院博学东楼到北院爱特楼怎么走": ("nh_bohu_e", "jh_aite"),
            "从化学化工学院到西院飞马广场怎么走": ("nh_chem", "mfs_feima"),
        }
        for text, (o, d) in cases.items():
            p = self._parse(text)
            self.assertEqual(p["intent"], "route", text)
            self.assertEqual(p["query"]["origin"]["node_id"], o, text)
            self.assertEqual(p["query"]["destination"]["node_id"], d, text)

    def test_gis_map_places(self):
        """2026-12-26：官方 GIS 385 标注补齐的三校区高频地点（28 个新节点 + 别名）。"""
        cases = {
            "从北1舍到博学主楼怎么走": ("jh_dorm_beiyuan", "nh_bohu_zhu"),
            "从卓园2舍到越苑食堂怎么走": ("nh_dorm_zhuoyuan", "nh_yueyuan"),
            "从升升公寓F栋到南湖图书馆怎么走": ("ss_dorm", "nh_library"),
            "从西22栋到东院南门怎么走": ("mfs_dorm_west2", "mfs_e_south_gate"),
            "从鉴湖大门到逸夫楼怎么走": ("jh_jiandihu_gate", "mfs_yifu"),
            "从南湖体育场到南湖体育中心怎么走": ("nh_stadium", "nh_sports_center"),
            "从西院校医院到管理学院怎么走": ("mfs_w_hospital", "nh_glxy"),
            "从北院学生公寓到博学主楼怎么走": ("jh_dorm_beiyuan", "nh_bohu_zhu"),
            "从东院南区宿舍到东院科研楼群怎么走": ("mfs_dorm_south", "mfs_e_research"),
            "从立行楼到化学化工学院怎么走": ("nh_lizi", "nh_chem"),
            "从南湖超市到南湖体育馆怎么走": ("nh_service_building", "nh_gym"),
            "从西院留学生公寓到西院图书馆怎么走": ("mfs_dorm_west", "mfs_w_library"),
            "从东院留学生公寓到东院体育馆怎么走": ("mfs_dorm_east", "mfs_e_gym"),
            "从文荟东门到南湖南院南门怎么走": ("nh_wenhui_gate", "nh_south_gate"),
            "从致远楼到思源楼怎么走": ("mfs_zhiyuan", "mfs_siyuan"),
        }
        for text, (o, d) in cases.items():
            p = self._parse(text)
            self.assertEqual(p["intent"], "route", text)
            self.assertEqual(p["query"]["origin"]["node_id"], o, text)
            self.assertEqual(p["query"]["destination"]["node_id"], d, text)


class TeachingShuttleData(unittest.TestCase):
    """教学通勤班车（后勤集团 2026-11-09 通知）时刻表入图校验。"""

    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads(GRAPH.read_text(encoding="utf-8"))
        cls.rides = [r for r in cls.graph["bus_rides"] if str(r.get("line_id", "")).startswith("teaching_")]

    def _ride(self, line, direction, frm, to):
        return next(r for r in self.rides if r["line_id"] == line and r["direction"] == direction and r["from"] == frm and r["to"] == to)

    def test_lines_and_counts(self):
        from collections import Counter
        c = Counter(r["line_id"] for r in self.rides)
        self.assertEqual(c, {"teaching_1": 56, "teaching_2": 81, "teaching_3": 42})
        self.assertEqual(len(self.graph["bus_rides"]), 220)
        for r in self.rides:
            self.assertEqual(r["service_days"], [1, 2, 3, 4, 5])
            self.assertEqual(r["board_buffer_minutes"], 5)
            self.assertEqual(r["vehicle"], "教学通勤班车")
            self.assertIn("学生可乘坐", r["note"])
            self.assertEqual(r["source"]["updated_at"], "2026-11-09")

    def test_route1_timetable(self):
        go = self._ride("teaching_1", "去行", "yu_activity_center", "mfs_hongyi")
        self.assertEqual(go["departures"], ["07:30", "13:30", "17:30"])
        self.assertEqual(go["ride_minutes"], 52)
        self.assertEqual(go["stops"][0], "余区大学生活动中心")
        self.assertEqual(go["stops"][-1], "弘毅楼（原东院教四楼）")
        back = self._ride("teaching_1", "回行", "mfs_hongyi", "yu_activity_center")
        self.assertEqual(back["departures"], ["17:30"])
        self.assertEqual(back["ride_minutes"], 49)

    def test_route2_timetable(self):
        go = self._ride("teaching_2", "去行", "nh_south_gate", "yu_activity_center")
        self.assertEqual(go["departures"], ["06:50", "08:40", "09:50", "12:30", "13:00", "15:50", "18:30", "21:35"])
        self.assertEqual(go["ride_minutes"], 57)
        back = self._ride("teaching_2", "回行", "yu_activity_center", "nh_south_gate")
        self.assertEqual(back["departures"], ["06:50", "08:40", "09:50", "12:30", "13:00", "15:50", "18:30", "21:35"])
        self.assertEqual(back["ride_minutes"], 58)
        self.assertEqual(back["stops"][0], "余区大学生活动中心")
        self.assertEqual(back["stops"][-1], "南湖南院南门（卓越路转盘）")

    def test_route3_timetable(self):
        go = self._ride("teaching_3", "去行", "mfs_hongyi", "nh_bohu_e")
        self.assertEqual(go["departures"], ["07:15", "08:10", "09:10", "13:30", "16:00", "17:10", "18:30"])
        self.assertEqual(go["ride_minutes"], 15)
        back = self._ride("teaching_3", "回行", "nh_bohu_e", "mfs_hongyi")
        self.assertEqual(back["departures"], ["10:00", "12:40", "16:45", "17:10", "18:40", "21:45"])
        self.assertEqual(back["ride_minutes"], 15)


class MapEndpoint(unittest.TestCase):
    """agent 的 /map 系列端点（无需启动 uvicorn，直接调 handler）。"""

    @classmethod
    def setUpClass(cls):
        try:
            from agent import web_service
        except Exception as exc:  # pragma: no cover
            raise unittest.SkipTest(f"fastapi 未安装：{exc}")
        cls.ws = web_service

    def test_manifest_and_layers(self):
        m = self.ws.map_manifest()
        self.assertEqual(m["serve"]["layer"], "/map/{id}")
        resp = self.ws.map_layer("zones")
        zones = json.loads(resp.body)  # JSONResponse
        self.assertEqual(zones["type"], "FeatureCollection")
        self.assertGreater(len(zones["features"]), 10)
        with self.assertRaises(Exception):
            self.ws.map_layer("no_such_layer")

    def test_preview(self):
        resp = self.ws.map_preview()
        self.assertTrue(str(resp.path).endswith("whut_campus_map.png"))
        self.assertTrue(Path(resp.path).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
