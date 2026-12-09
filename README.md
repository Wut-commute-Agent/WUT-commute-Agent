# WUT 通勤智能体（武汉理工大学出行智能体）

给武理学生规划跨校区路线。核心竞争力：**商业地图没有的校内通路**（地下通道、叮叮车班次、禁骑规则），以及一个直击痛点的答案——**「8 点前到，我最晚几点必须出发」**。

> 仓库当前只包含**算法（C++）与智能体（Python）**两个岗位的代码。前后端由团队其他成员开发，本仓库提供它们接入所需的全部契约与调用示例。

## 30 秒跑起来

```powershell
# 1. 构建 C++ 规划器（本机已装好 MinGW：g++14 / cmake / ninja）
pwsh planner-cpp/build.ps1

# 2. 不起服务，直接问一句话（命令行全链路）
python -m agent.cli "从鉴湖主楼到博学主楼，八点前到"

# 3. 或起 HTTP 服务给后端调
pip install -r agent/requirements.txt
uvicorn agent.web_service:app --port 8000
```

实际输出：

```
建议 07:38 出发：步行 6 分钟到地下通道北口（鉴湖侧），步行 3 分钟到地下通道南口（南院侧），
步行 5 分钟到博学主楼（新1）。全程约 14 分钟，07:52 到，步行约 901 米。
按时刻表能赶上，最晚 07:38 出发。
```

## 目录：每个文件夹是干什么的

| 目录 | 是什么 | 谁主要用它 |
| --- | --- | --- |
| [`planner-cpp/`](planner-cpp/README.md) | **C++ 路线规划器**（可执行文件 `planner_cli`，stdin 收 JSON → stdout 出 JSON） | 后端（进程调用）、算法岗 |
| [`agent/`](agent/README.md) | **Python 智能体服务**：自然语言解析 → 调规划器 → 渲染成话，暴露 FastAPI | 后端（HTTP 调用） |
| [`contract/v0.1/`](contract/v0.1/README.md) | **接口契约**：请求/响应 JSON Schema + 样例，三方唯一的对接依据 | 后端 + 前端 + 算法 |
| [`data/`](data/graph.jianhu-bohu.json) | **图数据**：节点、边、班次（当前为估算值，标 L0 待实测） | 数据采集、算法岗 |
| [`tools/`](tools/) | 验证工具：参考实现、双跑一致性校验、场景演示 | 算法岗 |
| [`tests/cases/`](tests/cases/) | 黄金样例：输入 → 期望输出 | 算法岗、CI |
| [`docs/`](docs/) | 设计文档（算法、ADL、事实核查） | 全员 |
| [`scripts/validate_contract.py`](scripts/validate_contract.py) | 契约与输出校验 | 开发 |
| [`third_party/`](third_party/nlohmann/LICENSE.MIT) | 第三方依赖（nlohmann/json，MIT） | — |

## 给后端开发者（Java）

两种调用方式，推荐 A：

**方式 A：HTTP 调智能体服务（推荐，不用管 C++）**

```bash
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"text":"从鉴湖主楼到博学主楼，八点前到"}'
```

四个端点：`/health`（探活）`/nlu/parse`（只解析）`/plan`（只规划）`/chat`（全链路）。详见 [`agent/README.md`](agent/README.md)。

**方式 B：直接调 C++ CLI（进程调用，示例）**

```java
// Spring Boot 里这样调（把 JSON 写进 stdin，读 stdout）
ProcessBuilder pb = new ProcessBuilder(
    "planner-cpp/build/planner_cli.exe",
    "data/graph.jianhu-bohu.json");
Process p = pb.start();
p.getOutputStream().write(requestJson.getBytes(StandardCharsets.UTF_8));
p.getOutputStream().close();
String response = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
// response 就是符合 contract/v0.1/response.schema.json 的 JSON
```

**约定**：永远输出合法 JSON（出错也输出 `status + error`），退出码 0=业务结果（含 NO_ROUTE）、2=请求非法、3=内部错误。时间一律 `+08:00` 绝对时间，相对时间（"十分钟后"）由智能体层解析，后端不用管。

## 给前端开发者

你不需要知道 C++。拿到的是这些 JSON：

- 请求结构：见 [`contract/v0.1/request.schema.json`](contract/v0.1/request.schema.json) 和 [req 样例](contract/v0.1/examples/req-01-arrive-by.json)
- 响应结构：见 [`contract/v0.1/response.schema.json`](contract/v0.1/response.schema.json) 和 [成功样例](contract/v0.1/examples/resp-01-arrive-by.json)、[迟到样例](contract/v0.1/examples/resp-02-deadline-infeasible.json)

要点：

- `journeys[]` 的顺序就是推荐顺序，**前端不要自己重排**；
- 每条路线带 `on_time.level`（safe/tight/late）和 `latest_depart_at`（最晚几点必须出发）——这是产品核心，记得突出展示；
- 每一段 `legs[]` 带 `confidence`（L3 实时 ~ L-1 未知）和 `source.updated_at`——界面要显示「数据是哪来的、多新」；
- 时间字段都是 `+08:00` 绝对时间；`cost_cny` 未知时是 `null` 不是 0；
- 错误统一看 `status` + `error.code`，枚举见契约。

## 测试与验证（一键）

```powershell
python -m unittest discover -s agent/tests -v        # 智能体：自然语言解析
python -m unittest discover -s tools -p 'test_*.py' -v  # 算法：概率模型
python tools/verify_planner_consistency.py --exe planner-cpp/build/planner_cli.exe  # C++ vs 参考实现逐字段比对
python scripts/validate_contract.py                   # 契约与样例校验
```

当前全部通过：C++ 编译零警告，5/5 黄金样例双跑一致。

## 当前状态与限制（诚实声明）

- 图数据中的**步行距离/耗时**是公开资料推算的估算值（L0），未经实地实测；实测后升 L1；
- 叮叮车线路与班次**已按官方运营方案入库**（鉴湖线 07:20–21:20、10 分钟一班，见 [docs/07](docs/07-叮叮车运营资料档.md)），但**乘车时长与票价仍待实测**；
- 无实时车辆数据，结论基于时刻表 + 实测耗时；`data_freshness.realtime_available` 会告诉前端；
- 查询只支持 24 小时内的时刻；小塔（电单车）暂未进候选（通道内禁骑，这条 OD 上不占优）。

## 文档索引

- [framework.md](framework.md) —— 系统框架与调用关系（四岗位一览）
- [docs/06-算法设计-鉴湖主楼到博学主楼.md](docs/06-算法设计-鉴湖主楼到博学主楼.md) —— 当前 OD 的完整算法设计
- [docs/07-叮叮车运营资料档.md](docs/07-叮叮车运营资料档.md) —— 叮叮车运营信息归档、数据落点、待核实清单
- [docs/02-算法与智能体设计-v0.1.md](docs/02-算法与智能体设计-v0.1.md) —— 通用图模型、准时概率模型、LLM 边界
- [docs/03-事实核查与合规清单.md](docs/03-事实核查与合规清单.md) —— 校区事实、小程序类目、地图 API、合规红线
- [docs/05-ADR-001-规划器语言选型.md](docs/05-ADR-001-规划器语言选型.md) —— 为什么规划器用 C++
