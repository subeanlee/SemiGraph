# 평가 실행 방법

골든셋 20문항(`golden_set_v1.csv`, 동결)을 세 시스템으로 풀고 같은 기준으로 채점한다.
LLM은 로컬 Ollama의 `beomi/Llama-3-Open-Ko-8B`(base 모델, GGUF Q4_K_M 약 4.9GB)다.

| 시스템 | 설명 |
|---|---|
| closed | LLM 단독(근거 없음). 환각의 하한선 |
| rag | 수시공시 본문을 500자 청크로 나눠 bge-m3로 임베딩, FAISS 상위 4개를 근거로 답 |
| graph | LangGraph 에이전트: 질문 → 조회 조건(JSON) → 그래프 조회 → 답 → 인용 검증 |

## 파일

| 파일 | 역할 |
|---|---|
| `golden_set_v1.csv` | 동결된 골든셋(고치지 않는다) |
| `scoring_spec_v1.json` | 골든셋 정답을 채점용 구조로 옮긴 것(CSV와 같은 값. 테스트가 서로 일치하는지 검사한다) |
| `dev_set.json` | 프롬프트·도구를 다듬는 연습 질문 6개. 정답은 그래프에서 뽑은 값이라 보고서에 쓰지 않는다 |
| `Modelfile` | Ollama 모델 정의 |
| `frozen/<태그>/` | 동결한 평가 코드·채점 파일 복사본과 해시 목록(골든셋 실행 직전에 만든다) |
| `index/`, `runs/`, `models/` | 인덱스·실행 기록·모델 파일(Git에 올리지 않음) |

## 1. 준비 (한 번만)

1. 패키지 설치(프로젝트 폴더, 가상환경 활성화 상태): `pip install -e ".[eval]"`
2. Ollama 설치(https://ollama.com).
3. 모델 파일 받기. `eval/models/` 폴더를 만들고 아래 파일을 넣는다.
   - 저장소: `QuantFactory/Llama-3-Open-Ko-8B-GGUF`, 파일: `Llama-3-Open-Ko-8B.Q4_K_M.gguf`
   - `pip install huggingface_hub` 후 `huggingface-cli download QuantFactory/Llama-3-Open-Ko-8B-GGUF Llama-3-Open-Ko-8B.Q4_K_M.gguf --local-dir eval/models`
4. `eval/` 폴더에서 모델 만들기: `cd eval` → `ollama create llama3-open-ko-8b -f Modelfile` → `cd ..`
5. 확인: `ollama run llama3-open-ko-8b "대한민국의 수도는"` 로 문장이 이어지면 된다.

메모리가 부족해 느리거나 멈추면: 다른 앱을 닫고, `SEMIGRAPH_NUM_CTX=3072`로 줄이거나, 더 작은 양자화(Q3_K_M, 약 4.0GB)로 바꾼다.
Hugging Face에서 받을 때 로그인이 필요하면 토큰은 환경변수 `HF_TOKEN`으로만 쓴다.

## 2. 임베딩 인덱스 만들기 (rag용)

로컬(`--device mps`) 또는 Colab(GPU)에서 한다. 필요한 파일은 `data/processed/sections.jsonl`, `eval/golden_set_v1.csv`, `eval/scoring_spec_v1.json`, `eval/dev_set.json`.

    python -m semigraph.evaluation build-index --device mps          # 그래프와 같은 문서(수시공시, 증권신고서 제외)
    python -m semigraph.evaluation --index-dir eval/index_all build-index --device mps --corpus all   # 보조 실험: 증권신고서 포함

`eval/index/`가 생긴다(faiss.index, chunks.jsonl, queries.npy, queries.json). Colab에서 했다면 이 폴더를 내려받아 같은 위치에 둔다.
질문 벡터를 이때 함께 저장하므로, 실행 단계에서는 임베딩 모델을 올리지 않는다(8GB에서 LLM과 같이 올리지 않기 위해).

## 3. 연습 질문으로 먼저 돌려 보기 (골든셋은 아직 쓰지 않는다)

    python -m semigraph.evaluation run --system graph --set dev
    python -m semigraph.evaluation run --system rag --set dev
    python -m semigraph.evaluation run --system closed --set dev

각 실행은 `eval/runs/`에 질문별 조건·근거·모델 원문 출력을 남긴다. 조건(plan)이 엉뚱하거나 답 형식이 깨지면 `prompts.py`를 고친다.
**프롬프트를 고치는 것은 연습 질문으로만 한다.** 골든셋을 보면서 고치면 평가가 무효가 된다.

## 4. 동결 후 골든셋 평가 (한 번만)

### 4-1. 동결

연습 질문으로 프롬프트를 확정했으면 골든셋을 돌리기 전에 현재 버전을 동결한다.

    python -m semigraph.evaluation freeze v1

`eval/frozen/v1/`에 평가 코드·채점 파일의 읽기 전용 복사본과 `MANIFEST.txt`(해시 목록)가 생긴다.
RAG 인덱스와 그래프 CSV는 해시만 기록한다. 이 파일이 달라지면 같은 코드여도 결과가 달라지기 때문이다.
같은 태그로 다시 동결할 수 없다(실수 방지). 고쳐야 하면 `v2`로 새로 동결하고, 이전 결과와 섞어 비교하지 않는다.

확인: `python -m semigraph.evaluation check-freeze v1` 이 "동결 버전 'v1'과 같습니다"를 출력해야 한다.
달라졌다면 어떤 파일이 바뀌었는지 목록이 나온다.

### 4-2. 실행

골든셋은 `--frozen v1` 없이 실행되지 않는다. 코드·데이터가 동결본과 다르면 실행 전에 멈춘다.
세 시스템을 **같은 터미널 세션에서, 중간에 아무것도 고치지 않고** 이어서 돌린다.

    caffeinate -i python -m semigraph.evaluation run --system closed --set golden --frozen v1
    caffeinate -i python -m semigraph.evaluation run --system rag --set golden --frozen v1
    caffeinate -i python -m semigraph.evaluation run --system graph --set golden --frozen v1

실행 기록마다 코드 지문과 모델 이름이 저장된다. 보고서 끝의 "실행 조건"에서 세 실행의 지문이 같은지 확인한다.

세 실행 결과로 보고서를 만든다(파일 이름은 실제 생성된 이름으로 바꾼다).

    python -m semigraph.evaluation report eval/runs/closed_golden_....jsonl eval/runs/rag_golden_....jsonl eval/runs/graph_golden_....jsonl

`eval/report.md`에 요약표, 유형별 정답 수, 문항별 O/X가 나온다.

## 5. Neo4j로 조회하기

기본은 `--backend csv`(그래프 CSV를 메모리에서 조회)다. Neo4j를 쓰려면 같은 터미널에서 `NEO4J_PASSWORD`를 설정하고:

    python -m semigraph.evaluation check-backends          # CSV와 Neo4j 조회 결과가 같은지 비교
    python -m semigraph.evaluation run --system graph --set golden --backend neo4j

`check-backends`가 모두 일치해야 Neo4j에 올라간 그래프가 CSV와 같다는 뜻이다.

## 채점 방식

문항의 모든 확인 항목(숫자·날짜·접수번호 등)이 맞아야 정답이다. 모델의 답 문장에서 숫자(쉼표·'억'·'만' 표기 포함), 날짜, 14자리 접수번호를 추출해 비교한다.
별도로 (1) 답이 `must_cite` 접수번호를 인용했는가, (2) 검색·조회 결과 안에 그 접수번호가 있었는가를 센다.
(2)가 O인데 정답이 X이면 검색은 맞고 LLM이 틀린 것이다. 답 없음 문항(G19, G20)에서 "근거에 없음"이라 하지 않으면 환각이다.
