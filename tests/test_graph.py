import json
from pathlib import Path

import yaml

from semigraph.graph import (
    EVENT_COLUMNS,
    NODE_SPECS,
    REL_SPECS,
    build_graph,
    cypher_script,
    load_topics,
    primary_name,
    tag_topics,
    to_iso_date,
    write_graph,
)
from semigraph.io_utils import read_csv, write_csv
from semigraph.settings import DataPaths

ROOT = Path(__file__).resolve().parents[1]
TOPICS = ROOT / "config/ontology/topics.csv"


def test_to_iso_date_handles_dart_formats():
    assert to_iso_date("2026.07.01") == "2026-07-01"
    assert to_iso_date("2025-06-20") == "2025-06-20"
    assert to_iso_date("2025년 06월 30일") == "2025-06-30"
    assert to_iso_date("20250728") == "2025-07-28"
    assert to_iso_date("06.26") == "" and to_iso_date("-") == "" and to_iso_date(None) == ""


def test_primary_name_drops_english_parenthetical():
    assert primary_name("삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)") == "삼성전기"
    assert primary_name("SK하이닉스(SK Hynix Inc.)") == "SK하이닉스"
    assert primary_name("ASE [Advanced Semiconductor Engineering,Inc.]") == "ASE"
    assert primary_name("(주)디비월드건설(DB World Construction Co., Ltd.)") == "디비월드건설"
    assert primary_name("UTAC Thai Limited.") == "UTAC Thai Limited"
    # 영문 이름 속 괄호는 번역 표기가 아니라 이름의 일부다. 앞이 한글이면 뒤따르는 영문은 번역으로 보고 자른다
    assert primary_name("SK hynix Semiconductor (China) Ltd.") == "SK hynix Semiconductor (China) Ltd"
    assert primary_name("하나마이크론 주식회사(가칭)Hana Micron, Inc. (가칭)") == "하나마이크론"


def _ev(**kw):
    base = {
        "fields": {},
        "checks": {},
        "kv": {},
        "skipped": None,
        "is_correction": False,
        "name": "한미반도체",
        "corp_code": "C2",
    }
    return {**base, **kw}


def test_topic_tagging_avoids_known_false_positives():
    topics = load_topics(TOPICS)

    def ids(event):
        return {t["topic_id"]: t["basis"] for t in tag_topics(event, topics)}

    # 주식분할은 shareholder_return이지 restructuring이 아니다
    assert ids(_ev(event_type="stock_split", fields={}))["shareholder_return"] == "primary"
    assert "restructuring" not in ids(_ev(event_type="stock_split", fields={"method": "주식분할"}))
    # '건설'(건설업 상대방)은 팹 증설로 태깅되지 않는다
    assert "fab_expansion" not in ids(
        _ev(event_type="merger_split", fields={"counterparty": "디비월드건설", "method": "흡수합병"})
    )
    # 영문 키워드는 단어 경계: MAIN 안의 'AI'는 걸리지 않고, 'AI,'는 걸린다
    assert "ai_demand" not in ids(_ev(event_type="other", fields={"purpose": "MAIN LINE"}))
    got = ids(_ev(event_type="equity_investment", fields={"purpose": "AI, 위성통신 수요"}))
    assert got["strategic_investment"] == "primary" and got["ai_demand"] == "keyword"
    # 세대 표기가 붙은 HBM4·HBM3E는 HBM으로 본다. 영문 단어 안(XHBMX)은 여전히 걸리지 않는다
    assert ids(_ev(event_type="supply_contract", fields={"detail": "HBM4 제조용 장비"})).get("hbm") == "keyword"
    assert ids(_ev(event_type="supply_contract", fields={"detail": "HBM3E 라인"})).get("hbm") == "keyword"
    assert "hbm" not in ids(_ev(event_type="supply_contract", fields={"detail": "XHBMX"}))


def _setup(tmp_path):
    paths = DataPaths(tmp_path / "data")
    write_csv(paths.companies_resolved, [
        {"name": "한미반도체", "role": "장비", "corp_code": "C2", "stock_code": "S2", "corp_name": "한미반도체", "status": "OK"},
        {"name": "SK하이닉스", "role": "메모리", "corp_code": "C1", "stock_code": "S1", "corp_name": "에스케이하이닉스", "status": "OK"},
        {"name": "삼성전자", "role": "메모리", "corp_code": "C3", "stock_code": "S3", "corp_name": "삼성전자", "status": "OK"},
    ], ("name", "role", "corp_code", "stock_code", "corp_name", "status"))  # fmt: skip
    companies = tmp_path / "companies.csv"
    write_csv(
        companies,
        [{"name": "SK하이닉스", "role": "", "aliases": "에스케이하이닉스", "stock_code": ""}],
        ("name", "role", "aliases", "stock_code"),
    )
    supply = lambda no, cp, amt, **kw: _ev(  # noqa: E731
        rcept_no=no, report_nm="단일판매ㆍ공급계약체결", rcept_dt=kw.pop("dt", "20260608"), event_type="supply_contract",
        fields={"counterparty": cp, "amount_krw": amt, "start": "2026-06-08", "end": "2027-01-01", **kw}, **{k: v for k, v in kw.items() if k in ()},
    )  # fmt: skip
    events = [
        supply("E1", "SK하이닉스(SK Hynix Inc.)", 44_200_000_000),
        supply("E2", "삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)", 24_480_000_000),
        _ev(rcept_no="S1", report_nm="단일판매ㆍ공급계약체결", rcept_dt="20250728", event_type="supply_contract", name="삼성전자", corp_code="C3",
            fields={"counterparty": "글로벌 대형기업", "amount_krw": 22_764_764_160_000}),
        _ev(rcept_no="S2", report_nm="[기재정정]단일판매ㆍ공급계약체결", rcept_dt="20250731", event_type="supply_contract", name="삼성전자", corp_code="C3",
            is_correction=True, fields={"counterparty": "글로벌 대형기업", "amount_krw": 22_800_000_000_000, "original_filed_on": "2025-07-28"}),
        _ev(rcept_no="F1", report_nm="신규시설투자등(자율공시)", rcept_dt="20250620", event_type="facility_investment",
            fields={"target": "한미반도체 7공장", "amount_krw": 28_480_000_000, "purpose": "HBM 전용 공장 건축"}),
        _ev(rcept_no="F2", report_nm="[기재정정]신규시설투자등(자율공시)", rcept_dt="20261130", event_type="facility_investment", is_correction=True,
            fields={"target": "한미반도체 7공장", "amount_krw": 44_555_485_000, "original_filed_on": "2025.06.20"}),
        _ev(rcept_no="Q1", report_nm="[기재정정]타법인주식및출자증권취득결정", rcept_dt="20261120", event_type="equity_investment", name="SK하이닉스", corp_code="C1",
            is_correction=True, fields={"original_filed_on": "2017-09-27"}),
        _ev(rcept_no="A1", report_nm="신규시설투자등", rcept_dt="20260807", event_type="facility_investment", name="SK하이닉스", corp_code="C1", fields={"target": "청주"}),
        _ev(rcept_no="A2", report_nm="신규시설투자등", rcept_dt="20260807", event_type="facility_investment", name="SK하이닉스", corp_code="C1", fields={"target": "용인"}),
        _ev(rcept_no="A3", report_nm="[기재정정]신규시설투자등", rcept_dt="20261101", event_type="facility_investment", name="SK하이닉스", corp_code="C1",
            is_correction=True, fields={"original_filed_on": "2026-08-07"}),
        _ev(rcept_no="CI0", report_nm="주요사항보고서(유상증자결정)", rcept_dt="20260624", event_type="capital_increase", name="SK하이닉스", corp_code="C1", fields={"method": "제3자배정증자"}),
        _ev(rcept_no="CI1", report_nm="[기재정정]주요사항보고서(유상증자결정)", rcept_dt="20260706", event_type="capital_increase", name="SK하이닉스", corp_code="C1", is_correction=True, fields={}),
        _ev(rcept_no="L1", report_nm="신규시설투자등", rcept_dt="20260101", event_type="facility_investment", name="리노공업", corp_code="C7", fields={"target": "긴 서술", "purpose": "가" * 400}),
        _ev(rcept_no="H0", report_nm="타법인주식및출자증권취득결정", rcept_dt="20260612", event_type="equity_investment", fields={"issuer": "X"}),
        _ev(rcept_no="H1", report_nm="[기재정정]타법인주식및출자증권취득결정", rcept_dt="20260615", event_type="equity_investment", is_correction=True,
            fields={"original_filed_on": "2026-06-15"}),  # 공시에 적힌 원공시 제출일이 정정 접수일과 같음(한미반도체 실제 사례)
        _ev(rcept_no="SB1", report_nm="유상증자결정(종속회사의주요경영사항)", rcept_dt="20260801", event_type="capital_increase", name="SK하이닉스", corp_code="C1",
            fields={"scope": "subsidiary", "subsidiary": "Solidigm Inc.", "method": "주주배정증자"}),
        _ev(rcept_no="SB2", report_nm="유상증자결정(종속회사의주요경영사항)", rcept_dt="20260801", event_type="capital_increase", name="SK하이닉스", corp_code="C1",
            fields={"scope": "subsidiary", "subsidiary": "SK hynix NAND Product Solutions Corp.", "method": "주주배정증자"}),
        _ev(rcept_no="SB3", report_nm="[기재정정]유상증자결정(종속회사의주요경영사항)", rcept_dt="20260901", event_type="capital_increase", name="SK하이닉스",
            corp_code="C1", is_correction=True,
            fields={"scope": "subsidiary", "subsidiary": "Solidigm Inc.", "method": "주주배정증자", "original_filed_on": "2026-08-01"}),
        _ev(rcept_no="D0", report_nm="회사합병결정", rcept_dt="20250324", event_type="merger_split", fields={"method": "흡수합병"}),
        _ev(rcept_no="D1", report_nm="[기재정정]회사합병결정", rcept_dt="20250324", event_type="merger_split", is_correction=True,
            fields={"original_filed_on": "2025-03-24"}),  # 원공시와 같은 날 제출한 정정 (DB하이텍 합병 정정 사례)
        _ev(rcept_no="B1", report_nm="증권신고서(분할)", rcept_dt="20250521", event_type="other", skipped="대형 문서"),
        _ev(rcept_no="M1", report_nm="회사분할결정", rcept_dt="20250117", event_type="merger_split", fields={"counterparty": "하나마이크론 주식회사(가칭)"}),
    ]  # fmt: skip
    paths.events_jsonl.parent.mkdir(parents=True, exist_ok=True)
    paths.events_jsonl.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events), encoding="utf-8")
    return paths, companies


def test_build_graph_end_to_end(tmp_path):
    paths, companies = _setup(tmp_path)
    g = build_graph(paths, companies, TOPICS, tmp_path / "none.csv")
    ev = g.nodes["Event"]

    assert "B1" not in ev  # 건너뛴 대형 문서는 노드가 아니다
    # 한미 -> SK하이닉스: 이름 정규화로 수집 대상 Company에 연결, 한미 -> 삼성전기: 외부 조직
    sup_c = {r["via_event"]: r for r in g.rels["supplies_to_company"]}
    assert sup_c["E1"]["from_id"] == "C2" and sup_c["E1"]["to_id"] == "C1"
    assert [r["via_event"] for r in g.rels["supplies_to_external"] if r["via_event"] == "E2"] == ["E2"]
    assert any(n["name"] == "삼성전기" for n in g.nodes["ExternalOrganization"].values())
    # 익명 상대는 접수번호별 노드로 두고 합치지 않는다. 정정이 원공시를 대체하면 원공시는 SUPPLIES_TO를 만들지 않는다
    assert {"anon:S1", "anon:S2"} <= set(g.nodes["ExternalOrganization"])
    sup_ext = {r["via_event"] for r in g.rels["supplies_to_external"]}
    assert "S2" in sup_ext and "S1" not in sup_ext and ev["S1"]["superseded_by"] == "S2"
    # CORRECTS 상태
    assert {(r["from_id"], r["to_id"]) for r in g.rels["corrects"]} == {("S2", "S1"), ("F2", "F1"), ("CI1", "CI0"), ("H1", "H0"), ("SB3", "SB1"), ("D1", "D0")}
    assert ev["F2"]["correction_status"] == "resolved"
    assert ev["Q1"]["correction_status"] == "unresolved"  # 원공시가 수집 범위 밖
    assert ev["A3"]["correction_status"] == "ambiguous"  # 같은 날 같은 유형 2건
    assert not any(r["from_id"] == "A3" for r in g.rels["corrects"])
    # 원공시 제출일이 없는 정정은 이전 비정정 공시가 1건뿐일 때만 추정 연결하고, 대체(superseded)로는 보지 않는다
    assert ev["CI1"]["correction_status"] == "inferred"
    assert {"from_id": "CI1", "to_id": "CI0", "basis": "inferred"} in g.rels["corrects"]
    assert "superseded_by" not in ev["CI0"]
    # 종속회사 공시: 주체(scope)를 구분하고, 같은 날 같은 유형이라도 종속회사가 다르면 정정을 맞출 때 섞지 않는다
    assert ev["SB1"]["scope"] == "subsidiary" and ev["CI0"]["scope"] == "self"
    assert ev["SB3"]["correction_status"] == "resolved" and ev["SB1"]["superseded_by"] == "SB3"
    subs = {g.nodes["ExternalOrganization"][r["from_id"]]["name"]: r for r in g.rels["subsidiary_of_external"]}
    assert set(subs) == {"Solidigm Inc", "SK hynix NAND Product Solutions Corp"}
    assert subs["Solidigm Inc"]["to_id"] == "C1" and subs["Solidigm Inc"]["n_events"] == 2
    assert sum(1 for r in g.rels["involves_external"] if r["role"] == "subsidiary") == 3
    # 시설투자 정정도 정정 후 금액을 읽었으면 원공시를 대체한다(이중 집계 방지). 추정 연결은 대체로 보지 않는다
    assert ev["F1"]["superseded_by"] == "F2" and "superseded_by" not in ev["F2"]
    # 공시에 적힌 원공시 제출일이 정정 접수일과 같거나 늦으면 그 값을 믿지 않고, 이전 공시 1건이면 추정 연결한다
    assert ev["H1"]["correction_status"] == "inferred"
    # 같은 날 제출한 정정은 그날 먼저 접수된 같은 유형의 공시를 원공시로 찾는다
    assert ev["D1"]["correction_status"] == "resolved"
    assert {"from_id": "H1", "to_id": "H0", "basis": "inferred"} in g.rels["corrects"]
    assert any(r["kind"] == "correction_inferred" and r["key"] == "H1" and "신뢰하지 않음" in r["detail"] for r in g.review)
    # 긴 서술 필드는 300자로 자른다
    assert len(ev["L1"]["purpose"]) == 301 and ev["L1"]["purpose"].endswith("…")
    # 분할로 새로 생기는 법인은 연결하지 않는다
    assert not any(r["from_id"] == "M1" for r in g.rels["involves_company"] + g.rels["involves_external"])
    # 주제: 시설투자는 fab_expansion(primary)
    assert any(
        r["from_id"] == "F1" and r["to_id"] == "fab_expansion" and r["basis"] == "primary" for r in g.rels["about"]
    )
    kinds = {r["kind"] for r in g.review}
    assert {
        "anonymous_counterparty",
        "external_name",
        "correction_unresolved",
        "correction_ambiguous",
        "spot_check",
    } <= kinds


def test_company_alias_decision_overrides_external(tmp_path):
    paths, companies = _setup(tmp_path)
    decisions = tmp_path / "decisions.csv"
    write_csv(decisions, [{"kind": "company_alias", "key": "삼성전기", "value": "C3"}], ("kind", "key", "value"))
    g = build_graph(paths, companies, TOPICS, decisions)
    assert any(r["via_event"] == "E2" and r["to_id"] == "C3" for r in g.rels["supplies_to_company"])
    # 존재하지 않는 corp_code를 가리키면 끊어진 관계를 만들지 않고 외부 조직으로 두며 확인 시트에 올린다
    write_csv(decisions, [{"kind": "company_alias", "key": "삼성전기", "value": "C9"}], ("kind", "key", "value"))
    g = build_graph(paths, companies, TOPICS, decisions)
    assert any(r["via_event"] == "E2" for r in g.rels["supplies_to_external"])
    assert any(r["kind"] == "decision_unknown_corp" for r in g.review)


def test_write_graph_outputs_match_ontology_and_cypher(tmp_path):
    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    for fname, *_ in NODE_SPECS.values():
        assert (paths.graph_dir / fname).exists()
    for name in REL_SPECS:
        header = (paths.graph_dir / f"{name}.csv").read_text(encoding="utf-8").splitlines()[0]
        assert header.startswith("from_id,to_id")
    assert read_csv(paths.review_csv)[0]["kind"] == "anonymous_counterparty"
    script = (paths.graph_dir / "load.cypher").read_text(encoding="utf-8")
    assert script == cypher_script() and script.count("LOAD CSV") == len(NODE_SPECS) + len(REL_SPECS)

    onto = yaml.safe_load((ROOT / "config/ontology/semiconductor.yaml").read_text(encoding="utf-8"))
    for label, (_, idcol, cols, _extra) in NODE_SPECS.items():
        props = set(onto["classes"][label]["properties"]) | set(
            onto["classes"].get("Organization", {})["properties"]
            if label in ("Company", "ExternalOrganization")
            else ()
        )
        assert {c for c, _ in cols} <= props, (label, {c for c, _ in cols} - props)
        assert onto["classes"][label]["properties"][idcol].get("id")
    for fname, (rtype, _a, _b, cols) in REL_SPECS.items():
        rel = onto["relations"][rtype]
        assert rel["status"] == "implemented", rtype
        assert {c for c, _ in cols} <= set(rel.get("properties", {})), fname
    assert {c for c, _ in EVENT_COLUMNS} <= set(onto["classes"]["Event"]["properties"])


def test_ratio_check_states_and_human_confirmation(tmp_path):
    paths, companies = _setup(tmp_path)
    recs = [json.loads(line) for line in paths.events_jsonl.read_text(encoding="utf-8").splitlines()]
    for r in recs:
        if r["rcept_no"] == "F1":
            r["checks"] = {"ratio_ok": False}
        if r["rcept_no"] == "E1":
            r["checks"] = {"ratio_ok": True}
    paths.events_jsonl.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
    g = build_graph(paths, companies, TOPICS, tmp_path / "none.csv")
    assert g.nodes["Event"]["F1"]["ratio_check"] == "mismatch" and g.nodes["Event"]["E1"]["ratio_check"] == "ok"
    assert any(r["kind"] == "ratio_mismatch" and r["key"] == "F1" for r in g.review)
    decisions = tmp_path / "decisions.csv"
    write_csv(decisions, [{"kind": "ratio_confirmed", "key": "F1", "value": ""}], ("kind", "key", "value"))
    g = build_graph(paths, companies, TOPICS, decisions)
    assert g.nodes["Event"]["F1"]["ratio_check"] == "confirmed_inconsistent"
    assert not any(r["kind"] == "ratio_mismatch" for r in g.review)


def test_supplies_to_merge_key_keeps_same_pair_events_separate():
    # 같은 두 기업 사이의 공급계약이 여러 건이어도 MERGE가 하나로 합치지 않아야 한다(via_event를 키로 사용)
    script = cypher_script()
    assert "MERGE (a)-[r:SUPPLIES_TO {via_event: row.via_event}]->(b)" in script
    # 키로 쓴 via_event는 SET에서 다시 쓰지 않는다
    block = script.split("supplies_to_company.csv")[1].split(";")[0]
    assert "SET r.via_event" not in block and "r.amount_krw" in block
    # 키가 없는 관계는 그대로 단순 MERGE
    assert "MERGE (a)-[r:CORRECTS]->(b)" in script
