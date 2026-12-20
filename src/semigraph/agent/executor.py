"""조회 조건과 Intent를 받아 그래프에서 행을 가져오고, 건수·합계·날짜·접수번호를 코드로 계산해 답을 만든다.

LLM은 여기에 들어오지 않는다. 같은 입력이면 항상 같은 답이 나오고, 답의 모든 숫자·번호가 조회한 행에서 온다.
"""

from __future__ import annotations

from collections import Counter

from semigraph.agent.intent import Intent
from semigraph.evaluation.graphtools import row_line

ABSTAIN = "근거에 없음"
LABELS = {"corrections": "정정공시", "effective": "정정으로 대체되지 않은 유효 공시", "originals": "원공시", "all": "공시"}
AMOUNT_LABEL = {"supply_contract": "계약금액", "facility_investment": "투자금액"}
BASE_LABEL = {"supply_contract": "최근 매출액", "facility_investment": "자기자본"}
OUTPUT_ORDER = (
    "group_count", "count", "count_effective", "sum", "field:counterparty", "field:start", "field:end",
    "field:announced_on", "field:amount", "ratio", "ids", "exists", "lookup",
)  # fmt: skip


def _won(x: int | None) -> str:
    return f"{x:,}원" if x is not None else "기재 없음"


def _select(rows: list[dict], how: str) -> list[dict]:
    if how == "corrections":
        return [r for r in rows if r["is_correction"]]
    if how == "originals":
        return [r for r in rows if not r["is_correction"]]
    if how == "effective":
        return [r for r in rows if not r["superseded_by"]]
    return list(rows)


def fetch(store, plan: dict, intent: Intent) -> tuple[list[dict], list[dict]]:
    """(가져온 행 전체, 선택한 행). 정정공시를 묻는데 공시일이 있으면 그 날짜는 '원공시'의 날짜이므로,
    날짜로 원공시를 먼저 찾고 정정 관계(CORRECTS)를 따라가 정정공시를 가져온다."""
    if intent.select == "corrections" and plan["announced_on"]:
        rows = store.find_events(**{**plan, "announced_on": ""})
        originals = {r["event_id"] for r in rows if r["announced_on"] == plan["announced_on"] and not r["is_correction"]}
        fetched = [r for r in rows if r["event_id"] in originals or (r["is_correction"] and originals & set(r["corrects"]))]
        return fetched, [r for r in fetched if r["is_correction"]]
    rows = store.find_events(**plan)
    return rows, _select(rows, intent.select)


def _pick(rows: list[dict], pick: str) -> list[dict]:
    return rows[:1] if pick == "first" else rows[-1:] if pick == "last" else rows


def _field(row: dict, name: str) -> str:
    if name == "counterparty":
        return "·".join(row["involved"]) or "기재 없음"
    if name == "amount":
        return _won(row["amount_krw"])
    return row.get(name) or "기재 없음"


def _ratio_text(row: dict) -> str:
    et = row["event_type"]
    parts = [f"{AMOUNT_LABEL.get(et, '금액')} {_won(row['amount_krw'])}", f"{BASE_LABEL.get(et, '기준금액')} {_won(row['base_krw'])}"]
    if row["ratio_pct"] is None:
        return ", ".join(parts) + ", 공시된 비율 기재 없음"
    parts.append(f"공시된 비율 {row['ratio_pct']}%")
    if row["amount_krw"] and row["base_krw"]:
        calc = row["amount_krw"] / row["base_krw"] * 100
        same = abs(calc - row["ratio_pct"]) <= 0.05
        parts.append(f"계산한 비율 {calc:.2f}% → " + ("일치" if same else "불일치(공시된 비율과 계산값이 다름)"))
    return ", ".join(parts)


def _row_phrases(row: dict, outputs: set[str]) -> list[str]:
    ph = []
    et = row["event_type"]
    if "field:counterparty" in outputs:
        ph.append(f"계약상대 {_field(row, 'counterparty')}")
    if "field:amount" in outputs:
        ph.append(f"{AMOUNT_LABEL.get(et, '금액')} {_field(row, 'amount')}")
    if "field:start" in outputs and "field:end" in outputs:
        ph.append(f"기간 {_field(row, 'start')} ~ {_field(row, 'end')}")
    else:
        for key, label in (("field:start", "시작일"), ("field:end", "종료일")):
            if key in outputs:
                ph.append(f"{label} {_field(row, key.split(':')[1])}")
    if "field:announced_on" in outputs:
        ph.append(f"접수일 {row['announced_on']}")
    if "ratio" in outputs:
        ph.append(_ratio_text(row))
    return ph


def _topic(word: str) -> str:
    """주제 조사를 붙인다: 마지막 글자에 받침이 있으면 '은', 없으면 '는'."""
    last = word.rstrip()[-1:]
    return word + ("은" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "는")


def _row_pairs(row: dict, outputs: set[str]) -> list[tuple[str, str]]:
    """`_row_phrases`와 같은 항목을 (이름, 값) 쌍으로 돌려준다(비율 제외). 서술형 문장용."""
    et = row["event_type"]
    pairs = []
    if "field:counterparty" in outputs:
        pairs.append(("계약상대", _field(row, "counterparty")))
    if "field:amount" in outputs:
        pairs.append((AMOUNT_LABEL.get(et, "금액"), _field(row, "amount")))
    if "field:start" in outputs and "field:end" in outputs:
        pairs.append(("기간", f"{_field(row, 'start')} ~ {_field(row, 'end')}"))
    else:
        for key, label in (("field:start", "시작일"), ("field:end", "종료일")):
            if key in outputs:
                pairs.append((label, _field(row, key.split(":")[1])))
    if "field:announced_on" in outputs:
        pairs.append(("접수일", row["announced_on"]))
    return pairs


def _fields_sentence(rows: list[dict], outputs: set[str]) -> str:
    if len(rows) == 1:
        row = rows[0]
        pairs = _row_pairs(row, outputs)
        out = ("이고, ".join(f"{_topic(k)} {v}" for k, v in pairs) + "입니다.") if pairs else ""
        if "ratio" in outputs:
            out = (out + " " if out else "") + f"관련 수치는 다음과 같습니다. {_ratio_text(row)}."
        return out
    return f"공시별 결과는 다음과 같습니다. {_fields_text(rows, outputs)}."


def _sum_sentence(effective: list[dict]) -> str:
    amounts = [r["amount_krw"] for r in effective if r["amount_krw"] is not None]
    missing = len(effective) - len(amounts)
    return f"금액 합계는 {sum(amounts):,}원입니다" + (f"(금액이 없는 {missing}건 제외)" if missing else "") + "."


def _sum_text(effective: list[dict]) -> str:
    amounts = [r["amount_krw"] for r in effective if r["amount_krw"] is not None]
    missing = len(effective) - len(amounts)
    return f"금액 합계 {sum(amounts):,}원" + (f"(금액이 없는 {missing}건 제외)" if missing else "")


def _fields_text(rows: list[dict], outputs: set[str]) -> str:
    if len(rows) == 1:
        return ", ".join(_row_phrases(rows[0], outputs))
    return "; ".join(f"{r['announced_on']} 공시 {', '.join(_row_phrases(r, outputs))}" for r in rows)


def group_counts(store, plan: dict, rows: list[dict]) -> list[str]:
    counts = Counter(r["company"] for r in rows)
    parts = [f"{c} {n}건" for c, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    if plan["scope"] == "self":  # 종속회사 공시만 있어서 빠진 기업도 0건으로 보여 준다
        only_sub = Counter(r["company"] for r in store.find_events(**{**plan, "scope": "subsidiary"}))
        parts += [f"{c} 0건(종속회사 공시 {n}건만 있어 제외)" for c, n in sorted(only_sub.items()) if c not in counts]
    return parts


def abstain(store, plan: dict) -> dict:
    hint = ""
    if plan["company"] and plan["event_type"]:
        total = store.count(company=plan["company"], event_type=plan["event_type"])
        hint = " (같은 기업·유형의 공시는 있으나 조건에 맞는 것이 없음)" if total else " (이 기업의 해당 유형 공시가 수집 범위에 없음)"
    return {
        "answer": ABSTAIN + hint,
        "sentence": f"조건에 맞는 공시를 근거에서 찾지 못했습니다{hint}.",
        "cited": [],
        "selected": [],
        "facts": {"fetched": 0, "selected": 0},
    }


def compute(store, plan: dict, intent: Intent, fetched: list[dict], selected: list[dict]) -> dict:
    if not selected:
        out = abstain(store, plan)
        out["facts"]["fetched"] = len(fetched)
        return out
    outputs = set(intent.outputs)
    rows = _pick(selected, intent.pick)
    label = LABELS.get(intent.select, "공시")
    effective = [r for r in selected if not r["superseded_by"]]
    field_keys = {o for o in outputs if o.startswith("field:") or o == "ratio"}
    sep = " → " if intent.ordered else ", "
    phrase = {
        "group_count": lambda: ", ".join(group_counts(store, plan, selected)),
        "count": lambda: f"{label} {len(rows) if intent.pick else len(selected)}건",
        "count_effective": lambda: f"정정으로 대체된 공시를 제외한 유효 건수 {len(effective)}건",
        "sum": lambda: _sum_text(effective),
        "ids": lambda: "접수번호 " + sep.join(r["event_id"] for r in rows),
        "exists": lambda: f"있음({len(rows)}건)",
        "lookup": lambda: "질문의 의도를 해석하지 못해 조회 결과만 보여 드립니다: "
        + "; ".join(f"[{r['event_id']}] {r['announced_on']} {r['company']} {r['event_type']} {_won(r['amount_krw'])}" for r in rows[:8]),
        "fields": lambda: _fields_text(rows, outputs),
    }
    # 화면용 서술 문장. 같은 값으로 만들고, 채점에 쓰는 answer(짧은 형태)는 바꾸지 않는다.
    groups = group_counts(store, plan, selected) if "group_count" in outputs else []
    n_rows = len(rows) if intent.pick else len(selected)
    sentence_of = {
        "group_count": lambda: f"기업별 공시 건수는 {', '.join(groups)}입니다.",
        "count": lambda: f"{_topic(label)} {n_rows}건입니다.",
        "count_effective": lambda: f"정정으로 대체된 공시를 제외한 유효 건수는 {len(effective)}건입니다.",
        "sum": lambda: _sum_sentence(effective),
        "ids": lambda: f"{_topic('접수번호')} " + sep.join(r["event_id"] for r in rows) + "입니다.",
        "exists": lambda: f"해당하는 공시가 있습니다({len(rows)}건).",
        "fields": lambda: _fields_sentence(rows, outputs),
    }
    if "group_count" in outputs:
        phrase["group_count"] = lambda: ", ".join(groups)
    parts, sentences = [], []
    for key in OUTPUT_ORDER:
        if key in field_keys:
            key = "fields"
        if (key in outputs or key == "fields" and field_keys) and key in phrase:
            text = phrase.pop(key)()
            parts.append(text)
            sentences.append(text + "." if key == "lookup" else sentence_of[key]())
    answer = ", ".join(p for p in parts if p)
    cited = [r["event_id"] for r in rows]
    return {
        "answer": answer,
        "sentence": " ".join(x for x in sentences if x),
        "cited": cited,
        "selected": rows,
        "facts": {"fetched": len(fetched), "selected": len(selected), "effective": len(effective), "picked": len(rows)},
    }


def evidence_text(plan: dict, intent: Intent, fetched: list[dict], rows: list[dict], facts: dict) -> str:
    cond = ", ".join(f"{k}={v}" for k, v in plan.items() if v) or "조건 없음"
    head = f"조회 조건: {cond} / 구하는 값: {', '.join(intent.outputs)} (선택={intent.select}, 고르기={intent.pick or '없음'}) / {facts}"
    return "\n".join([head, *(row_line(r) for r in rows[:12])])
