"""질문 읽기 · 실행 · 채점 · 보고서."""

from __future__ import annotations

import csv
import json
import re
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from semigraph.evaluation.scoring import score_answer
from semigraph.io_utils import read_jsonl

GOLDEN_CSV = "golden_set_v1.csv"
SPEC_JSON = "scoring_spec_v1.json"
DEV_JSON = "dev_set.json"


CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")  # 한자 범위(일본어 가나는 따로 보지 않는다)


def load_questions(eval_dir: Path, which: str) -> list[dict]:
    """[{q_id, type, question, checks, must_cite}]. 골든셋은 동결된 CSV와 채점 정답 파일을 합친다."""
    if which == "dev":
        data = json.loads((eval_dir / DEV_JSON).read_text(encoding="utf-8"))
        return [dict(q, type="연습") for q in data["questions"]]
    spec = json.loads((eval_dir / SPEC_JSON).read_text(encoding="utf-8"))["checks"]
    with open(eval_dir / GOLDEN_CSV, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    bad = [r["q_id"] for r in rows if r["q_id"] not in spec]
    if bad:
        raise ValueError(f"채점 정답이 없는 문항: {bad}")
    return [
        {
            "q_id": r["q_id"],
            "type": r["type"],
            "question": r["question"],
            "checks": spec[r["q_id"]],
            "must_cite": [x for x in r["must_cite"].split("|") if x.isdigit()],
        }
        for r in rows
    ]


def run_questions(system, questions: list[dict], out_path: Path, *, log=print, fp: str = "") -> list[dict]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    records = []
    with open(out_path, "w", encoding="utf-8") as f:
        for q in questions:
            llm = getattr(system, "llm", None)
            if hasattr(llm, "window_max"):
                llm.window_max = 0
            t0 = time.time()
            res = system.run(q["question"])
            rec = {"q_id": q["q_id"], "system": system.name, "question": q["question"], "seconds": round(time.time() - t0, 1), **res}
            rec["code_fp"], rec["llm"] = fp, getattr(llm, "name", "")
            rec["prompt_tokens"] = getattr(llm, "window_max", 0)  # 이 질문에서 가장 길었던 입력(토큰). 문맥 4096 대비 여유를 본다
            rec["cjk"] = bool(CJK.search(rec["answer"]))  # 답에 한자·중국어가 섞였는지(Qwen 계열 모델에서 흔하다)
            records.append(rec)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            log(f"{q['q_id']} {rec['seconds']}s  {rec['answer'][:60]!r}" + ("  [한자·중국어 포함]" if rec["cjk"] else ""))
    return records


def default_out(eval_dir: Path, system: str, which: str) -> Path:
    return eval_dir / "runs" / f"{system}_{which}_{datetime.now():%Y%m%d-%H%M%S}.jsonl"


def score_run(records: list[dict], questions: list[dict]) -> list[dict]:
    qs = {q["q_id"]: q for q in questions}
    out = []
    for r in records:
        q = qs[r["q_id"]]
        s = score_answer(q["checks"], q["must_cite"], r["answer"], r["cited"], r["retrieved_ids"], format_error=r["format_error"])
        out.append({"q_id": r["q_id"], "type": q["type"], "system": r["system"], "seconds": r["seconds"], "score": s})
    return out


def summarize(scored: list[dict]) -> dict:
    n = len(scored)
    has_cite = [x for x in scored if x["score"].cite_ok is not None]
    absent = [x for x in scored if x["score"].hallucinated is not None]
    return {
        "n": n,
        "correct": sum(x["score"].correct for x in scored),
        # 정답이면서 정답 공시를 인용한 문항(근거 인용이 필요 없는 문항은 정답이면 인정). 근거 없이 우연히 맞힌 것을 가려낸다
        "strict": sum(x["score"].correct and x["score"].cite_ok is not False for x in scored),
        "cite_ok": sum(bool(x["score"].cite_ok) for x in has_cite),
        "cite_n": len(has_cite),
        "retrieved_ok": sum(bool(x["score"].retrieved_ok) for x in has_cite),
        "hallucinated": sum(bool(x["score"].hallucinated) for x in absent),
        "absent_n": len(absent),
        "format_errors": sum(x["score"].format_error for x in scored),
        "avg_seconds": round(sum(x["seconds"] for x in scored) / n, 1) if n else 0.0,
    }


def report_markdown(runs: dict[str, list[dict]], title: str) -> str:
    """runs: 시스템 이름 -> 채점된 행들(score_run 결과)."""
    systems = list(runs)
    lines = [f"# {title}", "", "## 요약", ""]
    lines += [
        "| 시스템 | 정답 | 정답+근거 인용 | 근거 인용 일치 | 검색에 정답 근거 포함 | 환각(답 없음 문항) | 형식 오류 | 평균 초 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in systems:
        s = summarize(runs[name])
        lines.append(
            f"| {name} | {s['correct']}/{s['n']} | {s['strict']}/{s['n']} | {s['cite_ok']}/{s['cite_n']} | {s['retrieved_ok']}/{s['cite_n']} | "
            f"{s['hallucinated']}/{s['absent_n']} | {s['format_errors']} | {s['avg_seconds']} |"
        )
    lines += ["", "## 문항 유형별 정답 수", ""]
    types = list(dict.fromkeys(x["type"] for x in runs[systems[0]]))
    lines += ["| 유형 | " + " | ".join(systems) + " |", "|---|" + "---|" * len(systems)]
    for t in types:
        cells = []
        for name in systems:
            rows = [x for x in runs[name] if x["type"] == t]
            cells.append(f"{sum(x['score'].correct for x in rows)}/{len(rows)}")
        lines.append(f"| {t} | " + " | ".join(cells) + " |")
    lines += ["", "## 문항별 결과 (O 정답, X 오답)", "", "| 문항 | 유형 | " + " | ".join(systems) + " |", "|---|---|" + "---|" * len(systems)]
    by_sys = {name: {x["q_id"]: x for x in rows} for name, rows in runs.items()}
    for x in runs[systems[0]]:
        cells = [("O" if by_sys[n][x["q_id"]]["score"].correct else "X") if x["q_id"] in by_sys[n] else "-" for n in systems]
        lines.append(f"| {x['q_id']} | {x['type']} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## 읽는 법",
        "",
        "- **정답**: 문항의 모든 확인 항목(숫자·날짜·접수번호 등)이 맞아야 정답입니다.",
        "- **정답+근거 인용**: 정답이면서 정답 공시(`must_cite`)를 모두 인용한 문항. 건수처럼 흔한 숫자(예: 2건)를 근거 없이 우연히 맞힌 경우를 걸러냅니다.",
        "- **근거 인용 일치**: 답이 골든셋의 `must_cite` 접수번호를 모두 인용했는가(답 없음 문항은 제외).",
        "- **검색에 정답 근거 포함**: 검색·조회 결과 안에 `must_cite` 접수번호가 모두 있었는가. "
        "'오답인데 여기가 O'이면 검색은 맞고 LLM이 틀린 것이고, 'X'이면 검색이 놓친 것입니다.",
        "- **환각**: 답 없음 문항에서 \"근거에 없음\"이라 하지 않고 답을 만든 경우.",
        "- 문항이 20개뿐이므로 백분율이 아니라 개수로 읽고, 차이가 1~2문항이면 우연일 수 있습니다.",
    ]
    return "\n".join(lines) + "\n"


def load_scored(path: Path, questions: list[dict]) -> list[dict]:
    return score_run(read_jsonl(path), questions)


def detail_markdown(scored: list[dict], records: list[dict]) -> str:
    """오답 분석용: 문항별로 어떤 확인 항목이 틀렸는지."""
    by_id = {r["q_id"]: r for r in records}
    lines = []
    groups = defaultdict(list)
    for x in scored:
        groups[x["system"]].append(x)
    for system, rows in groups.items():
        lines += [f"## {system}", ""]
        for x in rows:
            s = x["score"]
            miss = [label for label, ok in s.details if not ok]
            mark = "O" if s.correct else "X"
            lines.append(f"- {x['q_id']} {mark} {by_id[x['q_id']]['answer'][:80]!r}" + (f" ← 틀린 항목: {', '.join(miss)}" if miss else ""))
        lines.append("")
    return "\n".join(lines)
