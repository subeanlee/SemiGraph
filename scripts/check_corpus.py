"""RAG 말뭉치(청크) 점검: 그래프 사건과의 대응, 공시별 청크 수 분포.

사용: python scripts/check_corpus.py        (프로젝트 폴더에서, data/ 가 있는 로컬에서)
"""

import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, "src")
from semigraph.evaluation.corpus import build_chunks  # noqa: E402
from semigraph.settings import DataPaths  # noqa: E402

paths = DataPaths(Path("data"))
chunks = build_chunks(paths)
per = Counter(c["rcept_no"] for c in chunks)
info = {c["rcept_no"]: (c["name"], c["report_nm"]) for c in chunks}
print(f"청크 {len(chunks)}개, 공시 {len(per)}건")

with open(paths.graph_dir / "event.csv", encoding="utf-8-sig", newline="") as f:
    events = {r["event_id"] for r in csv.DictReader(f)}
print(f"그래프 사건 {len(events)}건")
print("말뭉치에만 있는 공시:", [(r, *info[r]) for r in sorted(set(per) - events)])
print("그래프에만 있는 사건:", sorted(events - set(per)))

print("\n청크 수 상위 10개 공시(검색 풀을 많이 차지하는 문서)")
for rno, n in per.most_common(10):
    print(f"  {n:4d}  {rno}  {info[rno][0]}  {info[rno][1]}")
top = sum(n for _, n in per.most_common(5))
print(f"상위 5건이 전체의 {top}/{len(chunks)}")
print("\n공시당 청크 수 중앙값:", sorted(per.values())[len(per) // 2])
