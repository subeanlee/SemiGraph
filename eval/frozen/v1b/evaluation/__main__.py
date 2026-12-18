"""사용법: python -m semigraph.evaluation <명령> ...  (README: eval/README.md)"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from semigraph.errors import SemigraphError
from semigraph.evaluation import freeze, runner
from semigraph.evaluation.corpus import build_chunks
from semigraph.settings import DataPaths


def _questions_for_index(eval_dir: Path) -> list[str]:
    return [q["question"] for which in ("golden", "dev") for q in runner.load_questions(eval_dir, which)]


def cmd_build_index(a) -> None:
    from semigraph.evaluation.index import build_index

    paths = DataPaths(a.data)
    chunks = build_chunks(paths, include_registration=a.corpus == "all")
    print(f"청크 {len(chunks)}개 (수시공시 {len({c['rcept_no'] for c in chunks})}건)")
    build_index(chunks, _questions_for_index(a.eval_dir), a.index_dir, model_name=a.model, device=a.device, batch_size=a.batch_size)
    print(f"-> {a.index_dir}")


def _make_system(a):
    from semigraph.evaluation.llm import OllamaLLM
    from semigraph.evaluation.systems import make_system

    llm = OllamaLLM(model=a.llm_model)
    retriever = store = None
    if a.system == "rag":
        from semigraph.evaluation.index import Retriever

        retriever = Retriever(a.index_dir, allow_encode=False)
    if a.system == "graph":
        store = _make_store(a)
    return make_system(a.system, llm, retriever=retriever, store=store, k=a.k)


def _make_store(a):
    from semigraph.evaluation.graphstore import CsvGraphStore, Neo4jGraphStore

    return Neo4jGraphStore() if a.backend == "neo4j" else CsvGraphStore(DataPaths(a.data).graph_dir)


def cmd_run(a) -> None:
    if a.set == "golden":
        if a.frozen:
            freeze.assert_frozen(a.frozen, a.eval_dir, a.data, a.index_dir)
        elif not a.allow_unfrozen:
            raise SemigraphError("골든셋은 동결한 버전으로만 실행합니다. `freeze v1`을 실행한 뒤 `--frozen v1`을 붙이세요.")
    questions = runner.load_questions(a.eval_dir, a.set)
    if a.only:
        wanted = set(a.only.split(","))
        questions = [q for q in questions if q["q_id"] in wanted]
    system = _make_system(a)
    retriever = getattr(system, "retriever", None)
    if retriever is not None:  # 실행 도중이 아니라 시작 전에, 인덱스에 없는 질문이 있는지 확인한다
        missing = [q["q_id"] for q in questions if not retriever.has(q["question"])]
        if missing:
            raise SemigraphError(f"인덱스에 질문 벡터가 없는 문항: {', '.join(missing)}. 질문 문장이 바뀌었으면 `build-index`로 인덱스를 다시 만드세요.")
    out = a.out or runner.default_out(a.eval_dir, a.system, a.set)
    fp = freeze.fingerprint(a.eval_dir)
    records = runner.run_questions(system, questions, out, fp=fp)
    scored = runner.score_run(records, questions)
    s = runner.summarize(scored)
    print(f"\n{a.system}: 정답 {s['correct']}/{s['n']}, 환각 {s['hallucinated']}/{s['absent_n']}, 평균 {s['avg_seconds']}초 -> {out}")
    print(runner.detail_markdown(scored, records))
    print(f"답에 한자·중국어가 섞인 문항: {sum(r['cjk'] for r in records)}개 / 코드 지문 {fp}")
    llm = getattr(system, "llm", None)
    if hasattr(llm, "max_prompt_tokens"):
        print(f"가장 긴 입력 {llm.max_prompt_tokens}토큰 (문맥 {llm.num_ctx}), 문맥 초과 의심 호출 {llm.truncated}건")


def run_conditions(records: list[dict]) -> str:
    """보고서에 붙일 실행 조건. 코드 지문이 서로 다른 실행이 섞였으면 경고한다(같은 버전으로 돌린 결과만 비교할 수 있다)."""
    by_system: dict[str, set] = {}
    for r in records:
        by_system.setdefault(r["system"], set()).add(r.get("code_fp", ""))
    fps = set().union(*by_system.values()) if by_system else set()
    models = sorted({r.get("llm", "") for r in records} - {""})
    text = "\n\n## 실행 조건\n\n" + f"- 모델: {', '.join(models) or '기록 없음'}\n"
    if len(fps) == 1 and "" not in fps:
        text += f"- 코드 지문: {next(iter(fps))} (모든 실행이 같은 버전)\n"
    else:
        detail = ", ".join(f"{s}={'/'.join(sorted(v)) or '없음'}" for s, v in by_system.items())
        text += f"- **경고: 실행마다 코드 지문이 다릅니다({detail}). 같은 버전으로 돌린 결과가 아니므로 비교하지 마세요.**\n"
    return text


def cmd_freeze(a) -> None:
    dest = freeze.freeze(a.tag, a.eval_dir, a.data, a.index_dir, force=a.force)
    print(f"동결 완료: {dest}\n지문 {freeze.fingerprint(a.eval_dir)}\n목록: {dest / 'MANIFEST.txt'}")


def cmd_check_freeze(a) -> None:
    freeze.assert_frozen(a.tag, a.eval_dir, a.data, a.index_dir)
    print(f"동결 버전 '{a.tag}'과 같습니다. 지문 {freeze.fingerprint(a.eval_dir)}")


def cmd_report(a) -> None:
    questions = runner.load_questions(a.eval_dir, a.set)
    runs, allrecs = {}, []
    for p in a.runs:
        recs = runner.read_jsonl(Path(p))
        scored = runner.score_run(recs, questions)
        runs[recs[0]["system"]] = scored
        allrecs += recs
    text = runner.report_markdown(runs, a.title) + run_conditions(allrecs)
    a.out.write_text(text, encoding="utf-8")
    print(text)
    print(f"-> {a.out}")


def cmd_check_backends(a) -> None:
    """CSV와 Neo4j가 같은 결과를 내는지 대표 조회 몇 개로 비교한다(적재가 CSV와 같은지 확인)."""
    from semigraph.evaluation.graphstore import CsvGraphStore, Neo4jGraphStore

    csv_store, neo = CsvGraphStore(DataPaths(a.data).graph_dir), Neo4jGraphStore()
    cases = [
        {"company": "한미반도체", "event_type": "supply_contract"},
        {"company": "한미반도체", "counterparty": "SK하이닉스"},
        {"company": "SK하이닉스", "event_type": "capital_increase"},
        {"company": "SK하이닉스", "event_type": "capital_increase", "scope": "self"},
        {"topic": "hbm"},
        {"company": "하나마이크론", "event_type": "merger_split"},
        {"company": "솔브레인", "event_type": "facility_investment"},
        {"announced_on": "2026-10-06"},
        {"company": "삼성전자", "event_type": "supply_contract"},
    ]
    bad = 0
    for c in cases:
        x, y = csv_store.find_events(**c), neo.find_events(**c)
        same = x == y
        bad += not same
        print(("일치 " if same else "불일치 ") + str(c) + f" CSV {len(x)}건 / Neo4j {len(y)}건")
        if not same:
            for r1, r2 in zip(x, y):
                diff = {k: (r1[k], r2[k]) for k in r1 if r1[k] != r2[k]}
                if diff:
                    print("   ", r1["event_id"], diff)
                    break
    neo.close()
    print("모두 일치" if not bad else f"불일치 {bad}건")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m semigraph.evaluation")
    p.add_argument("--data", type=Path, default=Path("data"))
    p.add_argument("--eval-dir", type=Path, default=Path("eval"))
    p.add_argument("--index-dir", type=Path, default=Path("eval/index"))
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build-index", help="수시공시 본문 청크 + bge-m3 임베딩 + FAISS 인덱스 (Colab에서 해도 된다)")
    b.add_argument("--model", default="BAAI/bge-m3")
    b.add_argument("--device", default=None, help="cpu | mps | cuda (기본: 자동)")
    b.add_argument("--batch-size", type=int, default=8)
    b.add_argument("--corpus", choices=["events", "all"], default="events", help="events: 그래프와 같은 문서(기본) | all: 증권신고서 포함")
    b.set_defaults(fn=cmd_build_index)

    r = sub.add_parser("run", help="한 시스템으로 질문을 풀고 채점한다")
    r.add_argument("--system", choices=["closed", "rag", "graph"], required=True)
    r.add_argument("--set", choices=["golden", "dev"], default="dev")
    r.add_argument("--backend", choices=["csv", "neo4j"], default="csv", help="graph 시스템이 조회할 저장소")
    r.add_argument("--k", type=int, default=4, help="rag: 가져올 청크 수")
    r.add_argument("--only", default="", help="쉼표로 구분한 q_id만 실행 (예: G01,G02)")
    r.add_argument("--llm-model", default=None, help="Ollama 모델 이름(기본 환경변수 SEMIGRAPH_LLM_MODEL 또는 llama3-open-ko-8b)")
    r.add_argument("--out", type=Path, default=None)
    r.add_argument("--frozen", default=None, help="골든셋 실행 시 필수: 동결한 버전 태그(예: v1). 코드·데이터가 동결본과 다르면 실행하지 않는다")
    r.add_argument("--allow-unfrozen", action="store_true", help="동결 확인 없이 골든셋을 실행(권장하지 않음)")
    r.set_defaults(fn=cmd_run)

    t = sub.add_parser("report", help="실행 결과 여러 개를 비교하는 보고서(markdown)")
    t.add_argument("runs", nargs="+")
    t.add_argument("--set", choices=["golden", "dev"], default="golden")
    t.add_argument("--title", default="골든셋 v1 평가 결과")
    t.add_argument("--out", type=Path, default=Path("eval/report.md"))
    t.set_defaults(fn=cmd_report)

    f = sub.add_parser("freeze", help="골든셋 실행 전에 코드·평가 파일·입력 데이터를 동결(복사본과 해시 기록)")
    f.add_argument("tag", help="버전 태그(예: v1)")
    f.add_argument("--force", action="store_true", help="같은 태그를 덮어쓴다(골든셋 실행 후에는 쓰지 말 것)")
    f.set_defaults(fn=cmd_freeze)

    k = sub.add_parser("check-freeze", help="지금 코드·데이터가 동결본과 같은지 확인")
    k.add_argument("tag")
    k.set_defaults(fn=cmd_check_freeze)

    c = sub.add_parser("check-backends", help="CSV와 Neo4j 조회 결과가 같은지 비교")
    c.set_defaults(fn=cmd_check_backends)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except SemigraphError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
