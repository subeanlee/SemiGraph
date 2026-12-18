import copy
import json
from pathlib import Path

import pytest
from fixtures import CORP_XML, EVENT_DOC, FILINGS, FIN, PERIODIC_DOC, make_zip

from semigraph.dart.client import DartError
from semigraph.settings import DataPaths, Settings


class FakeClient:
    """DartClient 대역. 호출 기록(calls)으로 캐시·재시도 동작을 검증한다."""

    def __init__(self):
        self.calls = []

    def get_bytes(self, path, **params):
        self.calls.append((path, params))
        if path == "corpCode.xml":
            return make_zip({"CORPCODE.xml": CORP_XML})
        if path == "document.xml":
            event = params["rcept_no"] in ("20260101000007", "20260102000008")
            return make_zip({f"{params['rcept_no']}.xml": (EVENT_DOC if event else PERIODIC_DOC).encode()})
        raise DartError(f"unexpected bytes call {path}")

    def get_json(self, path, **params):
        self.calls.append((path, params))
        if path == "list.json":  # 2페이지로 쪼개 페이지네이션 검증
            chunk = FILINGS[:5] if params["page_no"] == 1 else FILINGS[5:]
            return {"status": "000", "total_page": 2, "list": copy.deepcopy(chunk)}
        if path == "fnlttSinglAcntAll.json":
            if params["bsns_year"] == "2023":
                return {"status": "013", "message": "no data"}
            return json.loads(json.dumps(FIN))
        raise DartError(f"unexpected json call {path}")


@pytest.fixture
def client():
    return FakeClient()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    companies = tmp_path / "companies.csv"
    companies.write_text(
        "name,role,aliases,stock_code\nSK하이닉스,IDM,에스케이하이닉스,\n한미반도체,장비,,\n없는회사,기타,,\n",
        encoding="utf-8",
    )
    return Settings(
        paths=DataPaths(tmp_path / "data"),
        companies_csv=companies,
        since="20241210",
        until="20261210",
        max_events=10,
        qa_min_chars=20,
    )
