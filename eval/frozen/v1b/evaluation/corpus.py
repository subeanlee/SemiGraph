"""베이스라인용 말뭉치: 수시공시 본문을 청크로 나눈다.

그래프가 쓰는 것과 같은 출처(sections.jsonl의 수시공시)만 쓴다. 정기보고서는 이 평가의 질문과 무관하고 양이 많아 뺀다.
청크마다 머리말(회사·보고서명·공시일·접수번호)을 붙여, 접수번호와 날짜가 검색과 인용에 쓰이게 한다.
"""

from __future__ import annotations

import re
from collections import defaultdict

from semigraph.io_utils import read_jsonl
from semigraph.settings import DataPaths

CHUNK_CHARS = 500  # 8B 모델의 문맥(4096 토큰)에 청크 4개 + 예시가 들어가도록 작게 나눈다
OVERLAP = 80


def split_text(text: str, size: int = CHUNK_CHARS, overlap: int = OVERLAP) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= size:
        return [text] if text else []
    out, start = [], 0
    while start < len(text):
        out.append(text[start : start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return out


def header(meta: dict) -> str:
    report_nm = " ".join(meta["report_nm"].split())  # DART 보고서명 뒤의 공백 패딩을 없앤다
    return f"[접수번호 {meta['rcept_no']} | {meta['name']} | {report_nm} | 공시일 {meta['rcept_dt']}]"


def is_registration_statement(report_nm: str) -> bool:
    """증권신고서(분할·합병 등)는 온톨로지의 사건 유형이 아니라 그래프에 들어가지 않는다."""
    return "증권신고서" in report_nm


def build_chunks(paths: DataPaths, include_registration: bool = False) -> list[dict]:
    """include_registration=False(기본): 그래프와 같은 문서 집합만 쓴다. True면 증권신고서도 넣는다(잡음 포함 보조 실험)."""
    docs: dict[str, dict] = {}
    parts: dict[str, list[str]] = defaultdict(list)
    for rec in read_jsonl(paths.sections_jsonl):
        if rec.get("category") != "event":
            continue
        if not include_registration and is_registration_statement(rec["report_nm"]):
            continue
        docs.setdefault(rec["rcept_no"], rec)
        parts[rec["rcept_no"]].append(rec["text"])
    chunks = []
    for rno, meta in docs.items():
        for i, piece in enumerate(split_text("\n".join(parts[rno]))):
            chunks.append(
                {
                    "chunk_id": f"{rno}#{i}",
                    "rcept_no": rno,
                    "name": meta["name"],
                    "report_nm": " ".join(meta["report_nm"].split()),
                    "rcept_dt": meta["rcept_dt"],
                    "text": f"{header(meta)}\n{piece}",
                }
            )
    return chunks
