import warnings

import pytest
from fixtures import EVENT_DOC, PERIODIC_DOC, make_zip

from semigraph.errors import ParseError
from semigraph.parsing.report import EXPECTED_SECTIONS, parse_report, split_business_sections


def test_periodic_sections_and_tables():
    parsed = parse_report(make_zip({"a.xml": PERIODIC_DOC.encode()}))
    assert [n for n, _ in parsed.sections] == list(EXPECTED_SECTIONS)  # 목차 줄을 무시하고 본문을 선택
    body = {n: "\n".join(b) for n, b in parsed.sections}
    assert "HBM" in body["사업의 개요"]
    assert "재무 본문" not in body["기타 참고사항"]  # III장 이전에서 끊김
    assert parsed.tables[0]["customer_hint"] and parsed.tables[0]["rows"][1] == ["A사", "30%"]
    assert parsed.warnings == []


def test_picks_largest_file_in_zip():
    parsed = parse_report(make_zip({"small.xml": "<x/>", "main.xml": PERIODIC_DOC.encode()}))
    assert len(parsed.sections) == 7


def test_event_report_is_single_section():
    parsed = parse_report(make_zip({"e.xml": EVENT_DOC.encode()}), category="event")
    assert [n for n, _ in parsed.sections] == ["공시본문"]
    assert parsed.tables[0]["rows"][0] == ["투자금액", "1,000,000,000"]


def test_fallback_when_business_section_missing():
    parsed = parse_report(make_zip({"a.xml": b"<DOCUMENT><P>hello</P></DOCUMENT>"}))
    assert parsed.sections[0][0] == "전문(파싱실패)" and parsed.warnings


def test_split_edge_cases():
    assert split_business_sections(["아무 내용", "없음"]) == []
    assert split_business_sections(["II. 사업의 내용", "본문만", "III. 재무에 관한 사항"])[0][0] == "사업의 내용(전체)"
    # 제목이 두 줄로 쪼개진 경우
    split = split_business_sections(["II.", "사업의 내용", "1.", "사업의 개요", "본문", "III. 재무에 관한 사항"])
    assert split and split[0][0] == "사업의 개요"


def test_no_document_in_zip_raises():
    with pytest.raises(ParseError):
        parse_report(make_zip({"readme.txt": "x"}))


def test_no_xml_warning_leaks():
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # 경고가 새면 예외가 되어 실패
        # 우리 코드가 아니라 최신 lxml/bs4 조합이 내는 사용 중단 경고는 이 테스트의 관심(XML을 HTML로 읽는다는 경고) 밖이다
        warnings.filterwarnings("ignore", message=".*strip_cdata.*", category=DeprecationWarning)
        parse_report(make_zip({"a.xml": b'<?xml version="1.0"?><DOCUMENT><P>x</P></DOCUMENT>'}))


def test_event_doc_with_wrong_meta_charset():
    """meta는 euc-kr인데 실제는 UTF-8인 거래소 공시: 바이트를 파서에 맡기면 표 0개·본문 빈칸이 된다."""
    from fixtures import make_zip

    from semigraph.parsing.report import parse_report

    html = (
        '<html><head><meta content="text/html; charset=euc-kr" http-equiv="Content-Type">'
        "<STYLE>.a{color:red}</STYLE><title>SK하이닉스/신규시설투자등</title></head><body><table><tbody>"
        "<tr><td><span>투자금액(원)</span></td><td><span>35,224,600,000,000</span></td></tr>"
        "</tbody></table></body></html>"
    )
    parsed = parse_report(make_zip({"20260807800613.xml": html.encode("utf-8")}), "event")
    assert parsed.tables and parsed.tables[0]["rows"][0] == ["투자금액(원)", "35,224,600,000,000"]
    assert any("35,224,600,000,000" in ln for ln in parsed.sections[0][1])


def test_decode_document_falls_back_to_cp949():
    from semigraph.parsing.report import decode_document

    assert decode_document("한글".encode("cp949")) == "한글"
    assert decode_document("한글".encode()) == "한글"
