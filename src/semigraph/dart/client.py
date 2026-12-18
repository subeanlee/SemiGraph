"""OpenDART HTTP 클라이언트.

API 키는 요청 쿼리로만 전송하고, 로그와 예외 메시지에는 남기지 않는다
(requests 예외 메시지에는 키가 담긴 URL이 들어갈 수 있어 예외 클래스명만 기록한다).
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import requests

from semigraph.errors import SemigraphError
from semigraph.settings import BASE_URL

log = logging.getLogger(__name__)

STATUS_OK = "000"
STATUS_NO_DATA = "013"
STATUS_RATE_LIMIT = "020"


class DartError(SemigraphError):
    """DART API 호출 실패."""


class DartClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        sleep: float = 0.25,
        backoff: float = 1.0,
        retries: int = 3,
        timeout: int = 60,
        base_url: str = BASE_URL,
    ) -> None:
        if not api_key:
            raise DartError("환경변수 DART_API_KEY가 없습니다. 예: export DART_API_KEY=발급받은키")
        self._api_key = api_key
        self._session = session or requests.Session()
        self._sleep, self._backoff = sleep, backoff
        self._retries, self._timeout = retries, timeout
        self._base_url = base_url

    @classmethod
    def from_env(cls, **kwargs: Any) -> DartClient:
        return cls(os.environ.get("DART_API_KEY", "").strip(), **kwargs)

    def get_bytes(self, path: str, **params: Any) -> bytes:
        """원본 응답 바이트(JSON/ZIP 등). 네트워크 오류는 재시도한다."""
        query = dict(params, crtfc_key=self._api_key)
        last = "unknown"
        for attempt in range(self._retries):
            try:
                resp = self._session.get(f"{self._base_url}/{path}", params=query, timeout=self._timeout)
                resp.raise_for_status()
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                last = f"{type(exc).__name__}" + (f" HTTP {status}" if status else "")
                time.sleep(self._backoff * 2**attempt)
                continue
            time.sleep(self._sleep)
            return resp.content
        raise DartError(f"요청 실패({path}): {last}")

    def get_json(self, path: str, **params: Any) -> dict:
        """JSON 응답. status 000(정상)·013(데이터 없음)만 반환하고 나머지는 예외."""
        raw = self.get_bytes(path, **params)
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise DartError(f"JSON이 아닌 응답({path})") from exc
        status = data.get("status")
        if status in (STATUS_OK, STATUS_NO_DATA):
            return data
        if status == STATUS_RATE_LIMIT:
            raise DartError("020: 요청 제한 초과. 시간을 두고 다시 실행하세요(받은 파일은 건너뜁니다).")
        raise DartError(f"{status}: {data.get('message')}")
