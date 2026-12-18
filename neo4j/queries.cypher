// SemiGraph 질의 예시 (실제 그래프 속성명 기준). 실행:
//   docker compose -f neo4j/docker-compose.yml exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" < neo4j/queries.cypher
// 각 질의 위의 주석이 "무엇을 묻는가"이다. 결과는 data/processed/graph/*.csv 와 같은 내용이어야 한다.

// Q1 (CQ3) 한미반도체가 공시한 공급계약: 상대방·금액·기간
MATCH (c:Company {name: '한미반도체'})-[:ANNOUNCED]->(e:Event {event_type: 'supply_contract'})-[i:INVOLVES]->(o:Organization)
RETURN e.event_id AS 공시, e.announced_on AS 공시일, o.name AS 상대방, o.anonymized AS 익명, e.amount_krw AS 금액, e.start AS 시작, e.end AS 종료
ORDER BY e.announced_on DESC;

// Q2 (CQ5) 같은 고객에게 납품하는 수집 대상 기업 쌍 (공통 이웃 2-hop)
MATCH (a:Company)-[:SUPPLIES_TO]->(x:Organization)<-[:SUPPLIES_TO]-(b:Company)
WHERE a.corp_code < b.corp_code
RETURN a.name AS 기업A, x.name AS 공통고객, b.name AS 기업B;

// Q3 (CQ6) HBM 주제와 연결된 사건 (근거 종류 primary=사건유형 기본, keyword=키워드 일치)
MATCH (t:Topic {topic_id: 'hbm'})<-[r:ABOUT]-(e:Event)<-[:ANNOUNCED]-(c:Company)
RETURN c.name AS 기업, e.event_type AS 유형, e.announced_on AS 공시일, e.amount_krw AS 금액, r.basis AS 근거, r.matched AS 일치키워드
ORDER BY e.announced_on DESC;

// Q4 정정 사슬 추적: 최신 정정에서 최초 원공시까지 (가변 길이 경로)
MATCH p = (last:Event)-[:CORRECTS*1..]->(first:Event)
WHERE NOT ()-[:CORRECTS]->(last) AND NOT (first)-[:CORRECTS]->()
MATCH (c:Company)-[:ANNOUNCED]->(last)
RETURN c.name AS 기업, length(p) AS 정정단계, [n IN nodes(p) | n.event_id] AS 사슬
ORDER BY 정정단계 DESC, 기업;

// Q5 삼성전자 공급계약: 익명 계약상대가 정정공시에서 실명으로 밝혀진 경우를 확인
MATCH (c:Company {name: '삼성전자'})-[s:SUPPLIES_TO]->(o:Organization)
RETURN s.via_event AS 근거공시, o.name AS 상대방, o.anonymized AS 익명, s.amount_krw AS 금액;

// Q6 기업별 사건 유형 수 (그래프로 집계)
MATCH (c:Company)-[:ANNOUNCED]->(e:Event)
RETURN c.name AS 기업, e.event_type AS 유형, count(*) AS 건수
ORDER BY 기업, 건수 DESC;

// Q7 주제별 사건 수 (한 사건이 여러 주제에 걸릴 수 있다)
MATCH (t:Topic)<-[r:ABOUT]-(e:Event)
RETURN t.topic_id AS 주제, r.basis AS 근거, count(*) AS 건수
ORDER BY 건수 DESC;

// Q8 사람이 확인한 비율 불일치와 자동 검증 결과 분포
MATCH (e:Event)
WHERE e.ratio_check IS NOT NULL AND e.ratio_check <> ''
RETURN e.ratio_check AS 비율검증, count(*) AS 건수;

// Q9 정정이 원공시를 대체한 사건 (이중 집계 방지 대상)
MATCH (e:Event)
WHERE e.superseded_by IS NOT NULL AND e.superseded_by <> ''
RETURN e.event_id AS 원공시, e.superseded_by AS 대체한정정;

// Q10 유상증자결정 공시: 기업·범위(self=본인, subsidiary=종속회사 공시)별 접수번호 (골든셋 G17용)
MATCH (c:Company)-[:ANNOUNCED]->(e:Event {event_type: 'capital_increase'})
RETURN c.name AS 기업, e.scope AS 범위, e.subsidiary AS 종속회사, collect(e.event_id) AS 공시
ORDER BY 기업, 범위;

// Q11 종속회사 관계: 종속회사가 공시에서 확인된 횟수
MATCH (s:Organization)-[r:SUBSIDIARY_OF]->(p:Company)
RETURN p.name AS 모회사, s.name AS 종속회사, r.n_events AS 공시건수, r.first_event AS 최초공시, r.basis AS 근거
ORDER BY 모회사, 공시건수 DESC;
