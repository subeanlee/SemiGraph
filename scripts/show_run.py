"""실행 기록(eval/runs/*.jsonl)을 질문별로 풀어 보여 준다.

사용: python scripts/show_run.py <기록 파일> [질문ID,...] [근거를 몇 글자까지 볼지(기본 700)]
예:   python scripts/show_run.py eval/runs/graph_dev_20261215-020726.jsonl D1,D2,D3
"""

import json
import sys

path = sys.argv[1]
only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 and sys.argv[2] else None
width = int(sys.argv[3]) if len(sys.argv) > 3 else 700
for line in open(path, encoding="utf-8"):
    r = json.loads(line)
    if only and r["q_id"] not in only:
        continue
    print("=" * 70)
    print(f"{r['q_id']}  [{r['system']}]  {r['seconds']}초  형식오류={r['format_error']}")
    print("질문:", r["question"])
    if "plan" in r:
        print("조회 조건(plan):", json.dumps(r["plan"], ensure_ascii=False))
    print("조회된 접수번호:", r["retrieved_ids"])
    print("--- 모델에게 준 근거 ---")
    print(r["evidence"][:width] + (" …(생략)" if len(r["evidence"]) > width else ""))
    print("--- 모델 원문 출력 ---")
    print(r["raw"])
    print("답:", r["answer"], "| 인용:", r["cited"])
