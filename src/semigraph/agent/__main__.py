"""사용:
  python -m semigraph.agent ask "한미반도체가 SK하이닉스를 상대로 공시한 공급계약은 몇 건인가?" [--backend csv|neo4j|s3] [--no-llm]
  python -m semigraph.agent eval --set golden|dev [--backend csv|neo4j|s3] [--no-llm] [--out 기록.jsonl]
  python -m semigraph.agent eval --questions eval/heldout_v2.json --no-llm

--no-llm 이면 LLM 없이 규칙만으로 조회 조건을 정한다(Ollama가 꺼져 있어도 되고 몇 초 안에 끝난다).
eval은 평가 코드의 채점기를 그대로 쓴다. v2는 골든셋의 오류를 본 뒤에 만들었으므로 이 점수는 사후 분석(post-hoc)이다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from semigraph.settings import DataPaths


def _store(backend: str, data: Path):
    from semigraph.evaluation.graphstore import CsvGraphStore, Neo4jGraphStore

    if backend == "neo4j":
        return Neo4jGraphStore()
    if backend == "s3":  # SEMIGRAPH_S3_BUCKET 등 환경변수 필요(serve/s3_graph.py)
        from semigraph.serve.s3_graph import graph_dir_from_env

        return CsvGraphStore(graph_dir_from_env())
    return CsvGraphStore(DataPaths(data).graph_dir)


def _agent(a):
    from semigraph.agent.agent import SemiGraphAgent

    llm = None
    if not a.no_llm:
        from semigraph.evaluation.llm import OllamaLLM

        llm = OllamaLLM(model=a.llm_model)
    return SemiGraphAgent(_store(a.backend, a.data), llm)


def cmd_ask(a) -> None:
    out = _agent(a).run(a.question)
    print("답:", out["answer"])
    print("인용:", ", ".join(out["cited"]) or "-")
    print("조회 조건:", {k: v for k, v in out["plan"].items() if v})
    print("구하는 값:", out["intent"])
    for n in out["notes"]:
        print("보정:", n)
    print("검증:", out["checks"])


def cmd_eval(a) -> None:
    from semigraph.evaluation import freeze, runner

    if a.questions:
        import json

        questions = [dict(q, type=q.get("style", "새 문항")) for q in json.loads(a.questions.read_text(encoding="utf-8"))["questions"]]
    else:
        questions = runner.load_questions(a.eval_dir, a.set)
    if a.only:
        questions = [q for q in questions if q["q_id"] in set(a.only.split(","))]
    agent = _agent(a)
    suffix = "agent_nollm" if a.no_llm else "agent"
    out = a.out or a.eval_dir / "runs" / f"{suffix}_{'heldout' if a.questions else a.set}.jsonl"
    fp = freeze.fingerprint(a.eval_dir)
    records = runner.run_questions(agent, questions, out, fp=fp)
    scored = runner.score_run(records, questions)
    s = runner.summarize(scored)
    print(f"\n{suffix}: 정답 {s['correct']}/{s['n']}, 환각 {s['hallucinated']}/{s['absent_n']}, 정답+근거 인용 {s['strict']}, 평균 {s['avg_seconds']}초 -> {out}")
    print(runner.detail_markdown(scored, records))
    fallback = [r["q_id"] for r in records if not r["intent"]["understood"]]
    lucky = [x["q_id"] for x in scored if x["q_id"] in fallback and x["score"].correct]
    print(f"질문 의도를 해석하지 못해 조회 결과만 보여 준 문항: {len(fallback)}개 {fallback} (그중 나열 안에 정답이 들어 있어 '정답'으로 센 것 {len(lucky)}개: 해석 성공으로 보지 마세요)")
    if a.questions:
        by_style: dict[str, list] = {}
        for x in scored:
            by_style.setdefault(x["type"], []).append(x["score"].correct)
        print("말투별 정답:", ", ".join(f"{k} {sum(v)}/{len(v)}" for k, v in sorted(by_style.items())))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m semigraph.agent")
    p.add_argument("--data", type=Path, default=Path("data"))
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("ask", cmd_ask), ("eval", cmd_eval)):
        c = sub.add_parser(name)
        c.add_argument("--backend", choices=["csv", "neo4j", "s3"], default="csv")
        c.add_argument("--no-llm", action="store_true")
        c.add_argument("--llm-model", default=None)
        if name == "ask":
            c.add_argument("question")
        else:
            c.add_argument("--set", choices=["golden", "dev"], default="golden")
            c.add_argument("--eval-dir", type=Path, default=Path("eval"))
            c.add_argument("--only", default=None)
            c.add_argument("--questions", type=Path, default=None, help="골든 대신 쓸 문항 파일(make_heldout.py가 만든 JSON)")
            c.add_argument("--out", type=Path, default=None)
        c.set_defaults(fn=fn)
    a = p.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
