"""연결 재무제표(단일회사 전체 재무제표)에서 핵심 지표 추출."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from semigraph.io_utils import to_int

ANNUAL_REPORT_CODE = "11011"  # 사업보고서
FS_DIV = "CFS"  # 연결재무제표
FS_DIVS = ("CFS", "OFS")  # 연결 우선, 연결 데이터가 없으면 별도(OFS)로 대체


@dataclass(frozen=True)
class AccountRule:
    """지표 하나를 재무제표 행에서 찾는 규칙: 재무제표 구분 + (account_id 또는 계정명 정규식)."""

    statements: tuple
    account_ids: tuple
    name_pattern: str


ACCOUNT_RULES = {
    "revenue": AccountRule(("IS", "CIS"), ("ifrs-full_Revenue", "ifrs_Revenue"), r"^(매출액|수익\(매출액\)|영업수익)"),
    "operating_income": AccountRule(("IS", "CIS"), ("dart_OperatingIncomeLoss",), r"^영업이익"),
    "net_income": AccountRule(("IS", "CIS"), ("ifrs-full_ProfitLoss", "ifrs_ProfitLoss"), r"^당기순이익"),
    "total_assets": AccountRule(("BS",), ("ifrs-full_Assets", "ifrs_Assets"), r"^자산총계"),
    "total_liabilities": AccountRule(("BS",), ("ifrs-full_Liabilities", "ifrs_Liabilities"), r"^부채총계"),
    "total_equity": AccountRule(("BS",), ("ifrs-full_Equity", "ifrs_Equity"), r"^자본총계"),
}

METRIC_FIELDS = (
    "name",
    "corp_code",
    "year",
    "metric",
    "value",
    "unit",
    "fs_div",
    "account_nm",
    "account_id",
    "sj_div",
    "rcept_no",
)


class _JsonClient(Protocol):
    def get_json(self, path: str, **params) -> dict: ...


def fetch_financials(client: _JsonClient, corp_code: str, year: int, fs_div: str = FS_DIV) -> dict:
    return client.get_json(
        "fnlttSinglAcntAll.json",
        corp_code=corp_code,
        bsns_year=str(year),
        reprt_code=ANNUAL_REPORT_CODE,
        fs_div=fs_div,
    )


def extract_metrics(rows: list[dict], corp_code: str, name: str, year: int, fs_div: str = FS_DIV) -> list[dict]:
    """재무제표 행 목록에서 ACCOUNT_RULES 지표를 지표당 첫 일치 행으로 추출한다."""
    metrics = []
    for metric, rule in ACCOUNT_RULES.items():
        for row in rows:
            matched = row.get("account_id") in rule.account_ids or re.match(
                rule.name_pattern, row.get("account_nm", "")
            )
            if row.get("sj_div") not in rule.statements or not matched:
                continue
            value = to_int(row.get("thstrm_amount"))
            if value is None:
                continue
            metrics.append(
                {
                    "name": name,
                    "corp_code": corp_code,
                    "year": year,
                    "metric": metric,
                    "value": value,
                    "unit": "KRW",
                    "fs_div": fs_div,
                    "account_nm": row.get("account_nm"),
                    "account_id": row.get("account_id"),
                    "sj_div": row.get("sj_div"),
                    "rcept_no": row.get("rcept_no"),
                }
            )
            break
    return metrics
