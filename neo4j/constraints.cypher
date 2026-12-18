// SemiGraph 온톨로지 v0.2: Neo4j 5 문법 기준 (버전은 사용하는 서버에서 확인).
// config/ontology/semiconductor.yaml의 id 속성과 일치해야 하며 tests/test_ontology_config.py가 이를 검사한다.
// Company는 (:Organization:Company) 다중 레이블로 저장한다.

CREATE CONSTRAINT company_corp_code IF NOT EXISTS FOR (n:Company) REQUIRE n.corp_code IS UNIQUE;
CREATE CONSTRAINT external_org_id IF NOT EXISTS FOR (n:ExternalOrganization) REQUIRE n.org_id IS UNIQUE;
CREATE CONSTRAINT document_rcept_no IF NOT EXISTS FOR (n:Document) REQUIRE n.rcept_no IS UNIQUE;
CREATE CONSTRAINT evidence_id IF NOT EXISTS FOR (n:Evidence) REQUIRE n.evidence_id IS UNIQUE;
CREATE CONSTRAINT fact_id IF NOT EXISTS FOR (n:FinancialFact) REQUIRE n.fact_id IS UNIQUE;
CREATE CONSTRAINT event_id IF NOT EXISTS FOR (n:Event) REQUIRE n.event_id IS UNIQUE;
CREATE CONSTRAINT topic_id IF NOT EXISTS FOR (n:Topic) REQUIRE n.topic_id IS UNIQUE;
CREATE CONSTRAINT news_id IF NOT EXISTS FOR (n:NewsItem) REQUIRE n.news_id IS UNIQUE;
