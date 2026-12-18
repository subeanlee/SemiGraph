"""공시 원문(ZIP) 다운로드."""

from __future__ import annotations

import logging
from typing import Protocol

from semigraph.settings import DataPaths

log = logging.getLogger(__name__)


class _BytesClient(Protocol):
    def get_bytes(self, path: str, **params) -> bytes: ...


def download_documents(client: _BytesClient, paths: DataPaths, targets: list[dict]) -> list[str]:
    """target_docs 행들의 원문을 raw에 저장한다. 이미 있으면 건너뛰고, 실패한 접수번호 목록을 반환한다."""
    failed: list[str] = []
    for t in targets:
        path = paths.doc_zip(t["corp_code"], t["rcept_no"])
        if path.exists():
            continue
        content = client.get_bytes("document.xml", rcept_no=t["rcept_no"])
        if content[:2] != b"PK":  # 오류 시 ZIP이 아니라 상태 메시지 XML이 온다
            log.warning("[실패] %s %s: %s", t["name"], t["rcept_no"], content[:200].decode("utf-8", "replace"))
            failed.append(t["rcept_no"])
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        log.info("[저장] %s %s (%s) %s bytes", t["name"], t["report_nm"], t["rcept_no"], f"{len(content):,}")
    return failed
