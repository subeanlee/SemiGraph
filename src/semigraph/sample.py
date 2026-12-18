"""단계 2(온톨로지 설계) 검토용 텍스트 샘플 발췌. 공개 공시 본문의 일부만 잘라 한 파일로 만든다."""

from __future__ import annotations

from semigraph.io_utils import read_jsonl

SAMPLE_SECTIONS = ("주요 제품 및 서비스", "원재료 및 생산설비", "매출 및 수주상황")
MAX_TABLES = 3
MAX_TABLE_ROWS = 15
MAX_CELL_CHARS = 40
MAX_EVENTS = 3


def clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n…(이하 생략, 전체 {len(text):,}자)"


def _table_md(rows: list[list[str]]) -> list[str]:
    out = []
    for row in rows[:MAX_TABLE_ROWS]:
        out.append("| " + " | ".join(c[:MAX_CELL_CHARS].replace("|", "/") for c in row) + " |")
    if len(rows) > MAX_TABLE_ROWS:
        out.append(f"(… 총 {len(rows)}행 중 {MAX_TABLE_ROWS}행만 표시)")
    return out


def _latest_annual(sections: list[dict]) -> str | None:
    annual = [s for s in sections if s["category"] == "periodic" and "사업보고서" in s["report_nm"]]
    return max((s["rcept_no"] for s in annual), default=None) if annual else None


def build_samples(paths, names: list[str], chars: int) -> str:
    sections = read_jsonl(paths.sections_jsonl)
    tables = read_jsonl(paths.tables_jsonl)
    out = [
        "# 텍스트 샘플 (단계 2 온톨로지 설계 검토용)",
        "",
        "공개 공시 본문의 일부 발췌입니다. 각 항목의 길이는 설정값으로 잘렸습니다.",
        "",
    ]
    for name in names:
        mine = [s for s in sections if s["name"] == name]
        out += [f"## {name}", ""]
        rcept = _latest_annual([s for s in mine if s["category"] == "periodic"])
        if not rcept:
            out += ["사업보고서 섹션 없음 (sections 단계 확인)", ""]
            continue
        head = next(s for s in mine if s["rcept_no"] == rcept)
        out += [f"출처: {head['report_nm']} ({head['rcept_dt']}) {head['source_url']}", ""]
        for sec in SAMPLE_SECTIONS:
            found = next((s for s in mine if s["rcept_no"] == rcept and s["section"] == sec), None)
            out += [f"### {sec}", "", clip(found["text"], chars) if found else "(섹션 없음)", ""]
        hints = [t for t in tables if t["rcept_no"] == rcept and t["customer_hint"]][:MAX_TABLES]
        out += [f"### 고객·매출처 힌트 표 ({len(hints)}개)", ""]
        for t in hints:
            out += [f"표 #{t['table_idx']}", *_table_md(t["rows"]), ""]
        events = [s for s in mine if s["category"] == "event"][:MAX_EVENTS]
        out += [f"### 수시공시 예시 ({len(events)}건)", ""]
        for ev in events:
            out += [f"**{ev['report_nm']}** ({ev['rcept_dt']})", "", clip(ev["text"], chars // 2), ""]
            for t in [t for t in tables if t["rcept_no"] == ev["rcept_no"]][:1]:
                out += [*_table_md(t["rows"]), ""]
    return "\n".join(out)
