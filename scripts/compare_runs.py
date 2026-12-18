"""두 서빙 측정 기록(jsonl)의 답을 q_id별로 비교한다.

사용: python scripts/compare_runs.py eval/runs/serving_neo4j_nollm.jsonl eval/runs/serving_lambda.jsonl
같은 질문(q_id)의 answer가 글자까지 같은지 보고, 다른 문항은 두 답을 나란히 보여 준다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def load(path: str) -> dict[str, str]:
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return {r["q_id"]: r["answer"] for r in rows if r.get("rep", 0) == 0}


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    a, b = load(sys.argv[1]), load(sys.argv[2])
    ids = sorted(set(a) | set(b))
    diff = [i for i in ids if a.get(i) != b.get(i)]
    for i in diff:
        print(f"{i}\n  A: {a.get(i)}\n  B: {b.get(i)}")
    print(f"같은 답 {len(ids) - len(diff)}/{len(ids)}")


if __name__ == "__main__":
    main()
