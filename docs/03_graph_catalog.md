# SemiGraph 그래프 카탈로그 (적재 검증본)

> 2026-12-14 Neo4j 적재본(수집 범위 2024-12-11~2026-12-10, 공시 5,351건) 기준. 숫자는 모두 이 날 Neo4j에서 질의한 결과이고, 구조는 `config/ontology/semiconductor.yaml`과
> `src/semigraph/graph.py`에서 가져왔다. 설계서(`02_ontology.md`)가 "무엇을 왜 이렇게 설계했나"라면, 이 문서는
> **"실제로 무엇이 얼마나 올라갔고 맞는지 어떻게 확인했나"**를 한 장에 모은 것이다.

## 0. 한눈에 보기

| 항목 | 값 |
|---|---|
| 노드 종류 | 6종 (Company, ExternalOrganization, Document, Event, FinancialFact, Topic). Company·ExternalOrganization은 공통 상위 라벨 `Organization`도 가진다 |
| 관계 종류 | 8종 (ANNOUNCED, INVOLVES, SUPPLIES_TO, SUBSIDIARY_OF, CORRECTS, ABOUT, HAS_FACT, REPORTED_IN) |
| 노드 합계 | 352 (FinancialFact 144 · Document 102 · Event 67 · ExternalOrganization 16 · Topic 14 · Company 9) |
| 관계 합계 | 581 (REPORTED_IN 211 · HAS_FACT 144 · ABOUT 82 · ANNOUNCED 67 · INVOLVES 41 · CORRECTS 21 · SUPPLIES_TO 9 · SUBSIDIARY_OF 6) |
| 검증 | 생성 CSV의 개수와 Neo4j 개수 일치, Event·주제 개수 교차 검산, 정정 사슬·비율 불일치를 DART 화면과 직접 대조 (5절) |

### 구조를 한 줄씩 읽기

```
Company ──ANNOUNCED──▶ Event ──INVOLVES──▶ Company 또는 ExternalOrganization
Event ──ABOUT──▶ Topic                      Event ──CORRECTS──▶ Event (정정공시 → 원공시)
Event ──REPORTED_IN──▶ Document ◀──REPORTED_IN── FinancialFact ◀──HAS_FACT── Company
Company ──SUPPLIES_TO──▶ Company 또는 ExternalOrganization  (공급계약 Event에서 유도)
Company/ExternalOrganization ──SUBSIDIARY_OF──▶ Company  (종속회사 공시에서 유도)
```

핵심 질문 "기업 A는 어떤 Event·이슈·관계 속에서 등장하는가?"는 **Company → Event → (상대 기업 / 주제 / 출처 문서)** 경로로 답한다.

---

## 1. 노드 6종

| 노드 | 식별자 | 의미 | 개수 | 만든 방법 | 주요 속성 |
|---|---|---|---|---|---|
| Company | `corp_code` | DART 고유번호로 식별되는 상장사. 그래프의 앵커 | 9 | OpenDART 기업코드 + 수집 대상 목록. 수집 대상 8개사 + 공시 상대방으로 자동 연결된 상장사 1(삼성전기) | name, stock_code, value_chain_role, tracked |
| ExternalOrganization | `org_id` | 수집 대상이 아닌 기업·기관(비상장, 해외, 익명, 종속회사) | 16 | 공시 표의 상대방 이름을 정규화. 익명 표기("글로벌 대형기업" 등)는 공시마다 `anon:<접수번호>`로 따로 둔다(합치지 않음) | name, name_raw, anonymized |
| Document | `rcept_no` | DART 공시 문서 한 건 | 102 | 공시 목록 API | report_nm, rcept_dt, doc_type, source_url |
| Event | `event_id`(=접수번호) | 수시공시로 확인되는 Event 한 건. 그래프의 뼈대 | 67 | 수시공시 표를 규칙으로 구조화 | 아래 "Event 속성" |
| FinancialFact | `fact_id` | 재무제표 지표 값(기업·연도·지표·연결/별도) | 144 | OpenDART 재무제표 API (연결 우선, 없으면 별도) | year, metric, value, unit, fs_div |
| Topic | `topic_id` | 통제 어휘로 정의한 주제·이슈 | 14 | `config/ontology/topics.csv` | label, kind, keywords |

**Event 속성** (`event.csv`의 열. Event 유형마다 일부만 채워진다)

| 묶음 | 속성 |
|---|---|
| 공통 | event_id, event_type, announced_on, is_correction, report_nm, scope(self/subsidiary), subsidiary |
| 정정·검증 | correction_status(resolved/inferred/ambiguous/unresolved), superseded_by, ratio_check(ok/mismatch/confirmed_inconsistent), corrected_on, original_filed_on, correction_reason |
| 시설투자·공급계약 | target, amount_krw, base_krw, ratio_pct, purpose, start, end, board_date, category, detail, counterparty, region, contract_date |
| 지분투자 | issuer, method, acquire_on |
| 유상증자 | new_shares, issue_price_krw, facility_funds_krw, payment_date |
| 합병·분할 | relation, effective_date |
| 자산양수 | asset, acquired_on, price_raw, price_krw |

`scope=subsidiary`는 "(종속회사의주요경영사항)" 공시로, 공시한 회사가 아니라 그 **종속회사의 Event**이다(`subsidiary`에 종속회사 이름). 집계할 때 본인 Event와 섞이지 않게 `scope`를 구분한다.

긴 서술 필드는 300자로 자르고 `…`을 붙인다.

### Event 유형별 분포 (합계 67)

| event_type | 건수 | 대표 주제(ABOUT primary) |
|---|---|---|
| facility_investment | 12 | fab_expansion |
| equity_investment | 11 | strategic_investment |
| supply_contract | 10 | (기본 주제 없음, 키워드로만) |
| capital_increase | 10 | funding |
| merger_split | 9 | restructuring |
| business_acquisition | 5 | restructuring |
| business_disposal | 3 | restructuring |
| trading_halt | 3 | (없음) |
| asset_transaction | 2 | restructuring |
| stock_split | 1 | shareholder_return |
| other | 1 | (없음) |

주체별로는 scope `self` 49건, `subsidiary` 18건이다.

### 기업별 Event (건수)

| 기업 | Event 유형(건수) | 합 |
|---|---|---|
| SK하이닉스 | capital_increase 8, equity_investment 5, business_acquisition 5, facility_investment 4, business_disposal 3, asset_transaction 2, other 1 | 28 |
| 한미반도체 | supply_contract 8, facility_investment 2, equity_investment 2 | 12 |
| 하나마이크론 | merger_split 5, trading_halt 1 | 6 |
| 솔브레인 | facility_investment 4, equity_investment 2 | 6 |
| DB하이텍 | merger_split 4, capital_increase 1 | 5 |
| 리노공업 | trading_halt 2, facility_investment 2, stock_split 1 | 5 |
| 삼성전자 | supply_contract 2, equity_investment 2, capital_increase 1 | 5 |

SK하이닉스의 건수가 많은 것은 SK하이닉스 NAND Product Solutions·Solidigm 같은 종속회사 공시(18건 중 10건)가 포함되어서다.

---

## 2. 관계 8종

| 관계 | 방향 | 의미 | 개수 | 방법 | 관계 속성 |
|---|---|---|---|---|---|
| ANNOUNCED | Company → Event | 기업이 수시공시로 Event를 공시했다 | 67 | rule | — |
| INVOLVES | Event → Company / ExternalOrganization | Event의 상대방·대상. 공급계약은 계약상대, 지분투자는 발행회사, 합병은 합병상대회사 | 41 (Company 6 + External 35) | rule | role, raw_name |
| SUPPLIES_TO | Company → Company / ExternalOrganization | 공시한 기업(공급자) → 계약상대(고객). 공급계약 Event에서 유도 | 9 (Company 6 + External 3) | derived | via_event, amount_krw, start, end |
| SUBSIDIARY_OF | Company / ExternalOrganization → Company | 종속회사 공시에서 확인된 종속 관계. 지분율은 담지 않는다 | 6 (공시 18건에서 유도) | derived | basis, first_event, n_events |
| CORRECTS | Event → Event | 정정공시가 원공시를 정정 | 21 (explicit 14 + inferred 7) | rule | basis(explicit/inferred) |
| ABOUT | Event → Topic | Event가 어떤 주제에 대한 것인가 | 82 (primary 53 + keyword 29) | rule | basis, matched |
| HAS_FACT | Company → FinancialFact | 기업의 재무 지표 값 | 144 | api | — |
| REPORTED_IN | Event → Document, FinancialFact → Document | 근거가 된 공시 문서(출처 추적) | 211 (Event 67 + FinancialFact 144) | api | — |

**방법의 뜻.** `api` = 정형 API 값을 그대로 사용 · `rule` = 정해진 서식을 규칙으로 읽음 · `derived` = 이미 만든 그래프 요소에서 규칙으로 유도. 이 단계에는 LLM이 만든 관계가 없다.

**관계를 읽을 때 주의할 점**
- **ABOUT.basis**: `primary`는 Event 유형이 정하는 기본 주제(시설투자 → fab_expansion), `keyword`는 `topics.csv` 키워드가 목적·대상 같은 핵심 필드에서 일치해 붙은 보조 주제다. keyword 건은 일치한 단어가 `matched`에 남는다.
- **CORRECTS.basis**: `explicit`는 정정공시가 적은 원공시 제출일로 원공시를 찾은 것이고, `inferred`는 제출일이 없거나 신뢰할 수 없어 같은 기업·유형의 이전 공시가 정확히 1건일 때 추정한 것이다(사람 확인 대상). 연결하지 못한 정정은 관계를 만들지 않고 `Event.correction_status`(unresolved/ambiguous)에 남긴다.
- **정정이 원공시를 대체하는 경우**: 정정 후 본문의 핵심 값을 읽었고 연결이 `explicit`이면 원공시에 `superseded_by`를 둔다. 금액·건수를 합칠 때는 `superseded_by`가 비어 있는 Event만 센다(이중 집계 방지). 공급계약은 대체된 원공시에서 SUPPLIES_TO를 만들지 않는다.
- **SUBSIDIARY_OF**는 종속회사 공시의 표에서 종속회사 이름을 읽어 만든다. 한 번 이상 공시에 등장한 종속회사만 있으므로 전체 종속회사 목록이 아니다.
- **분할공시**는 새로 생기는 법인이 기존 기업과 같다고 볼 수 없어 INVOLVES로 연결하지 않는다.

---

## 3. 아직 그래프에 없는 것 (설계만)

| 항목 | 상태 | 이유 |
|---|---|---|
| Evidence, MENTIONS, FROM_DOCUMENT | planned | LLM 추출 + 근거 구절 검증 단계가 필요 |
| NewsItem | planned | 뉴스 API 약관과 저장 범위 확인 후 |
| SUBSIDIARY_OF 전체 목록(지분율 포함) | planned | 연결재무제표 주석의 종속기업 표 파싱 필요. 지금은 종속회사 공시에 등장한 6곳만 |
| COMPETES_WITH | stretch | 시간이 남을 때만 |

Neo4j 스키마 시각화에도 위 항목은 나타나지 않는다(코드가 만들지 않으므로 정상).

---

## 4. 구조도를 직접 확인하는 방법 (Neo4j Browser, http://localhost:7474)

| 보고 싶은 것 | 입력 |
|---|---|
| 노드·관계 종류 전체 | `CALL db.schema.visualization()` |
| 한미반도체가 등장하는 Event와 상대 | `MATCH (c:Company {name:'한미반도체'})-[:ANNOUNCED]->(e:Event)-[r]->(x) RETURN c,e,r,x LIMIT 60` |
| 정정 사슬 | `MATCH p=(a:Event)-[:CORRECTS*1..]->(b:Event) RETURN p` |
| 공급 관계 | `MATCH p=(c:Company)-[:SUPPLIES_TO]->(o) RETURN p` |
| 기업–Event–주제 | `MATCH (c:Company)-[:ANNOUNCED]->(e:Event)-[:ABOUT]->(t:Topic) RETURN c,e,t LIMIT 100` |

그림은 `RETURN`에 노드나 경로를 반환해야 나온다. 속성을 반환하면 표로 나온다. `db.schema.visualization()`에서는 Company와 ExternalOrganization이 같이 가진 상위 라벨 `Organization`이 별도 원으로 한 번 더 그려진다(라벨 기준으로 그리기 때문이며 오류가 아니다).

---

## 5. 적재 검증 결과

### 5-1. 자동으로 확인한 것

| 확인 | 결과 |
|---|---|
| 노드 수: 생성 CSV(`graph_report.md`) vs Neo4j | 6종 모두 일치 (352) |
| 관계 수 | REPORTED_IN 211 = 67 + 144, INVOLVES 41 = 6 + 35, SUPPLIES_TO 9 = 6 + 3, ABOUT 82, CORRECTS 21, SUBSIDIARY_OF 6, ANNOUNCED 67, HAS_FACT 144 (합계 581) |
| SUPPLIES_TO | 같은 두 기업 사이 계약이 `MERGE`로 합쳐지던 문제를 `via_event`를 관계 키로 넣어 해결. 한미반도체→SK하이닉스 5건이 모두 별도 관계로 적재됨 |
| Event 합계 | 기업별 합 67 = 유형별 합 67 = Event 수. scope self 49 + subsidiary 18 = 67 |
| 주제 교차 검산 | ABOUT primary 53 = restructuring 19(합병·분할 9 + 자산양수 2 + 영업양수·양도 8) + fab_expansion 12 + strategic_investment 11 + funding 10 + shareholder_return 1. 각 값이 해당 Event 유형 건수와 일치. keyword 29 (adv_packaging 9 · hbm 7 · ai_demand 4 · nand 3 · foundry 2 · fab_expansion 2 · funding 1 · restructuring 1) |
| SUBSIDIARY_OF | `n_events` 합 4+1+6+4+1+2 = 18 = 종속회사 공시 건수 |
| 정정 상태 | 28건 = resolved 14 + inferred 7 + unresolved 7. CORRECTS 21 = 14 + 7 |
| 비율 검증 | 비율(투자금액÷자기자본 등)을 다시 계산해 공시 값과 비교: ok 26 · confirmed_inconsistent 4 (미해결 mismatch 0) |
| 정정 대체 | `superseded_by` 대체 쌍 10건(아래 5-3의 한계 참고) |
| 키워드 태그 점검 | 본문 검색(`scripts/check_hbm.py`)으로 HBM 태그가 빠진 공시를 찾아, 공급계약 서식의 계약 내용 칸 이름이 "세부내용"에서 "체결계약명"으로 바뀐 것과 HBM4 같은 세대 표기를 놓치는 규칙 두 가지를 고침. 고친 뒤 HBM 태그 7건 = 한미반도체 시설투자 2 + 공급계약 5, 본문에 HBM이 나오는 수시공시 10건 중 나머지 3건은 하나마이크론 증권신고서(산업 배경 설명) |
| 수집 누락 점검 | 한미반도체 단일판매ㆍ공급계약: 그래프 8건 = DART 검색 8건. 기업당 10건 상한으로 2건이 빠졌던 것을 DART 검색과 대조해 발견하고 상한을 200으로 고침 |

### 5-2. 사람이 DART 화면과 직접 대조한 것

| 대상 | 확인한 내용 | 결과 |
|---|---|---|
| SK하이닉스 `20260706000403`, `20260710000008` | 원공시가 `20260624000420`인가 | 일치 (`inferred` 규칙 확인) |
| 솔브레인 정정 4건 | 투자금액 61,328,525,960원, 자기자본 508,450,714,116원, 공시된 비율 10.32% (계산하면 12.06%) | 4건 모두 같은 값. 공시 자체가 불일치이므로 `ratio_confirmed`로 기록 |
| 솔브레인 정정 사슬 | 접수 `20250331903369` → `20241213901216`, `20250430900630` → `20250331903369`, `20250520900431` → `20250430900630` | 각 정정이 바로 앞 정정을 가리키는 3단계 사슬, `explicit`로 적재 |
| 한미반도체 `20260615800107` | 공시에 적힌 원공시 제출일이 6/15(정정일과 같음) | 실제 원공시는 6/12 `20260612800119`. 공시 기재 오류로 보고 `inferred`로 연결 |
| 하나마이크론 회사분할결정 정정 3건 | 제출 이력: 최초 2025-01-17 → 정정 04-22 → 07-25 → 07-29 | 정정 3건 모두 최초 공시 `20250117000532`가 대상이 맞음. 제출 이력 표의 "최초 제출일" 행을 읽는 규칙을 추가해 3건 모두 `explicit`로 적재됨 |
| 삼성전자 22.76조원 공급계약 | 원공시는 상대가 익명, 정정공시 `20250731800028`에서 실명 확정 | 정정이 원공시를 대체, SUPPLIES_TO는 정정공시 기준 1건 |
| 자산양수 양수가액 | 단위 | 백만원 (`20260626000363`, `20260626000359`) |
| 한미반도체 공급계약 2건 | `20250114800153` 10,807,500,000원, `20250516800319` 42,812,000,000원 | 그래프 값과 일치. 한미반도체→SK하이닉스 5건 합계 109,037,000,000원 |
| SK하이닉스 `20260303801364`, `20260213800001` | 정정 대상 | 둘 다 원공시 `20260128800915`. 추정 연결과 일치 |
| SK하이닉스 영업양수결정 정정 `20250317000576`, `20250328000083` | 원공시 | `20201020000014`로 수집 범위 밖. `unresolved`가 맞음 |

### 5-3. 알려진 한계

- DB하이텍 합병공시의 재무 값은 표 머리글(백만원)과 값의 자릿수가 맞지 않는 것으로 보여 숫자 속성으로 저장하지 않았다(원문은 `kv`에 보존).
- 공급계약 중 "같은 고객에게 납품하는 수집 대상 기업 쌍" 질의는 현재 결과가 0건이다(공통 고객을 둔 기업 쌍이 데이터에 없음).
- 수집 범위 밖의 원공시를 가진 정정(솔브레인 `20241213901216`, SK하이닉스 4건, 리노공업 2건)은 `unresolved`로 남는다. 모두 원공시가 2024-12-11 이전이다.
- 정정이 여러 번 이어진 원공시는 가장 늦은 정정 1건만 `superseded_by`로 가리킨다. 하나마이크론의 중간 정정(4/22, 7/25)은 CORRECTS로 원공시에 연결되어 있으나 서로 대체 관계는 표시하지 않는다.
- **SK하이닉스 종속회사 공시의 정정 사슬**: 같은 원공시를 2/13 정정(명시 연결)과 3/3 정정(추정 연결)이 함께 가리킨다. `superseded_by`는 명시 연결만 쓰므로 원공시 `20260128800941`·`20260128800915`는 2/13 정정으로 대체된 것으로 표시되고, 더 늦은 3/3 정정은 반영되지 않는다. 이 Event들의 "최신값" 질문은 아직 다루지 않는다(골든셋에 포함하지 않음).
- 영업양수·양도 Event는 유형만 나누었고 금액·상대 필드는 아직 읽지 않는다.
