"""공시 원문(ZIP) → 섹션 텍스트·표.

정기보고서는 'II. 사업의 내용'을 하위 절 7개로 나누고, 수시공시(event)는 본문 전체를 한 섹션으로 둔다.
표는 별도로 행 단위로 추출한다(2단계에서 매출처·금액 같은 값을 읽는 데 쓴다).
"""

from __future__ import annotations

import io
import re
import warnings
import zipfile
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from semigraph.errors import ParseError

try:  # bs4 버전에 따라 경고 클래스가 없을 수 있다
    from bs4 import XMLParsedAsHTMLWarning
except ImportError:  # pragma: no cover
    XMLParsedAsHTMLWarning = None

RX_II = re.compile(r"^\s*(?:II|Ⅱ)\s*\.\s*사업의\s*내용")
RX_III = re.compile(r"^\s*(?:III|Ⅲ)\s*\.\s*재무에\s*관한\s*사항")
SECTION_PATTERNS = (
    ("사업의 개요", re.compile(r"^\s*1\s*\.\s*사업의\s*개요")),
    ("주요 제품 및 서비스", re.compile(r"^\s*2\s*\.\s*주요\s*제품")),
    ("원재료 및 생산설비", re.compile(r"^\s*3\s*\.\s*원재료")),
    ("매출 및 수주상황", re.compile(r"^\s*4\s*\.\s*매출")),
    ("위험관리 및 파생거래", re.compile(r"^\s*5\s*\.\s*위험관리")),
    ("주요계약 및 연구개발활동", re.compile(r"^\s*6\s*\.\s*주요계약")),
    ("기타 참고사항", re.compile(r"^\s*7\s*\.\s*기타\s*참고")),
)
EXPECTED_SECTIONS = tuple(name for name, _ in SECTION_PATTERNS)
CUSTOMER_KEYWORDS = ("매출처", "주요 고객", "고객", "거래처")
HINT_MAX_CELL = 15  # 긴 문장 속에 우연히 들어간 단어(오탐)를 거르기 위해, 짧은 헤더성 셀만 본다
TABLE_CELL_TAGS = ["td", "th", "te", "tu"]

FALLBACK_SECTION = "전문(파싱실패)"
EVENT_SECTION = "공시본문"


@dataclass
class ParsedReport:
    sections: list[tuple[str, list[str]]]
    tables: list[dict]
    warnings: list[str] = field(default_factory=list)


def decode_document(data: bytes) -> str:
    """바이트를 직접 디코딩한다. 일부 공시는 meta에 euc-kr라고 쓰고 실제로는 UTF-8이라,
    파서에 바이트를 맡기면 한글이 깨지고 파싱이 중간에 멈춘다. 실제 인코딩은 UTF-8 -> CP949 순으로 시도한다."""
    for encoding in ("utf-8", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def open_report(content: bytes) -> BeautifulSoup:
    """ZIP 안에서 가장 큰 XML/HTML 파일(본문)을 열어 BeautifulSoup으로 파싱한다."""
    best = None
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        for name in zf.namelist():
            if name.lower().endswith((".xml", ".html", ".htm")):
                data = zf.read(name)
                if best is None or len(data) > len(best):
                    best = data
    if best is None:
        raise ParseError("ZIP 안에 문서 파일이 없습니다")
    with warnings.catch_warnings():
        if XMLParsedAsHTMLWarning is not None:
            warnings.simplefilter(
                "ignore", XMLParsedAsHTMLWarning
            )  # DART 원문은 XML 계열이지만 HTML 파서가 더 관대하다
        return BeautifulSoup(decode_document(best), "lxml")


def to_lines(soup: BeautifulSoup) -> list[str]:
    lines = (re.sub(r"\s+", " ", ln).strip() for ln in soup.get_text("\n").split("\n"))
    return [ln for ln in lines if ln]


def _find_all(lines: list[str], pattern: re.Pattern) -> list[int]:
    """줄이 패턴으로 시작하는 위치. 제목이 두 줄로 쪼개진 경우를 위해 다음 줄과 합친 것도 검사한다."""
    return [
        i
        for i in range(len(lines))
        if pattern.search(lines[i]) or (i + 1 < len(lines) and pattern.search(lines[i] + " " + lines[i + 1]))
    ]


def split_business_sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    """'II. 사업의 내용'을 하위 절로 분리한다. 찾지 못하면 빈 리스트."""
    ends = _find_all(lines, RX_III)
    best: tuple[int, int] | None = None
    for start in _find_all(lines, RX_II):
        end = next((e for e in ends if e > start), len(lines))
        if best is None or end - start > best[1] - best[0]:
            best = (start, end)  # 목차 줄(짧은 구간)보다 본문(긴 구간)을 선택
    if best is None:
        return []
    segment = lines[best[0] : best[1]]
    positions: list[tuple[str, int]] = []
    cursor = 0
    for name, pattern in SECTION_PATTERNS:
        found = [i for i in _find_all(segment, pattern) if i >= cursor]
        if found:
            positions.append((name, found[0]))
            cursor = found[0] + 1
    if not positions:
        return [("사업의 내용(전체)", segment)]
    bounds = [p for _, p in positions[1:]] + [len(segment)]
    return [(name, segment[start:end]) for (name, start), end in zip(positions, bounds)]


def extract_tables(soup: BeautifulSoup) -> list[dict]:
    tables = []
    for idx, table in enumerate(soup.find_all("table")):
        rows = []
        for tr in table.find_all("tr"):
            cells = [re.sub(r"\s+", " ", c.get_text(" ")).strip() for c in tr.find_all(TABLE_CELL_TAGS)]
            if any(cells):
                rows.append(cells)
        if rows:
            hint = any(k in c for r in rows for c in r if len(c) <= HINT_MAX_CELL for k in CUSTOMER_KEYWORDS)
            tables.append({"table_idx": idx, "rows": rows, "customer_hint": hint})
    return tables


def parse_report(content: bytes, category: str = "periodic") -> ParsedReport:
    soup = open_report(content)
    lines = to_lines(soup)
    tables = extract_tables(soup)
    if category == "event":
        return ParsedReport([(EVENT_SECTION, lines)], tables)
    sections = split_business_sections(lines)
    if not sections:
        return ParsedReport([(FALLBACK_SECTION, lines)], tables, ["'사업의 내용' 파싱 실패 -> 전문 저장"])
    return ParsedReport(sections, tables)
