"""수집 파이프라인 단계. 각 run_* 함수는 입력 파일을 읽고 data/ 아래에 결과를 쓴다.

단계 순서: master → list → fin → docs → sections → qa. raw는 한 번 받으면 재사용하므로 재실행해도 안전하다.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from semigraph.dart.client import DartClient
from semigraph.dart.documents import download_documents
from semigraph.dart.filings import classify, fetch_filings, select_events, select_targets
from semigraph.dart.financials import FS_DIVS, METRIC_FIELDS, extract_metrics, fetch_financials
from semigraph.dart.master import load_corp_codes, resolve_companies
from semigraph.errors import SemigraphError
from semigraph.events import extract_event
from semigraph.graph import build_graph, graph_report, write_graph
from semigraph.io_utils import filter_by_names, read_csv, read_json, read_jsonl, write_csv, write_json
from semigraph.parsing.report import parse_report
from semigraph.qa import build_qa_report
from semigraph.sample import build_samples
from semigraph.settings import DEFAULT_SAMPLE_COMPANIES, Settings

log = logging.getLogger(__name__)

FILING_FIELDS = ("name", "corp_code", "rcept_no", "report_nm", "rcept_dt", "flr_nm", "category")
RESOLVED_FIELDS = ("name", "role", "corp_code", "stock_code", "corp_name", "status")


def run_master(settings: Settings, client: DartClient) -> None:
    corps = load_corp_codes(client, settings.paths)
    companies = filter_by_names(read_csv(settings.companies_csv), settings.only)
    resolved = resolve_companies(companies, corps)
    for r in resolved:
        if r["status"] == "OK":
            log.info(
                "[OK] %s -> %s corp_code=%s stock_code=%s",
                r["name"],
                r["corp_name"],
                r["corp_code"],
                r["stock_code"],
            )
        else:
            log.warning("[확인 필요] %s: %s. 유사 후보: %s", r["name"], r["status"], r["corp_name"])
    write_csv(settings.paths.companies_resolved, resolved, RESOLVED_FIELDS)
    if any(r["status"] != "OK" for r in resolved):
        log.warning("config/companies.csv의 aliases 또는 stock_code 열을 채운 뒤 다시 실행하세요.")
    log.info("종목코드/기업명이 의도한 회사가 맞는지 눈으로 확인하세요.")


def _resolved(settings: Settings) -> list[dict]:
    path = settings.paths.companies_resolved
    if not path.exists():
        raise SemigraphError("먼저 master 단계를 실행하세요.")
    rows = [r for r in read_csv(path) if r["status"] == "OK"]
    return filter_by_names(rows, settings.only)


def run_list(settings: Settings, client: DartClient) -> None:
    paths = settings.paths
    all_filings: list[dict] = []
    targets: list[dict] = []
    for co in _resolved(settings):
        raw = paths.filings_raw(co["corp_code"])
        if raw.exists():
            items = read_json(raw)
        else:
            items = fetch_filings(client, co["corp_code"], settings.since, settings.until)
            write_json(raw, items)
        for item in items:
            item["name"], item["category"] = co["name"], classify(item["report_nm"])
        picked = select_targets(items, settings.annual_reports) + select_events(items, settings.max_events)
        targets += [dict(p, name=co["name"], category=classify(p["report_nm"])) for p in picked]
        all_filings += items
        counts = {c: sum(1 for i in items if i["category"] == c) for c in ("periodic", "event", "other")}
        log.info("%s: 공시 %d건 %s -> 원문 수집 대상 %d건", co["name"], len(items), counts, len(picked))
        if 0 < settings.max_events < counts["event"]:
            log.warning(
                "%s: 수시공시 후보 %d건 중 최근 %d건만 선택했다. 오래된 공시가 빠지므로 --max-events를 늘리세요",
                co["name"],
                counts["event"],
                settings.max_events,
            )
    write_csv(paths.filings_csv, all_filings, FILING_FIELDS)
    write_csv(paths.target_docs_csv, targets, FILING_FIELDS)
    log.info("-> %s (대상 목록을 눈으로 확인하세요)", paths.target_docs_csv)


def _load_fin(settings: Settings, client: DartClient, co: dict, year: int, fs_div: str) -> dict:
    raw = settings.paths.fin_raw(co["corp_code"], year, fs_div)
    if raw.exists():
        return read_json(raw)
    data = fetch_financials(client, co["corp_code"], year, fs_div)
    write_json(raw, data)
    return data


def run_fin(settings: Settings, client: DartClient) -> None:
    """사업연도별 핵심 지표 추출. 연결(CFS)에 데이터가 없으면 별도(OFS)로 대체하고 fs_div에 기록한다."""
    paths = settings.paths
    metrics: list[dict] = []
    for co in _resolved(settings):
        for year in settings.years:
            found: list[dict] = []
            statuses = []
            for fs_div in FS_DIVS:
                data = _load_fin(settings, client, co, year, fs_div)
                found = extract_metrics(data.get("list", []), co["corp_code"], co["name"], year, fs_div)
                statuses.append(f"{fs_div}={data.get('status')}")
                if found:
                    if fs_div != FS_DIVS[0]:
                        log.info("%s %s: 연결 데이터 없음 -> 별도(%s) 사용", co["name"], year, fs_div)
                    break
            metrics += found
            if not found:
                log.warning("%s %s: 재무 데이터 없음(%s)", co["name"], year, ", ".join(statuses))
    write_csv(paths.metrics_csv, metrics, METRIC_FIELDS)
    log.info("Metric %d개 -> %s", len(metrics), paths.metrics_csv)


def _targets(settings: Settings) -> list[dict]:
    path = settings.paths.target_docs_csv
    if not path.exists():
        raise SemigraphError("먼저 list 단계를 실행하세요.")
    return filter_by_names(read_csv(path), settings.only)


def run_docs(settings: Settings, client: DartClient) -> None:
    failed = download_documents(client, settings.paths, _targets(settings))
    if failed:
        log.warning("다운로드 실패 %d건: %s", len(failed), ", ".join(failed))


def run_sections(settings: Settings) -> None:
    paths = settings.paths
    paths.processed.mkdir(parents=True, exist_ok=True)
    with (
        open(paths.sections_jsonl, "w", encoding="utf-8") as fs,
        open(paths.tables_jsonl, "w", encoding="utf-8") as ft,
    ):
        for t in _targets(settings):
            zip_path = paths.doc_zip(t["corp_code"], t["rcept_no"])
            if not zip_path.exists():
                log.warning("%s %s: 원문 없음(docs 단계 확인)", t["name"], t["rcept_no"])
                continue
            category = t.get("category") or "periodic"
            parsed = parse_report(zip_path.read_bytes(), category)
            meta = {
                "name": t["name"],
                "corp_code": t["corp_code"],
                "rcept_no": t["rcept_no"],
                "report_nm": t["report_nm"],
                "rcept_dt": t["rcept_dt"],
                "category": category,
                "source_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={t['rcept_no']}",
                "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            for name, body in parsed.sections:
                record = dict(meta, section=name, text="\n".join(body), n_chars=sum(len(x) for x in body))
                fs.write(json.dumps(record, ensure_ascii=False) + "\n")
            for table in parsed.tables:
                ft.write(json.dumps(dict(meta, **table), ensure_ascii=False) + "\n")
            log.info(
                "%s %s: 섹션 %d개, 표 %d개 %s",
                t["name"],
                t["report_nm"],
                len(parsed.sections),
                len(parsed.tables),
                "; ".join(parsed.warnings),
            )
    log.info("-> %s, %s", paths.sections_jsonl, paths.tables_jsonl)


def run_events(settings: Settings) -> None:
    """수시공시 표를 규칙으로 구조화해 events.jsonl로 저장한다 (tables.jsonl 필요)."""
    paths = settings.paths
    if not paths.tables_jsonl.exists():
        raise SemigraphError("먼저 sections 단계를 실행하세요.")
    docs: dict[str, dict] = {}
    for rec in read_jsonl(paths.tables_jsonl):
        if rec.get("category") == "event":
            docs.setdefault(rec["rcept_no"], {"meta": rec, "tables": []})["tables"].append(rec["rows"])
    # 표가 하나도 없는 수시공시도 기록으로 남긴다
    for t in _targets(settings):
        if t.get("category") == "event" and t["rcept_no"] not in docs:
            docs[t["rcept_no"]] = {"meta": t, "tables": []}
    records = [extract_event(d["meta"], d["tables"]) for d in docs.values()]
    with open(paths.events_jsonl, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    log.info("수시공시 %d건 구조화 -> %s", len(records), paths.events_jsonl)


def run_graph(settings: Settings) -> None:
    """events.jsonl 등을 그래프 CSV·Neo4j 적재 스크립트·확인 시트(review.csv)로 변환한다."""
    paths = settings.paths
    if not paths.events_jsonl.exists():
        raise SemigraphError("먼저 events 단계를 실행하세요.")
    g = build_graph(paths, settings.companies_csv, settings.topics_csv, settings.decisions_csv)
    write_graph(g, paths)
    report = graph_report(g)
    (paths.graph_dir / "graph_report.md").write_text(report, encoding="utf-8")
    log.info("\n%s\n-> %s, %s", report, paths.graph_dir, paths.review_csv)


def run_qa(settings: Settings) -> None:
    report = build_qa_report(settings.paths, settings.qa_min_chars)
    settings.paths.qa_report_md.parent.mkdir(parents=True, exist_ok=True)
    settings.paths.qa_report_md.write_text(report, encoding="utf-8")
    log.info("\n%s\n-> %s", report, settings.paths.qa_report_md)


def run_sample(settings: Settings) -> None:
    """섹션·표 발췌를 samples.md로 저장한다. --only가 없으면 대표 3개 기업."""
    names = [n.strip() for n in (settings.only or DEFAULT_SAMPLE_COMPANIES).split(",") if n.strip()]
    paths = settings.paths
    if not paths.sections_jsonl.exists():
        raise SemigraphError("먼저 sections 단계를 실행하세요.")
    text = build_samples(paths, names, settings.sample_chars)
    paths.samples_md.write_text(text, encoding="utf-8")
    log.info("-> %s (%d자, 기업 %s)", paths.samples_md, len(text), ", ".join(names))
