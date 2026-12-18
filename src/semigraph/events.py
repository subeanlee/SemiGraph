"""수시공시 표(서식이 정해진 키-값 구조)를 규칙 기반으로 구조화한다.

LLM을 쓰지 않는 결정적 추출이다. 서식이 고정된 데이터는 규칙이 더 정확하고 값 사이의 관계로 검증할 수 있으며,
LLM은 서식이 없는 서술 문장에만 쓴다.
"""

from __future__ import annotations

import re

from semigraph.io_utils import to_int

SUBSIDIARY_KEY = re.compile(r"^종속회사인\s*/\s*(.+)$")
NUMBERED = re.compile(r"^\s*\d+\s*\.\s*")
DASH = re.compile(r"^\s*[-ㆍ·]\s*")
MAX_TABLES = 100  # 이보다 표가 많으면 증권신고서 같은 대형 문서라 구조화 대상이 아니다
# 계약상대가 실명이 아닌 표기: 빈 값·비공개 문구, "A사"·"고객B", "글로벌 대형기업"처럼 특징만 적은 설명
UNNAMED = re.compile(
    r"^(|-|해당\s*없음|미공개|비공개|공개\s*불가|기재\s*생략)$"
    r"|^[A-Za-z가-하]\s*사$"
    r"|^(고객|거래처|업체|회사)\s*[A-Za-z0-9가-하]?$"
    r"|(대형|글로벌|해외|국내|주요|유명)\s*(기업|회사|고객|업체|고객사|제조사)$"
)

# 보고서명 키워드 -> 이벤트 유형 (온톨로지 Event.event_type 열거값과 같아야 한다)
EVENT_TYPES = (
    ("합병등종료보고서", "other"),  # 끝난 일을 알리는 보고서라 '영업양수도'가 들어 있어도 사건(결정)이 아니다
    ("주권매매거래정지", "trading_halt"),
    ("주식분할", "stock_split"),
    ("자산양수", "asset_transaction"),
    ("영업양수", "business_acquisition"),
    ("영업양도", "business_disposal"),
    ("신규시설투자", "facility_investment"),
    ("단일판매", "supply_contract"),
    ("타법인주식", "equity_investment"),
    ("유상증자", "capital_increase"),
    ("회사합병", "merger_split"),
    ("회사분할", "merger_split"),
)

# 유형별 필드 -> 평탄화된 키(번호·"- " 제거). 공시 서식이 바뀌면 이 표만 고친다.
FIELD_MAP = {
    "facility_investment": {
        "target": "투자구분/투자대상",
        "amount_krw": "투자내역/투자금액(원)",
        "base_krw": "투자내역/자기자본(원)",
        "ratio_pct": "투자내역/자기자본대비(%)",
        "purpose": "투자목적",
        "start": "투자기간/시작일",
        "end": "투자기간/종료일",
        "board_date": "이사회결의일(결정일)",
    },
    "supply_contract": {
        "category": "판매ㆍ공급계약 구분",
        # 서식이 바뀌어 같은 칸(계약 내용)의 이름이 "세부내용" 또는 "체결계약명"이다. 먼저 발견되는 키를 쓴다
        "detail": ("판매ㆍ공급계약 구분/세부내용", "판매ㆍ공급계약 구분/체결계약명"),
        "amount_krw": "계약내역/계약금액(원)",
        "base_krw": "계약내역/최근매출액(원)",
        "ratio_pct": "계약내역/매출액대비(%)",
        "counterparty": "계약상대",
        "relation": "계약상대/회사와의 관계",
        "region": "판매ㆍ공급지역",
        "start": "계약기간/시작일",
        "end": "계약기간/종료일",
        "contract_date": "계약(수주)일",
    },
}
# 다른 유형의 공시 서식은 키가 섞이거나 단위가 불명확해, 실제 공시에서 확인된 키만 매핑한다.
# 값이 튜플이면 서식이 둘인 경우(합병/분할)라 먼저 발견되는 키를 쓴다.
FIELD_MAP.update(
    {
        "equity_investment": {
            "issuer": "발행회사/회사명",
            "amount_krw": "취득내역/취득금액(원)",
            "base_krw": "취득내역/자기자본(원)",
            "ratio_pct": "취득내역/자기자본대비(%)",
            "method": "취득방법",
            "purpose": "취득목적",
            "acquire_on": "취득예정일자",
            "board_date": "이사회결의일(결정일)",
        },
        "capital_increase": {
            "method": "증자방식",
            "new_shares": "신주의 종류와 수/보통주식(주)",
            "issue_price_krw": "신주 발행가액/보통주식(원)",
            "facility_funds_krw": "자금조달의 목적/시설자금(원)",
            "payment_date": "납입일",
            "board_date": "이사회결의일(결정일)",
        },
        "merger_split": {
            "method": ("합병방법", "분할방법"),
            "purpose": ("합병목적", "분할목적"),
            "counterparty": ("합병상대회사/회사명", "분할설립회사/회사명"),
            "relation": "합병상대회사/회사와의 관계",
            "effective_date": "합병일정/합병기일",
            "board_date": ("이사회결의일(결정일)", "분할일정/이사회결의일"),
        },
        "asset_transaction": {
            "acquired_on": "자산양수 내역/가. 양수일자",
            "asset": "자산양수 내역/나. 양수목적물",
            "price_raw": "자산양수 내역/다. 양수가액",  # 표 머리글에 단위가 있어 확인 전까지 원문 문자열로 둔다
            "purpose": "양수목적",
            "board_date": "이사회 의결일",
        },
    }
)
REQUIRED = {
    "facility_investment": ("target", "amount_krw", "base_krw", "ratio_pct", "start", "end"),
    "supply_contract": ("counterparty", "amount_krw", "base_krw", "ratio_pct", "start", "end"),
}
CORRECTION_FIELDS = {
    "corrected_on": "정정일자",
    "original_filed_on": "정정관련 공시서류제출일",
    "correction_reason": "정정사유",
}
NUMERIC = ("amount_krw", "base_krw", "new_shares", "issue_price_krw", "facility_funds_krw")


def classify_event(report_nm: str) -> str:
    name = re.sub(r"\s+", "", report_nm)
    return next((etype for keyword, etype in EVENT_TYPES if keyword in name), "other")


def _norm(label: str) -> str:
    label = DASH.sub("", NUMBERED.sub("", label))
    return re.sub(r"\s+", " ", label).strip(" :")


def _canon(key: str) -> str:
    """키 비교용: 공백 제거, 가운뎃점 변형 통일."""
    return re.sub(r"[·・•]", "ㆍ", re.sub(r"\s+", "", key))


def flatten_tables(tables: list[list[list[str]]]) -> dict[str, str]:
    """표 행들을 '그룹/항목' 경로 키의 평탄한 사전으로 만든다.

    공시 표는 '1. 투자구분' 같은 번호 행이 그룹을 열고, 이어지는 행은 rowspan 때문에 앞 칸이 비어 그룹에 속한다.
    그래서 번호 행에서 그룹을 갱신하고, 마지막 칸을 값, 앞 칸들을 라벨 경로로 본다.
    """
    out: dict[str, str] = {}
    for rows in tables:
        group = ""
        for raw in rows:
            cells = [c.strip() for c in raw if c and c.strip()]
            if not cells:
                continue
            if cells[0] == "정정항목":
                break  # 정정 전/후 비교표는 이 구조로 읽을 수 없어 건너뛴다
            if NUMBERED.match(cells[0]):
                group = _norm(cells[0])
                if len(cells) == 1:
                    continue
                labels = [group, *(_norm(c) for c in cells[1:-1])]
            else:
                if len(cells) == 1:
                    continue
                labels = [*([group] if group else []), *(_norm(c) for c in cells[:-1])]
            key = "/".join(label for label in labels if label)
            if not key:
                continue
            base, n = key, 2
            while key in out:
                key, n = f"{base}#{n}", n + 1
            out[key] = cells[-1]
    return out


def _ratio_tolerance(ratio: float) -> float:
    """공시 비율 표기의 마지막 자리 단위 하나(반올림·버림 모두 허용).

    공시마다 소수 둘째 자리(29.19)로 적기도 하고 첫째 자리(7.6)로 적기도 하며, 작성 주체에 따라
    반올림(1.3654 -> 1.37)도 버림(5.2654 -> 5.26)도 나타난다. 그래서 마지막 자리 단위 하나까지를 같은 값으로 본다.
    """
    text = repr(float(ratio))
    decimals = len(text.split(".")[1]) if "." in text else 0
    return 10**-decimals + 1e-9


def _number(value: str | None) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


_DATE_CELL = re.compile(r"\d{4}\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}")


def _first_filing_date(tables: list[list[list[str]]]) -> str | None:
    """제출 이력 표(일자 | 문서명 | 비고)에서 비고가 '최초 제출일'인 행의 날짜 칸을 돌려준다."""
    for table in tables:
        for row in table:
            if any(_canon(_norm(c or "")) == "최초제출일" for c in row):
                for cell in row:
                    if _DATE_CELL.search(cell or ""):
                        return cell.strip()
    return None


def extract_event(meta: dict, tables: list[list[list[str]]]) -> dict:
    report_nm = meta["report_nm"]
    etype = classify_event(report_nm)
    record = {
        "rcept_no": meta["rcept_no"],
        "name": meta["name"],
        "corp_code": meta["corp_code"],
        "report_nm": report_nm.strip(),
        "rcept_dt": meta["rcept_dt"],
        "event_type": etype,
        "is_correction": "정정" in report_nm,
        "fields": {},
        "kv": {},
        "checks": {},
        "skipped": None,
    }
    if not tables:
        record["skipped"] = "표 없음"
        return record
    if len(tables) > MAX_TABLES:
        record["skipped"] = f"대형 문서(표 {len(tables)}개)"
        return record
    kv = flatten_tables(tables)
    record["kv"] = kv
    lookup = {_canon(k): v for k, v in kv.items()}
    fields = {}
    for field, keys in {**FIELD_MAP.get(etype, {}), **CORRECTION_FIELDS}.items():
        for key in (keys,) if isinstance(keys, str) else keys:
            if _canon(key) in lookup:
                fields[field] = lookup[_canon(key)]
                break
    if "종속회사" in report_nm:
        # "(종속회사의주요경영사항)" 공시: 사건의 주체는 공시한 모회사가 아니라 종속회사다.
        # 표 첫 행이 "종속회사인 <이름> 의 주요경영사항 신고"라서 키에 이름이 들어 있다
        fields["scope"] = "subsidiary"
        for key in kv:
            m = SUBSIDIARY_KEY.match(key.strip())
            if m:
                fields["subsidiary"] = m.group(1).strip()
                break
    if record["is_correction"] and not fields.get("original_filed_on"):
        # 주요사항보고서 정정은 "정정관련 공시서류제출일" 행 대신
        # 제출 이력 표의 비고 열에 "최초 제출일"이 적힌다 (하나마이크론 회사분할결정 정정)
        first = _first_filing_date(tables)
        if first:
            fields["original_filed_on"] = first
    for field in NUMERIC:
        if field in fields:
            fields[field] = to_int(fields[field])
    if "ratio_pct" in fields:
        fields["ratio_pct"] = _number(fields["ratio_pct"])
    if etype == "asset_transaction" and to_int(fields.get("price_raw")) is not None:
        # 자산양수 서식의 양수가액 단위는 백만원이다 (DART 화면 대조로 20260626000363 확인)
        fields["price_krw"] = to_int(fields["price_raw"]) * 1_000_000
    record["fields"] = fields
    record["checks"] = _checks(etype, fields, record["is_correction"])
    return record


def _checks(etype: str, fields: dict, is_correction: bool) -> dict:
    checks: dict = {}
    amount, base, ratio = fields.get("amount_krw"), fields.get("base_krw"), fields.get("ratio_pct")
    if amount is not None and base and ratio is not None:
        checks["ratio_ok"] = abs(amount / base * 100 - ratio) <= _ratio_tolerance(ratio)
    required = REQUIRED.get(etype)
    if required and not is_correction:
        checks["missing"] = [f for f in required if fields.get(f) is None]
    if etype == "supply_contract" and "counterparty" in fields:
        checks["counterparty_named"] = not UNNAMED.search(fields["counterparty"].strip())
    return checks
