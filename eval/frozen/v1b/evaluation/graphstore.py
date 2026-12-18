"""그래프 조회 계층. 같은 find_events를 두 가지로 구현한다.

- CsvGraphStore: data/processed/graph/*.csv(Neo4j에 올리는 그 파일)를 메모리에서 조회. Neo4j 없이도 돌고 테스트의 기준이 된다.
- Neo4jGraphStore: Cypher로 조회. `check-backends` 명령이 두 구현의 결과가 같은지 비교해, Neo4j에 올라간 그래프가 CSV와 같은지도 확인한다.

조회 의미(두 구현이 같아야 한다): 기업=기업 이름 일치, 유형·범위=일치, 공시일=일치, 주제=ABOUT 주제 id 포함,
상대=INVOLVES로 연결된 조직 이름에 부분 문자열 포함. 결과는 공시일·접수번호 순.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from semigraph.errors import SemigraphError
from semigraph.io_utils import read_csv

INT_FIELDS = ("amount_krw", "base_krw")
TEXT_FIELDS = ("start", "end", "target", "purpose", "detail", "method", "issuer", "ratio_check", "correction_status", "superseded_by", "subsidiary")


def _int(x) -> int | None:
    try:
        return int(float(x)) if x not in ("", None) else None
    except (TypeError, ValueError):
        return None


def _flt(x) -> float | None:
    try:
        return float(x) if x not in ("", None) else None
    except (TypeError, ValueError):
        return None


def normalize_row(props: dict, *, company: str, topics: list[str], involved: list[str], corrects: list[str]) -> dict:
    """저장소에 상관없이 같은 모양의 공시 행으로 맞춘다."""
    row = {
        "event_id": str(props.get("event_id", "")),
        "company": company,
        "event_type": props.get("event_type", ""),
        "announced_on": str(props.get("announced_on", "") or ""),
        "report_nm": props.get("report_nm", "") or "",
        "is_correction": str(props.get("is_correction", "")).lower() == "true",
        "scope": props.get("scope", "") or "self",
        "ratio_pct": _flt(props.get("ratio_pct")),
        "topics": sorted(topics),
        "involved": sorted(involved),
        "corrects": sorted(corrects),
    }
    for k in INT_FIELDS:
        row[k] = _int(props.get(k))
    for k in TEXT_FIELDS:
        row[k] = str(props.get(k, "") or "")
    return row


class GraphStore(Protocol):
    def find_events(
        self, *, company: str = "", event_type: str = "", topic: str = "", counterparty: str = "", announced_on: str = "", scope: str = ""
    ) -> list[dict]: ...

    def count(self, *, company: str = "", event_type: str = "") -> int: ...


class CsvGraphStore:
    def __init__(self, graph_dir: Path):
        def rd(name: str) -> list[dict]:
            p = graph_dir / name
            if not p.exists():
                raise SemigraphError(f"{p} 가 없습니다. 먼저 `semigraph graph`를 실행하세요.")
            return read_csv(p)

        self.events = {r["event_id"]: r for r in rd("event.csv")}
        names = {r["corp_code"]: r["name"] for r in rd("company.csv")}
        ext = {r["org_id"]: r["name"] for r in rd("external_org.csv")}
        self.company_of = {r["to_id"]: names.get(r["from_id"], "") for r in rd("announced.csv")}
        self.involved: dict[str, list[str]] = {}
        for fname, table in (("involves_company.csv", names), ("involves_external.csv", ext)):
            for r in rd(fname):
                self.involved.setdefault(r["from_id"], []).append(table.get(r["to_id"], ""))
        self.topics: dict[str, list[str]] = {}
        for r in rd("about.csv"):
            self.topics.setdefault(r["from_id"], []).append(r["to_id"])
        self.corrects: dict[str, list[str]] = {}
        for r in rd("corrects.csv"):
            self.corrects.setdefault(r["from_id"], []).append(r["to_id"])

    def _row(self, eid: str) -> dict:
        return normalize_row(
            self.events[eid],
            company=self.company_of.get(eid, ""),
            topics=self.topics.get(eid, []),
            involved=self.involved.get(eid, []),
            corrects=self.corrects.get(eid, []),
        )

    def find_events(self, *, company="", event_type="", topic="", counterparty="", announced_on="", scope="") -> list[dict]:
        out = []
        for eid, e in self.events.items():
            if company and self.company_of.get(eid) != company:
                continue
            if event_type and e["event_type"] != event_type:
                continue
            if scope and (e.get("scope") or "self") != scope:
                continue
            if announced_on and e["announced_on"] != announced_on:
                continue
            if topic and topic not in self.topics.get(eid, []):
                continue
            if counterparty and not any(counterparty in n for n in self.involved.get(eid, [])):
                continue
            out.append(self._row(eid))
        return sorted(out, key=lambda r: (r["announced_on"], r["event_id"]))

    def count(self, *, company="", event_type="") -> int:
        return len(self.find_events(company=company, event_type=event_type))


FIND_CYPHER = """
MATCH (c:Company)-[:ANNOUNCED]->(e:Event)
WHERE ($company = '' OR c.name = $company)
  AND ($event_type = '' OR e.event_type = $event_type)
  AND ($scope = '' OR coalesce(e.scope, 'self') = $scope)
  AND ($announced_on = '' OR e.announced_on = date($announced_on))
OPTIONAL MATCH (e)-[:ABOUT]->(t:Topic)
WITH c, e, collect(DISTINCT t.topic_id) AS topics
WHERE $topic = '' OR $topic IN topics
OPTIONAL MATCH (e)-[:INVOLVES]->(o:Organization)
WITH c, e, topics, collect(DISTINCT o.name) AS involved
WHERE $counterparty = '' OR any(n IN involved WHERE n CONTAINS $counterparty)
OPTIONAL MATCH (e)-[:CORRECTS]->(orig:Event)
RETURN properties(e) AS props, c.name AS company, topics, involved, collect(DISTINCT orig.event_id) AS corrects
ORDER BY props.announced_on, props.event_id
"""
COUNT_CYPHER = """
MATCH (c:Company)-[:ANNOUNCED]->(e:Event)
WHERE ($company = '' OR c.name = $company) AND ($event_type = '' OR e.event_type = $event_type)
RETURN count(e) AS n
"""


class Neo4jGraphStore:
    """연결 정보는 환경변수로만 받는다: NEO4J_URI(기본 bolt://localhost:7687), NEO4J_USER(기본 neo4j), NEO4J_PASSWORD(필수)."""

    def __init__(self):
        try:
            from neo4j import GraphDatabase
        except ImportError as e:
            raise SemigraphError("neo4j 드라이버가 필요합니다: pip install neo4j") from e
        password = os.environ.get("NEO4J_PASSWORD")
        if not password:
            raise SemigraphError("환경변수 NEO4J_PASSWORD를 먼저 설정하세요.")
        self.driver = GraphDatabase.driver(
            os.environ.get("NEO4J_URI", "bolt://localhost:7687"), auth=(os.environ.get("NEO4J_USER", "neo4j"), password)
        )

    def close(self) -> None:
        self.driver.close()

    def find_events(self, *, company="", event_type="", topic="", counterparty="", announced_on="", scope="") -> list[dict]:
        params = dict(company=company, event_type=event_type, topic=topic, counterparty=counterparty, announced_on=announced_on, scope=scope)
        with self.driver.session() as s:
            records = list(s.run(FIND_CYPHER, params))
        return [
            normalize_row(
                {k: str(v) if hasattr(v, "iso_format") else v for k, v in r["props"].items()},
                company=r["company"] or "",
                topics=r["topics"],
                involved=[n for n in r["involved"] if n],
                corrects=r["corrects"],
            )
            for r in records
        ]

    def count(self, *, company="", event_type="") -> int:
        with self.driver.session() as s:
            return s.run(COUNT_CYPHER, company=company, event_type=event_type).single()["n"]
