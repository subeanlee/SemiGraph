import pytest
from fixtures import CORP_XML, FILINGS, FIN, make_zip

from semigraph.dart.client import DartClient, DartError
from semigraph.dart.filings import classify, select_events, select_targets
from semigraph.dart.financials import extract_metrics
from semigraph.dart.master import load_corp_codes, resolve_companies
from semigraph.io_utils import norm_name, to_int
from semigraph.settings import DataPaths


def test_norm_name_and_to_int():
    assert norm_name("(주) 에스케이 하이닉스") == "에스케이하이닉스"
    assert to_int("1,234") == 1234 and to_int("-50") == -50
    assert to_int("-") is None and to_int("") is None and to_int("abc") is None


def test_classify():
    assert classify("사업보고서 (2025.12)") == "periodic"
    assert classify("[기재정정]분기보고서 (2026.09)") == "periodic"
    assert classify("신규시설투자등") == "event"
    assert classify("임원ㆍ주요주주특정증권등소유상황보고서") == "other"
    # 첨부 서류만 바꾸는 정정은 본문 파일이 없어 수집 대상에서 뺀다
    assert classify("[첨부정정]주요사항보고서(회사분할결정)") == "other"
    assert classify("[첨부정정]분기보고서 (2025.03)") == "other"
    assert classify("[기재정정]주요사항보고서(회사분할결정)") == "event"


def test_select_targets_prefers_latest_correction_and_latest_interim():
    picked = {f["report_nm"] for f in select_targets(FILINGS, n_annual=2)}
    assert picked == {"[기재정정]사업보고서 (2025.12)", "사업보고서 (2024.12)", "분기보고서 (2026.09)"}


def test_select_targets_skips_stale_interim():
    stale = [f for f in FILINGS if "2026.09" not in f["report_nm"]]  # 최신 사업보고서(2025.12)보다 오래된 분기만 남음
    assert all("분기" not in f["report_nm"] for f in select_targets(stale, 2))


def test_select_events_limit_and_order():
    assert [f["rcept_no"] for f in select_events(FILINGS, 5)] == ["20260102000008", "20260101000007"]
    assert [f["rcept_no"] for f in select_events(FILINGS, 1)] == ["20260102000008"]
    assert select_events(FILINGS, 0) == []


def test_resolve_companies_alias_and_unlisted_filter(client, tmp_path):
    corps = load_corp_codes(client, DataPaths(tmp_path))
    rows = [
        {"name": "SK하이닉스", "role": "a", "aliases": "에스케이하이닉스"},
        {"name": "한미반도체", "role": "b", "aliases": ""},
        {"name": "없는회사", "role": "c", "aliases": ""},
    ]
    by = {r["name"]: r for r in resolve_companies(rows, corps)}
    assert by["SK하이닉스"]["corp_code"] == "00000001"
    assert by["한미반도체"]["corp_code"] == "00000002"  # 비상장 동명 법인(00000003) 제외
    assert by["없는회사"]["status"] == "UNRESOLVED"


def test_resolve_by_stock_code(client, tmp_path):
    corps = load_corp_codes(client, DataPaths(tmp_path))
    rows = [{"name": "아무이름", "role": "a", "aliases": "", "stock_code": "000002"}]
    assert resolve_companies(rows, corps)[0]["corp_code"] == "00000002"


def test_extract_metrics():
    got = {m["metric"]: m["value"] for m in extract_metrics(FIN["list"], "1", "x", 2025)}
    assert got == {
        "revenue": 500,
        "operating_income": -50,
        "net_income": 30,
        "total_assets": 1000,
        "total_liabilities": 400,
        "total_equity": 600,
    }


def test_client_requires_key_and_hides_it_in_errors():
    with pytest.raises(DartError):
        DartClient("")

    class Boom:
        def get(self, url, params, timeout):
            import requests

            raise requests.ConnectionError(f"failed {url}?crtfc_key={params['crtfc_key']}")

    c = DartClient("SECRET-KEY", session=Boom(), sleep=0, backoff=0, retries=2)
    with pytest.raises(DartError) as exc:
        c.get_json("list.json")
    assert "SECRET-KEY" not in str(exc.value)


def test_client_status_handling():
    class Resp:
        def __init__(self, body):
            self.content = body

        def raise_for_status(self):
            pass

    class Sess:
        def __init__(self, body):
            self.body = body

        def get(self, url, params, timeout):
            return Resp(self.body)

    ok = DartClient("k", session=Sess(b'{"status":"013","message":"x"}'), sleep=0)
    assert ok.get_json("a")["status"] == "013"
    with pytest.raises(DartError, match="요청 제한"):
        DartClient("k", session=Sess(b'{"status":"020"}'), sleep=0).get_json("a")
    with pytest.raises(DartError, match="JSON이 아닌"):
        DartClient("k", session=Sess(b"<html>"), sleep=0).get_json("a")


def test_zip_helper_is_zip():
    assert make_zip({"a.xml": CORP_XML})[:2] == b"PK"
