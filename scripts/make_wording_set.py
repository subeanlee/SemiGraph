"""사람이 쓴 질문에 정답을 붙여 평가 파일을 만든다. 정답은 그래프 CSV에서 직접 계산한다(agent 코드 미사용).

입력 CSV(UTF-8, 헤더 있음): q_id,group,kind,question
  group = '기업명/event_type'  예) DB하이텍/capital_increase
  kind  = count_all | count_effective | list_corrections | first_date | latest_amount
사용: python scripts/make_wording_set.py eval/wording_input.csv --out eval/wording_test.json --show
정답은 DART와 대조한 뒤에만 평가에 쓴다.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_heldout import load_groups  # noqa: E402

KINDS = ("count_all", "count_effective", "list_corrections", "first_date", "latest_amount")


def gold(kind: str, rows: list[dict]):
    eff = [r for r in rows if not r["sup"]]
    corr = [r for r in rows if r["corr"]]
    ids = lambda rs: [r["id"] for r in rs]  # noqa: E731
    if kind == "count_all":
        return [{"kind": "counts_include", "value": [len(rows)]}], ids(rows)
    if kind == "count_effective":
        return [{"kind": "counts_include", "value": [len(eff)]}], ids(eff)
    if kind == "list_corrections":
        return [{"kind": "counts_include", "value": [len(corr)]}, {"kind": "id_set", "value": ids(corr)}], ids(corr)
    if kind == "first_date":
        return [{"kind": "date", "value": rows[0]["date"]}], [rows[0]["id"]]
    last = eff[-1]
    return [{"kind": "number", "value": last["amount"]}], [last["id"]]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("--graph-dir", type=Path, default=Path("data/processed/graph"))
    p.add_argument("--out", type=Path, default=Path("eval/wording_test.json"))
    p.add_argument("--show", action="store_true")
    a = p.parse_args()
    groups = load_groups(a.graph_dir)
    out, bad = [], []
    with open(a.input, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            company, _, etype = r["group"].partition("/")
            rows = sorted((x for x in groups.get((company, etype), []) if x["scope"] == "self"), key=lambda x: (x["date"], x["id"]))
            if r["kind"] not in KINDS or not rows or (r["kind"] == "latest_amount" and not [x for x in rows if not x["sup"] and x["amount"] is not None]):
                bad.append(r["q_id"])
                continue
            checks, cite = gold(r["kind"], rows)
            out.append({"q_id": r["q_id"], "group": r["group"], "style": "wording", "kind": r["kind"], "type": "wording",
                        "question": r["question"].strip(), "checks": checks, "must_cite": cite})  # fmt: skip
    a.out.write_text(json.dumps({"_설명": "사람이 쓴 질문 + CSV로 계산한 정답. DART 대조 전", "questions": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)}문항 저장 -> {a.out}" + (f" / 만들 수 없는 문항(그룹·kind 확인): {bad}" if bad else ""))
    if a.show:
        for q in out:
            print(q["q_id"], q["kind"], "|", q["question"], "=>", json.dumps(q["checks"], ensure_ascii=False))


if __name__ == "__main__":
    main()
