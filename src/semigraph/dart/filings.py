"""공시 목록 수집, 분류, 수집 대상 선정."""

from __future__ import annotations

import re
from typing import Protocol

RE_PERIODIC = re.compile(r"(사업|반기|분기)보고서")
RE_PERIOD = re.compile(r"\((\d{4})\.(\d{2})\)")
EVENT_KEYWORDS = (
    "시설투자",
    "타법인주식",
    "공급계약",
    "합병",
    "분할",
    "유상증자",
    "영업양수",
    "영업양도",
    "자산양수",
    "자산양도",
)

PAGE_SIZE = 100
# 첨부서류만 고친 정정공시. DART가 본문 파일을 제공하지 않아(status 014) 원문 수집 대상에서 뺀다
ATTACH_ONLY = "[첨부정정]"


class _JsonClient(Protocol):
    def get_json(self, path: str, **params) -> dict: ...


def classify(report_nm: str) -> str:
    """보고서명으로 공시를 분류: periodic(정기) / event(수시, 관계·이벤트 후보) / other."""
    if "첨부정정" in report_nm:
        # 첨부 서류만 바꾸는 정정은 DART에 본문 파일이 없다(document.xml 상태 014, 예: 하나마이크론 20250530000945)
        return "other"
    if RE_PERIODIC.search(report_nm):
        return "periodic"
    if any(k in report_nm for k in EVENT_KEYWORDS):
        return "event"
    return "other"


def fetch_filings(client: _JsonClient, corp_code: str, bgn_de: str, end_de: str) -> list[dict]:
    """기간 내 모든 공시 목록(페이지 순회)."""
    items: list[dict] = []
    page = 1
    while True:
        data = client.get_json(
            "list.json", corp_code=corp_code, bgn_de=bgn_de, end_de=end_de, page_no=page, page_count=PAGE_SIZE
        )
        if data.get("status") == "013":
            break
        items.extend(data.get("list", []))
        if page >= int(data.get("total_page", 1)):
            break
        page += 1
    return items


def select_targets(filings: list[dict], n_annual: int = 2) -> list[dict]:
    """정기보고서 수집 대상.

    같은 (종류, 기간)은 정정 공시를 포함해 가장 늦게 접수된 것만 쓰고,
    사업보고서는 최근 n_annual개, 그보다 최신인 분기·반기보고서는 1개만 고른다.
    """
    latest: dict[tuple[str, str], dict] = {}
    for f in filings:
        name = f["report_nm"]
        kind_match, period = RE_PERIODIC.search(name), RE_PERIOD.search(name)
        if ATTACH_ONLY in name or classify(name) != "periodic" or not period:
            continue
        key = (kind_match.group(1), period.group(1) + period.group(2))
        cur = latest.get(key)
        if cur is None or (f["rcept_dt"], f["rcept_no"]) > (cur["rcept_dt"], cur["rcept_no"]):
            latest[key] = f
    annual = sorted((k for k in latest if k[0] == "사업"), key=lambda k: k[1], reverse=True)[:n_annual]
    interim = sorted((k for k in latest if k[0] in ("반기", "분기")), key=lambda k: k[1], reverse=True)[:1]
    if annual and interim and interim[0][1] <= annual[0][1]:
        interim = []  # 최신 사업보고서보다 오래된 분기보고서는 불필요
    return [latest[k] for k in annual + interim]


def select_events(filings: list[dict], limit: int) -> list[dict]:
    """이벤트 후보 수시공시를 최근 순으로 limit개."""
    if limit <= 0:
        return []
    events = [f for f in filings if classify(f["report_nm"]) == "event" and ATTACH_ONLY not in f["report_nm"]]
    return sorted(events, key=lambda f: (f["rcept_dt"], f["rcept_no"]), reverse=True)[:limit]
