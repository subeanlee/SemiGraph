"""LangGraph 에이전트: plan → ground → (refine) → retrieve → (조회 결과가 없으면 abstain | 있으면 compute) → validate.

  plan      LLM이 질문에서 기업·상대·주제·날짜 칸을 JSON으로 뽑는다(llm이 없으면 건너뛰고 규칙만 쓴다).
  ground    뽑은 칸이 질문에 실제로 있는지, 그래프에 있는 이름인지 코드로 확인하고, 유형·범위·날짜를 규칙으로 정한다. 구할 값(Intent)도 규칙으로 정한다.
  refine    규칙이 분명한 단서로 정하지 못한 칸(어떤 공시를 고르나·몇 번째·무엇을 답하나)이 있고 정정·순서를 가리키는 말이 있을 때만 LLM이 그 칸을 채운다.
  retrieve  그래프에서 행을 가져온다(정정 관계 따라가기 포함).
  abstain   조회 결과가 없으면 LLM을 부르지 않고 '근거에 없음'을 돌려준다.
  compute   건수·합계·날짜·접수번호를 코드로 계산해 답을 만든다.
  validate  답에 나온 접수번호가 모두 조회한 행에 있는지 확인한다.

langgraph가 설치되지 않았으면 같은 함수를 같은 순서로 호출한다(결과가 같다).
"""

from __future__ import annotations

from typing import TypedDict

from semigraph.agent import executor
from semigraph.agent import prompts as agent_prompts
from semigraph.agent.intent import Catalog, Intent, derive_intent_detail, ground_slots, merge_llm_intent, needs_help
from semigraph.evaluation import prompts
from semigraph.evaluation.llm import parse_json
from semigraph.evaluation.scoring import ids_in


class State(TypedDict, total=False):
    question: str
    raw_plan: dict
    plan: dict
    notes: list
    intent: Intent
    explicit: dict
    intent_source: str
    fetched: list
    selected: list
    answer: str
    sentence: str
    cited: list
    facts: dict
    checks: dict
    raw: str


class SemiGraphAgent:
    name = "agent"

    def __init__(self, store, llm=None, catalog: Catalog | None = None):
        self.store, self.llm = store, llm
        self.catalog = catalog or Catalog.from_store(store)
        self._app = self._compile()

    # --- 노드 ---
    def plan(self, s: State) -> State:
        if self.llm is None:
            return {"raw_plan": {}, "raw": ""}
        try:
            raw = self.llm.complete(prompts.plan_prompt(s["question"]), schema=prompts.PLAN_SCHEMA, max_tokens=150)
        except Exception as e:  # LLM 서버가 꺼져 있어도 규칙만으로 답한다
            return {"raw_plan": {}, "raw": f"LLM 오류: {e}"}
        return {"raw_plan": parse_json(raw), "raw": raw}

    def ground(self, s: State) -> State:
        plan, notes = ground_slots(s["question"], s.get("raw_plan", {}), self.catalog)
        intent, explicit = derive_intent_detail(s["question"])
        return {"plan": plan, "notes": notes, "intent": intent, "explicit": explicit, "intent_source": "rules"}

    def refine(self, s: State) -> State:
        """규칙이 분명한 단서로 정하지 못한 칸(select·pick·outputs)만 LLM이 고른 값으로 채운다."""
        try:
            raw = self.llm.complete(agent_prompts.intent_prompt(s["question"]), schema=agent_prompts.INTENT_SCHEMA, max_tokens=120)
        except Exception as e:
            return {"notes": [*s["notes"], f"의도 LLM 오류: {e}"]}
        merged = merge_llm_intent(s["intent"], s["explicit"], parse_json(raw))
        note = f"의도: 규칙 {s['intent'].select}/{s['intent'].pick or '-'}/{list(s['intent'].outputs)} → LLM 보완 {merged.select}/{merged.pick or '-'}/{list(merged.outputs)}"
        return {"intent": merged, "intent_source": "rules+llm", "notes": [*s["notes"], note]}

    def route_intent(self, s: State) -> str:
        return "refine" if self.llm is not None and needs_help(s["question"], s["explicit"]) else "retrieve"

    def retrieve(self, s: State) -> State:
        fetched, selected = executor.fetch(self.store, s["plan"], s["intent"])
        return {"fetched": fetched, "selected": selected}

    def abstain(self, s: State) -> State:
        out = executor.abstain(self.store, s["plan"])
        out["facts"]["fetched"] = len(s["fetched"])
        return {"answer": out["answer"], "sentence": out["sentence"], "cited": [], "selected": [], "facts": out["facts"]}

    def compute(self, s: State) -> State:
        out = executor.compute(self.store, s["plan"], s["intent"], s["fetched"], s["selected"])
        return {"answer": out["answer"], "sentence": out["sentence"], "cited": out["cited"], "selected": out["selected"], "facts": out["facts"]}

    def validate(self, s: State) -> State:
        retrieved = {r["event_id"] for r in s["fetched"]}
        unknown = [i for i in ids_in(s["answer"]) + s["cited"] if i not in retrieved]
        return {"checks": {"ids_in_retrieved": not unknown, "unknown_ids": unknown}, "cited": [c for c in s["cited"] if c in retrieved]}

    @staticmethod
    def route(s: State) -> str:
        return "compute" if s["selected"] else "abstain"

    def _compile(self):
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError:
            return None
        g = StateGraph(State)
        for name, fn in (("plan", self.plan), ("ground", self.ground), ("refine", self.refine), ("retrieve", self.retrieve), ("abstain", self.abstain), ("compute", self.compute), ("validate", self.validate)):
            g.add_node(name, fn)
        g.add_edge(START, "plan")
        g.add_edge("plan", "ground")
        g.add_conditional_edges("ground", self.route_intent, {"refine": "refine", "retrieve": "retrieve"})
        g.add_edge("refine", "retrieve")
        g.add_conditional_edges("retrieve", self.route, {"compute": "compute", "abstain": "abstain"})
        g.add_edge("compute", "validate")
        g.add_edge("abstain", "validate")
        g.add_edge("validate", END)
        return g.compile()

    def run(self, question: str) -> dict:
        if self._app is not None:
            s = self._app.invoke({"question": question})
        else:
            s: State = {"question": question}
            for fn in (self.plan, self.ground):
                s.update(fn(s))
            if self.route_intent(s) == "refine":
                s.update(self.refine(s))
            s.update(self.retrieve(s))
            s.update((self.compute if self.route(s) == "compute" else self.abstain)(s))
            s.update(self.validate(s))
        return {
            "answer": s["answer"],
            "sentence": s["sentence"],
            "cited": s["cited"],
            "retrieved_ids": [r["event_id"] for r in s["fetched"]],
            "evidence": executor.evidence_text(s["plan"], s["intent"], s["fetched"], s["selected"], s["facts"]),
            "raw": s.get("raw", ""),
            "format_error": False,
            "plan": s["plan"],
            "intent": s["intent"].__dict__,
            "intent_source": s["intent_source"],
            "notes": s["notes"],
            "checks": s["checks"],
        }
