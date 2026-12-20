"""v2 에이전트 시험: 질문 해석 규칙, 코드 계산, 정정 관계 따라가기, 0건 처리, LangGraph 경로."""

import json
from pathlib import Path

import pytest
from test_graph import TOPICS, _setup

from semigraph.agent.agent import SemiGraphAgent
from semigraph.agent.intent import Catalog, derive_intent, ground_slots
from semigraph.evaluation.graphstore import CsvGraphStore
from semigraph.evaluation.llm import FakeLLM
from semigraph.graph import build_graph, write_graph


@pytest.fixture()
def store(tmp_path):
    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    return CsvGraphStore(paths.graph_dir)


@pytest.fixture()
def agent(store):
    return SemiGraphAgent(store, llm=None)  # LLM 없이 규칙만으로


def ask(agent, q):
    return agent.run(q)


# ---------------------------------------------------------------- 질문 해석
def test_intent_rules_cover_the_question_shapes():
    i = derive_intent("한미반도체 7공장 시설투자의 정정 반영 후 최종 투자금액은?")
    assert (i.select, i.pick, i.outputs) == ("effective", "last", ("field:amount",))
    i = derive_intent("하나마이크론 회사분할결정 공시를 정정한 공시는 모두 몇 건이고 접수번호는?")
    assert i.select == "corrections" and set(i.outputs) == {"count", "ids"}
    i = derive_intent("한미반도체의 신규시설투자 공시는 정정 포함 총 몇 건이고, 정정으로 대체된 것을 제외한 유효 건수는?")
    assert i.select == "all" and set(i.outputs) == {"count", "count_effective"}
    i = derive_intent("솔브레인 신규시설투자등 공시의 정정 이력을 시간순 접수번호로 나열하면?")
    assert i.ordered and i.select == "all" and i.outputs == ("ids",)
    i = derive_intent("HBM 제품이 계약 대상으로 명시된 공시는? (정정으로 대체된 원공시는 제외)")
    assert i.select == "effective" and i.outputs == ("ids",)
    i = derive_intent("솔브레인 신규시설투자의 투자금액·자기자본·공시된 자기자본대비 비율은? 계산값과 일치하는가?")
    assert (i.select, i.pick, i.outputs) == ("effective", "last", ("ratio",))
    assert derive_intent("오늘 날씨는 어때?").understood is False


def test_ground_slots_drops_ungrounded_values_and_overrides_type(store):
    cat = Catalog.from_store(store)
    raw = {"company": "마바상사", "event_type": "business_disposal", "topic": "capital_increase", "counterparty": "", "announced_on": "2000-01-01", "scope": ""}
    plan, notes = ground_slots("한미반도체 회사분할결정을 최초로 공시한 날은?", raw, cat)
    assert plan["company"] == "한미반도체"  # 질문에 없는 기업은 버리고 질문 속 이름으로
    assert plan["event_type"] == "merger_split"  # 보고서명 키워드가 LLM의 유형보다 우선
    assert plan["topic"] == "" and plan["announced_on"] == ""
    assert len(notes) >= 3
    plan, _ = ground_slots("한미반도체가 현대자동차와 체결한 공급계약 공시가 있는가?", {}, cat)
    assert plan["counterparty"] == "현대자동차"  # 그래프에 없는 이름도 질문에서 읽어 0건이 나오게 한다
    plan, _ = ground_slots("수집 범위(2024년 12월 11일~2026년 12월 10일)에서 한미반도체 공급계약은?", {}, cat)
    assert plan["announced_on"] == ""  # 날짜가 둘이면 기간 설명이므로 조건으로 쓰지 않는다
    plan, _ = ground_slots("에스케이하이닉스의 유상증자는 종속회사 공시를 제외하면 몇 건인가?", {}, cat)
    assert plan["scope"] == "self" and plan["event_type"] == "capital_increase"


# ---------------------------------------------------------------- 코드 계산
def test_latest_effective_value_and_citation(agent):
    out = ask(agent, "한미반도체 7공장 시설투자의 정정 반영 후 최종 투자금액은?")
    assert out["answer"] == "투자금액 44,555,485,000원" and out["cited"] == ["F2"]


def test_counts_total_and_effective(agent):
    out = ask(agent, "한미반도체의 신규시설투자 공시는 정정 포함 총 몇 건이고, 정정으로 대체된 것을 제외한 유효 건수는?")
    assert "공시 2건" in out["answer"] and "유효 건수 1건" in out["answer"]
    assert set(out["cited"]) == {"F1", "F2"}


def test_corrections_are_followed_through_the_graph_not_the_date(agent):
    # 6월 24일은 원공시 날짜이고 정정공시는 7월 6일이다. 날짜 조건으로 찾으면 놓친다
    out = ask(agent, "에스케이하이닉스가 2026년 6월 24일에 공시한 유상증자결정의 정정공시는 몇 건이고 접수번호는?")
    assert out["answer"] == "정정공시 1건, 접수번호 CI1" and out["cited"] == ["CI1"]
    assert set(out["retrieved_ids"]) == {"CI0", "CI1"}


def test_earliest_original_even_if_replaced_and_latest_correction(agent):
    out = ask(agent, "한미반도체 신규시설투자를 최초로 공시한 날은?")
    assert out["answer"] == "접수일 2025-06-20" and out["cited"] == ["F1"]
    out = ask(agent, "한미반도체 신규시설투자의 가장 최근 정정공시의 접수일과 접수번호는?")
    assert out["answer"] == "접수일 2026-11-30, 접수번호 F2"


def test_counterparty_field_for_anonymous_original_vs_correction(agent):
    out = ask(agent, "삼성전자 공급계약의 최초 공시(2025년 7월 28일)에서 계약상대는 어떻게 표기되었나?")
    assert out["answer"] == "계약상대 글로벌 대형기업" and out["cited"] == ["S1"]


def test_group_count_lists_company_with_only_subsidiary_filings_as_zero(agent):
    q = "보고서명에 '유상증자'가 들어간 수시공시를 낸 기업과 기업별 공시 건수는? (정정·발행결과 포함, 종속회사의 주요경영사항 공시는 제외)"
    out = ask(agent, q)
    assert out["answer"] == "에스케이하이닉스 2건" and out["plan"]["scope"] == "self"  # 시험용 그래프에서는 기업 이름이 등록명이다


def test_sum_uses_effective_rows_only(agent):
    out = ask(agent, "한미반도체가 에스케이하이닉스를 상대로 공시한 공급계약은 몇 건이며 계약금액 합계는?")
    assert out["answer"] == "공시 1건, 금액 합계 44,200,000,000원" and out["cited"] == ["E1"]


def test_no_match_abstains_without_calling_llm(store):
    llm = FakeLLM([], default="{}")
    agent = SemiGraphAgent(store, llm)
    out = agent.run("한미반도체가 현대자동차와 체결한 공급계약 공시가 있는가?")
    assert out["answer"].startswith("근거에 없음") and out["cited"] == [] and out["retrieved_ids"] == []
    assert len(llm.prompts) == 1  # LLM은 조건 추출에만 한 번 쓰였다(답 생성에는 쓰이지 않는다)


def test_ratio_bundle_reports_match_or_mismatch(store):
    agent = SemiGraphAgent(store, llm=None)
    row = {"event_type": "facility_investment", "amount_krw": 61_328_525_960, "base_krw": 508_450_714_116, "ratio_pct": 10.32}
    from semigraph.agent.executor import _ratio_text

    text = _ratio_text(row)
    assert "계산한 비율 12.06%" in text and "불일치" in text
    assert "일치" in _ratio_text({**row, "ratio_pct": 12.06}) and "불일치" not in _ratio_text({**row, "ratio_pct": 12.06})
    assert agent is not None


def test_uses_llm_slots_when_grounded_and_langgraph_matches_sequential(store):
    plan = {"company": "한미반도체", "event_type": "facility_investment", "topic": "", "counterparty": "", "announced_on": "", "scope": ""}
    llm = FakeLLM([("[조건]", json.dumps(plan, ensure_ascii=False))])
    a1 = SemiGraphAgent(store, llm)
    a2 = SemiGraphAgent(store, llm)
    a2._app = None  # langgraph 없이 같은 순서로 호출
    q = "한미반도체 시설투자는 모두 몇 건인가?"
    r1, r2 = a1.run(q), a2.run(q)
    assert r1["answer"] == r2["answer"] == "공시 2건" and r1["checks"]["ids_in_retrieved"]


def test_unreadable_question_falls_back_to_listing_not_guessing(agent):
    out = ask(agent, "한미반도체 시설투자는 어땠어?")
    assert out["intent"]["understood"] is False and out["answer"].startswith("질문의 의도를 해석하지 못해")


# ---------------------------------------------------------------- LLM 의도 보완(refine)
def _llm(intent: dict | str):
    plan = {"company": "한미반도체", "event_type": "facility_investment", "topic": "", "counterparty": "", "announced_on": "", "scope": ""}
    return FakeLLM([("[조건]", json.dumps(plan, ensure_ascii=False)), ("[의도]", intent if isinstance(intent, str) else json.dumps(intent))])


def test_llm_fills_only_the_parts_rules_could_not_read(store):
    llm = _llm({"select": "corrections", "pick": "", "outputs": ["ids"]})
    agent = SemiGraphAgent(store, llm)
    out = agent.run("한미반도체가 신규시설투자를 고쳐서 다시 낸 공시의 접수번호를 알려 주세요.")
    assert out["answer"] == "접수번호 F2" and out["intent_source"] == "rules+llm"  # '고쳐서'는 규칙이 못 읽어 LLM이 채움
    assert len(llm.prompts) == 2  # 칸 추출 + 의도


def test_clear_cues_are_never_overridden_by_llm(store):
    llm = _llm({"select": "all", "pick": "last", "outputs": ["sum"]})  # 일부러 틀린 값
    agent = SemiGraphAgent(store, llm)
    out = agent.run("한미반도체 신규시설투자의 정정공시는 몇 건이고 접수번호는?")
    assert out["answer"] == "정정공시 1건, 접수번호 F2" and out["intent_source"] == "rules"
    assert len(llm.prompts) == 1  # 규칙이 읽었으면 의도 LLM을 부르지 않는다


def test_llm_values_outside_the_allowed_list_are_ignored(store):
    llm = _llm({"select": "everything", "pick": "middle", "outputs": ["drop_table"]})
    agent = SemiGraphAgent(store, llm)
    out = agent.run("한미반도체가 신규시설투자를 고쳐서 다시 낸 공시는?")
    assert out["intent"]["select"] == "all" and out["intent"]["pick"] == ""  # 허용되지 않은 값은 무시하고 규칙의 기본값을 쓴다
    assert out["answer"] == "접수번호 F1, F2"


def test_llm_error_or_garbage_keeps_rule_result(store):
    for bad in ("not json", ""):
        agent = SemiGraphAgent(store, _llm(bad))
        out = agent.run("한미반도체가 신규시설투자를 고쳐서 다시 낸 공시의 접수번호를 알려 주세요.")
        assert out["answer"] == "접수번호 F1, F2"  # 규칙의 기본값(전부)으로 답하고, 보완 실패가 오류가 되지 않는다


def test_refine_path_same_with_and_without_langgraph(store):
    q = "한미반도체 신규시설투자 중 정정으로 바뀌지 않고 남은 공시는 몇 건인가?"
    llm = _llm({"select": "effective", "pick": "", "outputs": ["count"]})
    a1, a2 = SemiGraphAgent(store, llm), SemiGraphAgent(store, llm)
    a2._app = None
    assert a1.run(q)["answer"] == a2.run(q)["answer"] == "정정으로 대체되지 않은 유효 공시 1건"


def test_unchanged_by_correction_wording_means_effective_and_abstain_has_no_digits(store):
    from semigraph.agent.intent import derive_intent

    assert derive_intent("한미반도체 신규시설투자 공시 가운데 정정으로 바뀌지 않고 그대로 남은 공시는 몇 건인가?").select == "effective"
    out = SemiGraphAgent(store, None).run("한미반도체 신규시설투자 공시 중 2020-01-01에 낸 공시의 계약금액은?")
    assert not any(ch.isdigit() for ch in out["answer"].split("근거에 없음", 1)[-1])  # 숫자가 있으면 채점기가 정답 숫자로 읽을 수 있다


# ---------------------------------------------------------------- 서빙(API)
def test_api_ask_and_health(store):
    from fastapi.testclient import TestClient

    from semigraph.serve.api import create_app

    with TestClient(create_app(SemiGraphAgent(store, None), backend="csv")) as client:
        _check_api(client)


def test_sentence_is_display_only_and_keeps_answer(agent):
    """서술 문장(sentence)은 화면용이다. 채점에 쓰는 짧은 답(answer)은 그대로여야 한다."""
    out = ask(agent, "한미반도체 신규시설투자의 정정공시는 몇 건이고 접수번호는?")
    assert out["answer"] == "정정공시 1건, 접수번호 F2"
    assert out["sentence"] == "정정공시는 1건입니다. 접수번호는 F2입니다."
    assert ask(agent, "삼성전자 공급계약의 최초 공시(2025년 7월 28일)에서 계약상대는 어떻게 표기되었나?")["sentence"] == "계약상대는 글로벌 대형기업입니다."
    assert ask(agent, "한미반도체 신규시설투자의 최종 투자금액은?")["sentence"] == "투자금액은 44,555,485,000원입니다."
    out = ask(agent, "한미반도체가 현대자동차와 체결한 공급계약 공시가 있는가?")
    assert out["answer"].startswith("근거에 없음") and out["sentence"].startswith("조건에 맞는 공시를 근거에서 찾지 못했습니다")


def test_topic_particle_and_pairs_match_phrases(agent):
    from semigraph.agent.executor import _row_pairs, _row_phrases, _topic

    assert [_topic(w) for w in ("계약상대", "계약금액", "시작일", "접수번호", "기간")] == ["계약상대는", "계약금액은", "시작일은", "접수번호는", "기간은"]
    plan = {"company": "삼성전자", "event_type": "supply_contract", "topic": "", "counterparty": "", "announced_on": "", "scope": ""}
    outputs = {"field:counterparty", "field:amount", "field:start", "field:end", "field:announced_on"}
    rows = agent.store.find_events(**plan)
    assert rows
    for r in rows:  # 문장용 쌍과 기존 짧은 답의 항목이 어긋나면 안 된다
        assert [f"{k} {v}" for k, v in _row_pairs(r, outputs)] == _row_phrases(r, outputs)


def _check_api(client):
    page = client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"] and "SemiGraph" in page.text
    assert "__EXAMPLES__" not in page.text  # 예시 질문이 채워져 나가야 한다
    assert client.get("/health").json() == {"status": "ok", "backend": "csv", "llm": None}
    r = client.post("/ask", json={"question": "한미반도체 신규시설투자의 정정공시는 몇 건이고 접수번호는?"})
    body = r.json()
    assert r.status_code == 200 and body["answer"].startswith("정정공시") and body["seconds"] >= 0 and body["checks"]["ids_in_retrieved"]
    assert body["answer_sentence"] == "정정공시는 1건입니다. 접수번호는 F2입니다."
    assert client.post("/ask", json={"question": ""}).status_code == 422
    assert client.post("/ask", json={"question": "가" * 501}).status_code == 422


# ---- S3 백엔드(Lambda용): 내려받기와 환경변수 경로 ----
class FakeS3:
    """boto3 클라이언트 대역. download_file(bucket, key, filename)만 흉내 낸다."""

    def __init__(self, files: dict[str, bytes]):
        self.files, self.calls = files, []

    def download_file(self, bucket, key, filename):
        self.calls.append((bucket, key))
        if key not in self.files:
            raise KeyError(key)
        Path(filename).write_bytes(self.files[key])


def _graph_files(store_dir):
    from semigraph.serve.s3_graph import REQUIRED_FILES

    return {f"graph/{n}": (Path(store_dir) / n).read_bytes() for n in REQUIRED_FILES}


def test_s3_required_files_match_csv_store(tmp_path, monkeypatch):
    """REQUIRED_FILES가 CsvGraphStore가 실제로 여는 파일과 같아야 한다(목록이 어긋나면 Lambda에서만 깨진다)."""
    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    opened = []
    real = CsvGraphStore.__init__.__globals__["read_csv"]
    monkeypatch.setitem(CsvGraphStore.__init__.__globals__, "read_csv", lambda p: (opened.append(Path(p).name), real(p))[1])
    CsvGraphStore(paths.graph_dir)
    from semigraph.serve.s3_graph import REQUIRED_FILES

    assert sorted(opened) == sorted(REQUIRED_FILES)


def test_s3_download_and_agent_answers_same(tmp_path, monkeypatch):
    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    fake = FakeS3(_graph_files(paths.graph_dir))
    from semigraph.serve.s3_graph import download_graph, graph_dir_from_env

    out = download_graph("b", "graph/", tmp_path / "dl", fake)
    assert out == tmp_path / "dl" and len(fake.calls) == 8 and all(c[0] == "b" for c in fake.calls)
    q = "한미반도체 신규시설투자의 정정공시는 몇 건이고 접수번호는?"
    assert SemiGraphAgent(CsvGraphStore(out), None).run(q)["answer"] == SemiGraphAgent(CsvGraphStore(paths.graph_dir), None).run(q)["answer"]
    monkeypatch.setenv("SEMIGRAPH_S3_BUCKET", "b")
    monkeypatch.setenv("SEMIGRAPH_S3_CACHE", str(tmp_path / "cache"))
    assert graph_dir_from_env(fake) == tmp_path / "cache" and (tmp_path / "cache" / "event.csv").exists()


def test_s3_missing_file_and_empty_bucket(tmp_path):
    from semigraph.errors import SemigraphError
    from semigraph.serve.s3_graph import download_graph

    with pytest.raises(SemigraphError, match="event.csv"):
        download_graph("b", "graph", tmp_path / "x", FakeS3({}))
    with pytest.raises(SemigraphError, match="BUCKET"):
        download_graph("", "graph", tmp_path / "y", FakeS3({}))


def test_build_agent_s3_backend(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from semigraph.serve import api, s3_graph

    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    fake = FakeS3(_graph_files(paths.graph_dir))
    monkeypatch.setattr(s3_graph, "_client", lambda: fake)
    for k, v in {"SEMIGRAPH_BACKEND": "s3", "SEMIGRAPH_USE_LLM": "0", "SEMIGRAPH_S3_BUCKET": "b", "SEMIGRAPH_S3_CACHE": str(tmp_path / "c")}.items():
        monkeypatch.setenv(k, v)
    with TestClient(api.create_app()) as client:
        body = client.post("/ask", json={"question": "한미반도체 신규시설투자의 정정공시는 몇 건이고 접수번호는?"}).json()
        assert client.get("/health").json()["backend"] == "s3" and body["answer"].startswith("정정공시")
