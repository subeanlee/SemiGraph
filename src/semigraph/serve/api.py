"""FastAPI 서버. 에이전트(`semigraph.agent`)를 그대로 호출하고 응답 시간을 함께 돌려준다.

환경변수(모두 선택, NEO4J_PASSWORD는 neo4j 백엔드에서 필수)
  SEMIGRAPH_BACKEND   neo4j(기본) | csv | s3   — s3는 SEMIGRAPH_S3_BUCKET/PREFIX의 CSV를 내려받아 csv와 같게 동작
  SEMIGRAPH_USE_LLM   1(기본) | 0   — 0이면 규칙과 코드 계산만 쓴다(LLM 호출 없음)
  SEMIGRAPH_DATA      csv 백엔드가 읽을 data 폴더(기본 data)
  SEMIGRAPH_LLM_MODEL, OLLAMA_HOST, NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
실행: uvicorn semigraph.serve.api:app --host 127.0.0.1 --port 8000   (브라우저에서 http://127.0.0.1:8000/ 열면 질문 화면)
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

MAX_QUESTION_CHARS = 500


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)


def build_agent():
    """환경변수로 백엔드와 LLM 사용 여부를 정해 에이전트를 만든다."""
    from semigraph.agent.agent import SemiGraphAgent
    from semigraph.evaluation.graphstore import CsvGraphStore, Neo4jGraphStore
    from semigraph.settings import DataPaths

    backend = os.environ.get("SEMIGRAPH_BACKEND", "neo4j")
    if backend == "neo4j":
        store = Neo4jGraphStore()
    elif backend == "s3":
        from semigraph.serve.s3_graph import graph_dir_from_env

        store = CsvGraphStore(graph_dir_from_env())
    else:
        store = CsvGraphStore(DataPaths(Path(os.environ.get("SEMIGRAPH_DATA", "data"))).graph_dir)
    llm = None
    if os.environ.get("SEMIGRAPH_USE_LLM", "1") != "0":
        from semigraph.evaluation.llm import OllamaLLM

        llm = OllamaLLM()
    return SemiGraphAgent(store, llm), backend


def build_agent_with_retry(tries: int = 30, wait: float = 2.0):
    """Neo4j가 아직 켜지는 중이면(컨테이너 시작 직후) 연결될 때까지 기다린다. 다른 오류는 바로 올린다."""
    for attempt in range(tries):
        try:
            return build_agent()
        except Exception as e:
            if type(e).__name__ not in ("ServiceUnavailable", "SessionExpired") or attempt == tries - 1:
                raise
            time.sleep(wait)


def create_app(agent=None, backend: str = "injected") -> FastAPI:
    state: dict = {"agent": agent, "backend": backend}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if state["agent"] is None:
            state["agent"], state["backend"] = build_agent_with_retry()
        yield

    app = FastAPI(title="SemiGraph QA", version="0.1.0", lifespan=lifespan)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> str:
        from semigraph.serve.web import index_html

        return index_html()

    @app.get("/health")
    def health() -> dict:
        ag = state["agent"]
        return {"status": "ok" if ag is not None else "starting", "backend": state["backend"], "llm": getattr(getattr(ag, "llm", None), "name", None)}

    @app.post("/ask")
    def ask(req: AskRequest) -> dict:
        ag = state["agent"]
        if ag is None:
            raise HTTPException(status_code=503, detail="에이전트가 아직 준비되지 않았습니다.")
        t0 = time.perf_counter()
        try:
            out = ag.run(req.question.strip())
        except Exception as e:  # 저장소 연결 오류 등. 내부 정보(비밀번호 등)가 응답에 새지 않게 종류만 알린다.
            raise HTTPException(status_code=502, detail=f"질의 처리 중 오류: {type(e).__name__}") from e
        return {
            "answer": out["answer"],
            "answer_sentence": out["sentence"],
            "cited": out["cited"],
            "plan": out["plan"],
            "intent": out["intent"],
            "intent_source": out.get("intent_source", "rules"),
            "notes": out["notes"],
            "checks": out["checks"],
            "retrieved_count": len(out["retrieved_ids"]),
            "seconds": round(time.perf_counter() - t0, 3),
        }

    return app


app = create_app()
