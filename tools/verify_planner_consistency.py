#!/usr/bin/env python
"""黄金样例双跑比对：C++ 规划器 vs Python 参考实现（planner_reference.py）。

用法：
    python tools/verify_planner_consistency.py                       # 跑 tests/cases 下全部样例
    python tools/verify_planner_consistency.py --exe path/to/planner_cli.exe

设计说明：
- 只比"语义"，不比字节。忽略随运行时刻变化的字段（见 IGNORED_KEYS）。
- C++ 未编译时不是失败，而是明确跳过——但会打印出来，不静默通过。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "tools" / "planner_reference.py"
GRAPH = ROOT / "data" / "graph.jianhu-bohu.json"
CASES = ROOT / "tests" / "cases"

# 这些字段随"现在几点"变化，两边不可能一致，比较时跳过。
IGNORED_KEYS = {
    "generated_at",
    "journey_id",
    "depart_at",
    "arrive_at",
    "start_at",
    "end_at",
    "graph_updated_at",
}


def scrub(value):
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in IGNORED_KEYS}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def diff(a, b, path="") -> list[str]:
    problems: list[str] = []
    if type(a) is not type(b):
        return [f"{path or '<root>'}: 类型不同 {type(a).__name__} vs {type(b).__name__}"]
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                problems.append(f"{path}/{k}: 仅右侧存在")
            elif k not in b:
                problems.append(f"{path}/{k}: 仅左侧存在")
            else:
                problems.extend(diff(a[k], b[k], f"{path}/{k}"))
    elif isinstance(a, list):
        if len(a) != len(b):
            problems.append(f"{path}: 数组长度不同 {len(a)} vs {len(b)}")
        for i in range(min(len(a), len(b))):
            problems.extend(diff(a[i], b[i], f"{path}[{i}]"))
    elif a != b:
        problems.append(f"{path or '<root>'}: {a!r} != {b!r}")
    return problems


def run(cmd: list[str], payload: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        input=payload.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "planner-cpp" / "build" / "planner_cli.exe"))
    ap.add_argument("--graph", default=str(GRAPH))
    args = ap.parse_args()

    exe = Path(args.exe)
    if not exe.exists():
        exe = exe.with_suffix("")  # Linux 上通常没有 .exe
    if not exe.exists():
        print(f"[跳过] 找不到 planner_cli：{args.exe}")
        print("       先构建：pwsh planner-cpp/build.ps1")
        print("       —— 这不是失败，但说明 C++ 侧还没有被验证过。")
        return 0

    cases = sorted(CASES.glob("*.json"))
    if not cases:
        print(f"[错误] {CASES} 下没有样例")
        return 1

    failures = 0
    for case in cases:
        payload = case.read_text(encoding="utf-8-sig").lstrip("\ufeff")
        rc_cpp, out_cpp, err_cpp = run([str(exe), args.graph], payload)
        rc_ref, out_ref, err_ref = run(
            [sys.executable, str(REF), "--graph", args.graph], payload
        )

        try:
            a = scrub(json.loads(out_cpp))
        except json.JSONDecodeError:
            print(f"[失败] {case.name}: C++ 输出不是 JSON (rc={rc_cpp})")
            print(err_cpp.strip()[:400])
            failures += 1
            continue
        try:
            b = scrub(json.loads(out_ref))
        except json.JSONDecodeError:
            print(f"[失败] {case.name}: 参考实现输出不是 JSON")
            print(err_ref.strip()[:400])
            failures += 1
            continue

        problems = diff(a, b)
        if problems:
            failures += 1
            print(f"[失败] {case.name}  ({len(problems)} 处不同)")
            for p in problems[:12]:
                print(f"        {p}")
        else:
            status = a.get("status")
            print(f"[通过] {case.name}  status={status}  rc_cpp={rc_cpp} rc_ref={rc_ref}")

    print()
    if failures:
        print(f"{failures} / {len(cases)} 个样例不一致。")
        return 1
    print(f"全部 {len(cases)} 个样例一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
