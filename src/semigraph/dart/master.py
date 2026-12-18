"""기업 마스터: 기업명 → DART 고유번호(corp_code) 해소."""

from __future__ import annotations

import io
import logging
import xml.etree.ElementTree as ET
import zipfile
from typing import Protocol

from semigraph.errors import SemigraphError
from semigraph.io_utils import norm_name
from semigraph.settings import DataPaths

log = logging.getLogger(__name__)

CORP_FIELDS = ("corp_code", "corp_name", "stock_code", "modify_date")


class _BytesClient(Protocol):
    def get_bytes(self, path: str, **params) -> bytes: ...


def load_corp_codes(client: _BytesClient, paths: DataPaths) -> list[dict[str, str]]:
    """DART 공시대상회사 목록(corpCode.xml ZIP). 한 번 받으면 raw에 보관해 재사용한다."""
    zip_path = paths.corpcode_zip()
    if not zip_path.exists():
        content = client.get_bytes("corpCode.xml")
        if content[:2] != b"PK":
            raise SemigraphError("corpCode.xml 응답이 ZIP이 아닙니다: " + content[:200].decode("utf-8", "replace"))
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        zip_path.write_bytes(content)
    return read_corp_codes(paths)


def read_corp_codes(paths: DataPaths) -> list[dict[str, str]]:
    """이미 받은 corpCode ZIP만 읽는다 (네트워크 없음)."""
    with zipfile.ZipFile(io.BytesIO(paths.corpcode_zip().read_bytes())) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".xml"))
        root = ET.fromstring(zf.read(name))
    return [{k: (el.findtext(k) or "").strip() for k in CORP_FIELDS} for el in root.iter("list")]


def resolve_companies(companies: list[dict[str, str]], corps: list[dict[str, str]]) -> list[dict[str, str]]:
    """companies.csv의 각 행을 상장사(종목코드 있음) 중 정확히 1곳에 매칭한다.

    stock_code 열이 있으면 그것으로, 없으면 기업명·별칭(aliases, '|' 구분)으로 매칭한다.
    """
    listed = [c for c in corps if c["stock_code"]]
    resolved = []
    for row in companies:
        code = (row.get("stock_code") or "").strip()
        names = {norm_name(row["name"])} | {norm_name(a) for a in (row.get("aliases") or "").split("|") if a}
        hits = [c for c in listed if (c["stock_code"] == code if code else norm_name(c["corp_name"]) in names)]
        out = {"name": row["name"], "role": row["role"], "corp_code": "", "stock_code": "", "corp_name": ""}
        if len(hits) == 1:
            out.update(
                corp_code=hits[0]["corp_code"],
                stock_code=hits[0]["stock_code"],
                corp_name=hits[0]["corp_name"],
                status="OK",
            )
        else:
            near = [c for c in listed if norm_name(row["name"]) in norm_name(c["corp_name"])][:5]
            out["status"] = "AMBIGUOUS" if hits else "UNRESOLVED"
            out["corp_name"] = ", ".join(f"{c['corp_name']}({c['stock_code']})" for c in near)  # 유사 후보 안내
        resolved.append(out)
    return resolved
