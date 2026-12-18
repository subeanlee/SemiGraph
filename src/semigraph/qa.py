"""수집 결과 자동 점검 리포트.

사람이 눈으로 확인하기 전에 기계적으로 잡을 수 있는 문제(빈 섹션, 파싱 실패, 재무 항등식 불일치)를 먼저 걸러낸다.
통과해도 값이 DART 화면과 같은지에 대한 수작업 대조(샘플 5~10개)는 여전히 필요하다.
"""

from __future__ import annotations

from collections import OrderedDict

from semigraph.dart.financials import ACCOUNT_RULES
from semigraph.events import FIELD_MAP, REQUIRED
from semigraph.io_utils import read_csv, read_jsonl
from semigraph.parsing.report import EXPECTED_SECTIONS
from semigraph.settings import DataPaths


def _md_table(header: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out + [""]


def _group_docs(records: list[dict]) -> OrderedDict[str, dict]:
    docs: OrderedDict[str, dict] = OrderedDict()
    for rec in records:
        doc = docs.setdefault(rec["rcept_no"], {"meta": rec, "sections": {}})
        doc["sections"][rec["section"]] = rec["n_chars"]
    return docs


def section_report(paths: DataPaths, min_chars: int) -> list[str]:
    out = ["## 1. 섹션 파싱", ""]
    if not paths.sections_jsonl.exists():
        return out + ["sections.jsonl 없음 (sections 단계 미실행)", ""]
    docs = _group_docs(read_jsonl(paths.sections_jsonl))
    tables_by_doc: dict[str, list[dict]] = {}
    if paths.tables_jsonl.exists():
        for rec in read_jsonl(paths.tables_jsonl):
            tables_by_doc.setdefault(rec["rcept_no"], []).append(rec)

    rows, ok, periodic = [], 0, 0
    for rcept_no, doc in docs.items():
        meta, secs = doc["meta"], doc["sections"]
        tables = tables_by_doc.get(rcept_no, [])
        hints = sum(1 for t in tables if t["customer_hint"])
        if meta.get("category", "periodic") == "event":
            verdict = "OK" if secs and all(n >= 1 for n in secs.values()) else "확인"
            rows.append([meta["name"], meta["report_nm"], rcept_no, "수시", len(tables), hints, verdict])
            continue
        periodic += 1
        missing = [s for s in EXPECTED_SECTIONS if s not in secs]
        short = [s for s, n in secs.items() if n < min_chars]
        verdict = (
            "OK"
            if not missing and not short
            else "확인: " + ", ".join([f"누락 {m}" for m in missing] + [f"짧음 {s}({secs[s]}자)" for s in short])
        )
        ok += verdict == "OK"
        rows.append(
            [
                meta["name"],
                meta["report_nm"],
                rcept_no,
                f"{len(secs)}/{len(EXPECTED_SECTIONS)}",
                len(tables),
                hints,
                verdict,
            ]
        )
    out += [
        f"정기보고서 섹션 파싱 성공: **{ok}/{periodic}** (7개 절 모두 존재하고 각 {min_chars}자 이상)",
        "",
    ]
    out += _md_table(["기업", "보고서", "접수번호", "섹션", "표", "매출처 후보 표", "판정"], rows)
    return out


def metric_report(paths: DataPaths) -> list[str]:
    out = ["## 2. 재무 지표", ""]
    if not paths.metrics_csv.exists():
        return out + ["metrics.csv 없음 (fin 단계 미실행)", ""]
    facts: dict[tuple[str, str], dict[str, int]] = {}
    basis: dict[tuple[str, str], str] = {}
    for row in read_csv(paths.metrics_csv):
        facts.setdefault((row["name"], row["year"]), {})[row["metric"]] = int(row["value"])
        basis[(row["name"], row["year"])] = row.get("fs_div") or "CFS"
    rows, bad = [], 0
    for (name, year), vals in sorted(facts.items()):
        needed = {"total_assets", "total_liabilities", "total_equity"}
        if needed <= vals.keys():
            diff = vals["total_assets"] - vals["total_liabilities"] - vals["total_equity"]
            identity = "OK" if diff == 0 else f"불일치 {diff:+,}"
        else:
            identity = "항목 부족"
        positive = "OK" if vals.get("revenue", 0) > 0 else "확인"
        count = f"{len(vals)}/{len(ACCOUNT_RULES)}"
        bad += identity != "OK" or positive != "OK" or len(vals) < len(ACCOUNT_RULES)
        rows.append([name, year, basis[(name, year)], count, identity, positive])
    out += [f"점검 대상 {len(rows)}건 중 확인 필요 **{bad}건**", ""]
    ofs = sorted({n for (n, _), b in basis.items() if b == "OFS"})
    if ofs:
        names = ", ".join(ofs)
        out += [f"별도(OFS) 기준으로 대체된 기업: {names} (연결 데이터 없음, 타사 연결 수치와 직접 비교 불가)", ""]
    out += _md_table(["기업", "연도", "기준", "지표 수", "자산=부채+자본", "매출>0"], rows)
    return out


def event_report(paths: DataPaths) -> list[str]:
    out = ["## 3. 수시공시 구조화", ""]
    if not paths.events_jsonl.exists():
        return out + ["events.jsonl 없음 (events 단계 미실행)", ""]
    events = read_jsonl(paths.events_jsonl)
    corrections = [e for e in events if e["is_correction"]]
    out += [f"수시공시 {len(events)}건 (정정공시 {len(corrections)}건 포함)", ""]
    rows, problems = [], []
    for etype in sorted({e["event_type"] for e in events}):
        group = [e for e in events if e["event_type"] == etype and not e["is_correction"]]
        if not group:
            continue
        checked = [e for e in group if "ratio_ok" in e["checks"]]
        ratio_ok = sum(e["checks"]["ratio_ok"] for e in checked)
        complete = sum(1 for e in group if not e["checks"].get("missing") and not e["skipped"])
        named = [e for e in group if "counterparty_named" in e["checks"]]
        named_ok = sum(e["checks"]["counterparty_named"] for e in named)
        rows.append(
            [
                etype,
                len(group),
                f"{complete}/{len(group)}" if etype in REQUIRED else "-",
                f"{ratio_ok}/{len(checked)}" if checked else "-",
                f"{named_ok}/{len(named)}" if named else "-",
            ]
        )
        for e in group:
            if e["checks"].get("ratio_ok") is False:
                problems.append(f"비율 불일치 {e['name']} {e['rcept_no']}")
            if e["checks"].get("missing"):
                problems.append(f"필드 누락 {e['name']} {e['rcept_no']}: {', '.join(e['checks']['missing'])}")
            if e["skipped"]:
                problems.append(f"건너뜀 {e['name']} {e['rcept_no']}: {e['skipped']}")
    out += _md_table(["유형(정정 제외)", "건수", "필수 필드 충족", "비율 검증 통과", "상대방 실명(익명 제외)"], rows)
    typed = set().union(*(FIELD_MAP[t] for t in FIELD_MAP))
    with_body = sum(1 for e in corrections if typed & set(e["fields"]))
    out += [f"정정공시 {len(corrections)}건 중 정정 후 본문 필드를 읽은 건: {with_body}건", ""]
    out += [f"- {p}" for p in problems] or ["확인 필요 항목 없음"]
    return out + [""]


def build_qa_report(paths: DataPaths, min_chars: int = 200) -> str:
    lines = [
        "# 수집 QA 리포트",
        "",
        "자동 점검 결과입니다. 수치의 정확성은 DART 화면과 샘플 대조로 따로 확인하세요.",
        "",
    ]
    lines += section_report(paths, min_chars)
    lines += metric_report(paths)
    lines += event_report(paths)
    return "\n".join(lines)
