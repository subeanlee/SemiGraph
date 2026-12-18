"""파일 입출력과 문자열·숫자 정규화 유틸."""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from semigraph.errors import SemigraphError


def read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: Iterable[dict], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def norm_name(name: str) -> str:
    """기업명 비교용 정규화: (주)·주식회사 제거, 공백 제거, 대문자화."""
    name = (name or "").replace("(주)", "").replace("㈜", "").replace("주식회사", "")
    return re.sub(r"\s+", "", name).upper()


def to_int(value: str | None) -> int | None:
    """'1,234' → 1234. 비어 있거나 '-'면 None."""
    text = (value or "").replace(",", "").strip()
    if text in ("", "-"):
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return None


def filter_by_names(rows: list[dict], only: str, key: str = "name") -> list[dict]:
    """쉼표로 구분한 기업명 목록(only)에 해당하는 행만 남긴다. only가 비어 있으면 전체."""
    if not only:
        return rows
    wanted = {norm_name(x) for x in only.split(",") if x.strip()}
    picked = [r for r in rows if norm_name(r[key]) in wanted]
    if not picked:
        raise SemigraphError(f"--only 에 해당하는 기업이 없습니다: {only}")
    return picked
