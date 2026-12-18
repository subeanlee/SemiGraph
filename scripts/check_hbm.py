"""골든셋 G16 재현율 점검: 수시공시 본문에 HBM이 나오는데 그래프가 HBM 주제를 붙이지 않은 공시를 찾는다.

실행(프로젝트 폴더에서):  python scripts/check_hbm.py
읽는 파일: data/processed/sections.jsonl, tables.jsonl, filings.csv, graph/about.csv  (모두 이미 만들어져 있음)
"""

import csv
import json
import re
from pathlib import Path

ROOT = Path("data/processed")
PATTERN = re.compile(r"HBM|고대역폭", re.IGNORECASE)  # config/ontology/topics.csv의 hbm 키워드와 같다


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main():
    tagged = set()
    with open(ROOT / "graph" / "about.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["to_id"] == "hbm":
                tagged.add(row["from_id"])

    hits = {}  # 접수번호 -> {회사, 보고서명, 접수일, 맥락 문장들}
    for fname, field in (("sections.jsonl", "text"), ("tables.jsonl", "rows")):
        for rec in read_jsonl(ROOT / fname):
            if rec.get("category") != "event":
                continue
            text = rec[field] if field == "text" else json.dumps(rec[field], ensure_ascii=False)
            for m in PATTERN.finditer(text):
                lo, hi = max(0, m.start() - 30), min(len(text), m.end() + 30)
                info = hits.setdefault(
                    rec["rcept_no"],
                    {"name": rec["name"], "report_nm": rec["report_nm"], "rcept_dt": rec["rcept_dt"], "ctx": []},
                )
                snippet = text[lo:hi].replace("\n", " ")
                if len(info["ctx"]) < 2 and snippet not in info["ctx"]:
                    info["ctx"].append(snippet)

    print(f"본문에 HBM/고대역폭이 나오는 수시공시: {len(hits)}건 (그래프 HBM 태그 {len(tagged)}건)\n")
    print("== 그래프가 태그하지 않은 공시 (골든셋 G16 정답에 넣을지 판단) ==")
    missed = sorted(set(hits) - tagged)
    for rno in missed:
        h = hits[rno]
        print(f"{rno}  {h['rcept_dt']}  {h['name']}  {h['report_nm']}")
        for c in h["ctx"]:
            print(f"    ...{c}...")
    if not missed:
        print("(없음)")

    print("\n== 태그는 됐지만 본문에는 HBM이 없는 공시 (정답에서 뺄지 판단) ==")
    extra = sorted(tagged - set(hits))
    for rno in extra:
        print(rno)
    if not extra:
        print("(없음)")


if __name__ == "__main__":
    main()
