"""S3에 올려 둔 그래프 CSV를 내려받아 CSV 백엔드가 읽을 폴더를 만든다(AWS Lambda용).

Lambda는 /tmp 외에는 쓸 수 없고 Neo4j도 없으므로, 시작할 때 필요한 CSV 8개를 /tmp로 내려받은 뒤
기존 CsvGraphStore가 그 폴더를 읽는다. 자격 증명은 코드에 넣지 않는다(Lambda 실행 역할 또는 로컬 환경변수).

환경변수
  SEMIGRAPH_S3_BUCKET   버킷 이름(필수)
  SEMIGRAPH_S3_PREFIX   폴더 경로(기본 graph/)
  SEMIGRAPH_S3_CACHE    내려받을 위치(기본 시스템 임시 폴더 아래 semigraph_graph)
  AWS_REGION            리전(boto3가 읽는다)
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from semigraph.errors import SemigraphError

# CsvGraphStore가 읽는 파일. 이 목록과 evaluation/graphstore.py의 rd(...) 호출이 같아야 한다(시험이 확인한다).
REQUIRED_FILES = (
    "event.csv",
    "company.csv",
    "external_org.csv",
    "announced.csv",
    "involves_company.csv",
    "involves_external.csv",
    "about.csv",
    "corrects.csv",
)


def _client():
    try:
        import boto3
    except ImportError as e:
        raise SemigraphError("boto3가 필요합니다: pip install '.[s3]'") from e
    return boto3.client("s3")


def download_graph(bucket: str, prefix: str, dest: Path, client=None) -> Path:
    """bucket/prefix 아래 필수 CSV를 dest로 내려받고 dest를 돌려준다. 하나라도 없으면 오류."""
    if not bucket:
        raise SemigraphError("SEMIGRAPH_S3_BUCKET 이 비어 있습니다.")
    client = client or _client()
    prefix = prefix.strip("/")
    dest.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_FILES:
        key = f"{prefix}/{name}" if prefix else name
        try:
            client.download_file(bucket, key, str(dest / name))
        except Exception as e:  # 권한·키 없음 등. 자격 증명이 새지 않게 종류와 키만 알린다.
            raise SemigraphError(f"S3에서 {key} 를 내려받지 못했습니다({type(e).__name__}).") from e
    return dest


def graph_dir_from_env(client=None) -> Path:
    cache = os.environ.get("SEMIGRAPH_S3_CACHE") or str(Path(tempfile.gettempdir()) / "semigraph_graph")
    return download_graph(os.environ.get("SEMIGRAPH_S3_BUCKET", ""), os.environ.get("SEMIGRAPH_S3_PREFIX", "graph/"), Path(cache), client)
