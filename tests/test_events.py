"""수시공시 구조화 테스트. 입력 표는 실제 공시 표의 행 구조(번호 행 + rowspan으로 앞 칸이 빈 행)를 그대로 옮겼다."""

from dataclasses import replace

from semigraph import pipeline
from semigraph.events import classify_event, extract_event, flatten_tables
from semigraph.io_utils import read_jsonl

META = {"rcept_no": "20261006800023", "name": "한미반도체", "corp_code": "00161383", "rcept_dt": "20261006"}

FACILITY = [
    ["1. 투자구분", "신규시설투자"],
    ["- 투자대상", "용인 반도체 클러스터 2기 Fab 건설"],
    ["2. 투자내역", "투자금액(원)", "35,224,600,000,000"],
    ["자기자본(원)", "120,666,750,890,698"],
    ["자기자본대비(%)", "29.19"],
    ["대규모법인여부", "해당"],
    ["3. 투자목적", "메모리 수요 대응 위한 중장기 생산 기반 확보"],
    ["4. 투자기간", "시작일", "2026-08-07"],
    ["종료일", "2031-10-31"],
    ["5. 이사회결의일(결정일)", "2026-08-07"],
    ["- 사외이사 참석여부", "참석(명)", "6"],
    ["불참(명)", "0"],
]

SUPPLY = [
    ["1. 판매ㆍ공급계약 구분", "기타 판매ㆍ공급계약"],
    ["- 세부내용", "AI 반도체 기판 제조용 대면적 micro SAW & VISION PLACEMENT(MSVP) 장비 수주"],
    ["2. 계약내역", "계약금액(원)", "24,480,000,000"],
    ["최근매출액(원)", "576,684,619,527"],
    ["매출액대비(%)", "4.24"],
    ["대규모법인여부", "미해당"],
    ["3. 계약상대", "삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)"],
    ["- 회사와의 관계", "-"],
    ["4. 판매ㆍ공급지역", "한국"],
    ["5. 계약기간", "시작일", "2026-10-02"],
    ["종료일", "2027-12-17"],
    ["7. 계약(수주)일", "2026-10-02"],
]


def test_classify_event():
    assert classify_event("신규시설투자등(자율공시)") == "facility_investment"
    assert classify_event("단일판매ㆍ공급계약체결(자율공시)") == "supply_contract"
    assert classify_event("[기재정정]타법인주식및출자증권취득결정") == "equity_investment"
    assert classify_event("주권매매거래정지 (분할)") == "trading_halt"  # '분할'만으로 합병·분할로 분류하지 않는다
    assert classify_event("주식분할결정") == "stock_split"
    assert classify_event("특수관계인으로부터자산양수") == "asset_transaction"
    assert classify_event("증권신고서(분할)") == "other"
    assert classify_event("회사합병결정(종속회사의주요경영사항)") == "merger_split"
    assert classify_event("[기재정정]주요사항보고서(영업양수결정)") == "business_acquisition"
    assert classify_event("영업양도결정(종속회사의주요경영사항)") == "business_disposal"
    assert classify_event("합병등종료보고서(영업양수도)") == "other"  # 끝난 일을 알리는 보고서는 결정이 아니다


def test_flatten_uses_group_for_rowspan_rows():
    kv = flatten_tables([FACILITY])
    assert kv["투자내역/자기자본(원)"] == "120,666,750,890,698"  # 앞 칸이 비어 있던 행이 그룹에 붙는다
    assert kv["투자기간/종료일"] == "2031-10-31"
    assert kv["투자구분/투자대상"] == "용인 반도체 클러스터 2기 Fab 건설"


def test_facility_investment_fields_and_ratio_check():
    rec = extract_event(dict(META, report_nm="신규시설투자등"), [FACILITY])
    f = rec["fields"]
    assert rec["event_type"] == "facility_investment"
    assert f["amount_krw"] == 35_224_600_000_000 and f["base_krw"] == 120_666_750_890_698 and f["ratio_pct"] == 29.19
    assert rec["checks"]["ratio_ok"] is True and rec["checks"]["missing"] == []


def test_supply_contract_counterparty_and_checks():
    rec = extract_event(dict(META, report_nm="단일판매ㆍ공급계약체결(자율공시)"), [SUPPLY])
    assert rec["fields"]["counterparty"].startswith("삼성전기")
    assert rec["fields"]["start"] == "2026-10-02" and rec["fields"]["end"] == "2027-12-17"
    assert rec["checks"]["ratio_ok"] is True and rec["checks"]["counterparty_named"] is True


def test_supply_contract_name_is_read_when_the_form_labels_it_contract_name():
    # 한미반도체 공급계약 3건은 "- 세부내용" 대신 "- 체결계약명" 칸에 계약 내용(HBM 제조용 장비)이 적혀 있다
    rows = [list(r) for r in SUPPLY]
    rows[1] = ["- 체결계약명", "HBM 제조용 장비 수주"]
    rec = extract_event(dict(META, report_nm="단일판매ㆍ공급계약체결"), [rows])
    assert rec["fields"]["detail"] == "HBM 제조용 장비 수주"


def test_ratio_mismatch_is_flagged():
    rows = [list(r) for r in SUPPLY]
    rows[4] = ["매출액대비(%)", "9.99"]
    rec = extract_event(dict(META, report_nm="단일판매ㆍ공급계약체결"), [rows])
    assert rec["checks"]["ratio_ok"] is False


def test_unnamed_counterparty():
    rows = [list(r) for r in SUPPLY]
    rows[6] = ["3. 계약상대", "-"]
    rec = extract_event(dict(META, report_nm="단일판매ㆍ공급계약체결"), [rows])
    assert rec["checks"]["counterparty_named"] is False


def test_correction_keeps_metadata_and_skips_before_after_table():
    rows = [
        ["정정일자", "2026-11-30"],
        ["1. 정정관련 공시서류", "신규 시설투자 등(자율공시)"],
        ["2. 정정관련 공시서류제출일", "2025-06-20"],
        ["3. 정정사유", "첨단 클린룸 설비 도입에 따른 투자금액 증가와 투자기간 연장"],
        ["4. 정정사항"],
        ["정정항목", "정정전", "정정후"],
        ["2. 투자내역", "- 투자금액(원)", "44,555,485,000"],
    ]
    rec = extract_event(dict(META, report_nm="[기재정정]신규시설투자등(자율공시)"), [rows])
    assert rec["is_correction"] and rec["fields"]["original_filed_on"] == "2025-06-20"
    assert rec["fields"]["corrected_on"] == "2026-11-30"
    assert "checks" in rec and "missing" not in rec["checks"]  # 정정공시는 필수 필드 검사에서 제외
    assert not any("정정전" in k for k in rec["kv"])


def test_large_or_empty_documents_are_skipped():
    big = extract_event(dict(META, report_nm="증권신고서(분할)"), [[["a", "b"]]] * 101)
    assert big["skipped"].startswith("대형 문서")
    assert extract_event(dict(META, report_nm="신규시설투자등"), [])["skipped"] == "표 없음"


def test_run_events_end_to_end(settings, client):
    from test_pipeline import run_all

    s = replace(run_all(settings, client), only="SK하이닉스")
    pipeline.run_events(s)
    events = read_jsonl(s.paths.events_jsonl)
    assert events and all(e["event_type"] for e in events)
    assert any(e["kv"].get("투자금액") == "1,000,000,000" for e in events)
    from semigraph.qa import build_qa_report

    assert "## 3. 수시공시 구조화" in build_qa_report(s.paths)


def test_ratio_tolerance_follows_disclosed_precision():
    from semigraph.events import _checks

    # 삼성전자 20250728800035: 22.76조/300.87조 = 7.566% 를 공시는 소수 첫째 자리 7.6 으로 표기
    f = {"amount_krw": 22_764_764_160_000, "base_krw": 300_870_903_000_000, "ratio_pct": 7.6}
    assert _checks("supply_contract", f, False)["ratio_ok"] is True
    # 한미반도체 20250620800077: 5.2654% 를 공시는 버림으로 5.26 표기
    f3 = {"amount_krw": 28_480_000_000, "base_krw": 540_887_863_389, "ratio_pct": 5.26}
    assert _checks("facility_investment", f3, False)["ratio_ok"] is True
    # 소수 둘째 자리 표기에서 한 단위(0.01)를 넘게 어긋나면 불일치
    f2 = {"amount_krw": 35_224_600_000_000, "base_krw": 120_666_750_890_698, "ratio_pct": 29.21}
    assert _checks("facility_investment", f2, False)["ratio_ok"] is False


def test_counterparty_named_detects_anonymized_descriptions():
    from semigraph.events import UNNAMED

    for anon in ["글로벌 대형기업", "A사", "고객B", "해외 고객사", "비공개", "-", ""]:
        assert UNNAMED.search(anon), anon
    for named in [
        "삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)",
        "SK하이닉스(SK Hynix Inc.)",
        "UTAC Thai Limited.",
        "ASE [Advanced Semiconductor Engineering,Inc.]",
    ]:
        assert not UNNAMED.search(named), named


def test_other_event_types_use_alternative_keys_and_keep_unit_unknown_raw():
    equity = [
        ["1. 발행회사", "회사명", "스페이스엑스(Space X)"],
        ["2. 취득내역", "취득금액(원)", "50,000,000,000"],
        ["", "자기자본(원)", "690,327,519,537"],
        ["", "자기자본대비(%)", "7.24"],
        ["3. 취득방법", "장내 매수"],
    ]
    rec = extract_event(dict(META, report_nm="타법인주식및출자증권취득결정"), [equity])
    f = rec["fields"]
    assert f["issuer"].startswith("스페이스엑스") and f["amount_krw"] == 50_000_000_000 and f["method"] == "장내 매수"
    assert rec["checks"]["ratio_ok"] is True

    merger = [
        ["합병방법", "A가 B를 흡수합병"],
        ["합병상대회사", "회사명", "(주)디비월드건설"],
        ["합병일정", "합병기일", "2025-10-01"],
    ]
    f = extract_event(dict(META, report_nm="회사합병결정"), [merger])["fields"]
    assert (
        f["method"].startswith("A가")
        and f["counterparty"] == "(주)디비월드건설"
        and f["effective_date"] == "2025-10-01"
    )
    split = [["분할방법", "인적분할"], ["분할설립회사", "회사명", "하나마이크론(가칭)"]]
    assert (
        extract_event(dict(META, report_nm="회사분할결정"), [split])["fields"]["counterparty"] == "하나마이크론(가칭)"
    )

    asset = [["2. 자산양수 내역", "가. 양수일자", "2026.07.01"], ["", "다. 양수가액", "24,879"]]
    f = extract_event(dict(META, report_nm="자산양수"), [asset])["fields"]
    assert f["price_raw"] == "24,879" and f["price_krw"] == 24_879_000_000 and "amount_krw" not in f

    capital = [
        ["신주의 종류와 수", "보통주식 (주)", "17,790,000"],
        ["자금조달의 목적", "시설자금 (원)", "45,453,450,000,000"],
    ]
    f = extract_event(dict(META, report_nm="유상증자결정"), [capital])["fields"]
    assert f["new_shares"] == 17_790_000 and f["facility_funds_krw"] == 45_453_450_000_000


def test_first_filing_date_is_read_from_submission_history_table():
    # 주요사항보고서 정정: "정정관련 공시서류제출일" 행 없이, 제출 이력 표의 비고 열에 최초 제출일이 있다 (하나마이크론 회사분할결정 정정)
    meta = {**META, "report_nm": "[기재정정]주요사항보고서(회사분할결정)", "rcept_no": "20250725000548"}
    tables = [
        [["일자", "문서명", "비고"],
         ["2025년 01월 17일", "주요사항보고서(회사분할결정)", "최초 제출일"],
         ["2025년 04월 22일", "[정정] 주요사항보고서(회사분할결정)", "정정"],
         ["2025년 07월 25일", "[정정] 주요사항보고서(회사분할결정)", "정정(\"빨간색 글씨\")"]],
    ]  # fmt: skip
    rec = extract_event(meta, tables)
    assert rec["is_correction"] and rec["fields"]["original_filed_on"] == "2025년 01월 17일"
    # 이미 읽은 값이 있으면 덮어쓰지 않고, 정정이 아닌 문서에는 적용하지 않는다
    plain = extract_event({**META, "report_nm": "주요사항보고서(회사분할결정)"}, tables)
    assert "original_filed_on" not in plain["fields"]


def test_subsidiary_disclosure_is_marked_and_names_the_subsidiary():
    # "(종속회사의주요경영사항)" 공시는 사건의 주체가 종속회사다. 표 첫 행이 "종속회사인 <이름> 의 주요경영사항 신고"
    meta = {**META, "report_nm": "유상증자결정(종속회사의주요경영사항)", "rcept_no": "20260303801345", "name": "SK하이닉스"}
    tables = [[["종속회사인", "Solidigm Inc.", "의 주요경영사항 신고"], ["1. 신주의 종류와 수", "보통주식(주)", "1,651,029,378"]]]
    rec = extract_event(meta, tables)
    assert rec["event_type"] == "capital_increase"
    assert rec["fields"]["scope"] == "subsidiary" and rec["fields"]["subsidiary"] == "Solidigm Inc."
    # 본사 자신의 공시에는 붙지 않는다
    own = extract_event({**meta, "report_nm": "유상증자결정"}, tables)
    assert "scope" not in own["fields"] and "subsidiary" not in own["fields"]
