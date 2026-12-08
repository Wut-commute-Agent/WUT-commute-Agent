"""LLM 适配层（可选，默认关闭）。

设计约定（docs/02 §8）：**模型只做理解，不做路线计算**。
- 没配 key：`llm_parse()` 返回 None，智能体自动走规则解析（text_parser.py）。
- 配了 key：用 OpenAI 兼容接口的 JSON mode 抽槽位，输出**仍要**落回别名表对齐，
  解析失败 / 超时 / 实体对不上，一律返回 None，不让模型带病上阵。

⚠️ 本文件未联调（需要真实 key）。接入前请把 `agent/tests/test_text_parser.py` 的用例在模型上过一遍。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

# 优先 DEEPSEEK，其次 OPENAI；都可覆盖 BASE_URL
_ENV_KEY = ("DEEPSEEK_API_KEY", "OPENAI_API_KEY")
_DEFAULT_BASE = {
    "DEEPSEEK_API_KEY": "https://api.deepseek.com",
    "OPENAI_API_KEY": "https://api.openai.com/v1",
}

_SYSTEM = (
    "你是校园出行助手的槽位抽取器。只输出 JSON，不要解释。"
    "字段：origin_alias（起点，用用户原话或别名）、destination_alias（终点）、"
    "time_mode（depart_now/depart_at/arrive_by）、time_value（ISO 8601 带+08:00，"
    "depart_now 时为 null）、preference（fastest/least_walk/least_transfer/空）。"
    "拿不准的字段填 null，不要猜。"
)


def config() -> tuple[str, str] | None:
    for k in _ENV_KEY:
        key = os.environ.get(k)
        if key:
            base = os.environ.get(f"{k.rstrip('_API_KEY')}_BASE_URL") or _DEFAULT_BASE[k]
            return base, key
    return None


def llm_parse(text: str, timeout: float = 3.0) -> dict | None:
    """返回 {'origin_alias':..., ...}；失败返回 None。"""
    cfg = config()
    if not cfg:
        return None
    base, key = cfg
    body = {
        "model": os.environ.get("AGENT_LLM_MODEL", "deepseek-chat"),
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": text},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_tokens": 200,
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
        return None

    try:
        content = payload["choices"][0]["message"]["content"]
        return json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        return None
