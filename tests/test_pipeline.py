import json

from semigraph import pipeline
from semigraph.io_utils import read_csv, read_jsonl


def run_all(settings, client, only="SK하이닉스"):
    from dataclasses import replace

    s = replace(settings, only=only)
    pipeline.run_master(replace(settings, only=""), client)
    pipeline.run_list(s, client)
    pipeline.run_fin(s, client)
    pipeline.run_docs(s, client)
    pipeline.run_sections(s)
    pipeline.run_qa(s)
    return s


def test_end_to_end(settings, client):
    s = run_all(settings, client)
    paths = s.paths

    status = {r["name"]: r["status"] for r in read_csv(paths.companies_resolved)}
    assert status == {"SK하이닉스": "OK", "한미반도체": "OK", "없는회사": "UNRESOLVED"}

    assert len(read_csv(paths.filings_csv)) == 9  # 2페이지 합산
    targets = read_csv(paths.target_docs_csv)
    assert {t["category"] for t in targets} == {"periodic", "event"}
    assert len(targets) == 5  # 정기 3 + 이벤트 2

    metrics = {(r["year"], r["metric"]): r["value"] for r in read_csv(paths.metrics_csv)}
    assert metrics[("2025", "revenue")] == "500" and ("2023", "revenue") not in metrics  # 013 → 없음 처리

    sections = read_jsonl(paths.sections_jsonl)
    event_secs = [r for r in sections if r["category"] == "event"]
    assert {r["section"] for r in event_secs} == {"공시본문"}
    assert all(r["source_url"].endswith(r["rcept_no"]) for r in sections)

    report = paths.qa_report_md.read_text(encoding="utf-8")
    assert "정기보고서 섹션 파싱 성공: **3/3**" in report
    assert "점검 대상 2건 중 확인 필요 **0건**" in report  # 2024·2025, 자산=부채+자본 통과


def test_second_run_uses_cache(settings, client):
    s = run_all(settings, client)
    before = len(client.calls)
    pipeline.run_list(s, client)
    pipeline.run_fin(s, client)
    pipeline.run_docs(s, client)
    assert len(client.calls) == before  # raw가 있으면 API를 다시 부르지 않음


def test_events_can_be_disabled(settings, client):
    from dataclasses import replace

    s = replace(settings, only="SK하이닉스", max_events=0)
    pipeline.run_master(replace(settings, only=""), client)
    pipeline.run_list(s, client)
    assert {t["category"] for t in read_csv(s.paths.target_docs_csv)} == {"periodic"}


def test_qa_flags_broken_metrics(settings, client, tmp_path):
    s = run_all(settings, client)
    rows = read_csv(s.paths.metrics_csv)
    for r in rows:
        if r["metric"] == "total_equity" and r["year"] == "2025":
            r["value"] = "999"  # 항등식 위반 주입
    from semigraph.dart.financials import METRIC_FIELDS
    from semigraph.io_utils import write_csv
    from semigraph.qa import build_qa_report

    write_csv(s.paths.metrics_csv, rows, METRIC_FIELDS)
    assert "불일치" in build_qa_report(s.paths)


def test_qa_flags_short_section(settings, client):
    s = run_all(settings, client)
    records = read_jsonl(s.paths.sections_jsonl)
    for r in records:
        if r["section"] == "원재료 및 생산설비":
            r["n_chars"] = 5
    s.paths.sections_jsonl.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
    from semigraph.qa import build_qa_report

    report = build_qa_report(s.paths, min_chars=20)
    assert "짧음 원재료 및 생산설비(5자)" in report
    assert "짧음 사업의 개요" not in report


def test_fin_falls_back_to_ofs(settings, client):
    """연결(CFS) 013이면 별도(OFS)로 대체하고 fs_div에 기록한다. 재실행은 캐시만 쓴다."""
    from dataclasses import replace

    orig = client.get_json

    def get_json(path, **params):
        if path == "fnlttSinglAcntAll.json" and params["fs_div"] == "CFS":
            client.calls.append((path, params))
            return {"status": "013", "message": "no data"}
        return orig(path, **params)

    client.get_json = get_json
    s = replace(settings, only="SK하이닉스")
    pipeline.run_master(replace(settings, only=""), client)
    pipeline.run_fin(s, client)
    rows = read_csv(s.paths.metrics_csv)
    assert rows and {r["fs_div"] for r in rows} == {"OFS"}
    from semigraph.qa import build_qa_report

    report = build_qa_report(s.paths)
    assert "별도(OFS) 기준으로 대체된 기업: SK하이닉스" in report
    before = len(client.calls)
    pipeline.run_fin(s, client)
    assert len(client.calls) == before


def test_sample_extracts_clipped_text(settings, client):
    from dataclasses import replace

    s = replace(run_all(settings, client), sample_chars=30)
    pipeline.run_sample(s)
    text = s.paths.samples_md.read_text(encoding="utf-8")
    assert "## SK하이닉스" in text
    assert "A사" in text  # customer_hint 표
    assert "1,000,000,000" in text  # 수시공시 표
    assert "이하 생략" in text


def test_graph_command_runs_after_events(settings, client):
    s = run_all(settings, client)
    pipeline.run_events(s)
    pipeline.run_graph(s)
    assert (s.paths.graph_dir / "load.cypher").exists() and (s.paths.graph_dir / "event.csv").exists()
    assert (s.paths.graph_dir / "graph_report.md").exists() and s.paths.review_csv.exists()


def test_default_event_cap_does_not_silently_drop_old_filings():
    # 기업당 10건 상한 때문에 한미반도체·SK하이닉스의 오래된 공급계약이 빠진 적이 있다 (DART 검색과 대조해 발견)
    from semigraph.dart.filings import select_events
    from semigraph.settings import DEFAULT_MAX_EVENTS

    filings = [{"report_nm": "단일판매ㆍ공급계약체결", "rcept_dt": f"2025{m:02d}01", "rcept_no": f"2025{m:02d}01{n:06d}"}
               for m in range(1, 13) for n in range(3)]  # fmt: skip
    assert len(select_events(filings, DEFAULT_MAX_EVENTS)) == len(filings) == 36
    assert len(select_events(filings, 10)) == 10


def test_attachment_only_corrections_are_not_collected():
    # [첨부정정]은 첨부서류만 고친 공시라 DART가 본문 파일을 주지 않는다 (하나마이크론 20250530000945, status 014)
    from semigraph.dart.filings import select_events, select_targets

    filings = [
        {"report_nm": "주요사항보고서(회사분할결정)", "rcept_dt": "20250117", "rcept_no": "20250117000532"},
        {"report_nm": "[첨부정정]주요사항보고서(회사분할결정)", "rcept_dt": "20250530", "rcept_no": "20250530000945"},
        {"report_nm": "분기보고서 (2025.03)", "rcept_dt": "20250515", "rcept_no": "20250515000100"},
        {"report_nm": "[첨부정정]분기보고서 (2025.03)", "rcept_dt": "20250530", "rcept_no": "20250530000946"},
    ]
    assert [f["rcept_no"] for f in select_events(filings, 200)] == ["20250117000532"]
    assert [f["rcept_no"] for f in select_targets(filings)] == ["20250515000100"]
