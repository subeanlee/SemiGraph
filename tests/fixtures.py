"""테스트용 가짜 DART 응답. 실제 DART 응답이 아니라 구조 검증용이다."""

import io
import zipfile

CORP_XML = """<?xml version="1.0" encoding="UTF-8"?><result>
<list><corp_code>00000001</corp_code><corp_name>에스케이하이닉스</corp_name><stock_code>000001</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00000002</corp_code><corp_name>한미반도체</corp_name><stock_code>000002</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00000003</corp_code><corp_name>한미반도체</corp_name><stock_code> </stock_code><modify_date>20260101</modify_date></list>
</result>"""

PERIODIC_DOC = """<DOCUMENT><BODY>
<SECTION-1><TITLE>목차</TITLE><P>II. 사업의 내용</P><P>III. 재무에 관한 사항</P></SECTION-1>
<SECTION-1><TITLE>I. 회사의 개요</TITLE><P>회사 개요 본문</P></SECTION-1>
<SECTION-1><TITLE>II. 사업의 내용</TITLE>
<SECTION-2><TITLE>1. 사업의 개요</TITLE><P>HBM을 생산한다. 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
<SECTION-2><TITLE>2. 주요 제품 및 서비스</TITLE><P>DRAM, NAND 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
<SECTION-2><TITLE>3. 원재료 및 생산설비</TITLE><P>원재료 본문 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
<SECTION-2><TITLE>4. 매출 및 수주상황</TITLE><P>주요 매출처 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P>
<TABLE><TR><TD>매출처</TD><TD>비중</TD></TR><TR><TD>A사</TD><TD>30%</TD></TR></TABLE></SECTION-2>
<SECTION-2><TITLE>5. 위험관리 및 파생거래</TITLE><P>위험 본문 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
<SECTION-2><TITLE>6. 주요계약 및 연구개발활동</TITLE><P>연구 본문 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
<SECTION-2><TITLE>7. 기타 참고사항</TITLE><P>기타 본문 가나다라마바사 아자차카타파하 가나다라마바사 아자차카타파하</P></SECTION-2>
</SECTION-1>
<SECTION-1><TITLE>III. 재무에 관한 사항</TITLE><P>재무 본문</P></SECTION-1>
</BODY></DOCUMENT>"""

EVENT_DOC = """<DOCUMENT><BODY><P>신규시설투자 공시</P>
<TABLE><TR><TD>투자금액</TD><TD>1,000,000,000</TD></TR></TABLE></BODY></DOCUMENT>"""


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _f(nm, no, dt):
    return {"corp_code": "00000001", "report_nm": nm, "rcept_no": no, "rcept_dt": dt, "flr_nm": "x"}


FILINGS = [
    _f("사업보고서 (2025.12)", "20260310000001", "20260310"),
    _f("[기재정정]사업보고서 (2025.12)", "20260320000002", "20260320"),
    _f("사업보고서 (2024.12)", "20250310000003", "20250310"),
    _f("사업보고서 (2023.12)", "20240310000004", "20240310"),
    _f("분기보고서 (2025.09)", "20251110000005", "20251110"),
    _f("분기보고서 (2026.09)", "20261110000006", "20261110"),
    _f("신규시설투자등", "20260101000007", "20260101"),
    _f("단일판매ㆍ공급계약체결", "20260102000008", "20260102"),
    _f("임원ㆍ주요주주특정증권등소유상황보고서", "20260103000009", "20260103"),
]

FIN = {
    "status": "000",
    "list": [
        {
            "rcept_no": "R",
            "sj_div": "BS",
            "account_id": "ifrs-full_Assets",
            "account_nm": "자산총계",
            "thstrm_amount": "1,000",
        },
        {
            "rcept_no": "R",
            "sj_div": "BS",
            "account_id": "ifrs-full_Liabilities",
            "account_nm": "부채총계",
            "thstrm_amount": "400",
        },
        {
            "rcept_no": "R",
            "sj_div": "BS",
            "account_id": "ifrs-full_Equity",
            "account_nm": "자본총계",
            "thstrm_amount": "600",
        },
        {"rcept_no": "R", "sj_div": "CIS", "account_id": "-", "account_nm": "매출액", "thstrm_amount": "500"},
        {
            "rcept_no": "R",
            "sj_div": "CIS",
            "account_id": "dart_OperatingIncomeLoss",
            "account_nm": "영업이익",
            "thstrm_amount": "-50",
        },
        {
            "rcept_no": "R",
            "sj_div": "CIS",
            "account_id": "ifrs-full_ProfitLoss",
            "account_nm": "당기순이익(손실)",
            "thstrm_amount": "30",
        },
    ],
}
