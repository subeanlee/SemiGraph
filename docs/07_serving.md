# 서빙 (FastAPI + Neo4j)

에이전트 v2(`docs/05_agent_v2.md`)를 HTTP API로 감싼다. 코드는 `src/semigraph/serve/api.py`.

## 구성
- API: FastAPI(uvicorn). 시작할 때 에이전트를 한 번 만들고(그래프 이름 목록을 읽음) 요청마다 `agent.run`을 호출한다.
- 저장소: Neo4j(Docker, `neo4j/docker-compose.yml`). 연결 정보는 환경변수(`NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`)로만 받는다.
- LLM: Ollama의 `llama3-open-ko-8b`(컨테이너 밖). 의도 규칙과 코드 계산만 쓰려면 `SEMIGRAPH_USE_LLM=0`.
- 백엔드는 `SEMIGRAPH_BACKEND=neo4j|csv`로 고른다(기본 neo4j). 에이전트는 두 백엔드에서 골든 20문항의 답이 같았다.

## 엔드포인트
| 경로 | 설명 |
|---|---|
| `GET /health` | 상태, 백엔드, LLM 이름(LLM 없으면 null) |
| `POST /ask` | 본문 `{"question": "..."}`(1~500자). 응답: `answer`, `cited`, `plan`, `intent`, `intent_source`, `notes`, `checks`, `retrieved_count`, `seconds` |

저장소 연결 오류는 오류 종류만 알리고 내부 정보(비밀번호 등)를 응답에 싣지 않는다. 서버는 `127.0.0.1`에만 연다.

## 실행
    export NEO4J_PASSWORD='...'                       # 파일·Git에 쓰지 않는다
    docker start neo4j-neo4j-1
    uvicorn semigraph.serve.api:app --host 127.0.0.1 --port 8000
    curl -s http://127.0.0.1:8000/health
    python scripts/measure_latency.py --out eval/runs/serving_neo4j_llm.jsonl

LLM 없이: `SEMIGRAPH_USE_LLM=0 uvicorn ...`

컨테이너로 올리기(선택, 같은 compose 프로젝트라 기존 Neo4j 컨테이너와 데이터 볼륨을 그대로 쓴다):

    docker compose -f neo4j/docker-compose.yml up -d --build api

모델은 컨테이너 밖의 Ollama를 `host.docker.internal:11434`로 호출한다.

## 측정 결과 (골든 20문항, 한 번씩, Apple M2 8GB, 로컬)
| 경로 | 첫 호출 | 이후 평균 | 중앙값 | 최대 |
|---|---|---|---|---|
| LLM 슬롯 추출 + 코드 계산 | 25.06초 | 5.62초 | 5.55초 | 8.29초 |
| 규칙 + 코드 계산 (LLM 없음) | 0.03초 | 0.01초 | 0.01초 | 0.02초 |
| LLM 슬롯 추출 + 코드 계산, API를 Docker 컨테이너로 실행 | 35.00초 | 5.51초 | 5.28초 | 10.62초 |

컨테이너 행은 같은 측정을 API만 Docker 컨테이너(`neo4j-api-1`)로 옮겨 한 번 잰 값이다. 컨테이너를 거쳐도 이후 평균이 로컬 직접 실행(5.62초)과 비슷하다(차이는 한 번 측정의 편차 범위로 본다). 첫 호출(콜드 스타트)은 Ollama가 모델을 다시 올리는 시간에 따라 25초와 35초로 달랐다.

읽는 법과 한계는 `docs/06_evaluation_report.md` 7장. 요약: 지연의 대부분은 LLM 호출이며, 단일 클라이언트 순차 측정이라 동시 요청 성능은 알 수 없다.
