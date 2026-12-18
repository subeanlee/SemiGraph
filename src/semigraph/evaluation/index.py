"""bge-m3 임베딩 + FAISS 인덱스 만들기와 검색. Colab(GPU)에서 만들어 내려받아도 된다.

메모리 때문에(8GB 맥에서 LLM과 임베딩 모델을 함께 올리지 못한다) 질문 벡터를 인덱스를 만들 때 함께 계산해 저장한다.
평가 실행 단계에서는 임베딩 모델을 올리지 않는다. 새 질문을 검색해야 하면(서빙) 그때 모델을 올린다.
"""

from __future__ import annotations

import json
from pathlib import Path

from semigraph.errors import SemigraphError

MODEL_NAME = "BAAI/bge-m3"


def _need(module: str, extra: str):
    try:
        return __import__(module)
    except ImportError as e:
        raise SemigraphError(f"{module}이(가) 필요합니다: pip install {extra}") from e


def _encoder(model_name: str, device: str | None):
    st = _need("sentence_transformers", "sentence-transformers")
    model = st.SentenceTransformer(model_name, device=device)
    model.max_seq_length = 512
    return model


def build_index(chunks: list[dict], questions: list[str], out_dir: Path, *, model_name: str = MODEL_NAME, device: str | None = None, batch_size: int = 8) -> None:
    np, faiss = _need("numpy", "numpy"), _need("faiss", "faiss-cpu")
    out_dir.mkdir(parents=True, exist_ok=True)
    model = _encoder(model_name, device)
    vecs = model.encode([c["text"] for c in chunks], batch_size=batch_size, normalize_embeddings=True, show_progress_bar=True)
    index = faiss.IndexFlatIP(vecs.shape[1])
    index.add(np.asarray(vecs, dtype="float32"))
    faiss.write_index(index, str(out_dir / "faiss.index"))
    with open(out_dir / "chunks.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks)
    qvecs = model.encode(questions, normalize_embeddings=True)
    np.save(out_dir / "queries.npy", np.asarray(qvecs, dtype="float32"))
    (out_dir / "queries.json").write_text(json.dumps({"model": model_name, "texts": questions}, ensure_ascii=False), encoding="utf-8")


class Retriever:
    def __init__(self, index_dir: Path, device: str | None = None, allow_encode: bool = True):
        """allow_encode=False: 인덱스에 없는 질문이 오면 임베딩 모델을 올리지 않고 오류로 멈춘다.
        8GB 메모리에서는 LLM(약 5.5GB)과 bge-m3(약 2GB)를 함께 올리면 컴퓨터가 멈추기 때문이다(평가 실행은 이 모드로 쓴다)."""
        np, faiss = _need("numpy", "numpy"), _need("faiss", "faiss-cpu")
        self._np, self.device, self.allow_encode = np, device, allow_encode
        self.index = faiss.read_index(str(index_dir / "faiss.index"))
        self.chunks = [json.loads(x) for x in (index_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if x]
        meta = json.loads((index_dir / "queries.json").read_text(encoding="utf-8"))
        self.model_name = meta["model"]
        self._qvecs = {t: v for t, v in zip(meta["texts"], np.load(index_dir / "queries.npy"))}
        self._model = None

    def has(self, question: str) -> bool:
        return question in self._qvecs

    def _vector(self, question: str):
        if question in self._qvecs:
            return self._qvecs[question]
        if not self.allow_encode:
            raise SemigraphError(
                "인덱스에 없는 질문입니다(질문 문장이 인덱스를 만들 때와 다릅니다). 임베딩 모델을 올리면 메모리가 모자라 멈출 수 있어 중단합니다.\n"
                f"질문: {question}\n`build-index`로 인덱스를 다시 만드세요(질문은 eval/golden_set_v1.csv, eval/dev_set.json에서 읽습니다)."
            )
        if self._model is None:  # 인덱스를 만들 때 없던 질문: 이때만 모델을 올린다
            self._model = _encoder(self.model_name, self.device)
        return self._model.encode([question], normalize_embeddings=True)[0]

    def search(self, question: str, k: int = 4) -> list[dict]:
        q = self._np.asarray([self._vector(question)], dtype="float32")
        scores, idx = self.index.search(q, k)
        return [dict(self.chunks[i], score=float(s)) for s, i in zip(scores[0], idx[0]) if i >= 0]
