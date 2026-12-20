# 서빙 (FastAPI + Neo4j)

에이전트 v2(`docs/05_agent_v2.md`)를 HTTP API로 감싼다. 코드는 `src/semigraph/serve/api.py`.

## 구성
- API: FastAPI(uvicorn). 시작할 때 에이전트를 한 번 만들고(그래프 이름 목록을 읽음) 요청마다 `agent.run`을 호출한다.
- 저장소: Neo4j(Docker, `neo4j/docker-compose.yml`). 연결 정보는 환경변수(`NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`)로만 받는다.
- LLM: Ollama의 `llama3-open-ko-8b`(컨테이너 밖). 의도 규칙과 코드 계산만 쓰려면 `SEMIGRAPH_USE_LLM=0`.
- 백엔드는 `SEMIGRAPH_BACKEND=neo4j|csv|s3`로 고른다(기본 neo4j). `s3`는 S3에 둔 그래프 CSV 8개를 시작할 때 내려받아 `csv`와 같은 코드로 읽는다. 에이전트는 neo4j와 csv 백엔드에서 골든 20문항의 답이 같았다.

## 엔드포인트
| 경로 | 설명 |
|---|---|
| `GET /` | 질문 입력 화면(HTML 한 장, 외부 라이브러리 없음). 답, 근거 접수번호, 질문에서 읽은 조건, 코드 검증 결과를 보여 준다 |
| `GET /health` | 상태, 백엔드, LLM 이름(LLM 없으면 null) |
| `POST /ask` | 본문 `{"question": "..."}`(1~500자). 응답: `answer`(채점에 쓰는 짧은 답), `answer_sentence`(화면용 서술 문장), `cited`, `plan`, `intent`, `intent_source`, `notes`, `checks`, `retrieved_count`, `seconds` |

저장소 연결 오류는 오류 종류만 알리고 내부 정보(비밀번호 등)를 응답에 싣지 않는다. 서버는 `127.0.0.1`에만 연다.

## 실행
    export NEO4J_PASSWORD='...'                       # 파일·Git에 쓰지 않는다
    docker start neo4j-neo4j-1
    uvicorn semigraph.serve.api:app --host 127.0.0.1 --port 8000
    curl -s http://127.0.0.1:8000/health
    python scripts/measure_latency.py --out eval/runs/serving_neo4j_llm.jsonl

LLM 없이: `SEMIGRAPH_USE_LLM=0 uvicorn ...`

## 웹 화면 (`GET /`)
서버를 켜고 브라우저에서 `http://127.0.0.1:8000/`을 열면 질문 화면이 나온다. 상단 배지에 그래프 백엔드와 LLM 사용 여부가 표시된다.
- 화면의 조건 칸은 질문에서 뽑은 기업·유형·상대방·날짜 등이다. LLM을 켠 서버에서는 LLM이 추출하고 코드가 이름·유형을 보정한 값이고, 끈 서버에서는 규칙으로 읽은 값이다. 답과 근거 접수번호는 코드가 만든다.
- 태그 "의도 해석: 규칙"은 무엇을 구하는 질문인지(건수·접수번호 등)를 규칙만으로 정했다는 뜻이고, "의도 해석: LLM 보완"은 규칙이 읽지 못한 부분을 LLM이 채웠다는 뜻이다.
- 근거 접수번호(14자리)는 DART 공시 뷰어로 연결된다.
- 큰 글씨의 답은 서술 문장(`answer_sentence`)이고, 그 아래에 계산 결과 원문(`answer`)을 작게 보여 준다. 채점과 "같은 답" 비교는 `answer`로만 한다.
- 서술 문장은 같은 계산 값에 고정 문형(템플릿)을 씌워 만들며 LLM이 쓰지 않는다. LLM이 문장을 쓰게 하는 것은 아직 붙이지 않았다(`README`의 한계 참고).

## 측정 결과 (골든 20문항, 한 번씩, Apple M2 8GB, 로컬)
| 경로 | 첫 호출 | 이후 평균 | 중앙값 | 최대 |
|---|---|---|---|---|
| LLM 슬롯 추출 + 코드 계산 | 25.06초 | 5.62초 | 5.55초 | 8.29초 |
| 규칙 + 코드 계산 (LLM 없음) | 0.03초 | 0.01초 | 0.01초 | 0.02초 |
| LLM 슬롯 추출 + 코드 계산, API를 Docker 컨테이너로 실행 | 35.00초 | 5.51초 | 5.28초 | 10.62초 |
| 규칙 + 코드 계산 (LLM 없음), AWS Lambda(시드니) + S3 CSV, 클라이언트는 로컬 Mac | 0.82초 | 0.83초 | 0.79초 | 1.43초 |

컨테이너 행은 같은 측정을 API만 Docker 컨테이너(`neo4j-api-1`)로 옮겨 한 번 잰 값이다. 컨테이너를 거쳐도 이후 평균이 로컬 직접 실행(5.62초)과 비슷하다(차이는 한 번 측정의 편차 범위로 본다). 첫 호출(콜드 스타트)은 Ollama가 모델을 다시 올리는 시간에 따라 25초와 35초로 달랐다.

AWS Lambda 행은 클라이언트에서 잰 왕복 시간(네트워크 포함)이다. 같은 요청의 서버 내부 처리 시간은 기록 파일의 `server_seconds`에 따로 있고 훨씬 짧다. 이 행은 LLM이 없는 경로라 위 LLM 행과 직접 비교하지 않는다.

읽는 법과 한계는 `docs/06_evaluation_report.md` 7장. 요약: 지연의 대부분은 LLM 호출이며, 단일 클라이언트 순차 측정이라 동시 요청 성능은 알 수 없다.

## AWS Lambda 배포 (프로토타입)
Lambda에는 Ollama와 Neo4j를 둘 수 없으므로, LLM 없이(`SEMIGRAPH_USE_LLM=0`) 규칙과 코드 계산 경로만 올린다. 그래프는 이미지에 넣지 않고 S3의 CSV를 시작할 때 `/tmp`로 내려받아 읽는다(`src/semigraph/serve/s3_graph.py`). 데이터와 코드가 분리되어 있다.

구성
- 이미지: `Dockerfile.lambda`(python:3.11-slim + AWS Lambda Web Adapter). FastAPI 코드를 그대로 쓰고 Lambda 호출은 어댑터가 HTTP 요청으로 바꿔 준다.
- 저장소: S3 버킷의 `graph/` 아래 CSV 8개(event, company, external_org, announced, involves_company, involves_external, about, corrects). 공개 공시에서 만든 표만 올린다.
- 함수: ECR 이미지, arm64, 메모리 1024MB, 제한 시간 30초. 환경 변수 `SEMIGRAPH_S3_BUCKET`.
- 권한: 실행 역할에 해당 버킷의 `graph/*` 읽기(`s3:GetObject`)만 허용한다.
- 확인은 Function URL(인증 없음)을 잠시 열어 `/health`와 골든 20문항을 호출한 뒤 URL과 배포용 액세스 키를 삭제했다.
- 같은 20문항의 답이 로컬 Neo4j(LLM 없음) 기록과 모두 같았다(`python scripts/compare_runs.py eval/runs/serving_neo4j_nollm.jsonl eval/runs/serving_lambda.jsonl` → 같은 답 20/20).

만들 때 알게 된 점
- Docker Desktop이 기본으로 붙이는 출처 증명(provenance) 때문에 이미지가 "이미지 목록" 형식으로 올라가면 Lambda가 받지 않는다(함수 생성 시 manifest 미지원 오류). `docker buildx build --provenance=false --sbom=false ... --push`로 올리면 된다.
- Apple Silicon에서 빌드한 이미지는 arm64이므로 함수 아키텍처도 arm64로 맞춘다.
- zsh에서는 `$REPO:latest`의 `:l`이 소문자 변환으로 해석되므로 `${REPO}:latest`로 쓴다.

한계: Event 67개를 메모리에 올리는 소규모 구조이며 운영 서비스가 아니다. LLM이 없어 규칙이 읽지 못하는 표현은 처리하지 못한다. 콜드 스타트 시간과 동시 요청 성능은 재지 않았다.
