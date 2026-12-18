"""새 평가 문항(heldout)을 그래프 CSV에서 만든다. 정답은 에이전트 코드(agent/)를 쓰지 않고 CSV를 직접 읽어 계산한다.

사용: python scripts/make_heldout.py [--graph-dir data/processed/graph] [--out eval/heldout_v2.json] [--exclude-file 이전문항.json]

- 골든셋에서 쓴 (기업, 공시 유형) 조합은 기본으로 뺀다(--include-golden-groups로 포함).
- style=standard: 골든셋과 비슷한 말투. style=paraphrase: 같은 뜻을 다른 말로 쓴 것(규칙이 말투에 얼마나 민감한지 본다).
- 만든 정답은 DART 화면과 몇 건 대조해야 한다(--show로 사람이 읽기 좋게 출력).
"""

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path

GOLDEN_GROUPS = {
    ("한미반도체", "supply_contract"), ("한미반도체", "facility_investment"), ("하나마이크론", "merger_split"),
    ("솔브레인", "facility_investment"), ("SK하이닉스", "capital_increase"), ("삼성전자", "supply_contract"),
}  # fmt: skip
LABELS = (
    ("신규시설투자", "신규시설투자"), ("단일판매", "단일판매ㆍ공급계약"), ("타법인주식", "타법인주식 및 출자증권 취득결정"),
    ("유상증자", "유상증자결정"), ("회사분할", "회사분할결정"), ("회사합병", "회사합병결정"), ("자산양수", "자산양수결정"),
    ("영업양수", "영업양수결정"), ("영업양도", "영업양도결정"), ("주식분할", "주식분할결정"),
)  # fmt: skip


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_groups(graph_dir: Path) -> dict:
    events = {r["event_id"]: r for r in read(graph_dir / "event.csv")}
    names = {r["corp_code"]: r["name"] for r in read(graph_dir / "company.csv")}
    owner = {r["to_id"]: names.get(r["from_id"], "") for r in read(graph_dir / "announced.csv")}
    groups = defaultdict(list)
    for eid, e in events.items():
        groups[(owner.get(eid, ""), e["event_type"])].append(
            {
                "id": eid, "date": e["announced_on"], "corr": e["is_correction"] == "true", "sup": bool(e.get("superseded_by")),
                "scope": e.get("scope") or "self", "amount": int(float(e["amount_krw"])) if e.get("amount_krw") else None,
                "report_nm": "".join(e["report_nm"].split()),
            }
        )  # fmt: skip
    return groups


def josa(word: str, with_final: str, without_final: str) -> str:
    """받침이 있으면 앞 조사, 없으면 뒤 조사를 붙인다(을/를, 와/과, 이/가, 은/는)."""
    last = word.strip()[-1]
    has_final = "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 != 0
    return word + (with_final if has_final else without_final)


def label_of(rows: list[dict]) -> str:
    found = {lab for kw, lab in LABELS if all(kw in r["report_nm"] for r in rows)}
    return found.pop() if len(found) == 1 else ""


def build(groups: dict, include_golden: bool) -> list[dict]:
    out = []
    for (company, etype), allrows in sorted(groups.items()):
        if not company or (not include_golden and (company, etype) in GOLDEN_GROUPS):
            continue
        rows = sorted((r for r in allrows if r["scope"] == "self"), key=lambda r: (r["date"], r["id"]))
        has_sub = len(rows) != len(allrows)
        label = label_of(rows) if rows else ""
        if not label or len(rows) < 2:  # 공시가 1건뿐이면 어떤 말투로 물어도 답이 같아 변별력이 없다
            continue
        note = " (종속회사 공시는 제외)" if has_sub else ""
        eff = [r for r in rows if not r["sup"]]
        corr = [r for r in rows if r["corr"]]
        tag = f"{company}/{etype}"

        def add(style, kind, q, checks, cite):
            out.append({"group": tag, "style": style, "kind": kind, "type": style, "question": q, "checks": checks, "must_cite": cite})

        ids = lambda rs: [r["id"] for r in rs]  # noqa: E731
        add("standard", "count_all", f"{company}의 {label} 공시는 정정공시를 포함해 모두 몇 건인가?{note}", [{"kind": "counts_include", "value": [len(rows)]}], ids(rows))
        add("paraphrase", "count_all", f"{josa(company, '이', '가')} {josa(label, '과', '와')} 관련해 낸 공시는 정정까지 합쳐 전부 몇 개인가?{note}", [{"kind": "counts_include", "value": [len(rows)]}], ids(rows))
        if len(eff) < len(rows):  # 유효 건수가 전체 건수와 같으면 '유효'를 못 읽어도 맞으므로 만들지 않는다
            add("standard", "count_effective", f"{company}의 {label} 공시 중 정정으로 대체된 것을 제외한 유효 공시는 몇 건인가?{note}", [{"kind": "counts_include", "value": [len(eff)]}], ids(eff))
            add("paraphrase", "count_effective", f"{company}의 {label} 공시 가운데 정정으로 바뀌지 않고 그대로 남은 공시는 몇 건인가?{note}", [{"kind": "counts_include", "value": [len(eff)]}], ids(eff))
        if corr and len(corr) < len(rows):  # 전부 정정공시인 조합은 전체를 나열해도 맞으므로 제외
            add("standard", "list_corrections", f"{company}의 {label} 정정공시는 몇 건이고 접수번호는?{note}", [{"kind": "counts_include", "value": [len(corr)]}, {"kind": "id_set", "value": ids(corr)}], ids(corr))
            add("paraphrase", "list_corrections", f"{josa(company, '이', '가')} {josa(label, '을', '를')} 고쳐서 다시 낸 공시의 접수번호를 알려 주세요.{note}", [{"kind": "id_set", "value": ids(corr)}], ids(corr))
        add("standard", "first_date", f"{josa(company, '이', '가')} {josa(label, '을', '를')} 처음 공시한 날은?{note}", [{"kind": "date", "value": rows[0]["date"]}], [rows[0]["id"]])
        add("paraphrase", "first_date", f"{company}의 {josa(label, '이', '가')} 맨 처음 나온 날짜는?{note}", [{"kind": "date", "value": rows[0]["date"]}], [rows[0]["id"]])
        last = eff[-1] if eff else None
        if last and last["amount"] is not None and etype in ("supply_contract", "facility_investment"):
            add("standard", "latest_amount", f"{company}의 {label} 정정 반영 후 최종 금액은?{note}", [{"kind": "number", "value": last["amount"]}], [last["id"]])
            add("paraphrase", "latest_amount", f"{company}의 {label}에서 마지막으로 확정된 금액은 얼마인가?{note}", [{"kind": "number", "value": last["amount"]}], [last["id"]])
    return out


def pick(items: list[dict], n: int, seed: int) -> list[dict]:
    """종류별로 고르게 n개를 고른다. 같은 시드면 같은 결과(재현 가능)이고, 기업 이름순 편향을 피하려고 섞는다."""
    by_kind = defaultdict(list)
    for it in items:
        by_kind[it["kind"]].append(it)
    rng = random.Random(seed)
    for lst in by_kind.values():
        rng.shuffle(lst)
    chosen, i = [], 0
    while len(chosen) < n and any(by_kind.values()):
        for kind in sorted(by_kind):
            if by_kind[kind] and len(chosen) < n:
                chosen.append(by_kind[kind].pop(0))
        i += 1
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph-dir", type=Path, default=Path("data/processed/graph"))
    ap.add_argument("--out", type=Path, default=Path("eval/heldout_v2.json"))
    ap.add_argument("--n-standard", type=int, default=14)
    ap.add_argument("--n-paraphrase", type=int, default=14)
    ap.add_argument("--include-golden-groups", action="store_true")
    ap.add_argument("--seed", type=int, default=20261216)
    ap.add_argument("--exclude-file", type=Path, default=None, help="이미 쓴 문항 파일. 그 문항의 (기업/유형) 조합은 빼고 새로 만든다")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    items = build(load_groups(a.graph_dir), a.include_golden_groups)
    if a.exclude_file:
        used = {q["group"] for q in json.loads(a.exclude_file.read_text(encoding="utf-8"))["questions"]}
        items = [i for i in items if i["group"] not in used]
        print(f"제외한 조합 {len(used)}개: {sorted(used)}")
    chosen = pick([i for i in items if i["style"] == "standard"], a.n_standard, a.seed) + pick([i for i in items if i["style"] == "paraphrase"], a.n_paraphrase, a.seed)
    for n, q in enumerate(chosen, 1):
        q["q_id"] = f"H{n:02d}"
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"_설명": "새 평가 문항. 정답은 그래프 CSV를 직접 읽어 계산했다(agent 코드 미사용). DART 대조 전", "questions": chosen}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(chosen)}문항 -> {a.out} (후보 {len(items)}개 중)")
    if a.show:
        for q in chosen:
            print(q["q_id"], q["style"], q["kind"], q["group"], "|", q["question"], "=>", json.dumps(q["checks"], ensure_ascii=False))


if __name__ == "__main__":
    main()
