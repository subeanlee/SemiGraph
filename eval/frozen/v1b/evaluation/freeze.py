"""평가 버전 동결. 골든셋을 돌리기 전에 코드·프롬프트·채점 파일·입력 데이터의 해시를 기록해 두고, 실행 때 바뀌지 않았는지 확인한다.

  freeze  : eval/frozen/<태그>/ 에 평가 코드와 평가 파일의 복사본(읽기 전용)과 해시 목록(MANIFEST.txt)을 만든다.
  check   : 지금 파일이 동결본과 같은지 비교한다(다르면 어떤 파일이 다른지 알려 준다).

복사하는 파일: 평가 패키지의 *.py, golden_set_v1.csv, scoring_spec_v1.json, dev_set.json, Modelfile.
해시만 기록하는 파일(용량이 크거나 재생성 가능): RAG 인덱스 파일, 그래프 CSV. 이 파일이 바뀌면 같은 코드라도 결과가 달라진다.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from semigraph.errors import SemigraphError

EVAL_FILES = ("golden_set_v1.csv", "scoring_spec_v1.json", "dev_set.json", "Modelfile")
INDEX_FILES = ("faiss.index", "chunks.jsonl", "queries.json", "queries.npy")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _package_dir(package_dir: Path | None) -> Path:
    return package_dir or Path(__file__).parent


def tracked(eval_dir: Path, data_dir: Path, index_dir: Path, package_dir: Path | None = None) -> tuple[dict[str, Path], dict[str, Path]]:
    """(복사하는 파일, 해시만 기록하는 파일). 키는 동결 폴더 안의 상대 경로 이름."""
    copy = {f"evaluation/{p.name}": p for p in sorted(_package_dir(package_dir).glob("*.py"))}
    copy |= {name: eval_dir / name for name in EVAL_FILES if (eval_dir / name).exists()}
    ref = {f"index/{name}": index_dir / name for name in INDEX_FILES if (index_dir / name).exists()}
    graph_dir = data_dir / "processed" / "graph"
    ref |= {f"graph/{p.name}": p for p in sorted(graph_dir.glob("*.csv"))} if graph_dir.exists() else {}
    return copy, ref


def freeze(tag: str, eval_dir: Path, data_dir: Path, index_dir: Path, *, package_dir: Path | None = None, force: bool = False) -> Path:
    dest = eval_dir / "frozen" / tag
    if dest.exists():
        if not force:
            raise SemigraphError(f"이미 동결된 버전입니다: {dest}. 새 버전은 다른 태그(예: v2)로 만드세요.")
        for p in dest.rglob("*"):
            if p.is_file():
                p.chmod(0o644)
        shutil.rmtree(dest)
    copy, ref = tracked(eval_dir, data_dir, index_dir, package_dir)
    lines = [f"# 동결 {tag}  {datetime.now():%Y-%m-%d %H:%M}", "# 형식: 해시  이름  (복사=동결 폴더에 복사본 있음 / 참조=해시만 기록)"]
    for name, src in copy.items():
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        target.chmod(0o444)  # 실수로 고치지 못하게 읽기 전용
        lines.append(f"{sha256(src)}  {name}  복사")
    for name, src in ref.items():
        lines.append(f"{sha256(src)}  {name}  참조")
    manifest = dest / "MANIFEST.txt"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest.chmod(0o444)
    return dest


def read_manifest(tag: str, eval_dir: Path) -> dict[str, str]:
    path = eval_dir / "frozen" / tag / "MANIFEST.txt"
    if not path.exists():
        raise SemigraphError(f"동결 버전 '{tag}'이 없습니다({path}). 먼저 `python -m semigraph.evaluation freeze {tag}`를 실행하세요.")
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            digest, name, *_ = line.split()
            out[name] = digest
    return out


def check(tag: str, eval_dir: Path, data_dir: Path, index_dir: Path, *, package_dir: Path | None = None) -> list[str]:
    """동결본과 달라진 점의 목록. 비어 있으면 같다."""
    frozen = read_manifest(tag, eval_dir)
    copy, ref = tracked(eval_dir, data_dir, index_dir, package_dir)
    now = {name: sha256(p) for name, p in (copy | ref).items()}
    diffs = []
    for name, digest in frozen.items():
        if name not in now:
            diffs.append(f"없어짐: {name}")
        elif now[name] != digest:
            diffs.append(f"바뀜: {name}")
    diffs += [f"추가됨: {name}" for name in now if name not in frozen and name.startswith("evaluation/")]
    return diffs


def assert_frozen(tag: str, eval_dir: Path, data_dir: Path, index_dir: Path, *, package_dir: Path | None = None) -> None:
    diffs = check(tag, eval_dir, data_dir, index_dir, package_dir=package_dir)
    if diffs:
        raise SemigraphError(f"동결 버전 '{tag}'과 다릅니다:\n  " + "\n  ".join(diffs) + "\n골든셋은 동결한 그대로의 코드·데이터로만 실행합니다.")


def fingerprint(eval_dir: Path, package_dir: Path | None = None) -> str:
    """코드와 채점 파일 전체의 짧은 지문. 실행 기록마다 남겨서 서로 다른 버전의 결과가 섞이지 않았는지 보고서가 확인한다."""
    h = hashlib.sha256()
    files = sorted(_package_dir(package_dir).glob("*.py")) + [eval_dir / n for n in ("golden_set_v1.csv", "scoring_spec_v1.json") if (eval_dir / n).exists()]
    for f in files:
        h.update(f.name.encode("utf-8"))
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def unlock(dest: Path) -> None:  # 테스트 정리용
    for p in dest.rglob("*"):
        if p.is_file():
            os.chmod(p, 0o644)
