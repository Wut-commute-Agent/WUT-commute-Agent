# data · 图数据与校园地图

## 当前版本（唯一被规划器读取）

**`graph.campus-mm.json`** —— 多校区多模式通勤图，`version = "campus-mm-0.6"`，WGS84，约 58.1MB（紧凑 JSON）。

| 项 | 值 |
| --- | --- |
| 节点 | **106**：91 个地点 + 15 个站点。地点 = 33 building + 8 landmark + 9 canteen + 11 dormitory（园区）+ 15 college + 15 gate；站点 = 15 个（10 个叮叮车/校园巴士站 + 5 个教学班车/余区徐东停靠点） |
| 步行边 | **11130** 有向边 = 任意两节点间最短路（每条含 `steps[]` 导航、`geometry` 折线、`way_ids`、`road_names`、`confidence`、`source`）；OSM extract 已扩到余区/徐东（30.494–30.622°N, 114.300–114.385°E） |
| 公交乘车段 | **220** 条 `bus_rides`：鉴湖线 去/回、西院线 去/回、校园巴士 去/回（周一–四 + 周五两套）、慧园专线 去/回 = 41；**教学通勤班车 1/2/3 号线 去/回 = 179**（56 + 81 + 42；逐班次 `departures`、`board_buffer_minutes=5`、`service_days=[1..5]`） |
| 人工估算段 | **19 对（38 条有向边）**：博学楼群步道（新1–新4/博学广场 10 对）、站前步道（站点↔楼/广场/慧苑餐厅 9 对） |
| 来源 | OpenStreetMap 湖北 extract（2026-12-19，ODbL）+ 校方《校园命名方案》 + 《武理出行-叮叮车最新运营方案》 + 官方校园 GIS（食堂/学院/宿舍/校门点，2026-12-20，L0）+ 后勤集团《2026年秋季学期教学通勤班车安排的通知》（2026-11-09，见 docs/07 §8） |

- 结构/字段/生成方法：见 [`docs/08-三校区路网与天气感知设计.md`](../docs/08-三校区路网与天气感知设计.md) §3–§4、[`docs/11-校园地图与地点扩展.md`](../docs/11-校园地图与地点扩展.md)、[`docs/10-实现规范-v0.3.md`](../docs/10-实现规范-v0.3.md) §2。
- 地点表（id / 名称 / 别名 / 坐标）：`nodes[]`；歧义组：顶层 `ambiguous_aliases`。
- 2026-12-20 新增：食堂 9（智苑/越苑/韵苑/慧苑餐厅/雅苑/莘子苑/临桂苑/恬苑/升升）、宿舍 7 个园区（学海/越苑/智苑/慧园/西院/东院/升升；每个楼名都是别名）、学院/单位 15（经济学院、自动化学院、外国语学院、化生学院、艺设学院、资环学院、土木、马院、法社、国际教育、继续教育、创业、材料国际化示范、体育部、安全应急）。
- 2026-12-23 新增：教学通勤班车 1/2/3 号线（见 docs/07 §8）+ 9 个停靠点（余区大学生活动中心/希岸酒店门口/武车路（西）/江南车管所/友谊小区/数学与统计楼/南湖南院南门/东院大门口/西院大门口）。
- **不是实测数据**：步行耗时 = 距离 / 1.2 m/s（p90 0.92 m/s）；乘车时长、校园巴士 20 分钟间隔、慧园专线 10 分钟间隔与工作日假设均为估算（L0）；教学班车乘车时长为 L0 估算（直线×1.25÷20km/h，最少 2min），发车时刻为通知原表；大环线未建模；官方 GIS 点位 OCN→WGS84 仿射约 10–50m（L0）。
- **教学通勤班车（2026-12-23）**：1/2/3 号线；原通知面向教职工，**团队 2026-12-23 确认学生可乘坐**（note 已改）；周一至周五，周末/节假日停运；提前 5 分钟候车；新增 9 个停靠点（余区/徐东 5 + 三校区 4）；详见 [docs/07 §8](../docs/07-叮叮车运营资料档.md)。
- **2026-12-26 新增（campus-mm-0.6）**：按官方 GIS 385 标注补齐 28 个校内高频地点（宿舍聚合 4 / 校门 12 / 体育 4 / 服务 1 / 医院 2 / 教学科研 5）+ 大量别名；图 106 节点 / 11130 步行边 / 58.1MB；见 [docs/13](../docs/13-地图标注地点补齐-2026-12-26.md)。

重建（需要 `pip install osmium` 与湖北 extract，约 60MB，下载地址见 `docs/08` §2）：

```powershell
# 下载 https://download.openstreetmap.fr/extracts/asia/china/hubei.osm.pbf
python tools/build_campus_graph.py --pbf D:\data\hubei.osm.pbf --save-extract data\osm_campus_extract.json
# 之后可离线重建：
python tools/build_campus_graph.py --extract data\osm_campus_extract.json
```

地点/别名/站点/线路定义在 [`tools/campus_places.py`](../tools/campus_places.py)；构建器 [`tools/build_campus_graph.py`](../tools/build_campus_graph.py)。

## 校园地图（`data/map/`，不调用高德 key）

由 `tools/build_campus_map.py` 从 `data/sources/` 的两个快照离线生成：

| 文件 | 内容 | 数量 |
| --- | --- | --- |
| `whut_campus_zones.geojson` | 校区边界 + 功能区（教学科研区/生活服务区/文体活动区） | 88 面 |
| `whut_campus_roads.geojson` | OSM 道路 | 1122 线 |
| `whut_campus_buildings.geojson` | OSM 建筑轮廓 | 1343 面 |
| `whut_campus_pois.geojson` | 图 106 节点 + 7 校门（type/campus/aliases；含 12-26 新增 28 个校内高频地点）；余区/徐东 5 停靠点在静态图视野外（`manifest.static_outside_ids`） | 113 点 |
| `whut_official_hotspots.geojson` | 官方 385 个建筑热点（地图搜索底库，不进规划） | 385 点 |
| `whut_campus_map.png` | 2000×1500 静态地图（README/PPT 直接用） | — |
| `manifest.json` | 图层索引/bounds/署名/坐标说明（`GET /map` 返回它） | — |

数据源快照（`data/sources/`）：

- `gis_whut_snapshot.json`：官方校园地图服务系统（`https://gis.whut.edu.cn/index.shtml`，2026-12-20 抓取）的 27 学院/单位、8 食堂、7 校门、385 建筑热点、88 面；含 OCN→WGS84 的仿射参数与 6 个锚点。**版权归武汉理工大学，仅用于校内项目演示。**
- `osm_campus_map_extract.json`：OSM 建筑/道路（2026-12-19；© OpenStreetMap contributors，ODbL）。

详见 [`docs/11-校园地图与地点扩展.md`](../docs/11-校园地图与地点扩展.md)。

## 历史文件（不再被规划器读取，仅留档）

| 文件 | 说明 |
| --- | --- |
| `graph.jianhu-bohu.json` | v0.1 单 OD（鉴湖主楼→博学主楼）的 11 节点图；旧节点 id（`jh_main` 等）已废弃；`docs/06` 为历史设计文档 |
| `graph.sample.json` | v0.1 契约样例小图 |

> 当前契约是 `contract/v0.2/`；旧 `contract/v0.1/` 仅留档。新代码不要引用上面两个旧文件。
