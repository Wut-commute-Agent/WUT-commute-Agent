"""places：运行时从 data/graph.campus-mm.json 读取别名 / 歧义组 / 路名（真实图）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent import places  # noqa: E402


class TestPlaces(unittest.TestCase):
    def test_graph_loaded(self):
        g = places.load_graph()
        self.assertEqual(places.graph_version(), "campus-mm-0.5")
        self.assertGreaterEqual(len(g["nodes"]), 40)
        self.assertGreaterEqual(len(places.nodes()), 40)
        self.assertEqual(places.graph_path().name, "graph.campus-mm.json")

    def test_aliases_come_from_graph(self):
        ids = [h.node_id for h in places.resolve("从鉴湖爱特楼到学海楼怎么走")]
        self.assertEqual(ids, ["jh_aite", "jh_xuehai"])
        # 图里真实存在的别名
        for alias, expected in (
            ("鉴4", "jh_xuehai"),
            ("IT楼", "jh_aite"),
            ("鉴湖主楼", "jh_aite"),
            ("东院图书馆", "mfs_library"),
            ("管院楼", "nh_glxy"),
            ("叮叮车爱特楼站", "jh_aite_stop"),
        ):
            hits = places.resolve(alias)
            self.assertEqual([h.node_id for h in hits], [expected], alias)

    def test_long_alias_wins(self):
        ids = [h.node_id for h in places.resolve("从南湖图书馆到西院图书馆")]
        self.assertEqual(ids, ["nh_library", "mfs_w_library"])
        ids2 = [h.node_id for h in places.resolve("从鉴湖到马房山图书馆")]
        self.assertEqual(ids2, ["jh_aite", "mfs_library"])

    def test_ambiguous_groups_from_graph(self):
        groups = places.ambiguous_groups()
        self.assertEqual(groups["博学楼"], ["nh_bohu_zhu", "nh_bohu_e", "nh_bohu_w", "nh_bohu_n"])
        self.assertEqual(groups["图书馆"], ["nh_library", "mfs_library", "mfs_w_library"])
        self.assertEqual(len(groups["教学楼"]), 6)
        hits = places.resolve("博学楼")
        self.assertTrue(hits[0].ambiguous)
        self.assertEqual(hits[0].candidates, groups["博学楼"])

    def test_teaching_building_group_alias(self):
        hits = places.resolve("从教学楼到爱特楼")
        self.assertEqual(len(hits), 2)
        self.assertTrue(hits[0].ambiguous)
        self.assertEqual(hits[0].matched, "教学楼")
        self.assertEqual(len(hits[0].candidates), 6)

    def test_display_name_short_and_full(self):
        self.assertEqual(places.display_name("jh_aite"), "爱特楼")
        self.assertIn("东院教四楼", places.display_name("mfs_hongyi"))   # short_name 以最新图为准
        self.assertEqual(places.display_name("jh_aite", full=True), "爱特楼（鉴湖主楼）")
        self.assertEqual(places.display_name("unknown_node"), "unknown_node")

    def test_no_overlap_and_unknown_text(self):
        self.assertEqual(places.resolve("从食堂到宿舍"), [])
        hits = places.resolve("从爱特楼到学海楼")
        self.assertEqual([(h.start, h.end) for h in hits], [(1, 4), (5, 8)])
        self.assertGreaterEqual(hits[0].confidence, 0.7)

    def test_road_names_from_graph(self):
        roads = places.all_road_names()
        for must in ("工大路", "校内道路", "博学路", "地下通道", "南湖地下通道", "博学楼群步道", "站前步道"):
            self.assertIn(must, roads)

    def test_reload_invalidates_road_cache(self):
        before = places.all_road_names()
        self.assertIn("站前步道", before)
        places.reload()
        after = places.all_road_names()
        self.assertEqual(before, after)
        self.assertIsNot(before, after)

    def test_all_aliases_include_required_names(self):
        aliases = places.all_aliases()
        for must in ("爱特楼", "学海楼", "博学主楼", "博学东楼", "博学西楼", "博学北楼",
                     "南湖图书馆", "马房山图书馆", "西院图书馆", "管理学院", "飞马广场", "弘毅楼"):
            self.assertIn(must, aliases)

    def test_cached_and_reload(self):
        first = places.load_graph()
        second = places.load_graph()
        self.assertIs(first, second)
        places.reload()
        third = places.load_graph()
        self.assertIsNot(first, third)
        self.assertEqual(third["version"], "campus-mm-0.5")


if __name__ == "__main__":
    unittest.main()
