# planner-cpp

规划器的 C++ 实现，作为**独立命令行程序**（ADR-001 方案 B）。

## 契约

```
stdin   ← PlannerRequest JSON   （contract/v0.1/request.schema.json）
stdout  → PlannerResponse JSON  （contract/v0.1/response.schema.json）
stderr  → 人类看的日志
退出码  → 0 正常业务结果（含 NO_ROUTE）
          2 请求非法（JSON 解析失败 / 字段缺失）
          3 内部错误
```

**输出永远是合法 JSON**，即使出错。调用方按 `status` 字段判断，不要依赖退出码。

## ⚠️ 当前验证状态

- 源码：**未在本机编译过**。这台机器没有 C++ 编译器（见 `build.ps1` 里的安装指引）。
- 逻辑：Python 参考实现（`tools/ref_planner.py`）已跑通并通过契约校验，
  本目录的 C++ 代码是它的逐行移植。**但移植本身未经编译验证。**
- 因此：第一次构建时如果报错，先修编译问题，再用 `tools/compare.py` 确认两侧一致。

## 构建

```powershell
pwsh planner-cpp/build.ps1
```

或手动：

```bash
cmake -S planner-cpp -B planner-cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build planner-cpp/build
```

依赖：CMake ≥ 3.16、C++17 编译器。第三方只有 `third_party/nlohmann/json.hpp`（MIT，已 vendored，不需要联网）。

## 运行

```bash
planner_cli data/graph.sample.json < tests/cases/01-depart-now.json
```

Windows PowerShell 注意编码：

```powershell
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Get-Content tests\cases\01-depart-now.json -Raw -Encoding UTF8 | .\planner-cpp\build\planner_cli.exe data\graph.sample.json
```

## 一致性验证

```bash
python tools/compare.py --exe planner-cpp/build/planner_cli.exe
```

同一批输入分别喂给 C++ 和 Python 参考实现，忽略时间类字段后逐字段比对。

## 当前实现范围（原型）

| 已做 | 未做 |
| --- | --- |
| 请求校验、错误码映射 | 时间依赖（班次等待） |
| 图加载（JSON，带置信度） | 多目标 Pareto |
| 单目标 Dijkstra（只走步行边） | 共享单车 / 电动车 / 班车 |
| 契约完整的响应结构 | 准时概率的分布模型（现在是占位值 0.9/0.6/0.0） |
| 整体置信度取最差段 | 候选去重与偏好排序 |

**占位值不要当成结果用**：`on_time.probability` 目前是固定值，`assumptions` 里已经写明。
下一步（M3）会替换 `dijkstra()` 为时间依赖多目标搜索，函数签名不变。

## 目录

```
src/main.cpp        CLI 入口：stdin/stdout、退出码
src/planner.cpp     请求→响应，含最短路与响应组装
src/planner.hpp     对外接口
src/graph.hpp       图模型与 JSON 加载
src/time_util.hpp   时间解析/格式化（固定 +08:00）
CMakeLists.txt      /utf-8 必须保留，否则中文变乱码
docker/Dockerfile   多阶段构建
```
