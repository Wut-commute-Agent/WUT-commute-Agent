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

## ✅ 验证状态（2026-12-08）

- **已编译**：MinGW-w64 g++ 14.2（C++17），零警告零错误，`planner-cpp/build/planner_cli.exe`。
- **已交叉验证**：`python tools/compare.py` —— C++ 与 Python 参考实现对 5 条黄金样例**逐字段一致**（忽略时间字段）。
- 概率模型有 9 条单元测试锁死（`python -m unittest discover -s tools -p 'test_*.py'`）。

## 构建

本机已有完整 MinGW 工具链（Code::Blocks 自带，g++14 / cmake 3.31 / ninja / gdb），已加入用户 PATH：

```powershell
pwsh planner-cpp/build.ps1          # 或手动：
cmake -S planner-cpp -B planner-cpp/build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build planner-cpp/build
```

没有 MinGW 的机器上（Docker 已内置 gcc 13），Dockerfile 可以兜底。MSVC 也能编（CMakeLists 保留了 `/utf-8` 分支），但需要先装 VS Build Tools。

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
