# data · 图数据

## 当前版本（唯一被规划器读取）

**`graph.campus-mm.json`** —— 三校区多模式通勤图，`version = "campus-mm-0.3"`，WGS84，约 6.0MB（紧凑 JSON）。

| 项 | 值 |
| --- | --- |
| 节点 | **40**：30 个地点（鉴湖 7 / 南湖 11 / 马房山 12）+ 10 个叮叮车/校园巴士站点 |
| 步行边 | **1560** 有向边 = 任意两节点间最短路（每条含 `steps[]` 导航、`geometry` 折线、`way_ids`、`road_names`、`confidence`、`source`） |
| 公交乘车段 | **41** 条 `bus_rides`：鉴湖线 去/回、西院线 去/回、校园巴士 去/回（周一–四 + 周五两套）、慧园专线 去/回；含上车站发车时刻、乘车分钟、站序、`service_days` |
| 人工估算段 | 18 对（36 条有向边）：博学楼群步道（新1–新4/博学广场）、站前步道（站点↔楼，如 博学东楼站→新1、管理学院站→管理学院楼） |
| 来源 | OpenStreetMap 湖北 extract（2026-12-19，ODbL）+ 校方命名方案 + 《武理出行-叮叮车最新运营方案》 |

- 结构/字段/生成方法：见 [`docs/08-三校区路网与天气感知设计.md`](../docs/08-三校区路网与天气感知设计.md) §3–§4 与 [`docs/10-实现规范-v0.3.md`](../docs/10-实现规范-v0.3.md) §2。
- 地点表（id / 名称 / 别名 / 坐标）：`nodes[]`；歧义组：顶层 `ambiguous_aliases`。
- **不是实测数据**：步行耗时 = 距离 / 1.2 m/s（p90 0.92 m/s）；乘车时长、校园巴士 20 分钟间隔、慧园专线 10 分钟间隔与工作日假设均为估算（L0）；大环线未建模。
- 重建（需要 `pip install osmium` 与湖北 extract，约 60MB，下载地址见 `docs/08` §2）：

```powershell
# 下载 https://download.openstreetmap.fr/extracts/asia/china/hubei.osm.pbf
python tools/build_campus_graph.py --pbf D:\data\hubei.osm.pbf --save-extract data\osm_campus_extract.json
# 之后可离线重建：
python tools/build_campus_graph.py --extract data\osm_campus_extract.json
```

地点/别名/站点/线路定义在 [`tools/campus_places.py`](../tools/campus_places.py)；构建器 [`tools/build_campus_graph.py`](../tools/build_campus_graph.py)。

## 历史文件（不再被规划器读取，仅留档）

| 文件 | 说明 |
| --- | --- |
| `graph.jianhu-bohu.json` | v0.1 单 OD（鉴湖主楼→博学主楼）的 11 节点图；旧节点 id（`jh_main` 等）已废弃；`docs/06` 为历史设计文档 |
| `graph.sample.json` | v0.1 契约样例小图 |

> 当前契约是 `contract/v0.2/`；旧 `contract/v0.1/` 仅留档。新代码不要引用上面两个旧文件。
