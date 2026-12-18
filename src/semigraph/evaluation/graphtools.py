"""그래프 조회 결과를 LLM이 읽을 [근거] 문장으로 바꾼다. 집계(건수·합계·기업별 건수)는 코드가 계산해 붙인다.

8B 모델이 다섯 개 금액을 직접 더하게 하면 틀리는 경우가 많다. 그래서 '정정으로 대체된 공시를 뺀 건수와 합계'를
도구가 계산해 주고, LLM은 그것을 읽어 문장으로 쓴다. 이 계산은 그래프에 정정 연결(superseded_by)이 있어야 가능하다.
"""

from __future__ import annotations

from collections import Counter

from semigraph.evaluation.graphstore import GraphStore

MAX_ROWS = 12
PLAN_KEYS = ("company", "event_type", "topic", "counterparty", "announced_on", "scope")


def clean_plan(plan: dict) -> dict:
    return {k: (plan.get(k) or "").strip() if isinstance(plan.get(k), str) or plan.get(k) is None else str(plan[k]) for k in PLAN_KEYS}


def _won(x: int) -> str:
    return f"{x:,}원"


def row_line(r: dict) -> str:
    parts = [f"[{r['event_id']}] {r['company']} {r['event_type']} 공시일 {r['announced_on']}"]
    if r["scope"] == "subsidiary":
        parts.append(f"종속회사 공시({r['subsidiary']})")
    if r["involved"]:
        parts.append("관련 조직 " + ", ".join(r["involved"][:3]))
    if r["amount_krw"] is not None:
        parts.append(f"금액 {_won(r['amount_krw'])}")
    if r["base_krw"] is not None:
        parts.append(f"기준금액(자기자본·매출액) {_won(r['base_krw'])}")
    if r["ratio_pct"] is not None:
        parts.append(f"공시된 비율 {r['ratio_pct']}%")
        if r["amount_krw"] and r["base_krw"]:
            parts.append(f"계산한 비율 {r['amount_krw'] / r['base_krw'] * 100:.2f}% (검산 {r['ratio_check'] or '-'})")
    if r["start"] or r["end"]:
        parts.append(f"기간 {r['start']}~{r['end']}")
    for key, label in (("target", "대상"), ("detail", "내용"), ("purpose", "목적"), ("method", "방법")):
        if r[key]:
            parts.append(f"{label} {r[key][:80]}")
    if r["topics"]:
        parts.append("주제 " + ",".join(r["topics"]))
    parts.append(f"{r['report_nm']}")
    # 구분 표시: '정정공시'라는 말은 정정공시 자신에게만 쓴다(원공시 줄에도 쓰면 8B 모델이 두 줄을 혼동한다)
    if r["is_correction"]:
        parts.append(f"구분: 정정공시(정정대상 {', '.join(r['corrects']) or '미확인'})")
    elif r["superseded_by"]:
        parts.append(f"구분: 원공시(정정으로 {r['superseded_by']}에 대체됨)")
    else:
        parts.append("구분: 원공시")
    return " ".join(parts)


def condition_text(plan: dict) -> str:
    labels = {"company": "기업", "event_type": "유형", "topic": "주제", "counterparty": "상대", "announced_on": "공시일", "scope": "범위"}
    return ", ".join(f"{labels[k]}={v}" for k, v in plan.items() if v) or "조건 없음"


def retrieve(store: GraphStore, plan: dict) -> tuple[str, list[str]]:
    """(근거 텍스트, 검색된 접수번호 목록)."""
    plan = clean_plan(plan)
    rows = store.find_events(**plan)
    effective = [r for r in rows if not r["superseded_by"]]
    head = f"조회 조건: {condition_text(plan)} → "
    if not rows:
        if plan["company"] and plan["event_type"]:
            total = store.count(company=plan["company"], event_type=plan["event_type"])
            return head + f"0건 (같은 기업·유형 전체 {total}건 중)", []
        return head + "0건", []
    shown = rows[:MAX_ROWS]
    head += f"전체 {len(rows)}건(정정으로 대체된 원공시를 뺀 건수 {len(effective)}건)"
    amounts = [r["amount_krw"] for r in effective if r["amount_krw"] is not None]
    if amounts:
        head += f", 대체되지 않은 공시의 금액 합 {_won(sum(amounts))}"
    by_company = Counter(r["company"] for r in rows)
    if len(by_company) > 1:
        head += "\n기업별 건수(정정 포함): " + ", ".join(f"{c} {n}건" for c, n in by_company.most_common())
    # 정정 관계는 줄마다 흩어져 있으면 모델이 놓치므로 목록으로도 한 번 적어 준다
    corrections = [r["event_id"] for r in shown if r["is_correction"]]
    replaced = [r["event_id"] for r in shown if r["superseded_by"]]
    if corrections:
        head += "\n정정공시 접수번호: " + ", ".join(corrections)  # 여기에 건수를 쓰면 모델이 전체 건수 대신 이 숫자를 베낀다
    if replaced:
        head += "\n정정으로 대체된 원공시 접수번호: " + ", ".join(replaced)
    lines = [row_line(r) for r in shown]
    if len(rows) > MAX_ROWS:
        lines.append(f"(그 외 {len(rows) - MAX_ROWS}건 생략)")
    return head + "\n" + "\n".join(lines), [r["event_id"] for r in shown]
