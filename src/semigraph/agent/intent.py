"""질문을 읽어 (1) 조회 조건 칸을 검증·보정하고 (2) 무엇을 구할지(Intent)를 정한다.

원칙: LLM은 질문에서 이름·날짜 같은 칸을 뽑는 일만 하고, 그 칸이 질문 글자에 실제로 있는지는 코드가 확인한다.
공시 유형은 보고서명 키워드 사전(events.EVENT_TYPES)이 우선한다. 건수·합계·날짜 선택·정정 관계 따라가기는
LLM이 아니라 코드(executor.py)가 하므로, 여기서는 '무엇을 구하는 질문인가'만 규칙으로 정한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from semigraph.events import EVENT_TYPES

PLAN_KEYS = ("company", "event_type", "topic", "counterparty", "announced_on", "scope")
VALID_TYPES = {t for _, t in EVENT_TYPES if t != "other"}
# 질문에 자주 쓰는 말 중 보고서명 키워드와 다른 것
EXTRA_TYPE_WORDS = (
    ("시설투자", "facility_investment"),
    ("공급계약", "supply_contract"),
    ("분할결정", "merger_split"),
    ("합병결정", "merger_split"),
    ("타법인주식", "equity_investment"),
)
KO_DATE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
COUNTERPARTY_PATTERN = re.compile(r"([^\s()·,]+?)(?:(?:와|과)\s*(?:체결|맺)|(?:을|를)\s*상대로)")
ISO_DATE = re.compile(r"(?<!\d)(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?!\d)")


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


@dataclass(frozen=True)
class Catalog:
    """그래프에 실제로 있는 이름들. 질문 속 이름을 찾고 LLM이 뽑은 칸을 확인하는 데 쓴다."""

    companies: tuple[str, ...] = ()
    counterparties: tuple[str, ...] = ()
    topics: tuple[str, ...] = ()

    @classmethod
    def from_store(cls, store) -> Catalog:
        rows = store.find_events()
        by_len = lambda xs: tuple(sorted(xs, key=lambda x: (-len(x), x)))  # noqa: E731
        return cls(
            companies=by_len({r["company"] for r in rows if r["company"]}),
            counterparties=by_len({n for r in rows for n in r["involved"] if n}),
            topics=tuple(sorted({t for r in rows for t in r["topics"]})),
        )


def _first_in(question: str, names, exclude: str = "") -> str:
    """질문에 나오는 이름 중 가장 앞에 나오는 것(같은 자리면 더 긴 것)."""
    q, best = squash(question), None
    for name in names:
        n = squash(name)
        if not n or n == squash(exclude):
            continue
        pos = q.find(n)
        if pos >= 0 and (best is None or (pos, -len(n)) < best[0]):
            best = ((pos, -len(n)), name)
    return best[1] if best else ""


def _grounded(value: str, question: str) -> bool:
    return bool(value) and squash(value) in squash(question)


def question_dates(question: str) -> list[str]:
    found = {f"{int(y):04d}-{int(m):02d}-{int(d):02d}" for rx in (KO_DATE, ISO_DATE) for y, m, d in rx.findall(question)}
    return sorted(found)


def event_type_from_question(question: str) -> str:
    q, best = squash(question), None
    for kw, etype in (*EXTRA_TYPE_WORDS, *EVENT_TYPES):
        pos = q.find(kw)
        if etype != "other" and pos >= 0 and (best is None or pos < best[0]):
            best = (pos, etype)
    return best[1] if best else ""


def scope_from_question(question: str) -> str:
    q = squash(question)
    if re.search(r"종속회사.{0,20}(제외|빼고|말고)", q):
        return "self"
    if re.search(r"종속회사(의)?(공시|주요경영사항)?(만|가낸|가공시)", q):
        return "subsidiary"
    return ""


def ground_slots(question: str, raw: dict, catalog: Catalog) -> tuple[dict, list[str]]:
    """LLM이 뽑은 칸(raw)을 질문 글자와 그래프의 실제 이름으로 확인해 고친다. (조회 조건, 고친 내용 메모)."""
    raw = {k: (raw.get(k) or "").strip() if isinstance(raw.get(k), (str, type(None))) else str(raw[k]) for k in PLAN_KEYS}
    notes: list[str] = []
    plan = dict.fromkeys(PLAN_KEYS, "")

    company = raw["company"] if _grounded(raw["company"], question) else _first_in(question, catalog.companies)
    if company != raw["company"]:
        notes.append(f"기업: '{raw['company']}' → '{company}'(질문에 있는 이름으로 보정)")
    plan["company"] = company

    cp = raw["counterparty"] if _grounded(raw["counterparty"], question) else _first_in(question, catalog.counterparties, exclude=company)
    if not cp:  # 그래프에 없는 이름(예: 수집 범위에 없는 회사)은 '~와 체결', '~를 상대로' 모양에서 읽는다. 그래야 0건으로 '없음'이 나온다
        m = COUNTERPARTY_PATTERN.search(question)
        cp = m.group(1) if m and squash(m.group(1)) != squash(company) else ""
    if cp != raw["counterparty"]:
        notes.append(f"상대: '{raw['counterparty']}' → '{cp}'(질문에 있는 이름으로 보정)")
    plan["counterparty"] = cp

    rule_type = event_type_from_question(question)
    etype = rule_type or (raw["event_type"] if raw["event_type"] in VALID_TYPES else "")
    if etype != raw["event_type"]:
        notes.append(f"유형: '{raw['event_type']}' → '{etype}'(보고서명 키워드 사전)")
    plan["event_type"] = etype

    topic = raw["topic"].lower() if raw["topic"].lower() in catalog.topics else ""
    if not topic:
        topic = next((t for t in catalog.topics if re.search(rf"(?<![a-z_]){re.escape(t)}(?![a-z_])", question.lower())), "")
    if topic != raw["topic"]:
        notes.append(f"주제: '{raw['topic']}' → '{topic}'(그래프에 있는 주제만 허용)")
    plan["topic"] = topic

    dates = question_dates(question)
    date = dates[0] if len(dates) == 1 else ""  # 날짜가 둘 이상이면 기간 설명(수집 범위 등)이라 조건으로 쓰지 않는다
    if date != raw["announced_on"]:
        notes.append(f"공시일: '{raw['announced_on']}' → '{date}'(질문에 적힌 날짜만 허용)")
    plan["announced_on"] = date

    plan["scope"] = scope_from_question(question)
    return plan, notes


@dataclass(frozen=True)
class Intent:
    select: str = "all"  # all | originals | corrections | effective(정정으로 대체되지 않은 공시)
    pick: str = ""  # "" | first | last (공시일·접수번호 순)
    outputs: tuple[str, ...] = ()
    ordered: bool = False  # 접수번호를 시간순 화살표로 나열
    understood: bool = True


FIELD_CUES = (
    (r"계약상대", "field:counterparty"),
    (r"시작일", "field:start"),
    (r"종료일", "field:end"),
    (r"공시한날|접수일|공시일|공시된날", "field:announced_on"),
)


CORRECTION_STEMS = re.compile(r"정정|고쳐|고친|수정|바뀌|바꿔|대체|변경")
ORDER_STEMS = re.compile(r"처음|최초|먼저|마지막|최근|최신|최종|나중|맨")
SELECT_VALUES = ("all", "originals", "corrections", "effective")
PICK_VALUES = ("", "first", "last")
OUTPUT_VALUES = (
    "count", "count_effective", "sum", "ids", "group_count", "exists", "ratio",
    "field:counterparty", "field:start", "field:end", "field:announced_on", "field:amount",
)  # fmt: skip


def derive_intent_detail(question: str) -> tuple[Intent, dict]:
    """(Intent, explicit). explicit은 select·pick·outputs 중 질문 속 분명한 단서로 정해진 것(True)과
    단서가 없어 기본값을 쓴 것(False)을 나타낸다. 기본값을 쓴 칸만 LLM이 채울 수 있다."""
    n = squash(question)
    corr_ask = bool(re.search(r"정정공시|정정한공시", n)) and not re.search(r"정정(공시)?(을|를)?포함", n)
    include_all = bool(re.search(r"정정[^?]{0,10}포함|정정이력", n))
    effective_cue = bool(re.search(r"대체된.{0,40}제외|정정반영|최종|확정|유효|바뀌지않|대체되지않|변경되지않|그대로남", n))
    if corr_ask:
        select = "corrections"
    elif "유효건수" in n:
        select = "all"
    elif effective_cue:
        select = "effective"
    else:
        select = "all"
    select_explicit = corr_ask or "유효건수" in n or effective_cue or include_all
    first, last = bool(re.search(r"최초|처음|맨처음", n)), bool(re.search(r"가장최근|최종|최신|확정|정정반영후", n))
    pick = "first" if first else "last" if last else ""

    out: list[str] = []
    if "기업별" in n:
        out.append("group_count")
    elif re.search(r"몇건|모두몇|총몇|건수|몇개", n):
        out.append("count")
    if re.search(r"유효건수|대체된것을제외한", n):
        out.append("count_effective")
    if re.search(r"합계|총액|합산", n):
        out.append("sum")
    if re.search(r"접수번호|나열|공시는\??(\(|$)|어떤공시", n):
        out.append("ids")
    for pattern, name in FIELD_CUES:
        if re.search(pattern, n):
            out.append(name)
    if re.search(r"자기자본|비율", n):
        out.append("ratio")
    elif "sum" not in out and re.search(r"금액", n):
        out.append("field:amount")
    if re.search(r"있는가|있나요|있습니까|있었는가", n):
        out.append("exists")
    if "ratio" in out and not pick:  # 비율 검증은 정정이 반영된 가장 최근 공시 하나로 한다
        pick = "last"
        select = "effective" if select == "all" else select
    if select == "effective" and "count_effective" in out:  # 유효 공시만 세는 질문이면 같은 말을 두 번 하지 않는다
        out.remove("count_effective")
    understood = bool(out)
    if not out:
        out = ["lookup"]
    intent = Intent(select, pick, tuple(out), ordered=bool(re.search(r"시간순|이력|순서", n)), understood=understood)
    return intent, {"select": select_explicit, "pick": first or last or "ratio" in out, "outputs": understood}


def derive_intent(question: str) -> Intent:
    return derive_intent_detail(question)[0]


def needs_help(question: str, explicit: dict) -> bool:
    """규칙이 놓쳤을 가능성이 있을 때만 LLM에게 묻는다: 구할 값을 못 읽었거나, 정정·순서를 가리키는 말이 있는데 규칙이 못 읽은 경우."""
    n = squash(question)
    return (
        not explicit["outputs"]
        or (not explicit["select"] and bool(CORRECTION_STEMS.search(n)))
        or (not explicit["pick"] and bool(ORDER_STEMS.search(n)))
    )


def merge_llm_intent(rule: Intent, explicit: dict, llm: dict) -> Intent:
    """분명한 단서로 정해진 칸은 규칙을 그대로 두고, 기본값이던 칸만 LLM이 고른 값(허용된 값일 때만)으로 채운다."""
    select, pick, outputs = rule.select, rule.pick, rule.outputs
    if not explicit["select"] and llm.get("select") in SELECT_VALUES:
        select = llm["select"]
    if not explicit["pick"] and llm.get("pick") in PICK_VALUES:
        pick = llm["pick"]
    llm_out = tuple(o for o in (llm.get("outputs") or []) if o in OUTPUT_VALUES)
    understood = rule.understood
    if not explicit["outputs"] and llm_out:
        outputs, understood = llm_out, True
    if select == "effective" and "count_effective" in outputs:
        outputs = tuple(o for o in outputs if o != "count_effective")
    return Intent(select, pick, outputs, rule.ordered, understood)
