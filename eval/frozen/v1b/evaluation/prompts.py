"""프롬프트. base 모델에 맞춘 few-shot 이어쓰기 형식이다.

예시는 모두 지어낸 회사·접수번호다. 골든셋의 실제 사실을 예시에 넣으면 정답을 가르쳐 주는 셈이라 쓰지 않는다.
세 시스템(LLM 단독·RAG·GraphRAG)이 같은 답변 틀을 쓴다. 다른 것은 [근거]에 들어가는 내용뿐이다.
"""

from __future__ import annotations

import json

from semigraph.evaluation.corpus import header as chunk_header

ANSWER_SCHEMA = {
    "type": "object",
    # 접수번호는 숫자 14자리다. 형식을 묶어 두지 않으면 모델이 빈 문자열("")이나 깨진 문자열을 인용 칸에 넣는다(길이만 묶으면 14자를 아무 글자로나 채운다)
    "properties": {
        "answer": {"type": "string"},
        "cited": {"type": "array", "items": {"type": "string", "pattern": "^[0-9]{14}$"}},
    },
    "required": ["answer", "cited"],
}

RULES = (
    "공시 근거만 보고 질문에 답합니다.\n"
    "규칙: (1) 근거에 없는 내용은 쓰지 않습니다. (2) 근거에서 답을 찾을 수 없으면 answer를 \"근거에 없음\"으로 씁니다. "
    "(3) 금액은 원 단위 숫자에 쉼표를 넣고, 날짜는 YYYY-MM-DD로 씁니다. (4) 답의 근거가 된 접수번호를 모두 cited에 적습니다.\n"
)

# 지어낸 예시. 접수번호는 20000101으로 시작해 실제 공시와 겹치지 않는다.
# 예시마다 정답 숫자가 달라야 한다(같은 숫자가 반복되면 8B 모델이 근거를 읽지 않고 예시의 숫자를 베낀다).
_SHOTS = [
    (
        "조회 조건: 기업=가나전자, 유형=supply_contract, 공시일=2000-01-10 → 전체 1건(정정으로 대체된 원공시를 뺀 건수 1건), 대체되지 않은 공시의 금액 합 5,000,000,000원\n"
        "[20000101000001] 가나전자 supply_contract 공시일 2000-01-10 관련 조직 다라산업 금액 5,000,000,000원 기간 2000-01-10~2000-06-30 구분: 원공시",
        "가나전자가 2000년 1월 10일에 공시한 공급계약의 계약상대와 금액은?",
        {"answer": "다라산업, 5,000,000,000원", "cited": ["20000101000001"]},
    ),
    (
        "조회 조건: 기업=가나전자, 유형=supply_contract → 전체 4건(정정으로 대체된 원공시를 뺀 건수 3건), 대체되지 않은 공시의 금액 합 21,000,000,000원\n"
        "정정공시 접수번호: 20000101000005\n정정으로 대체된 원공시 접수번호: 20000101000004\n"
        "[20000101000002] 가나전자 supply_contract 공시일 2000-02-01 금액 4,000,000,000원 구분: 원공시\n"
        "[20000101000003] 가나전자 supply_contract 공시일 2000-03-01 금액 8,000,000,000원 구분: 원공시\n"
        "[20000101000004] 가나전자 supply_contract 공시일 2000-03-15 금액 7,000,000,000원 구분: 원공시(정정으로 20000101000005에 대체됨)\n"
        "[20000101000005] 가나전자 supply_contract 공시일 2000-03-20 금액 9,000,000,000원 구분: 정정공시(정정대상 20000101000004)",
        "가나전자의 공급계약은 정정공시를 포함해 모두 몇 건인가?",
        {"answer": "4건", "cited": ["20000101000002", "20000101000003", "20000101000004", "20000101000005"]},
    ),
    (
        "조회 조건: 기업=가나전자, 유형=facility_investment → 전체 4건(정정으로 대체된 원공시를 뺀 건수 2건)\n"
        "정정공시 접수번호: 20000101000008, 20000101000009\n정정으로 대체된 원공시 접수번호: 20000101000006, 20000101000007\n"
        "[20000101000006] 가나전자 facility_investment 공시일 2000-04-01 금액 3,000,000,000원 구분: 원공시(정정으로 20000101000008에 대체됨)\n"
        "[20000101000007] 가나전자 facility_investment 공시일 2000-05-01 금액 6,000,000,000원 구분: 원공시(정정으로 20000101000009에 대체됨)\n"
        "[20000101000008] 가나전자 facility_investment 공시일 2000-04-05 금액 3,500,000,000원 구분: 정정공시(정정대상 20000101000006)\n"
        "[20000101000009] 가나전자 facility_investment 공시일 2000-05-04 금액 6,500,000,000원 구분: 정정공시(정정대상 20000101000007)",
        "가나전자의 시설투자 공시 중 정정공시의 접수번호는?",
        {"answer": "20000101000008, 20000101000009", "cited": ["20000101000008", "20000101000009"]},
    ),
    (
        "조회 조건: 기업=가나전자, 유형=supply_contract, 상대=마바상사 → 0건 (같은 기업·유형 전체 4건 중)",
        "가나전자가 마바상사와 체결한 공급계약 공시가 있는가?",
        {"answer": "근거에 없음", "cited": []},
    ),
]


# ---- RAG용 예시: 위 그래프용 예시와 같은 허구 사실·같은 질문·같은 정답이고, [근거]만 RAG가 실제로 받는 모양(공시 청크)이다.
# 청크 머리말은 corpus.header()로 만들어 실제 인덱스의 청크와 같은 형식을 보장한다.
def _chunk(rcept_no: str, report_nm: str, date: str, body: str, name: str = "가나전자") -> str:
    meta = {"rcept_no": rcept_no, "name": name, "report_nm": report_nm, "rcept_dt": date.replace("-", "")}
    return f"{chunk_header(meta)}\n{name}/{report_nm}/({date.replace('-', '.')}){report_nm}\n{body}"


def _contract(rcept_no: str, date: str, amount: str, corrected: str = "", counterparty: str = "다라산업") -> str:
    if corrected:
        body = f"정정신고(보고)\n2. 정정관련 공시서류제출일\n{corrected}\n4. 정정사항\n계약금액 {amount}"
        return _chunk(rcept_no, "[기재정정]단일판매ㆍ공급계약체결", date, body)
    return _chunk(rcept_no, "단일판매ㆍ공급계약체결", date, f"1. 판매ㆍ공급계약 내용\n- 계약상대 {counterparty}\n- 계약금액 {amount}")


def _facility(rcept_no: str, date: str, amount: str, corrected: str = "") -> str:
    if corrected:
        body = f"정정신고(보고)\n2. 정정관련 공시서류제출일\n{corrected}\n4. 정정사항\n투자금액 {amount}"
        return _chunk(rcept_no, "[기재정정]신규시설투자등", date, body)
    return _chunk(rcept_no, "신규시설투자등", date, f"1. 투자내용\n- 투자금액 {amount}")


_SEP = "\n---\n"
_RAG_SHOTS = [
    (
        _SEP.join(
            [
                _contract("20000101000001", "2000-01-10", "5,000,000,000원 계약기간 2000-01-10~2000-06-30"),
                _chunk("20000101000090", "주요사항보고서(유상증자결정)", "2000-01-12", "- 보통주식 100,000주", name="사아물산"),
            ]
        ),
        "가나전자가 2000년 1월 10일에 공시한 공급계약의 계약상대와 금액은?",
        {"answer": "다라산업, 5,000,000,000원", "cited": ["20000101000001"]},
    ),
    (
        _SEP.join(
            [
                _contract("20000101000002", "2000-02-01", "4,000,000,000원"),
                _contract("20000101000003", "2000-03-01", "8,000,000,000원"),
                _contract("20000101000004", "2000-03-15", "7,000,000,000원"),
                _contract("20000101000005", "2000-03-20", "9,000,000,000원", corrected="2000-03-15"),
            ]
        ),
        "가나전자의 공급계약은 정정공시를 포함해 모두 몇 건인가?",
        {"answer": "4건", "cited": ["20000101000002", "20000101000003", "20000101000004", "20000101000005"]},
    ),
    (
        _SEP.join(
            [
                _facility("20000101000006", "2000-04-01", "3,000,000,000원"),
                _facility("20000101000007", "2000-05-01", "6,000,000,000원"),
                _facility("20000101000008", "2000-04-05", "3,500,000,000원", corrected="2000-04-01"),
                _facility("20000101000009", "2000-05-04", "6,500,000,000원", corrected="2000-05-01"),
            ]
        ),
        "가나전자의 시설투자 공시 중 정정공시의 접수번호는?",
        {"answer": "20000101000008, 20000101000009", "cited": ["20000101000008", "20000101000009"]},
    ),
    (
        _SEP.join(
            [
                _contract("20000101000002", "2000-02-01", "4,000,000,000원"),
                _contract("20000101000003", "2000-03-01", "8,000,000,000원", counterparty="바사상사"),
            ]
        ),
        "가나전자가 마바상사와 체결한 공급계약 공시가 있는가?",
        {"answer": "근거에 없음", "cited": []},
    ),
]


def _shot(evidence: str, question: str, out: dict) -> str:
    return f"[근거]\n{evidence}\n[질문] {question}\n[답] {json.dumps(out, ensure_ascii=False)}\n\n"


def answer_prompt(question: str, evidence: str, style: str = "graph") -> str:
    """style: 'graph'(조회 결과 줄 형식의 예시) | 'rag'(공시 청크 형식의 예시). 지시문·규칙·답변 형식은 같다."""
    shots_src = _RAG_SHOTS if style == "rag" else _SHOTS
    shots = "".join(_shot(e, q, o) for e, q, o in shots_src)
    return f"{RULES}\n{shots}[근거]\n{evidence}\n[질문] {question}\n[답] "


def closed_book_prompt(question: str) -> str:
    """LLM 단독: 근거 없이 아는 대로 답하게 한다(환각 하한선)."""
    shots = (
        "질문에 간단히 답합니다. 금액은 원 단위 숫자에 쉼표를 넣고, 날짜는 YYYY-MM-DD로 씁니다. "
        "답의 근거가 된 접수번호를 알면 cited에 적고, 모르면 비워 둡니다.\n\n"
        f"[질문] 가나전자가 2000년 1월 10일에 공시한 공급계약의 계약상대와 금액은?\n[답] "
        f"{json.dumps({'answer': '다라산업, 5,000,000,000원', 'cited': ['20000101000001']}, ensure_ascii=False)}\n\n"
    )
    return f"{shots}[질문] {question}\n[답] "


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "company": {"type": "string"},
        "event_type": {
            "type": "string",
            "enum": [
                "",
                "facility_investment",
                "supply_contract",
                "equity_investment",
                "capital_increase",
                "merger_split",
                "asset_transaction",
                "business_acquisition",
                "business_disposal",
                "stock_split",
                "trading_halt",
            ],
        },
        "topic": {"type": "string"},
        "counterparty": {"type": "string"},
        "announced_on": {"type": "string"},
        "scope": {"type": "string", "enum": ["", "self", "subsidiary"]},
    },
    "required": ["company", "event_type", "topic", "counterparty", "announced_on", "scope"],
}

PLAN_RULES = (
    "질문을 공시 그래프 조회 조건으로 바꿉니다. 모르는 칸은 빈 문자열로 둡니다.\n"
    "event_type: facility_investment(시설투자) supply_contract(단일판매·공급계약) equity_investment(타법인주식 취득) "
    "capital_increase(유상증자) merger_split(합병·분할) asset_transaction(자산양수도) business_acquisition(영업양수) "
    "business_disposal(영업양도) stock_split(주식분할) trading_halt(주권매매거래정지).\n"
    "topic: hbm, ai_demand, adv_packaging, nand, foundry 등 주제 이름(소문자). announced_on은 YYYY-MM-DD.\n"
    "scope: 종속회사 공시를 빼라고 하면 self, 종속회사 공시만 원하면 subsidiary, 아니면 빈 문자열.\n\n"
)
_PLAN_SHOTS = [
    ("가나전자가 2000년 1월 10일에 공시한 공급계약의 계약상대는?",
     {"company": "가나전자", "event_type": "supply_contract", "topic": "", "counterparty": "", "announced_on": "2000-01-10", "scope": ""}),
    ("가나전자가 마바상사와 맺은 공급계약이 있는가?",
     {"company": "가나전자", "event_type": "supply_contract", "topic": "", "counterparty": "마바상사", "announced_on": "", "scope": ""}),
    ("라마제약의 유상증자 공시는 종속회사 것을 빼고 몇 건인가?",
     {"company": "라마제약", "event_type": "capital_increase", "topic": "", "counterparty": "", "announced_on": "", "scope": "self"}),
    ("수집 대상 기업의 공시 중 AI 수요와 관련된 것은?",
     {"company": "", "event_type": "", "topic": "ai_demand", "counterparty": "", "announced_on": "", "scope": ""}),
]


def plan_prompt(question: str) -> str:
    shots = "".join(f"[질문] {q}\n[조건] {json.dumps(o, ensure_ascii=False)}\n\n" for q, o in _PLAN_SHOTS)
    return f"{PLAN_RULES}{shots}[질문] {question}\n[조건] "
