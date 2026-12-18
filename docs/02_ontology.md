# SemiGraph 온톨로지 v0.2 해설서

작성일 2026-12-10, 갱신 2026-12-11. 상태: 초안. 기계가 읽는 정의는 `config/ontology/semiconductor.yaml`이고, 이 문서는 사람이 읽고 **직접 설명할 수 있게** 쓴 해설입니다. 둘이 어긋나지 않도록 테스트(`tests/test_ontology_config.py`)가 이름·열거값·필드를 대조합니다.

표기: `implemented`는 코드로 이미 만들어지는 것, `planned`는 설계만 한 것, `stretch`는 시간이 남을 때만 하는 것입니다. 수치는 2026-12-10 기준 수집 결과(QA 리포트)이며, 아직 사람이 DART 화면과 대조한 값은 아닙니다.

---

## 1. 한 장 요약

**온톨로지란** 그래프에 "어떤 종류의 노드(엔터티)가 있고, 어떤 관계로 이어지고, 각각 어떤 속성을 갖는가"를 미리 정해 둔 약속(스키마)입니다. 데이터베이스의 테이블 정의에 해당하지만, 단순한 칸 정의가 아니라 **이 세계를 어떤 개념으로 볼 것인가**를 포함합니다.

**이 프로젝트가 답하려는 질문**은 "기업 A는 어떤 Event·이슈·관계 속에서 등장하는가?"입니다. 그래서 그래프의 중심에 *기업*과 *Event(Event)*을 두고, Event를 문서·상대방·주제와 연결합니다.

```
                          ┌────────────┐
                          │   Topic    │  (HBM, 팹 증설, 자금조달 …  통제된 어휘)
                          └─────▲──────┘
                                │ ABOUT
 ┌───────────┐  ANNOUNCED ┌─────┴──────┐  INVOLVES(role) ┌──────────────────────┐
 │  Company  ├───────────►│   Event    ├────────────────►│ Organization          │
 │ (corp_code)│           │ (rcept_no) │                  │ (Company/External)    │
 └─────┬─────┘            └──┬──────┬──┘                  └──────────▲───────────┘
       │ HAS_FACT            │      │ CORRECTS (정정 → 원공시)         │ MENTIONS(role, 근거)
       ▼                     │      └──► Event                       │
 ┌─────────────┐   REPORTED_IN                              ┌────────┴─────────┐
 │FinancialFact│────────────►┌───────────┐◄──────────────────┤ Document / News  │
 └─────────────┘             │ Document  │                   └──────────────────┘
                             └───────────┘
 SUPPLIES_TO: 공급계약 Event에서 규칙으로 유도 (공시한 기업 → 계약상대)
```

핵심 사실 세 가지를 먼저 기억하세요.

1. **정형 표에서 규칙으로 뽑은 값이 뼈대**이고, 그 위에 LLM이 문장에서 뽑은 관계(MENTIONS)를 근거와 함께 얹습니다.
2. **모든 값은 출처로 되돌아갈 수 있어야** 합니다 (접수번호 + 표 안의 칸 경로, 또는 원문 구절).
3. **수치는 서로 맞는지 자동으로 검산**합니다 (자산 = 부채 + 자본, 투자금액 ÷ 자기자본 = 공시 비율).

---

## 2. 왜 v0.1에서 바꿨나 (데이터가 보여준 것)

처음에는 "누가 누구에게 공급하나"를 중심으로 설계했습니다. 실제 공시를 열어 보니 다음이 확인됐습니다.

| 관찰 | 의미 |
|---|---|
| SK하이닉스 사업보고서의 매출처·공급사 서술은 "세계 유수의 전자 업체", "9개사"처럼 익명 | 사업보고서 문장만으로는 기업 간 공급 관계를 촘촘하게 만들기 어렵다 |
| 수시공시(신규시설투자, 단일판매·공급계약)는 서식이 고정된 표이고 금액·기간·상대방이 칸으로 들어 있다 | 규칙만으로 정확하게 구조화할 수 있다. 공급계약 공시 7건(정정 제외) 모두 계약상대 칸이 비어 있지 않음(아래 한계 참고) |
| 수시공시 51건 중 20건(약 39%)이 정정공시 | 정정을 모델링하지 않으면 같은 Event가 중복되거나 틀린 값이 남는다 |

그래서 **Event(Event)을 핵심 노드로 올리고**, 제품 분류(Product, PRODUCES, SUBCLASS_OF, USED_IN)는 범위에서 뺐습니다. 대신 Event·뉴스를 묶는 **통제된 주제 어휘(Topic)**와, 문서가 어떤 기업을 어떤 역할로 언급하는지(MENTIONS)를 넣었습니다.

---

## 3. 엔터티(노드)

### 3.1 한눈에 보기

| 클래스 | 한 줄 정의 | 식별자(왜 이것인가) | 실제 예 | 출처 → 방법 | 상태 |
|---|---|---|---|---|---|
| Company | 수집 대상 상장사 | `corp_code` (DART 고유번호. 이름은 표기가 달라 키로 못 쓴다) | SK하이닉스 `00164779` | 고유번호 파일 → api | implemented |
| ExternalOrganization | 대상 밖 기업·기관 | `org_id` (정규화한 이름 또는 익명 식별자) | 삼성전기, UTAC Thai Limited | Event의 상대방 칸 → rule | implemented |
| Document | 공시 문서 한 건 | `rcept_no` (접수번호, DART가 부여하는 고유 번호) | 20261006800023 | 공시 목록 → api | implemented |
| Event | 수시공시로 확인되는 Event | `event_id` = 접수번호 | 한미반도체 공급계약 2026-10-06 | 수시공시 표 → rule | implemented |
| FinancialFact | 재무 지표 값 | `fact_id` = 기업\|연도\|지표\|기준 | SK하이닉스 2025 매출 | 재무제표 API → api | implemented |
| Topic | 통제 어휘 주제 | `topic_id` | `hbm`, `fab_expansion` | `topics.csv` → 수작업 정의 | implemented |
| Evidence | LLM 추출의 근거 구절 | `evidence_id` | 사업보고서 문장 중 한 구절 | 섹션 텍스트 → llm + 검증 | planned |
| NewsItem | 뉴스 메타데이터 | `news_id` (링크 해시) | 제목·날짜·링크 | 뉴스 검색 API → api | planned (선택) |

### 3.2 중요한 설계 선택

**Event를 왜 "관계"가 아니라 "노드"로 두었나.** "한미반도체가 삼성전기에 납품했다"를 관계 하나로 그릴 수도 있습니다. 그러나 이 공시에는 금액, 매출 대비 비율, 기간, 계약일, 지역, 정정 여부가 있고, 이것이 문서·주제·정정공시와 *다시* 연결되어야 합니다. 관계에 속성이 많아지거나 그 관계를 다른 것과 다시 이어야 하면 노드로 승격하는 것이 원칙입니다(그래프에서 이것을 reification, 즉 관계의 노드화라고 합니다).

**Company와 ExternalOrganization을 왜 나눴나.** 수집 대상은 `corp_code`로 확실하게 식별되지만, 계약상대는 "삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)"처럼 문자열일 뿐입니다. 둘을 같은 노드로 섞으면 이름이 비슷한 다른 회사가 합쳐지는 오류가 생깁니다. 상대가 수집 대상 기업의 별칭과 정확히 일치할 때만 Company로 연결합니다.

**Topic을 왜 자유 태그가 아니라 통제 어휘로 두었나.** "HBM", "에이치비엠", "고대역폭메모리"를 자유롭게 허용하면 같은 주제가 여러 노드로 갈라집니다. 14개의 주제를 `topics.csv`에 정의하고, 각 주제에 키워드 목록을 둬서 규칙으로 태깅합니다. 새 산업(예: 자동차)으로 확장할 때는 이 파일만 교체하면 되도록 `domain` 층으로 분리했습니다. 키워드는 초안이며 실제 문구로 보정해야 합니다.

**Event 필드 이름이 코드와 같은 이유.** `events.py`가 뽑는 필드(`amount_krw`, `ratio_pct`, `counterparty` 등)는 온톨로지의 Event 속성과 이름이 같습니다. 어긋나면 `test_event_properties_cover_extractor_fields`가 실패해서, 스키마와 코드가 따로 놀지 않게 합니다.

**날짜를 나눈 이유.** SK하이닉스의 한 타법인주식취득 정정공시는 접수일이 2026-11-20인데, 원공시는 2017-09-27에 제출되었고 2018-05-31에 한 번 정정된 뒤 다시 정정된 것입니다(DART 화면 확인). 그래서 `announced_on`(접수일), `original_filed_on`(원공시 제출일), `corrected_on`(정정일)을 구분합니다. Event가 *언제* 일어났는지 묻는 질문에 접수일만 쓰면 틀릴 수 있기 때문입니다.

---

## 4. 관계(엣지)

| 관계 | 방향 | 의미 | 생성 방법 | 상태 |
|---|---|---|---|---|
| ANNOUNCED | Company → Event | 기업이 Event를 공시했다 | rule (공시 목록의 기업 코드) | implemented |
| INVOLVES `{role, raw_name}` | Event → Organization | Event의 상대방. 공급계약 `counterparty`, 지분취득 `investee`, 합병 `merger_partner` | rule (표의 칸) | implemented |
| SUPPLIES_TO | Organization → Organization | 공시한 기업(공급자) → 계약상대(고객) | derived (공급계약 Event에서 유도) | implemented |
| CORRECTS `{basis}` | Event → Event | 정정공시가 원공시를 정정. basis는 explicit(제출일로 매칭)·inferred(추정). 연결 실패는 관계 대신 `Event.correction_status`(unresolved/ambiguous)로 남김 | rule (기업·유형·원공시 제출일로 매칭) | implemented |
| SUBSIDIARY_OF `{basis, first_event, n_events}` | Organization → Company | 종속회사 → 모회사. "(종속회사의주요경영사항)" 공시 표 첫 행에서 읽는다(지분율은 공시에 없어 비움. 주석의 종속기업 표는 미구현) | rule | implemented |
| MENTIONS `{role, evidence_ids}` | Document/News → Organization | 문서가 기업을 고객·공급·경쟁 등의 역할로 언급 | llm + 근거 검증 | planned |
| COMPETES_WITH | Organization ↔ Organization | 경쟁 | llm + 근거 검증 | stretch |
| ABOUT `{basis, matched}` | Event/News → Topic | Event·뉴스의 주제. `primary`=Event 유형의 기본 주제, `keyword`=키워드로 붙은 보조 주제 | rule | implemented (Event) |
| HAS_FACT | Company → FinancialFact | 기업의 재무 지표 | api | implemented |
| REPORTED_IN | FinancialFact/Event → Document | 어느 문서에서 나왔나 | api | implemented |
| FROM_DOCUMENT | Evidence → Document | 근거 구절이 어느 문서인가 | llm | planned |

**SUPPLIES_TO를 "유도(derived)" 관계로 둔 이유.** v0.1에서는 사업보고서 문장에서 LLM으로 공급 관계를 뽑으려 했지만, 익명 표기가 많아 정확도가 불안했습니다. 공급계약 공시는 계약상대가 표의 칸이라 *틀릴 가능성이 낮습니다.* 그래서 "공시한 기업 → 계약상대" 관계를 규칙으로 유도하고(`via_event`로 근거 Event를 남김), 문장 추출은 별도 관계(MENTIONS)로 분리해 신뢰도를 구분합니다.

**MENTIONS의 역할(role)과 근거를 관계에 두는 이유.** "A사가 B사의 보고서에 어떤 맥락으로 나오는가"가 이 프로젝트의 핵심 질문이기 때문입니다. Neo4j 관계 속성은 중첩 구조를 담지 못해, 근거 구절은 Evidence 노드로 두고 관계에는 `evidence_ids` 목록만 둡니다.

---

## 5. 실제 공시 한 건이 그래프가 되는 과정

사례: 한미반도체 `단일판매ㆍ공급계약체결(자율공시)`, 접수번호 `20261006800023`.

1. **수집(docs)**: 접수번호로 원문 ZIP을 받아 `data/raw`에 *그대로* 저장합니다.
2. **파싱(sections)**: 원문은 `euc-kr`라고 선언한 UTF-8 HTML이라, 직접 디코딩한 뒤 표를 행·셀로 추출합니다.
3. **구조화(events)**: 표에서 번호 행(`3. 계약상대`)이 그룹을 열고 이어지는 행이 그 그룹에 속한다는 서식 규칙으로 평탄화합니다. 결과는 이런 값입니다.

| 필드 | 값 |
|---|---|
| event_type | supply_contract (보고서명의 "단일판매" 키워드) |
| detail | AI 반도체 기판 제조용 대면적 micro SAW & VISION PLACEMENT(MSVP) 장비 수주 |
| amount_krw | 24,480,000,000 |
| base_krw (최근 매출액) | 576,684,619,527 |
| ratio_pct | 4.24 |
| counterparty | 삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.) |
| 기간 | 2026-10-02 ~ 2027-12-17, 지역: 한국 |

4. **검산**: 24,480,000,000 ÷ 576,684,619,527 × 100 = 4.2449… 이고 공시의 4.24와 소수 둘째 자리 표기의 한 단위(0.01) 안에서 일치하므로 통과합니다.
5. **그래프 변환(graph)**: `(Company 한미반도체)-[:ANNOUNCED]->(Event)`, `(Event)-[:INVOLVES {role:'counterparty'}]->(ExternalOrganization 삼성전기)`, `(한미반도체)-[:SUPPLIES_TO {via_event, amount_krw}]->(삼성전기)`, 세부내용의 "AI 반도체"가 `ai_demand` 키워드와 맞아 보조 주제 `(Event)-[:ABOUT {basis:'keyword'}]->(Topic ai_demand)`. 공급계약은 Event 유형이 정하는 기본 주제가 없어 키워드로만 붙습니다.

---

## 6. 데이터 엔지니어링: 파이프라인과 그 이유

```
master → list → fin → docs → sections → events → graph → qa   (→ sample: 사람이 검토할 발췌)
 기업식별   색인   재무   원문   파싱      구조화    그래프화  점검
```

| 단계 | 입력 → 산출 | 왜 이렇게 했나 |
|---|---|---|
| master | 기업명 → `corp_code` | 이름은 "에스케이하이닉스"처럼 표기가 달라 키로 못 쓴다. 별칭 사전으로 해소하고, 종목코드가 있는 상장사만 남긴다 |
| list | 기업코드 → 공시 목록, 수집 대상 | 어떤 문서를 받을지 정하는 색인. 같은 보고서의 정정본이 있으면 최신본을 쓴다. 정기보고서는 사업보고서 2건 + 최신 분기, 수시공시는 기업당 최신 10건 |
| fin | 기업·연도 → 6개 지표 | 매출·영업이익·순이익·자산·부채·자본이면 규모와 수익성을 비교할 수 있고 `자산 = 부채 + 자본`으로 자동 검증된다. 연결(CFS)이 없으면 별도(OFS)로 대체하고 `fs_div`에 기록한다 |
| docs | 접수번호 → 원문 ZIP | **원본은 수정하지 않고 보관**한다(raw). 파싱 규칙을 바꿔도 다시 내려받지 않고 재현할 수 있다. 이미 있으면 건너뛰어(멱등성) 중단 후 재실행해도 안전하다 |
| sections | ZIP → 섹션·표 | 사업보고서 '사업의 내용'을 7개 절로 나눈다. 목차에도 같은 제목이 있어 가장 긴 구간을 본문으로 고른다 |
| events | 수시공시 표 → `events.jsonl` | **규칙 기반**. 서식이 고정된 데이터는 규칙이 더 정확하고 값끼리 검산할 수 있다. LLM은 서식이 없는 서술 문장에만 쓴다 |
| graph | `events.jsonl` 등 → `graph/*.csv`, `load.cypher`, `review.csv` | Event에서 관계를 **규칙으로 유도**한다(ANNOUNCED, INVOLVES, CORRECTS, SUPPLIES_TO, ABOUT). 같은 입력이면 같은 그래프가 나오고, Neo4j 적재는 CSV를 읽는 `MERGE`라 다시 올려도 중복이 생기지 않는다. 사람이 확인할 항목(익명 상대, 외부 이름, 정정 미연결, 비율 불일치, 유형별 표본)은 `review.csv`로 뽑는다 |
| qa | 전체 → `qa_report.md` | 사람이 눈으로 보기 전에 기계가 잡을 수 있는 문제를 먼저 거른다 |

**raw와 processed를 나누는 이유.** 원본(raw)은 한 번 받으면 바꾸지 않고, 가공 결과(processed)는 언제든 다시 만들 수 있습니다. 문제가 생겼을 때 "원본이 틀렸나, 내 코드가 틀렸나"를 분리해서 볼 수 있습니다.

**이번에 실제로 겪은 문제 두 가지 (면접에서 말할 수 있는 사례).**

- *인코딩*: 거래소 공시 문서는 `meta`에 `euc-kr`라고 쓰지만 실제는 UTF-8이었습니다. 파서에 바이트를 맡기면 선언을 믿고 잘못 해석해 `<title>`에서 파싱이 멈췄고, 표 0개·본문 빈칸이 됐습니다. QA의 "확인" 표시로 발견했고, 직접 디코딩하도록 고친 뒤 51건 모두 표가 잡혔습니다. 회귀 테스트도 추가했습니다.
- *연결 재무가 없는 기업*: 리노공업은 연결 재무제표가 없어 처음엔 6개 지표가 모두 비었습니다. 별도 재무로 대체하고 QA에 "별도 기준"으로 표시합니다.

### 데이터 계보(lineage): 그래프의 각 요소는 어디서 왔나

| 그래프 요소 | 원천 | 방법 | 검증 |
|---|---|---|---|
| Company | `corpCode.xml` + `companies.csv` | api + 별칭 매칭 | 사람이 종목코드 확인 |
| FinancialFact | `fnlttSinglAcntAll.json` | api | 자산=부채+자본, 매출>0 |
| Event 필드 | 수시공시 표 | rule | 비율 = 금액/기준금액, 필수 필드 충족 |
| INVOLVES(상대방) | 공급계약 `계약상대`, 지분취득 `발행회사`, 합병 `합병상대회사` | rule | "A사"·"글로벌 대형기업" 같은 익명 표기는 감지해 접수번호별 익명 노드로 둔다(합치지 않음). 이름은 괄호 앞부분만 정규화해 수집 대상·상장사 마스터와 대조하고, 못 찾으면 외부 조직 |
| SUPPLIES_TO | 공급계약 Event | derived | 공시 기업 → 계약상대. 같은 두 기업 사이에 계약이 여러 건이어도 합쳐지지 않도록 적재 시 `via_event`를 관계의 MERGE 키로 쓴다. 정정 후 본문이 있는 정정공시가 원공시를 대체하면 원공시에서는 만들지 않는다(이중 집계 방지) |
| CORRECTS | 정정공시의 `정정관련 공시서류제출일` | rule | 같은 기업·유형·제출일의 이벤트가 정확히 1건이면 `explicit`로 연결. 제출일을 읽지 못한 정정(주요사항보고서 정정 등)과, 공시에 적힌 원공시 제출일이 정정 접수일과 같거나 늦은 정정(원공시는 정정보다 먼저 제출되므로 공시 자체의 기재 오류로 본다. 한미반도체 `20260615800107` 사례)은 같은 기업·유형의 이전 비정정 공시가 1건뿐일 때만 `inferred`로 연결하고 사람이 확인. 0건이면 `unresolved`(수집 범위 밖), 2건 이상이면 `ambiguous`로 남김 |
| ABOUT | Event 유형(기본 주제) + 핵심 필드의 `topics.csv` 키워드(보조 주제) | rule | `basis`로 구분(primary/keyword). 영문 키워드는 단어 경계로만 매칭. 골든셋으로 정밀도·재현율 측정(예정) |
| MENTIONS | 사업보고서 문장 | llm | 근거 구절이 원문에 그대로 있어야 적재 |

---

## 7. 엔터티 해소(entity resolution)

같은 대상을 같은 노드로 묶는 작업입니다.

- 수집 대상은 `corp_code`로 식별합니다.
- 상대방은 한글과 영문이 함께 적히는 경우가 많습니다("삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)"). 정규화해 `org_id`를 만들고, 수집 대상 기업의 별칭과 일치할 때만 Company로 연결합니다.
- "A사" 같은 익명 표기는 문서마다 다른 회사를 가리킬 수 있어, **같은 표기라도 자동으로 합치지 않습니다**(`anonymized=true`).

---

## 8. 품질 규칙

| 규칙 | 이유 |
|---|---|
| 규칙 기반 값은 접수번호 + `kv` 경로로 추적 | 값이 어느 문서의 어느 칸에서 왔는지 보여야 한다 |
| LLM 추출은 Evidence 없이 적재하지 않는다 | 근거 없는 관계가 그래프에 섞이는 것을 막는다 |
| `Evidence.text_span`은 섹션 텍스트에 그대로 있어야 한다 | LLM이 지어낸 문장을 걸러낸다 |
| 비율이 금액/기준금액과 안 맞으면 적재하지 않고 QA에 올린다 | 표 파싱 오류와 공시 오기를 잡는다 |
| 표가 100개를 넘는 문서(증권신고서 등)는 구조화하지 않는다 | Event 정보가 아니라 문서 전체라서 의미가 없다 |

---

## 9. 질의 예 (Cypher, Neo4j 5)

> 아직 Neo4j에서 실행해 보지 않았으므로 아래 쿼리는 **실행해 본 적이 없는 설계 예시**입니다. 적재 후 실제 결과로 검증합니다.

```cypher
// CQ3: 한미반도체의 공급계약 상대방과 금액·기간
MATCH (c:Company {corp_code: '00161383'})-[:ANNOUNCED]->(e:Event {event_type: 'supply_contract'})
      -[:INVOLVES {role: 'counterparty'}]->(o:Organization)
RETURN e.announced_on, o.name, e.amount_krw, e.ratio_pct, e.start, e.end
ORDER BY e.announced_on DESC;

// CQ5: 같은 고객에게 납품하는 수집 대상 기업 쌍 (공통 이웃을 찾는 2-hop)
MATCH (a:Company)-[:SUPPLIES_TO]->(x:Organization)<-[:SUPPLIES_TO]-(b:Company)
WHERE a.corp_code < b.corp_code
RETURN a.name, x.name, b.name;

// CQ6: HBM 주제와 연결된 기업과 Event
MATCH (t:Topic {topic_id: 'hbm'})<-[:ABOUT]-(e:Event)<-[:ANNOUNCED]-(c:Company)
RETURN c.name, e.event_type, e.announced_on, e.amount_krw;

// CQ7 + CQ9: 문서가 기업을 어떤 역할로 언급했는지와 근거 구절
MATCH (d:Document)-[m:MENTIONS]->(o:Organization {name: $name})
MATCH (ev:Evidence) WHERE ev.evidence_id IN m.evidence_ids
RETURN d.report_nm, m.role, ev.text_span;
```

---

## 10. 현재 한계와 미결정 (솔직한 상태)

- **단위 불확실 값은 저장을 보류한다.** DB하이텍 합병 공시는 키에 `(백만원)`이 붙어 있는데 값이 원 단위처럼 보여(합병상대 자산총계 27,276,740,460) 공시 라벨과 값의 단위가 어긋난 것으로 의심된다. 이 필드는 숫자로 저장하지 않고 `kv` 원문에만 남긴다. 반면 자산양수 `양수가액`은 DART 화면 대조로 백만원임을 확인해(20260626000363·20260626000359) `price_krw = price_raw × 1,000,000`로 변환한다.
- 분할로 새로 생기는 법인(예: 하나마이크론 분할설립회사)은 기존 기업과 같다고 볼 수 없어 INVOLVES로 연결하지 않는다.
- **익명 계약상대 판정은 표기 패턴 기반이다.** `A사`, `고객B`, `글로벌 대형기업`처럼 특징만 적은 표기와 비공개 문구를 익명으로 본다. 실제 공시에서 삼성전자 공급계약 1건(`글로벌 대형기업`)이 익명으로 잡혔고 한미반도체 6건은 실명이다. 패턴에 없는 새로운 익명 표기는 놓칠 수 있어 `review.csv`에서 사람이 확인한다.
- **비율 검산은 공시의 표기 자릿수에 맞춘다.** 공시는 소수 첫째·둘째 자리로 적고, 작성 주체에 따라 반올림(1.3654→1.37)도 버림(5.2654→5.26)도 쓴다. 그래서 마지막 자리 단위 한 개까지를 같은 값으로 본다. 처음에는 반올림만 가정해 정상 공시 2건을 불일치로 판정했고, 실제 값으로 원인을 확인해 고쳤다.
- **정정공시의 "정정 후" 값을 읽은 건은 20건 중 17건입니다.** 나머지는 대형 증권신고서 정정 2건과 표가 없는 1건입니다. 정정 전·후 비교표(`정정항목`)는 건너뛰고 정정 후 본문 표를 읽습니다. 원공시가 수집 범위 밖인 정정공시(예: SK하이닉스 2017년 원공시)는 `unresolved`로 남습니다.
- **유형별 필드는 실제 공시에서 확인된 키만 매핑**했습니다(시설투자, 공급계약, 타법인주식, 증자, 합병·분할, 자산양수). 병합 셀 때문에 값이 키 안으로 들어가는 칸(예: 발행회사 자본금)은 신뢰할 수 없어 매핑하지 않았습니다.
- **Topic 키워드는 직접 검토·수정 중**이고, 태깅 품질을 측정할 정답 세트가 아직 없습니다. 짧은 키워드의 오탐(`건설`, `분할` 등)은 키워드를 구체화하고 영문은 단어 경계로 매칭해 줄였습니다.
- **Neo4j 적재 스크립트(`load.cypher`)는 만들었지만 실제 서버에서 실행해 보지 않았고**, LLM 추출(MENTIONS)과 뉴스 층은 미착수입니다. 뉴스는 약관과 제공 항목을 확인한 뒤 소규모로만 진행합니다.

---

## 11. 설명 연습 (예상 질문)

1. **온톨로지와 지식그래프의 차이는?** 온톨로지는 개념·관계의 설계도(스키마와 규칙), 지식그래프는 그 설계도에 따라 채운 실제 데이터입니다.
2. **왜 수시공시를 규칙으로 파싱하고 LLM을 안 썼나?** 서식이 고정되어 있어 규칙이 더 정확하고 재현 가능하며, 값끼리 검산할 수 있습니다. LLM은 서식이 없는 서술 문장에만 쓰고, 그때도 근거 구절이 원문에 그대로 있어야 적재합니다.
3. **Event를 왜 노드로 했나?** 속성이 많고(금액·기간·비율·정정 여부) 문서·상대방·주제·정정공시와 다시 연결되어야 해서, 관계가 아니라 노드로 승격했습니다.
4. **데이터 품질은 어떻게 보장했나?** 원본 보관, 자산=부채+자본과 비율 검산 같은 자동 점검, 모든 값의 출처 추적을 적용했고, 실제로 인코딩 버그와 연결 재무 누락을 QA로 찾아 고쳤습니다.
5. **한계는?** 표본이 작고(공급계약 7건), Neo4j 적재를 실제 서버에서 아직 검증하지 못했으며, LLM 추출·뉴스 층이 없고, 키워드 태깅의 정확도는 측정 전입니다.
6. **다른 산업에 재사용하려면?** Company, Event, Document, Evidence 같은 core는 그대로 두고 `topics.csv`와 `companies.csv`만 교체합니다.

---

## 변경 이력

- v0.2 (2026-12-10): 맥락 중심으로 전환. Event 승격, Topic·NewsItem 추가, MENTIONS·CORRECTS·SUBSIDIARY_OF·ABOUT 추가, SUPPLIES_TO를 유도 관계로 변경, Product 계열 제거.
- v0.1 (2026-12-10): 공급망 중심 초안.
- v0.2.2 (2026-12-14): 원공시 제출일 신뢰성 검사(정정 접수일 이상이면 추정 경로), SUPPLIES_TO 적재 키에 via_event 추가(같은 쌍의 복수 계약이 합쳐지던 문제). Neo4j 적재 후 노드 수 일치 확인.
- v0.2.3 (2026-12-14): 수시공시 기업당 상한 10건 → 200건(오래된 공시 누락 수정). `(종속회사의주요경영사항)` 공시는 `Event.scope=subsidiary`와 종속회사 이름을 읽고, INVOLVES(role=subsidiary)와 SUBSIDIARY_OF를 만든다. 정정과 원공시를 맞출 때 본사 공시와 종속회사 공시를 구분한다.
- v0.2.1 (2026-12-11): graph 단계 추가(CORRECTS·SUPPLIES_TO·ABOUT·INVOLVES 구현), strategic_investment 토픽 추가(총 14개), 필드 매핑 확대, 비율 검산 허용오차와 익명 상대 판정 개선, 자산양수 단위(백만원) 확정.
