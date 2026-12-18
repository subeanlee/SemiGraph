"""질문의 '의도'(어떤 공시를 골라, 몇 번째를 쓰고, 무엇을 답하는가)를 LLM이 고르게 하는 프롬프트.

규칙이 읽지 못한 칸에만 쓴다. 예시는 모두 가상의 회사·문장이며, 평가 문항의 말투를 그대로 옮기지 않았다.
"""

from __future__ import annotations

import json

from semigraph.agent.intent import OUTPUT_VALUES, PICK_VALUES, SELECT_VALUES

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "select": {"enum": list(SELECT_VALUES)},
        "pick": {"enum": list(PICK_VALUES)},
        "outputs": {"type": "array", "items": {"enum": list(OUTPUT_VALUES)}},
    },
    "required": ["select", "pick", "outputs"],
}

INTENT_RULES = """공시에 대한 질문을 읽고 JSON으로 답한다. 질문의 기업·날짜는 쓰지 않는다.
select: 어떤 공시를 고르는가. all=원공시와 정정공시 전부, originals=원공시만, corrections=정정공시만, effective=정정으로 대체되지 않고 남은 공시
pick: 고른 공시 중 어느 것을 쓰는가. ""=전부, first=가장 먼저 공시된 것, last=가장 나중에 공시된 것
outputs: 무엇을 답하는가(여러 개 가능). count=건수, count_effective=정정으로 대체된 것을 뺀 건수, sum=금액 합계, ids=접수번호,
  group_count=기업별 건수, exists=있는지 여부, field:counterparty=계약상대, field:start=시작일, field:end=종료일,
  field:announced_on=공시한 날짜, field:amount=금액, ratio=투자금액·자기자본·비율 검산

"""

_SHOTS = (
    ("가나전자가 신규시설투자를 수정해서 다시 제출한 것은 몇 건이야?", {"select": "corrections", "pick": "", "outputs": ["count"]}),
    ("나다화학 공급계약 중 지금도 유효한 공시의 접수번호를 알려줘", {"select": "effective", "pick": "", "outputs": ["ids"]}),
    ("다라소재 유상증자가 처음 공시된 시점은?", {"select": "all", "pick": "first", "outputs": ["field:announced_on"]}),
    ("라마장비 시설투자 중 가장 마지막 정정의 날짜와 번호는?", {"select": "corrections", "pick": "last", "outputs": ["field:announced_on", "ids"]}),
    ("마바소재가 맺은 계약들의 금액을 다 더하면 얼마야?", {"select": "all", "pick": "", "outputs": ["sum"]}),
    ("바사전자 계약의 최종 상대방과 기간은?", {"select": "effective", "pick": "last", "outputs": ["field:counterparty", "field:start", "field:end"]}),
    ("사아반도체 합병 공시는 몇 번 나왔고 그중 정정 없이 남은 건 몇 건?", {"select": "all", "pick": "", "outputs": ["count", "count_effective"]}),
)  # fmt: skip


def intent_prompt(question: str) -> str:
    shots = "".join(f"[질문] {q}\n[의도] {json.dumps(o, ensure_ascii=False)}\n\n" for q, o in _SHOTS)
    return f"{INTENT_RULES}{shots}[질문] {question}\n[의도] "
