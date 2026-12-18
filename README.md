# SemiGraph

반도체 밸류체인 상장사의 공시(OpenDART)를 사건 단위 지식그래프로 구조화하고, 로컬 LLM과 LangGraph 에이전트로 근거를 추적하며 질의응답하는 프로젝트입니다.

## 문제와 접근

**문제.** 공시는 정정공시, 종속회사 공시, 금액 단위처럼 맥락이 얽혀 있습니다. "정정공시가 몇 건인가", "정정 반영 후 최종 금액은"과 같은 질문은 문서 검색(RAG)만으로는 건수와 최신값을 틀리기 쉽습니다.

**가정.**
1. 공시를 (기업, 유형, 날짜, 정정 관계) 단위의 사건으로 구조화하면, 질문에 필요한 근거만 정확히 조회할 수 있다.
2. 8B급 로컬 LLM은 질문에서 조건을 뽑는 일은 하지만 세기·고르기·정렬은 불안정하다. 이 계산은 코드가 맡는 편이 안정적이다.

**접근.** 공시를 그래프로 만들고(Neo4j), 에이전트가 LLM으로 조건만 추출하고 나머지는 규칙과 코드로 계산하도록 분리했습니다. 이 가정은 동결한 골든셋으로 시스템 3종을 비교해 확인했습니다(아래 평가).

## 구성

```
OpenDART 수집 → 공시 표 구조화(Event) → 그래프 CSV → Neo4j 적재 → LangGraph 에이전트 → FastAPI
```

| 단계 | 내용 | 위치 |
|---|---|---|
| 수집 | 공시 목록·재무·원문·섹션·표 파싱 | `src/semigraph/dart`, `parsing` |
| 구조화 | 수시공시 표를 규칙으로 사건화, 정정 관계 추정 | `events.py`, `graph.py` |
| 그래프 | 노드 6종, 관계 8종, Neo4j 적재와 검증 | `neo4j/`, `docs/03_graph_catalog.md` |
| 에이전트 | 조건 추출, 규칙 해석, 그래프 조회, 코드 계산, 근거 검증 | `src/semigraph/agent` |
| 서빙 | `/ask`, `/health` API와 응답 시간 측정 | `src/semigraph/serve`, `scripts/measure_latency.py` |
| 평가 | 동결 골든셋, 코드 지문, 채점 | `src/semigraph/evaluation`, `eval/` |

수집 범위는 2024-12-11부터 2026-12-10까지이며 공시 5,351건을 수집했습니다. 이 중 수시공시를 사건 67개로 구조화했고, 그래프는 노드 352개와 관계 581개입니다. 설계는 [`docs/02_ontology.md`](docs/02_ontology.md)에 있습니다.

## 에이전트 구조 (LangGraph)

![에이전트 구조](docs/img/agent_structure.png)

LLM은 조건 추출(plan)과 규칙이 읽지 못한 칸의 보완(refine)에만 쓰고, 조회·계산·검증은 코드가 합니다. 조건에 맞는 공시가 없으면 LLM 없이 "근거에 없음"으로 답합니다. 그림은 컴파일된 그래프에서 직접 생성합니다(`python scripts/render_agent_figures.py structure`). 자세한 설명은 [`docs/05_agent_v2.md`](docs/05_agent_v2.md)에 있습니다.

## 평가

동일한 8B 모델(`Llama-3-Open-Ko-8B`, Q4_K_M)과 동일한 답변 틀로, 동결한 골든 20문항을 한 번씩 실행했습니다.

| 시스템 | 정답 (20문항) | 근거가 있는 18문항 | 평균 응답 |
|---|---|---|---|
| closed-book | 2 | 0 | 7.7초 |
| RAG (bge-m3 + FAISS) | 4 | 2 | 33.4초 |
| GraphRAG v1 | 7 | 5 | 43.9초 |

- 틀린 답의 대부분은 검색이 아니라, 근거를 읽은 뒤 8B 모델이 세고 고르는 단계에서 나왔습니다.
- 이를 반영한 v2 에이전트는 골든 20/20입니다. 이 결과는 오류를 확인한 뒤 규칙을 만든 회귀 결과라서 성능 주장에 쓰지 않습니다. 새로 작성해 DART와 대조한 12문항에서는 8/12였고, 실패 원인(정정의 정정 미반영, 규칙 누락, 채점 사양)은 보고서에 정리했습니다.
- 서빙 응답 시간(Neo4j, Apple M2 8GB): LLM 조건 추출 포함 평균 5.6초, 규칙과 코드 계산만 쓰면 평균 0.01초입니다.

상세: [`docs/06_evaluation_report.md`](docs/06_evaluation_report.md), [`docs/07_serving.md`](docs/07_serving.md)

## 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e . --no-deps
cp .env.example .env     # DART_API_KEY를 입력한 뒤: set -a; source .env; set +a
```

수집과 그래프 생성:

```bash
semigraph all            # 수집·파싱·사건 구조화·그래프 CSV 생성 (이미 받은 파일은 건너뜀)
semigraph qa             # 자동 점검 리포트
```

Neo4j 적재(로컬 Docker):

```bash
export NEO4J_PASSWORD='...'                         # 8자 이상. 파일·Git에 쓰지 않는다
docker compose -f neo4j/docker-compose.yml up -d neo4j
docker compose -f neo4j/docker-compose.yml exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" < neo4j/constraints.cypher
docker compose -f neo4j/docker-compose.yml exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" < data/processed/graph/load.cypher
```

질의와 서빙(Ollama에 `llama3-open-ko-8b`가 있어야 LLM 경로가 동작):

```bash
python -m semigraph.agent ask "SK하이닉스 신규시설투자의 최종 투자금액은?" --backend csv
uvicorn semigraph.serve.api:app --host 127.0.0.1 --port 8000        # Neo4j 백엔드
docker compose -f neo4j/docker-compose.yml up -d --build api        # 컨테이너로 실행
python scripts/measure_latency.py --out eval/runs/serving.jsonl     # 응답 시간 측정
```

테스트: `pytest -q`, `ruff check .`

## 디렉터리

```
src/semigraph/  dart/ parsing/ events.py graph.py  agent/ serve/ evaluation/
config/         companies.csv, ontology/ (온톨로지·주제 정의)
neo4j/          constraints.cypher, queries.cypher, docker-compose.yml
eval/           골든셋, 동결 코드(frozen/), 평가 문항
scripts/        평가 문항 생성, 그림 생성, 지연 측정
docs/           설계·온톨로지·그래프 카탈로그·에이전트·평가·서빙
tests/          오프라인 테스트(가짜 DART 응답)
```

## 한계

- 그래프 규모가 작습니다(사건 67개). 평가 문항은 소수이며 정답률은 참고용입니다.
- 정정의 정정을 체인으로 잇지 않아, 정정이 여러 번 이어진 경우 유효 건수가 실제와 다를 수 있습니다.
- 수집 기간 이전의 원공시는 없습니다. "처음 공시한 날"은 수집 기간 안의 첫 공시를 뜻합니다.
- 규칙이 해석하지 못한 질문은 LLM 보완에 의존하며, 이 보완이 틀린 값을 고를 수 있습니다.

## 데이터와 보안

- API 키와 비밀번호는 환경변수로만 읽으며 로그와 오류 메시지에 남기지 않습니다. `.env`와 `data/`는 커밋하지 않습니다.
- 공개 공시 데이터만 사용합니다. 증권사 리서치 리포트 원문은 저장소에 포함하지 않습니다.
- 이 프로젝트는 투자 조언을 생성하지 않습니다.

## 라이선스

미정
