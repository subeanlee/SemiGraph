"""경로와 기본 상수. 파일 위치는 이 모듈에서만 정의한다."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BASE_URL = "https://opendart.fss.or.kr/api"

DEFAULT_YEARS = (2023, 2024, 2025)  # 재무제표 수집 사업연도
DEFAULT_LOOKBACK_DAYS = 730  # 공시 목록 조회 기간
DEFAULT_ANNUAL_REPORTS = 2  # 수집할 사업보고서 개수(최근 순)
# 기업당 수집할 수시공시 상한. 사실상 기간 내 전부다. 0이면 수집 안 함. (10이던 때 오래된 공시가 잘렸다)
DEFAULT_MAX_EVENTS = 200
DEFAULT_QA_MIN_CHARS = 200  # QA에서 섹션이 이보다 짧으면 "확인 필요"로 표시
DEFAULT_SAMPLE_CHARS = 2500  # sample 명령이 섹션당 발췌하는 글자 수
DEFAULT_SAMPLE_COMPANIES = "SK하이닉스,한미반도체,솔브레인"


@dataclass(frozen=True)
class DataPaths:
    """data/ 아래 위치. raw는 원본(수정 금지), processed는 가공 결과."""

    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def processed(self) -> Path:
        return self.root / "processed"

    def corpcode_zip(self) -> Path:
        return self.raw / "corpcode" / "CORPCODE.zip"

    def filings_raw(self, corp_code: str) -> Path:
        return self.raw / "dart_list" / f"{corp_code}.json"

    def fin_raw(self, corp_code: str, year: int, fs_div: str = "CFS") -> Path:
        return self.raw / "dart_fin" / f"{corp_code}_{year}_{fs_div}.json"

    def doc_zip(self, corp_code: str, rcept_no: str) -> Path:
        return self.raw / "dart" / corp_code / f"{rcept_no}.zip"

    @property
    def companies_resolved(self) -> Path:
        return self.processed / "companies_resolved.csv"

    @property
    def filings_csv(self) -> Path:
        return self.processed / "filings.csv"

    @property
    def target_docs_csv(self) -> Path:
        return self.processed / "target_docs.csv"

    @property
    def metrics_csv(self) -> Path:
        return self.processed / "metrics.csv"

    @property
    def sections_jsonl(self) -> Path:
        return self.processed / "sections.jsonl"

    @property
    def tables_jsonl(self) -> Path:
        return self.processed / "tables.jsonl"

    @property
    def samples_md(self) -> Path:
        return self.processed / "samples.md"

    @property
    def events_jsonl(self) -> Path:
        return self.processed / "events.jsonl"

    @property
    def graph_dir(self) -> Path:
        return self.processed / "graph"

    @property
    def review_csv(self) -> Path:
        return self.processed / "review.csv"

    @property
    def qa_report_md(self) -> Path:
        return self.processed / "qa_report.md"


@dataclass(frozen=True)
class Settings:
    """한 번의 실행에 필요한 옵션 묶음."""

    paths: DataPaths
    companies_csv: Path
    only: str = ""
    years: tuple = DEFAULT_YEARS
    since: str = ""
    until: str = ""
    annual_reports: int = DEFAULT_ANNUAL_REPORTS
    max_events: int = DEFAULT_MAX_EVENTS
    qa_min_chars: int = DEFAULT_QA_MIN_CHARS
    sample_chars: int = DEFAULT_SAMPLE_CHARS
    topics_csv: Path = Path("config/ontology/topics.csv")
    decisions_csv: Path = Path("config/review/decisions.csv")  # 사람이 확인한 결정(선택)
