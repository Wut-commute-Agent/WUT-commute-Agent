#!/usr/bin/env python
"""校验 contract/v0.1 下的 JSON Schema 与样例。

用法:
    python scripts/validate_contract.py
    python scripts/validate_contract.py --check out.json --kind response

规则:
  1. 所有 .json 必须是合法 JSON；
  2. 若安装了 jsonschema，样例必须通过对应 schema 校验；
  3. 未安装 jsonschema 时只做语法检查并给出提示（不静默通过）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract" / "v0.1"

# 样例 -> 使用的 schema
CASES = [
    ("examples/req-01-arrive-by.json", "request.schema.json"),
    ("examples/resp-01-arrive-by.json", "response.schema.json"),
    ("examples/resp-02-deadline-infeasible.json", "response.schema.json"),
]


def load(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", metavar="FILE", help="额外校验这个 JSON 文件")
    ap.add_argument("--kind", choices=["request", "response"], default="response")
    args = ap.parse_args()

    failures = 0

    # 1. 语法
    for path in sorted(CONTRACT.rglob("*.json")):
        try:
            load(path)
            print(f"[json ] ok   {path.relative_to(ROOT)}")
        except json.JSONDecodeError as exc:
            failures += 1
            print(f"[json ] FAIL {path.relative_to(ROOT)}: {exc}")

    if failures:
        print(f"\n{failures} 个文件不是合法 JSON。")
        return 1

    # 2. schema 校验
    try:
        import jsonschema  # type: ignore
    except ImportError:
        print("\n[提示] 未安装 jsonschema，跳过结构校验。")
        print("       安装后重跑：pip install jsonschema")
        return 0

    validator_cls = jsonschema.validators.validator_for(
        load(CONTRACT / "request.schema.json")
    )
    for example_rel, schema_name in CASES:
        schema = load(CONTRACT / schema_name)
        instance = load(CONTRACT / example_rel)
        validator = validator_cls(schema)
        errors = sorted(validator.iter_errors(instance), key=str)
        if errors:
            failures += 1
            print(f"[schema] FAIL {example_rel}  ({schema_name})")
            for err in errors:
                where = "/".join(str(p) for p in err.absolute_path) or "<root>"
                print(f"         at {where}: {err.message}")
        else:
            print(f"[schema] ok   {example_rel}  ({schema_name})")

    if args.check:
        schema = load(CONTRACT / f"{args.kind}.schema.json")
        instance = load(Path(args.check))
        errors = sorted(validator_cls(schema).iter_errors(instance), key=str)
        if errors:
            failures += 1
            print(f"[check ] FAIL {args.check}  ({args.kind})")
            for err in errors:
                where = "/".join(str(p) for p in err.absolute_path) or "<root>"
                print(f"         at {where}: {err.message}")
        else:
            print(f"[check ] ok   {args.check}  ({args.kind})")

    if failures:
        print(f"\n{failures} 项未通过。")
        return 1
    print("\n全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
