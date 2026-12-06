"""사용법
  python -m judge data/scripts/s01.json            # 한 개 판정 (마크다운 출력)
  python -m judge data/scripts/*.json --json       # 여러 개, JSON 출력
  python -m judge data/scripts/s01.json --no-llm   # 규칙만
"""
import argparse
import json
import sys

from .schema import Script
from .verdict import evaluate, to_markdown


def main() -> int:
    p = argparse.ArgumentParser(prog="judge")
    p.add_argument("paths", nargs="+")
    p.add_argument("--no-llm", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    results = [evaluate(Script.load(path), use_llm=not a.no_llm) for path in a.paths]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("\n\n".join(to_markdown(r) for r in results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
