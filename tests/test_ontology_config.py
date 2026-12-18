"""온톨로지 YAML과 Neo4j 제약조건이 서로 어긋나지 않는지 검사한다."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def onto():
    return yaml.safe_load((ROOT / "config/ontology/semiconductor.yaml").read_text(encoding="utf-8"))


def test_parents_exist(onto):
    for name, cls in onto["classes"].items():
        parent = cls.get("parent")
        assert parent is None or parent in onto["classes"], f"{name}: 없는 부모 {parent}"


def test_concrete_classes_have_exactly_one_id(onto):
    for name, cls in onto["classes"].items():
        if cls.get("abstract"):
            continue
        ids = [p for p, spec in cls["properties"].items() if spec.get("id")]
        assert len(ids) == 1, f"{name}: id 속성은 정확히 1개여야 함 {ids}"


def test_relation_endpoints_are_known_classes(onto):
    classes = set(onto["classes"])
    for name, rel in onto["relations"].items():
        for end in rel["domain"] + rel["range"]:
            assert end in classes, f"{name}: 알 수 없는 클래스 {end}"


def test_evidence_required_relations_have_source_sections(onto):
    for name, rel in onto["relations"].items():
        if rel.get("evidence_required"):
            assert rel.get("source_sections"), f"{name}: 근거 필수인데 source_sections가 없음"


def test_competency_questions_use_defined_relations(onto):
    ids = [q["id"] for q in onto["competency_questions"]]
    assert len(ids) == len(set(ids))
    for q in onto["competency_questions"]:
        assert q["uses"], q["id"]
        for rel in q["uses"]:
            assert rel in onto["relations"], f"{q['id']}: 정의되지 않은 관계 {rel}"
    assert {q["type"] for q in onto["competency_questions"]} >= {"single_hop", "multi_hop", "verification"}


def test_financial_metrics_match_extractor(onto):
    from semigraph.dart.financials import ACCOUNT_RULES

    enum = set(onto["classes"]["FinancialFact"]["properties"]["metric"]["enum"])
    assert enum == set(ACCOUNT_RULES)


def test_cypher_constraints_cover_all_id_properties(onto):
    cypher = (ROOT / "neo4j/constraints.cypher").read_text(encoding="utf-8")
    declared = set(re.findall(r"FOR \(n:(\w+)\) REQUIRE n\.(\w+) IS UNIQUE", cypher))
    expected = {
        (name, prop)
        for name, cls in onto["classes"].items()
        if not cls.get("abstract")
        for prop, spec in cls["properties"].items()
        if spec.get("id")
    }
    assert declared == expected


def test_relation_status_and_method_values(onto):
    for name, rel in onto["relations"].items():
        assert rel["status"] in {"implemented", "planned", "stretch"}, name
        assert rel["method"] in {"api", "rule", "derived", "llm"}, name


def test_event_types_match_extractor(onto):
    """온톨로지의 Event.event_type 열거값과 events.py의 분류 결과가 같아야 한다."""
    from semigraph.events import EVENT_TYPES

    enum = set(onto["classes"]["Event"]["properties"]["event_type"]["enum"])
    assert enum == {etype for _, etype in EVENT_TYPES} | {"other"}


def test_event_properties_cover_extractor_fields(onto):
    """events.py가 뽑는 필드는 모두 Event 속성으로 정의되어 있어야 한다 (코드와 스키마의 단일 기준 유지)."""
    from semigraph.events import CORRECTION_FIELDS, FIELD_MAP

    props = set(onto["classes"]["Event"]["properties"])
    extracted = set(CORRECTION_FIELDS).union(*(set(m) for m in FIELD_MAP.values()))
    assert extracted <= props, extracted - props


def test_topics_vocabulary(onto):
    import csv

    with open(ROOT / "config/ontology/topics.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = [r["topic_id"] for r in rows]
    assert len(ids) == len(set(ids)) and len(ids) >= 10
    kinds = set(onto["classes"]["Topic"]["properties"]["kind"]["enum"])
    for r in rows:
        assert r["kind"] in kinds, r["topic_id"]
        assert r["keywords"].strip(), f"{r['topic_id']}: 키워드가 비어 있음"


def test_removed_v01_concepts_are_gone(onto):
    assert "Product" not in onto["classes"]
    assert not {"PRODUCES", "SUBCLASS_OF", "USED_IN"} & set(onto["relations"])


def test_neo4j_compose_has_no_hardcoded_password_and_mounts_graph_dir():
    text = (ROOT / "neo4j/docker-compose.yml").read_text(encoding="utf-8")
    compose = yaml.safe_load(text)
    svc = compose["services"]["neo4j"]
    assert "${NEO4J_PASSWORD" in svc["environment"]["NEO4J_AUTH"]
    assert "../data/processed/graph:/import:ro" in svc["volumes"]
    assert all(p.startswith("127.0.0.1:") for p in svc["ports"])  # 외부 네트워크에 열지 않는다
