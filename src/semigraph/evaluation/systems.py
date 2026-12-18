"""평가 대상 세 시스템. 모두 run(question) -> 같은 모양의 dict를 돌려준다.

  closed: LLM 단독(근거 없음)       rag: bge-m3 + FAISS 상위 k개 청크       graph: LangGraph 에이전트(조건 추출 → 그래프 조회 → 답)
LLM·답변 틀·생성 설정은 세 시스템이 같고, [근거]에 들어가는 내용만 다르다.
"""

from __future__ import annotations

from typing import TypedDict

from semigraph.errors import SemigraphError
from semigraph.evaluation import prompts
from semigraph.evaluation.graphstore import GraphStore
from semigraph.evaluation.graphtools import clean_plan, retrieve
from semigraph.evaluation.index import Retriever
from semigraph.evaluation.llm import LLM, parse_json

EVIDENCE_CHARS = 3000  # 두 시스템의 근거 길이 상한을 같게 둔다(문맥 4096 토큰 안에 들어가도록)


def _clip(evidence: str) -> str:
    if len(evidence) <= EVIDENCE_CHARS:
        return evidence
    cut = evidence[:EVIDENCE_CHARS]
    return cut[: cut.rfind("\n")] if "\n" in cut else cut


def generate_answer(llm: LLM, prompt: str) -> tuple[str, list[str], str, bool]:
    raw = llm.complete(prompt, schema=prompts.ANSWER_SCHEMA, max_tokens=300)
    obj = parse_json(raw)
    answer = obj.get("answer") if isinstance(obj.get("answer"), str) else ""
    cited = [str(c) for c in obj.get("cited", []) if isinstance(c, (str, int))] if isinstance(obj.get("cited"), list) else []
    return answer, cited, raw, not answer


def _result(answer, cited, retrieved, evidence, raw, fmt_err, **extra) -> dict:
    return {"answer": answer, "cited": cited, "retrieved_ids": retrieved, "evidence": evidence, "raw": raw, "format_error": fmt_err, **extra}


class ClosedBook:
    name = "closed"

    def __init__(self, llm: LLM):
        self.llm = llm

    def run(self, question: str) -> dict:
        answer, cited, raw, err = generate_answer(self.llm, prompts.closed_book_prompt(question))
        return _result(answer, cited, [], "", raw, err)


class Rag:
    name = "rag"

    def __init__(self, llm: LLM, retriever: Retriever, k: int = 4):
        self.llm, self.retriever, self.k = llm, retriever, k

    def run(self, question: str) -> dict:
        chunks = self.retriever.search(question, self.k)
        evidence = _clip("\n---\n".join(c["text"] for c in chunks))
        retrieved = list(dict.fromkeys(c["rcept_no"] for c in chunks))
        answer, cited, raw, err = generate_answer(self.llm, prompts.answer_prompt(question, evidence, style="rag"))
        return _result(answer, cited, retrieved, evidence, raw, err)


class AgentState(TypedDict, total=False):
    question: str
    plan: dict
    evidence: str
    retrieved: list
    answer: str
    cited: list
    raw: str
    format_error: bool


class GraphAgent:
    """LangGraph 상태 그래프: plan → retrieve → answer → validate. langgraph가 없으면 같은 함수를 순서대로 호출한다."""

    name = "graph"

    def __init__(self, llm: LLM, store: GraphStore):
        self.llm, self.store = llm, store
        self._app = self._compile()

    # --- 노드 ---
    def plan(self, s: AgentState) -> AgentState:
        raw = self.llm.complete(prompts.plan_prompt(s["question"]), schema=prompts.PLAN_SCHEMA, max_tokens=150)
        return {"plan": clean_plan(parse_json(raw))}

    def fetch(self, s: AgentState) -> AgentState:
        evidence, retrieved = retrieve(self.store, s["plan"])
        return {"evidence": _clip(evidence), "retrieved": retrieved}

    def answer(self, s: AgentState) -> AgentState:
        answer, cited, raw, err = generate_answer(self.llm, prompts.answer_prompt(s["question"], s["evidence"]))
        return {"answer": answer, "cited": cited, "raw": raw, "format_error": err}

    def validate(self, s: AgentState) -> AgentState:
        # 조회 결과에 없는 접수번호를 인용했다면 지어낸 것이므로 뺀다
        return {"cited": [c for c in s["cited"] if c in set(s["retrieved"])]}

    def _compile(self):
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError:
            return None
        g = StateGraph(AgentState)
        for name, fn in (("plan", self.plan), ("retrieve", self.fetch), ("answer", self.answer), ("validate", self.validate)):
            g.add_node(name, fn)
        g.add_edge(START, "plan")
        g.add_edge("plan", "retrieve")
        g.add_edge("retrieve", "answer")
        g.add_edge("answer", "validate")
        g.add_edge("validate", END)
        return g.compile()

    def run(self, question: str) -> dict:
        if self._app is not None:
            s = self._app.invoke({"question": question})
        else:
            s = {"question": question}
            for fn in (self.plan, self.fetch, self.answer, self.validate):
                s.update(fn(s))
        return _result(
            s["answer"], s["cited"], s["retrieved"], s["evidence"], s["raw"], s["format_error"], plan=s["plan"]
        )


def make_system(name: str, llm: LLM, *, retriever: Retriever | None = None, store: GraphStore | None = None, k: int = 4):
    if name == "closed":
        return ClosedBook(llm)
    if name == "rag":
        if retriever is None:
            raise SemigraphError("rag에는 인덱스가 필요합니다. 먼저 build-index를 실행하세요.")
        return Rag(llm, retriever, k)
    if name == "graph":
        if store is None:
            raise SemigraphError("graph에는 그래프 저장소가 필요합니다.")
        return GraphAgent(llm, store)
    raise SemigraphError(f"알 수 없는 시스템: {name} (closed|rag|graph)")
