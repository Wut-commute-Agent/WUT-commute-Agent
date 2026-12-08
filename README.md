# WUT 通勤智能体（武汉理工出行智能体）

帮武汉理工大学学生规划跨校区出行路线的工具。核心差异化：**商业地图不知道的校内通路**（地下通道、校内捷径、班车、骑行规则）。

> 本仓库当前处于「共识会前」阶段。除 `docs/01` 的判断外，所有技术文件都是**提案，未冻结**。

## 文档索引

| 文件 | 用途 | 面向 |
| --- | --- | --- |
| [docs/01-会议问题解决方案.md](docs/01-会议问题解决方案.md) | 逐条回答团队共识会 35 个问题，标注状态、负责人、风险 | 全员／会议 |
| [docs/02-算法与智能体设计-v0.1.md](docs/02-算法与智能体设计-v0.1.md) | 图模型、求解算法、准时概率、LLM 边界、交付物、测试 | 算法／后端／大模型 |
| [docs/03-事实核查与合规清单.md](docs/03-事实核查与合规清单.md) | 小程序主体、地图 API、校区与通道、合规红线 + 仍需核实清单 | 全员（**会前必读**） |
| [docs/04-协作约定与开源复用规则.md](docs/04-协作约定与开源复用规则.md) | 开源优先的执行规则、License 红线、候选清单、登记表 | 算法／开发（**长期有效**） |
| [docs/05-ADR-001-规划器语言选型.md](docs/05-ADR-001-规划器语言选型.md) | 用 C++ 还是 Java：四个方案、代价、必须配的三件事 | 算法负责人（**待你决策**） |
| [contract/v0.1/](contract/v0.1/) | 请求／响应 JSON Schema 与样例（接口唯一真源） | 前端／后端／算法 |
| [contract/CHANGELOG.md](contract/CHANGELOG.md) | 契约变更记录 | 全员 |

## 目录约定

```
planner-cpp/ 规划器（C++17，独立 CLI，stdin/stdout 传 JSON）—— 已决定，见 ADR-001
backend/     Spring Boot（Java 17）—— 唯一的时间解析点、调规划器、对外 API
frontend/    uni-app（Vue3）—— 小程序 + H5 一套代码
ml/          FastAPI —— 只做 NLU 与文案渲染，无状态
data/        节点、边、班次、别名表（YAML/JSON，第一阶段不引数据库）
contract/    接口契约（schema + 样例），唯一真源
tools/       ref_planner.py（参考实现/Mock）、compare.py（双跑比对）
tests/       黄金样例
docs/        设计与会议文档
third_party/ vendored 依赖（nlohmann/json，MIT）
```

## 现有代码

| 路径 | 说明 | 验证状态 |
| --- | --- | --- |
| [planner-cpp/](planner-cpp/README.md) | 规划器主体：图模型 + 最短路/班车候选 + 准时概率 | ✅ **已编译（g++14）+ 双跑比对通过** |
| [tools/ref_planner.py](tools/ref_planner.py) | 同协议的 Python 参考实现，兼作 MockPlanner | ✅ 已跑通 5 条样例，输出通过契约校验 |
| [tools/compare.py](tools/compare.py) | C++ 与参考实现逐字段比对 | 待 C++ 构建后可用 |
| [data/graph.sample.json](data/graph.sample.json) | 6 节点样例图（含通道与班车边） | 仅供跑通链路，非真实数据 |
| [scripts/validate_contract.py](scripts/validate_contract.py) | 契约与输出校验 | ✅ 可用 |
| [tests/cases/](tests/cases/) | 初始 5 条黄金样例 | ✅ |

**工具链已就绪**：本机 Code::Blocks 自带完整 MinGW（g++ 14.2 / cmake 3.31 / ninja / gdb），已加入用户 PATH；`pwsh planner-cpp/build.ps1` 一条命令即可构建。

## 三个先决问题（未回答前不要开工）

1. 赛事截止时间与提交材料清单是什么？
2. 现在已有代码／数据到什么程度（文档提到「后端 v0.2 接口草案」，是纸面还是代码）？
3. 数据：40 余节点、200 余班次是**已有清单**还是**计划规模**？

已核实、不必再争的三条（细节见 [docs/03](docs/03-事实核查与合规清单.md)）：

- 个人主体小程序没有「交通服务」类目 → 需要学校主体，或按工具类目 + H5 兜底；
- 高德 API 未认证配额为 0，公开运营需商用授权 → 不把地图 SDK 当依赖；
- 鉴湖是南湖校区北院；**鉴湖—西院新通道是机动车道，行人暂不能走** → 开场案例需实地复核。
