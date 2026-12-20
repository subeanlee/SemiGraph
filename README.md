# SemiGraph

반도체 밸류체인 상장사의 공시(OpenDART)를 Event 단위 지식그래프로 구조화하고, 로컬 LLM과 LangGraph 에이전트로 근거를 추적하며 질의응답하는 프로젝트입니다.

## 배경과 목적

리서치를 하려면 여러 상장사의 공시를 일일이 열어 보며 무엇이 언제 어떻게 바뀌었는지 확인해야 합니다. 정정공시가 이어지거나 종속회사 공시가 섞이면, 같은 Event의 최종 내용이 무엇인지와 몇 건인지를 파악하기가 특히 어렵습니다.

이 프로젝트는 반도체 밸류체인 상장사의 공시를 Event 단위 지식그래프로 구조화해, 필요한 정보를 빠르게 조회하고 근거(접수번호)까지 추적할 수 있게 합니다. 질의응답에서는 로컬 LLM이 질문에서 조건을 뽑고, 건수와 최신값 계산은 코드가 맡도록 역할을 나눴습니다. 이 구조의 효과는 문서 검색(RAG)과 비교해 동결한 골든셋으로 확인했습니다(아래 평가).

## 구성

```
OpenDART 수집 → 공시 표 구조화(Event) → 그래프 CSV → Neo4j 적재 → LangGraph 에이전트 → FastAPI
```

| 단계 | 내용 | 위치 |
|---|---|---|
| 수집 | 공시 목록·재무·원문·섹션·표 파싱 | `src/semigraph/dart`, `parsing` |
| 구조화 | 수시공시 표를 규칙으로 Event화, 정정 관계 추정 | `events.py`, `graph.py` |
| 그래프 | 노드 6종, 관계 8종, Neo4j 적재와 검증 | `neo4j/`, `docs/03_graph_catalog.md` |
| 에이전트 | 조건 추출, 규칙 해석, 그래프 조회, 코드 계산, 근거 검증 | `src/semigraph/agent` |
| 서빙 | `/ask`, `/health` API, 질문 화면(`/`), Docker, AWS Lambda(컨테이너 + S3 그래프 CSV) 배포 프로토타입, 응답 시간 측정 | `src/semigraph/serve`, `Dockerfile`, `Dockerfile.lambda`, `scripts/measure_latency.py` |
| 평가 | 동결 골든셋, 코드 지문, 채점 | `src/semigraph/evaluation`, `eval/` |

수집 범위는 2024-12-11부터 2026-12-10까지이며 공시 5,351건을 수집했습니다. 이 중 수시공시를 Event 67개로 구조화했고, 그래프는 노드 352개와 관계 581개입니다. 설계는 [`docs/02_ontology.md`](docs/02_ontology.md)에 있습니다.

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
- AWS Lambda(시드니, LLM 없음, S3 CSV) 배포 프로토타입: 골든 20문항 요청에 모두 응답했고(로컬 Neo4j 결과와 답이 같음) 평균 왕복 0.83초(네트워크 포함)입니다. 운영 서비스가 아니며 Lambda에는 LLM을 올리지 않았습니다.

상세: [`docs/06_evaluation_report.md`](docs/06_evaluation_report.md), [`docs/07_serving.md`](docs/07_serving.md)

## 질의응답 화면

서버를 켜고 `http://127.0.0.1:8000/`을 열면 아래 화면이 나옵니다(Neo4j 백엔드, `llama3-open-ko-8b` 사용).

![SemiGraph 질의응답 데모 화면](docs/img/demo_web.png)

- 왼쪽에 질문과 예시, 오른쪽에 답·근거 접수번호·질문에서 읽은 조건·코드 검증 결과가 나옵니다. 접수번호는 DART 공시 뷰어로 연결됩니다.
- LLM은 질문에서 조건을 뽑는 데만 쓰고, 조회·계산·근거 확인과 답 문장은 코드가 만듭니다. 서술 문장은 같은 계산 값에 고정 문형을 씌운 것입니다.
- 위 예시는 골든셋 문항입니다(개발 중 오류 분석에 사용). 화면의 처리 시간은 그 호출 1회의 값이며, 평균은 위 평가의 측정값을 따릅니다.
- 자료 출처: 금융감독원 DART 공시정보(OpenDART). 수집한 데이터 파일은 저장소에 포함하지 않습니다.

## 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e . --no-deps
cp .env.example .env     # DART_API_KEY를 입력한 뒤: set -a; source .env; set +a
```

수집과 그래프 생성:

```bash
semigraph all            # 수집·파싱·Event 구조화·그래프 CSV 생성 (이미 받은 파일은 건너뜀)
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
uvicorn semigraph.serve.api:app --host 127.0.0.1 --port 8000        # Neo4j 백엔드. 브라우저에서 http://127.0.0.1:8000/ 열면 질문 화면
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

- 그래프 규모가 작습니다(Event 67개). 평가 문항은 소수이며 정답률은 참고용입니다.
- 정정의 정정을 체인으로 잇지 않아, 정정이 여러 번 이어진 경우 유효 건수가 실제와 다를 수 있습니다.
- 수집 기간 이전의 원공시는 없습니다. "처음 공시한 날"은 수집 기간 안의 첫 공시를 뜻합니다.
- 규칙이 해석하지 못한 질문은 LLM 보완에 의존하며, 이 보완이 틀린 값을 고를 수 있습니다.
- 답 문장은 계산한 값에 고정 문형을 씌운 템플릿이며 LLM이 쓰지 않습니다. LLM이 문장을 쓰게 하려면 값이 바뀌지 않았는지 검사하는 단계와 별도 평가가 필요해 아직 붙이지 않았습니다.
- 수집 데이터가 저장소에 없어, 그래프를 다시 만들려면 OpenDART 키로 같은 기간을 수집해야 합니다. 재수집하면 정정·추가 공시로 숫자가 조금 달라질 수 있습니다.

## 데이터와 보안

- API 키와 비밀번호는 환경변수로만 읽으며 로그와 오류 메시지에 남기지 않습니다. `.env`와 `data/`는 커밋하지 않습니다.
- 공개 공시 데이터만 사용합니다. 증권사 리서치 리포트 원문은 저장소에 포함하지 않습니다.
- 이 프로젝트는 투자 조언을 생성하지 않습니다.

## 라이선스

코드는 [MIT License](LICENSE)입니다. 수집한 공시 데이터와 모델 파일은 저장소에 포함하지 않으며, 각각 OpenDART 이용 약관과 모델 배포처의 라이선스를 따릅니다.
