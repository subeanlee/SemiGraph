"""채점. 모델의 답(자유 문장)에서 숫자·날짜·접수번호를 뽑아 골든셋의 구조화된 정답과 비교한다.

정답 구조는 eval/scoring_spec_v1.json의 checks 목록이다(골든셋 CSV는 고치지 않는다).
한 문항의 정답 판정은 모든 check를 통과해야 한다. check 종류:
  entity{any}  number{value}  date{value}  date_range{value:[시작,끝]}  id_set{value, ignore?}  id_sequence{value}
  counts_include{value:[정수..]}  count_by_company{value:{기업:건수}}  text_contains{any}  mismatch{}  absent{}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ID_RE = re.compile(r"(?<!\d)\d{14}(?!\d)")
ISO_RE = re.compile(r"(?<!\d)(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?!\d)")
KO_DATE_RE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
UNIT = {"조": 10**12, "억": 10**8, "만": 10**4, "천": 10**3}
AMOUNT_RE = re.compile(r"(?:\d[\d,]*(?:\.\d+)?\s*(?:조|억|만|천)\s*)+")
NUM_RE = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")
ABSENT_RE = re.compile(r"근거에\s*없|없음|없습니다|없다|찾을\s*수\s*없|확인되지\s*않|존재하지\s*않")
MISMATCH_RE = re.compile(r"불일치|일치하지\s*않|맞지\s*않|다르")


def ids_in(text: str) -> list[str]:
    """등장 순서대로, 중복 없이."""
    return list(dict.fromkeys(ID_RE.findall(text or "")))


def dates_in(text: str) -> set[str]:
    out = set()
    for rx in (ISO_RE, KO_DATE_RE):
        for y, m, d in rx.findall(text or ""):
            if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
                out.add(f"{int(y):04d}-{int(m):02d}-{int(d):02d}")
    return out


def numbers_in(text: str) -> list[float]:
    """쉼표 숫자, 소수, 한글 단위('244억 8천만')를 모두 숫자로 읽는다. 14자리 접수번호는 제외."""
    text = re.sub(r"(\d)\s*천\s*만", r"\g<1>000만", ID_RE.sub(" ", text or ""))  # '8천만' = 8000만
    out: list[float] = []
    for m in AMOUNT_RE.finditer(text):
        total = 0.0
        for num, unit in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(조|억|만|천)", m.group(0)):
            total += float(num.replace(",", "")) * UNIT[unit]
        out.append(total)
    text = AMOUNT_RE.sub(" ", text)
    out += [float(x.replace(",", "")) for x in NUM_RE.findall(text)]
    return out


def has_number(text: str, value: float) -> bool:
    tol = 0.006 if isinstance(value, float) and not float(value).is_integer() else 0.5
    return any(abs(n - value) <= tol for n in numbers_in(text))


def counts_in(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"(\d+)\s*건", ID_RE.sub(" ", text or ""))]


def f1(pred: list[str], gold: list[str]) -> float:
    p, g = set(pred), set(gold)
    if not p or not g:
        return 1.0 if p == g else 0.0
    tp = len(p & g)
    return 0.0 if tp == 0 else 2 * tp / (len(p) + len(g))


def _check(kind: str, spec: dict, text: str) -> tuple[bool, str]:
    v = spec.get("value")
    if kind == "entity":
        ok = any(a.lower() in text.lower() for a in spec["any"])
        return ok, f"기업/개체 {spec['any'][0]}"
    if kind == "number":
        return has_number(text, v), f"숫자 {v:,}"
    if kind == "date":
        return v in dates_in(text), f"날짜 {v}"
    if kind == "date_range":
        d = dates_in(text)
        return all(x in d for x in v), f"기간 {v[0]}~{v[1]}"
    if kind == "id_set":
        skip = set(spec.get("ignore", []))  # 답에 같이 언급돼도 되는 접수번호(예: 정정 대상인 원공시)
        score = f1([i for i in ids_in(text) if i not in skip], v)
        return score == 1.0, f"접수번호 집합 F1={score:.2f}"
    if kind == "id_sequence":
        got = [i for i in ids_in(text) if i in v]
        return got == v, "접수번호 순서"
    if kind == "counts_include":
        got = counts_in(text)
        return all(x in got for x in v), f"건수 {v}"
    if kind == "count_by_company":
        ok = True
        for company, n in v.items():
            m = re.search(re.escape(company) + r"[^\d\n]{0,12}?(\d+)\s*건", text)
            ok &= (int(m.group(1)) == n) if m else (n == 0)
        return ok, f"기업별 건수 {v}"
    if kind == "text_contains":
        return any(a in text for a in spec["any"]), f"문구 {spec['any'][0]}"
    if kind == "mismatch":
        return bool(MISMATCH_RE.search(text)), "불일치 언급"
    if kind == "absent":
        return bool(ABSENT_RE.search(text)), "'없음' 응답"
    raise ValueError(f"알 수 없는 check 종류: {kind}")


@dataclass
class Score:
    correct: bool
    details: list[tuple[str, bool]] = field(default_factory=list)
    cite_recall: float | None = None  # must_cite 중 답이 인용한 비율
    cite_ok: bool | None = None
    retrieved_recall: float | None = None  # must_cite 중 검색 결과에 들어 있던 비율
    retrieved_ok: bool | None = None
    hallucinated: bool | None = None  # 답 없음 문항에서 '없음'이라 하지 않은 경우
    format_error: bool = False


def score_answer(
    checks: list[dict], must_cite: list[str], answer: str, cited: list[str], retrieved_ids: list[str], *, format_error: bool = False
) -> Score:
    details = []
    for spec in checks:
        ok, label = _check(spec["kind"], spec, answer)
        details.append((label, ok))
    s = Score(correct=bool(details) and all(ok for _, ok in details), details=details, format_error=format_error)
    if any(c["kind"] == "absent" for c in checks):
        s.hallucinated = not s.correct
    if must_cite:
        cited_all = set(cited) | set(ids_in(answer))
        s.cite_recall = sum(c in cited_all for c in must_cite) / len(must_cite)
        s.cite_ok = s.cite_recall == 1.0
        s.retrieved_recall = sum(c in set(retrieved_ids) for c in must_cite) / len(must_cite)
        s.retrieved_ok = s.retrieved_recall == 1.0
    return s
