# ml · 智能体层（Python）

> 岗位边界：只做**理解与表达**，不做路线计算。路线永远由 C++ 规划器算。

## 结构

```
agent/
  entities.py       别名表 + 实体解析（唯一实体来源，模型不许发明地名）
  nlu.py            自然语言 → QueryRequest（规则优先，配 key 可切 LLM）
  llm.py            LLM 适配层（可选；没配 key 就返回 None）
  planner_client.py 调规划器（planner_cli 或 ref_planner，上层透明）
  render.py         事实包 → 人话 + 一致性校验（禁编造）
  service.py        FastAPI：/health /nlu/parse /plan /chat
  cli.py            无框架命令行入口
tests/
  test_nlu.py       NLU 回归测试（标准库，不需要 pytest）
```

## 运行

```bash
# 命令行（不需要装任何东西）
cd ml
python -m agent.cli "从鉴湖主楼到博学主楼，八点前到"
python -m agent.cli --json "十分钟后去博学主楼"

# 单元测试
python -m unittest discover -s tests -v

# HTTP 服务（需 pip install -r requirements.txt）
cd ml && uvicorn agent.service:app --reload --port 8000
```

## 三条硬规则

1. **解析失败比解析错好**：拿不准就反问（`need_clarification`），不猜。
2. **没有大模型也能跑**：默认规则解析；LLM 是可选项。
3. **渲染必须过一致性校验**：文本里的时间/地名必须是事实包子集，否则退回模板。

## 规划器选择顺序

1. 环境变量 `PLANNER_CLI`（手动指定）；
2. `../planner-cpp/build/planner_cli[.exe]`（C++，构建后）；
3. `../tools/ref_planner.py`（Python 参考实现 / Mock）。

图数据默认用 `../data/graph.jianhu-bohu.json`，可用 `--graph` 覆盖。
