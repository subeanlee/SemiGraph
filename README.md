# SemiGraph

반도체 밸류체인 상장사의 공시(OpenDART)를 **출처를 추적할 수 있는 지식그래프**로 구조화하고, 그래프와 벡터 검색을 결합한 RAG 에이전트가 멀티홉 질문에 답하는지 벡터 단독 RAG와 비교하는 프로젝트입니다.

## 문제와 목표

- 재무 수치(정형)와 기업 간 관계(공시 문장 속 비정형)가 따로 있어 멀티홉 질문과 출처 검증이 어렵다.
- 공시를 온톨로지 기반 그래프로 만들고 모든 관계에 근거 구절을 붙여, 답변의 숫자·관계를 원문까지 추적할 수 있게 한다.
- 벡터 단독 RAG 대비 멀티홉 정답률·근거 일치율을 골든셋으로 비교한다 (결과는 측정 후 기록).

자세한 설계: [`docs/00-01_project_design.md`](docs/00-01_project_design.md), [`docs/02_ontology.md`](docs/02_ontology.md)

## 진행 상황

- [x] 1단계 데이터 수집 파이프라인 (공시 목록, 연결 재무, 원문, 섹션·표 파싱, QA 점검), 8개사 수집·점검
- [x] 2단계 온톨로지 v0.2, 사건 구조화, 그래프 CSV, Neo4j 적재·검증 (사건 67개)
- [x] 3단계 평가: 골든셋 20문항 통제 비교(closed-book / RAG / GraphRAG)와 LangGraph 에이전트 v2
- [x] 4단계 로컬 서빙: FastAPI + Neo4j, 응답 시간 측정 ([`docs/07_serving.md`](docs/07_serving.md))
- [ ] 클라우드 배포 (최소 구성: S3 + Lambda 예정)

## 평가 결과 요약

같은 8B 모델·같은 답변 틀에서 동결된 골든 20문항을 한 번 실행한 결과입니다(근거가 있는 질문 18개 기준 정답은 closed-book 0, RAG 2, GraphRAG 5).

| 시스템 | 정답 (20문항) | 평균 응답 |
|---|---|---|
| closed-book | 2 (근거 없음 질문 2개만) | 7.7초 |
| RAG (bge-m3 + FAISS) | 4 | 33.4초 |
| GraphRAG v1 (LangGraph) | 7 | 43.9초 |

- 오답의 대부분은 근거를 가져온 뒤 8B 모델이 세고 고르는 생성 단계에서 나왔습니다.
- v2 에이전트는 세기·고르기를 코드로 옮겼습니다. 골든 20/20은 오류를 본 뒤 만든 회귀 결과이며, 직접 쓴 새 문항 12개에서는 8/12입니다. 한계와 실패 원인은 평가 보고서에 있습니다.
- 서빙 응답 시간(Neo4j, 로컬 M2 8GB): LLM 슬롯 추출 포함 평균 5.62초(콜드 스타트 25초), 규칙·코드 계산만 쓰면 평균 0.01초.
- 자세한 내용: [`docs/05_agent_v2.md`](docs/05_agent_v2.md), [`docs/06_evaluation_report.md`](docs/06_evaluation_report.md)

## 에이전트 구조 (v2, LangGraph)

![에이전트 구조](docs/img/agent_structure.png)

위 그림은 컴파일된 LangGraph에서 직접 뽑은 것입니다(`python scripts/render_agent_figures.py structure`). 같은 구조를 Mermaid로도 적어 둡니다.

```mermaid
flowchart LR
    Q([질문]) --> plan[plan<br/>LLM: 기업·유형·주제·상대·날짜·범위 칸 추출<br/>LLM 없으면 건너뜀]
    plan --> ground[ground<br/>코드: 칸 검증, 의도 규칙]
    ground -->|규칙이 못 읽은 칸 있음| refine[refine<br/>LLM: 빈 칸만 보완]
    ground --> retrieve
    refine --> retrieve[retrieve<br/>그래프 조회 Neo4j 또는 CSV, 정정 관계 따라가기]
    retrieve -->|조건에 맞는 공시 0건| abstain[abstain<br/>근거에 없음]
    retrieve -->|조건에 맞는 공시 있음| compute[compute<br/>건수·합계·날짜 계산]
    abstain --> validate
    compute --> validate[validate<br/>답·인용 접수번호가 조회한 공시에 있는지 검증]
    validate --> A([답변])
```

```bash
python -m semigraph.agent ask "SK하이닉스 신규시설투자의 최종 투자금액은?" --backend csv
python -m semigraph.agent eval --set golden --no-llm
```

## 빠른 시작

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt   # 실행만 할 경우 requirements.txt
pip install -e . --no-deps         # semigraph 명령 등록
cp .env.example .env            # DART_API_KEY 입력 후: set -a; source .env; set +a
```

```bash
semigraph master   --only "SK하이닉스"   # 기업명 → DART 고유번호 (결과를 눈으로 확인)
semigraph list     --only "SK하이닉스"   # 공시 목록, 수집 대상 선정
semigraph fin      --only "SK하이닉스"   # 재무 지표 (연결 우선, 연결 데이터가 없으면 별도로 대체, fs_div에 기록)
semigraph docs     --only "SK하이닉스"   # 공시 원문 다운로드
semigraph sections --only "SK하이닉스"   # 섹션·표 파싱
semigraph events                          # 수시공시 표 -> 규칙 기반 구조화(data/processed/events.jsonl)
semigraph graph                           # 사건 -> 그래프 CSV·load.cypher·review.csv (data/processed/graph/)
semigraph qa                              # 자동 점검 리포트
semigraph sample --only "SK하이닉스,한미반도체,솔브레인"  # 단계 2 설계용 텍스트 발췌(data/processed/samples.md)
semigraph all                             # 전체 기업, 전체 단계
```

이미 받은 raw 파일은 건너뛰므로 중단 후 다시 실행해도 안전합니다. 옵션은 `semigraph --help`를 참고하세요.

## 구조

```
src/semigraph/
  dart/        client.py master.py filings.py financials.py documents.py   # OpenDART 수집
  parsing/     report.py                                                    # 원문 → 섹션·표
  pipeline.py  events.py  graph.py  qa.py  sample.py  cli.py  settings.py  io_utils.py
config/        companies.csv  ontology/semiconductor.yaml
neo4j/         constraints.cypher
docs/          설계 문서
tests/         오프라인 테스트 (가짜 DART 응답)
data/          수집 결과 (git 제외): raw/(원본) processed/(가공)
```

## 개발

```bash
pytest -q          # 오프라인 테스트
ruff check src tests && ruff format src tests
```

## 데이터와 보안

- API 키는 환경변수로만 읽으며 로그·예외 메시지에 남기지 않습니다. `.env`와 `data/`는 커밋하지 않습니다.
- 공시 데이터는 공개 자료이지만 OpenDART 이용 약관을 확인하세요. 증권사 리서치 리포트 원문은 저장소에 포함하지 않습니다.
- 이 프로젝트는 투자 조언을 생성하지 않습니다.

## 라이선스

미정 (공개 전에 선택).

## Neo4j에 올려 보기 (로컬, Docker)

```bash
export NEO4J_PASSWORD='직접_정한_비밀번호'          # 8자 이상. 파일·Git에 쓰지 않는다
docker compose -f neo4j/docker-compose.yml up -d   # http://localhost:7474 (이 컴퓨터에서만 접속)
semigraph graph                                    # data/processed/graph/ 에 CSV와 load.cypher 생성
docker compose -f neo4j/docker-compose.yml exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" < neo4j/constraints.cypher
docker compose -f neo4j/docker-compose.yml exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" < data/processed/graph/load.cypher
```

`data/processed/graph`가 컨테이너의 `/import`로 읽기 전용 연결되어 있어 `LOAD CSV ... 'file:///company.csv'`가 그대로 동작한다.
