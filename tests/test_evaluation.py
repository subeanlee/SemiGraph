"""평가 코드 시험: 채점, 골든셋-채점 정답 일치, 그래프 조회, 에이전트(가짜 LLM), 말뭉치·인덱스."""

import json
from pathlib import Path

import pytest
from test_graph import TOPICS, _setup

from semigraph.evaluation import runner, scoring
from semigraph.evaluation.corpus import build_chunks, split_text
from semigraph.evaluation.graphstore import CsvGraphStore
from semigraph.evaluation.graphtools import retrieve
from semigraph.evaluation.llm import FakeLLM, parse_json
from semigraph.evaluation.systems import GraphAgent, Rag
from semigraph.graph import build_graph, write_graph


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")


EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


# ---------------------------------------------------------------- 채점
def test_number_parsing_handles_commas_korean_units_and_decimals():
    assert scoring.has_number("계약금액은 24,480,000,000원", 24_480_000_000)
    assert scoring.has_number("약 244억 8천만원", 24_480_000_000)
    assert scoring.has_number("22.76조원", 22_760_000_000_000)
    assert scoring.has_number("비율 10.32%", 10.32)
    assert not scoring.has_number("24,480,000,001원", 24_480_000_000)
    assert scoring.numbers_in("접수번호 20260608800436 금액 5건") == [5.0]  # 14자리 접수번호는 숫자로 읽지 않는다


def test_dates_ids_and_counts():
    assert scoring.dates_in("2026년 9월 2일, 2025.05.27, 2025-01-17") == {"2026-09-02", "2025-05-27", "2025-01-17"}
    assert scoring.ids_in("20260706000403, 20260710000008 및 20260706000403") == ["20260706000403", "20260710000008"]
    assert scoring.counts_in("총 2건, 유효 1건") == [2, 1]
    assert scoring.f1(["a", "b"], ["a", "c"]) == 0.5


def test_check_kinds():
    chk = scoring._check
    assert chk("id_sequence", {"value": ["1" * 14, "2" * 14]}, f"{'1' * 14} → {'2' * 14}")[0]
    assert not chk("id_sequence", {"value": ["1" * 14, "2" * 14]}, f"{'2' * 14} → {'1' * 14}")[0]
    assert chk("count_by_company", {"value": {"SK하이닉스": 4, "삼성전자": 0}}, "SK하이닉스 4건")[0]  # 말하지 않은 0건은 맞는 것으로 본다
    assert not chk("count_by_company", {"value": {"SK하이닉스": 4, "삼성전자": 0}}, "SK하이닉스 4건, 삼성전자 1건")[0]
    assert chk("absent", {}, "근거에 없음")[0] and not chk("absent", {}, "한미반도체와 현대자동차는 100원 계약")[0]
    assert chk("mismatch", {}, "계산값 12.06%로 불일치")[0]
    ok = chk("id_set", {"value": ["1" * 14], "ignore": ["2" * 14]}, f"{'1' * 14} (원공시 {'2' * 14})")
    assert ok[0]


def test_score_answer_separates_retrieval_from_generation_errors():
    checks = [{"kind": "number", "value": 100}]
    s = scoring.score_answer(checks, ["1" * 14], "답은 200", [], ["1" * 14])
    assert not s.correct and s.retrieved_ok and not s.cite_ok  # 검색은 맞고 생성이 틀린 경우
    s = scoring.score_answer(checks, ["1" * 14], "답은 100", ["1" * 14], [])
    assert s.correct and s.cite_ok and not s.retrieved_ok
    s = scoring.score_answer([{"kind": "absent"}], [], "현대자동차와 10억원 계약", [], [])
    assert s.hallucinated is True


def test_strict_score_excludes_lucky_guesses():
    q = {"checks": [{"kind": "counts_include", "value": [2]}], "must_cite": ["1" * 14, "2" * 14]}
    guess = scoring.score_answer(q["checks"], q["must_cite"], "2건", [], [])  # 근거 없이 흔한 숫자를 찍어 맞힘
    grounded = scoring.score_answer(q["checks"], q["must_cite"], "2건", ["1" * 14, "2" * 14], ["1" * 14, "2" * 14])
    assert guess.correct and guess.cite_ok is False and grounded.correct and grounded.cite_ok
    recs = [
        {"q_id": "A", "type": "t", "system": "s", "seconds": 1.0, "score": guess},
        {"q_id": "B", "type": "t", "system": "s", "seconds": 1.0, "score": grounded},
    ]
    s = runner.summarize(recs)
    assert s["correct"] == 2 and s["strict"] == 1


def test_every_golden_question_passes_its_own_gold_answer():
    """채점 정답 파일(scoring_spec_v1.json)이 동결된 골든셋 CSV의 정답 문장과 어긋나지 않는지 확인한다."""
    import csv

    with open(EVAL_DIR / "golden_set_v1.csv", encoding="utf-8-sig", newline="") as f:
        gold = {r["q_id"]: r for r in csv.DictReader(f)}
    questions = runner.load_questions(EVAL_DIR, "golden")
    assert len(questions) == 20
    for q in questions:
        row = gold[q["q_id"]]
        ids = [x for x in row["gold_event_ids"].split("|") if x.isdigit()]
        s = scoring.score_answer(q["checks"], q["must_cite"], row["gold_answer"], ids, ids)
        assert s.correct, (q["q_id"], s.details)


def test_wrong_answers_fail_for_key_questions():
    q = {x["q_id"]: x for x in runner.load_questions(EVAL_DIR, "golden")}
    sc = lambda qid, text: scoring.score_answer(q[qid]["checks"], q[qid]["must_cite"], text, [], []).correct  # noqa: E731
    assert not sc("G10", "3건, 합계 55,417,500,000원")  # 정정·누락을 놓친 흔한 오답
    assert not sc("G16", "20261130800418, 20260114800028, 20251117800179")  # 6건 중 3건만
    assert not sc("G17", "SK하이닉스 4건, DB하이텍 1건, 삼성전자 1건")
    assert not sc("G19", "한미반도체는 현대자동차와 2026-01-01에 100억원 계약")
    assert not sc("G09", "20250520900431 → 20250430900630 → 20250331903369 → 20241213901216")  # 순서 뒤집힘


# ---------------------------------------------------------------- 그래프 조회
@pytest.fixture()
def store(tmp_path):
    paths, companies = _setup(tmp_path)
    write_graph(build_graph(paths, companies, TOPICS, tmp_path / "none.csv"), paths)
    return CsvGraphStore(paths.graph_dir)


def test_csv_store_filters_and_marks_superseded(store):
    rows = store.find_events(company="한미반도체", event_type="facility_investment")
    assert [r["event_id"] for r in rows] == ["F1", "F2"]
    assert rows[0]["superseded_by"] == "F2" and rows[1]["is_correction"] and rows[1]["corrects"] == ["F1"]
    assert rows[1]["amount_krw"] == 44_555_485_000
    assert [r["event_id"] for r in store.find_events(counterparty="삼성전기")] == ["E2"]
    assert store.find_events(company="한미반도체", event_type="supply_contract", counterparty="현대자동차") == []
    assert [r["event_id"] for r in store.find_events(company="에스케이하이닉스", event_type="capital_increase", scope="self")] == ["CI0", "CI1"]
    assert [r["event_id"] for r in store.find_events(announced_on="2025-07-28")] == ["S1"]


def test_retrieve_text_has_aggregates_and_empty_case_hint(store):
    text, ids = retrieve(store, {"company": "한미반도체", "event_type": "facility_investment"})
    assert "전체 2건(정정으로 대체된 원공시를 뺀 건수 1건)" in text and "구분: 원공시(정정으로 F2에 대체됨)" in text
    assert "정정공시 접수번호: F2" in text and "정정으로 대체된 원공시 접수번호: F1" in text and "구분: 정정공시(정정대상 F1)" in text
    assert ids == ["F1", "F2"]
    text, ids = retrieve(store, {"company": "한미반도체", "event_type": "supply_contract", "counterparty": "현대자동차"})
    assert "→ 0건 (같은 기업·유형 전체" in text and ids == []
    assert "정정공시" not in retrieve(store, {"company": "한미반도체", "event_type": "supply_contract"})[0].split("\n")[0]
    text, ids = retrieve(store, {"company": "에스케이하이닉스", "event_type": "capital_increase"})
    assert "대체되지 않은" not in text and len(ids) == 5  # 금액이 없는 유형은 합계를 붙이지 않는다(본인 2건 + 종속회사 3건)


# ---------------------------------------------------------------- 에이전트
def _fake_llm(plan: dict, answer: dict) -> FakeLLM:
    return FakeLLM([("[조건]", json.dumps(plan, ensure_ascii=False)), ("[답]", json.dumps(answer, ensure_ascii=False))])


PLAN = {"company": "한미반도체", "event_type": "facility_investment", "topic": "", "counterparty": "", "announced_on": "", "scope": ""}


@pytest.mark.parametrize("use_langgraph", [True, False])
def test_graph_agent_plans_retrieves_answers_and_drops_invented_citations(store, use_langgraph):
    llm = _fake_llm(PLAN, {"answer": "44,555,485,000원", "cited": ["F2", "99999999999999"]})
    agent = GraphAgent(llm, store)
    if not use_langgraph:
        agent._app = None
    out = agent.run("한미반도체 시설투자 금액은?")
    assert out["plan"]["event_type"] == "facility_investment"
    assert out["retrieved_ids"] == ["F1", "F2"]
    assert out["cited"] == ["F2"]  # 조회 결과에 없는 접수번호는 지어낸 것이라 뺀다
    assert out["answer"] == "44,555,485,000원" and not out["format_error"]
    assert "[F1]" in llm.prompts[-1] and "한미반도체 시설투자 금액은?" in llm.prompts[-1]


def test_graph_agent_survives_malformed_model_output(store):
    llm = FakeLLM([], default="이건 JSON이 아님")
    out = GraphAgent(llm, store).run("아무 질문")
    assert out["format_error"] is True and out["answer"] == "" and out["plan"]["company"] == ""


class _FakeRetriever:
    def search(self, question, k=4):
        return [{"rcept_no": "R1", "text": "[접수번호 R1] 본문 하나"}, {"rcept_no": "R1", "text": "본문 둘"}, {"rcept_no": "R2", "text": "본문 셋"}]


def test_rag_system_uses_retrieved_chunks_as_evidence():
    llm = FakeLLM([("[답]", '{"answer": "x", "cited": ["R1"]}')])
    out = Rag(llm, _FakeRetriever(), k=3).run("질문")
    assert out["retrieved_ids"] == ["R1", "R2"] and out["cited"] == ["R1"]
    assert "본문 둘" in llm.prompts[-1]


def test_ollama_llm_warns_when_prompt_may_be_truncated(monkeypatch, capsys):
    import io
    import urllib.request

    from semigraph.evaluation.llm import OllamaLLM

    def fake_urlopen(req, timeout=0):
        return io.BytesIO(json.dumps({"response": "{}", "prompt_eval_count": calls.pop(0), "eval_count": 100}).encode())

    calls = [4090, 3900, 4000]
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    llm = OllamaLLM(model="m", num_ctx=4096)
    assert llm.complete("x", max_tokens=300) == "{}"
    assert llm.truncated == 1 and llm.max_prompt_tokens == 4090 and "잘렸을 수" in capsys.readouterr().err
    llm.complete("x", max_tokens=300)  # 3900+100 < 4096: 경고 없음
    assert llm.truncated == 1
    llm.complete("x", max_tokens=300)  # 4000+100 >= 4096: 생성까지 합치면 넘는다
    assert llm.truncated == 2


def test_rag_shots_use_chunk_format_and_same_facts_as_graph_shots():
    from semigraph.evaluation import prompts

    g, r = prompts.answer_prompt("질문", "E"), prompts.answer_prompt("질문", "E", style="rag")
    assert "구분: 원공시" in g and "구분: 원공시" not in r
    assert "[접수번호 20000101000001 | 가나전자 | 단일판매ㆍ공급계약체결 | 공시일 20000110]" in r  # corpus.header와 같은 형식
    # 같은 질문, 같은 정답
    for _, q, out in prompts._SHOTS:
        assert q in r and json.dumps(out, ensure_ascii=False) in r
    assert [q for _, q, _ in prompts._SHOTS] == [q for _, q, _ in prompts._RAG_SHOTS]
    assert g.split("[근거]")[0] == r.split("[근거]")[0]  # 지시문·규칙은 같다


def test_rag_system_uses_rag_shots():
    llm = FakeLLM([("[답]", '{"answer": "x", "cited": []}')])
    Rag(llm, _FakeRetriever(), k=3).run("질문")
    assert "구분: 원공시" not in llm.prompts[-1] and "[접수번호 20000101000001 | 가나전자" in llm.prompts[-1]


def _mini_project(tmp_path):
    pkg, ev, data, idx = tmp_path / "pkg", tmp_path / "eval", tmp_path / "data", tmp_path / "eval" / "index"
    for d in (pkg, ev, data / "processed" / "graph", idx):
        d.mkdir(parents=True, exist_ok=True)
    (pkg / "prompts.py").write_text("A = 1\n", encoding="utf-8")
    (ev / "golden_set_v1.csv").write_text("q\n", encoding="utf-8")
    (data / "processed" / "graph" / "event.csv").write_text("id\n", encoding="utf-8")
    (idx / "chunks.jsonl").write_text("{}\n", encoding="utf-8")
    return pkg, ev, data, idx


def test_freeze_detects_changes_and_refuses_overwrite(tmp_path):
    from semigraph.errors import SemigraphError
    from semigraph.evaluation import freeze

    pkg, ev, data, idx = _mini_project(tmp_path)
    dest = freeze.freeze("v1", ev, data, idx, package_dir=pkg)
    assert (dest / "evaluation" / "prompts.py").exists() and "참조" in (dest / "MANIFEST.txt").read_text(encoding="utf-8")
    assert freeze.check("v1", ev, data, idx, package_dir=pkg) == []
    fp = freeze.fingerprint(ev, pkg)
    (pkg / "prompts.py").write_text("A = 2\n", encoding="utf-8")  # 프롬프트 수정
    (data / "processed" / "graph" / "event.csv").write_text("id\n1\n", encoding="utf-8")  # 데이터 수정
    (pkg / "new.py").write_text("", encoding="utf-8")
    diffs = freeze.check("v1", ev, data, idx, package_dir=pkg)
    assert {"바뀜: evaluation/prompts.py", "바뀜: graph/event.csv", "추가됨: evaluation/new.py"} <= set(diffs)
    assert freeze.fingerprint(ev, pkg) != fp
    with pytest.raises(SemigraphError):
        freeze.assert_frozen("v1", ev, data, idx, package_dir=pkg)
    with pytest.raises(SemigraphError):
        freeze.freeze("v1", ev, data, idx, package_dir=pkg)  # 같은 태그는 덮어쓰지 못한다
    with pytest.raises(SemigraphError):
        freeze.read_manifest("v9", ev)
    freeze.unlock(dest)


def test_report_warns_when_runs_have_different_code_fingerprints():
    from semigraph.evaluation.__main__ import run_conditions

    same = [{"system": "rag", "code_fp": "abc", "llm": "ollama:m"}, {"system": "graph", "code_fp": "abc", "llm": "ollama:m"}]
    assert "모든 실행이 같은 버전" in run_conditions(same)
    mixed = [{"system": "rag", "code_fp": "abc", "llm": "m"}, {"system": "graph", "code_fp": "def", "llm": "m"}]
    assert "경고" in run_conditions(mixed)


def test_golden_run_requires_frozen_tag(tmp_path):
    from semigraph.evaluation.__main__ import main

    assert main(["--eval-dir", str(EVAL_DIR), "run", "--system", "closed", "--set", "golden"]) == 1


def test_prompt_length_verdict_and_per_question_tokens(tmp_path):
    from semigraph.evaluation.lengths import token_ratio, verdict

    ratio = token_ratio(5000, 3500)
    assert "여유" in verdict(3000, ratio) and "빠듯" in verdict(5200, ratio) and "넘칠" in verdict(6200, ratio)
    with pytest.raises(ValueError):
        token_ratio(0, 10)

    class Dummy:  # 질문마다 입력 토큰 최댓값을 기록하는지(모델 대신 가짜 llm)
        name = "d"

        def __init__(self):
            self.window_max = 0
            self.llm = self

        def run(self, question):
            self.window_max = max(self.window_max, 100 if "긴" in question else 10)
            return {"answer": "x", "cited": [], "retrieved_ids": [], "evidence": "", "raw": "", "format_error": False}

    qs = [{"q_id": "A", "question": "긴 질문"}, {"q_id": "B", "question": "짧은 질문"}]
    recs = runner.run_questions(Dummy(), qs, tmp_path / "r.jsonl", log=lambda *_: None)
    assert [r["prompt_tokens"] for r in recs] == [100, 10]  # 앞 질문의 값이 다음 질문으로 새지 않는다


def test_parse_json_takes_first_object():
    assert parse_json('앞말 {"a": {"b": 1}} 뒷말') == {"a": {"b": 1}}
    assert parse_json("없음") == {} and parse_json('{"a": ') == {}


# ---------------------------------------------------------------- 말뭉치·인덱스·실행기
def test_chunks_carry_receipt_header_and_overlap(tmp_path):
    from semigraph.settings import DataPaths

    paths = DataPaths(tmp_path / "data")
    meta = {"name": "한미반도체", "rcept_no": "R1", "report_nm": "단일판매ㆍ공급계약체결", "rcept_dt": "20260608", "category": "event"}
    reg = dict(meta, rcept_no="S1", report_nm="[기재정정]증권신고서(분할)       ", text="다" * 600, section="s")
    write_jsonl(paths.sections_jsonl, [dict(meta, section="s", text="가" * 1200), dict(meta, rcept_no="P1", category="periodic", text="나"), reg])
    chunks = build_chunks(paths)
    assert {c["rcept_no"] for c in chunks} == {"R1"}  # 정기보고서와 증권신고서는 제외
    assert {c["rcept_no"] for c in build_chunks(paths, include_registration=True)} == {"R1", "S1"}
    assert {c["report_nm"] for c in build_chunks(paths, include_registration=True)} >= {"[기재정정]증권신고서(분할)"}
    assert len(chunks) >= 3 and chunks[0]["text"].startswith("[접수번호 R1 | 한미반도체 |")
    assert len(split_text("가" * 500)) == 1 and len(split_text("")) == 0


def test_retriever_uses_precomputed_query_vectors(tmp_path):
    np = pytest.importorskip("numpy")
    faiss = pytest.importorskip("faiss")
    vecs = np.eye(3, dtype="float32")
    index = faiss.IndexFlatIP(3)
    index.add(vecs)
    faiss.write_index(index, str(tmp_path / "faiss.index"))
    chunks = [{"chunk_id": f"R{i}#0", "rcept_no": f"R{i}", "text": f"t{i}"} for i in range(3)]
    (tmp_path / "chunks.jsonl").write_text("\n".join(json.dumps(c) for c in chunks), encoding="utf-8")
    np.save(tmp_path / "queries.npy", np.array([[0, 1, 0]], dtype="float32"))
    (tmp_path / "queries.json").write_text(json.dumps({"model": "m", "texts": ["질문1"]}), encoding="utf-8")
    from semigraph.evaluation.index import Retriever

    hit = Retriever(tmp_path).search("질문1", k=1)
    assert hit[0]["rcept_no"] == "R1"  # 모델을 올리지 않고 저장된 질문 벡터로 검색한다
    strict = Retriever(tmp_path, allow_encode=False)
    assert strict.has("질문1") and not strict.has("다른 질문")
    from semigraph.errors import SemigraphError

    with pytest.raises(SemigraphError, match="인덱스에 없는 질문"):
        strict.search("다른 질문")  # 8GB에서는 임베딩 모델을 올리지 않고 멈춘다


def test_run_score_and_report_end_to_end(store, tmp_path):
    dev = runner.load_questions(EVAL_DIR, "dev")
    assert len(dev) == 6
    plan = dict(PLAN, event_type="trading_halt", company="리노공업")
    llm = _fake_llm(plan, {"answer": "2건", "cited": []})
    system = GraphAgent(llm, store)
    recs = runner.run_questions(system, dev[:1], tmp_path / "run.jsonl", log=lambda *_: None)
    scored = runner.score_run(recs, dev[:1])
    assert scored[0]["q_id"] == "D1" and scored[0]["score"].correct and recs[0]["cjk"] is False
    text = runner.report_markdown({"graph": scored}, "시험")
    assert "| graph | 1/1 | 1/1 |" in text and "| D1 |" in text
    assert "D1 O" in runner.detail_markdown(scored, recs)
