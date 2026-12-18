"""명령행 진입점: `semigraph <command>` 또는 `python -m semigraph <command>`."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

from semigraph import pipeline
from semigraph.dart.client import DartClient
from semigraph.errors import SemigraphError
from semigraph.settings import (
    DEFAULT_ANNUAL_REPORTS,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_MAX_EVENTS,
    DEFAULT_QA_MIN_CHARS,
    DEFAULT_SAMPLE_CHARS,
    DEFAULT_YEARS,
    DataPaths,
    Settings,
)

NEEDS_CLIENT = {
    "master": pipeline.run_master,
    "list": pipeline.run_list,
    "fin": pipeline.run_fin,
    "docs": pipeline.run_docs,
}
OFFLINE = {
    "sections": pipeline.run_sections,
    "events": pipeline.run_events,
    "graph": pipeline.run_graph,
    "qa": pipeline.run_qa,
    "sample": pipeline.run_sample,
}
ORDER = ["master", "list", "fin", "docs", "sections", "events", "graph", "qa"]


def build_parser() -> argparse.ArgumentParser:
    today = datetime.now()
    p = argparse.ArgumentParser(prog="semigraph", description="OpenDART 공시 수집·파싱·점검 파이프라인")
    p.add_argument(
        "command",
        choices=[*ORDER, "sample", "all"],
        help="실행할 단계 (all: 전체 순서대로, sample은 all에 포함되지 않음)",
    )
    p.add_argument("--companies", default="config/companies.csv", type=Path)
    p.add_argument("--data", default="data", type=Path)
    p.add_argument("--only", default="", help="쉼표로 구분한 기업명만 처리 (예: 'SK하이닉스,한미반도체')")
    p.add_argument("--years", nargs="+", type=int, default=list(DEFAULT_YEARS), help="재무제표 사업연도")
    p.add_argument("--since", default=(today - timedelta(days=DEFAULT_LOOKBACK_DAYS)).strftime("%Y%m%d"))
    p.add_argument("--until", default=today.strftime("%Y%m%d"))
    p.add_argument("--annual-reports", type=int, default=DEFAULT_ANNUAL_REPORTS, help="수집할 사업보고서 개수")
    p.add_argument("--max-events", type=int, default=DEFAULT_MAX_EVENTS, help="기업당 수시공시 개수 (0이면 제외)")
    p.add_argument("--qa-min-chars", type=int, default=DEFAULT_QA_MIN_CHARS, help="QA 섹션 최소 글자 수")
    p.add_argument("--sample-chars", type=int, default=DEFAULT_SAMPLE_CHARS, help="sample: 섹션당 발췌 글자 수")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    settings = Settings(
        paths=DataPaths(args.data),
        companies_csv=args.companies,
        only=args.only,
        years=tuple(args.years),
        since=args.since,
        until=args.until,
        annual_reports=args.annual_reports,
        max_events=args.max_events,
        qa_min_chars=args.qa_min_chars,
        sample_chars=args.sample_chars,
    )
    steps = ORDER if args.command == "all" else [args.command]
    try:
        client = DartClient.from_env() if any(s in NEEDS_CLIENT for s in steps) else None
        for step in steps:
            logging.info("\n=== %s ===", step)
            if step in NEEDS_CLIENT:
                NEEDS_CLIENT[step](settings, client)
            else:
                OFFLINE[step](settings)
    except SemigraphError as exc:
        sys.exit(f"[중단] {exc}")


if __name__ == "__main__":
    main()
