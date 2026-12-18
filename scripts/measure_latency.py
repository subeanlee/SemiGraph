"""실행 중인 API(/ask)에 질문을 차례로 보내 응답 시간을 잰다. 첫 호출(콜드 스타트)은 따로 표시한다.

사용: python scripts/measure_latency.py --url http://127.0.0.1:8000 --questions eval/golden_set_v1.csv --out eval/runs/serving_neo4j_llm.jsonl
질문 파일은 골든 CSV(question 열) 또는 wording/heldout JSON(questions 목록)을 읽는다.
"""

import argparse
import csv
import json
import statistics
import time
from pathlib import Path

import requests


def load_questions(path: Path) -> list[tuple[str, str]]:
    if path.suffix == ".json":
        return [(q["q_id"], q["question"]) for q in json.loads(path.read_text(encoding="utf-8"))["questions"]]
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [(r["q_id"], r["question"]) for r in csv.DictReader(f)]


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--questions", type=Path, default=Path("eval/golden_set_v1.csv"))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--repeat", type=int, default=1, help="전체 질문 목록을 몇 번 반복할지")
    a = ap.parse_args()
    print("health:", requests.get(f"{a.url}/health", timeout=10).json())
    rows = []
    for rep in range(a.repeat):
        for qid, q in load_questions(a.questions):
            t0 = time.perf_counter()
            r = requests.post(f"{a.url}/ask", json={"question": q}, timeout=900)
            wall = time.perf_counter() - t0
            body = r.json() if r.ok else {"answer": f"HTTP {r.status_code}", "seconds": None}
            rows.append({"q_id": qid, "rep": rep, "status": r.status_code, "wall_seconds": round(wall, 3), "server_seconds": body.get("seconds"), "intent_source": body.get("intent_source"), "answer": body["answer"]})
            print(f"{qid} {wall:6.2f}s  {body['answer'][:50]}")
    ok = [r["wall_seconds"] for r in rows if r["status"] == 200]
    if ok:
        warm = ok[1:] or ok
        print(f"\n성공 {len(ok)}/{len(rows)}  첫 호출 {ok[0]:.2f}초  이후 평균 {statistics.mean(warm):.2f}초  중앙값 {statistics.median(warm):.2f}초  p95 {pct(warm, 0.95):.2f}초  최대 {max(warm):.2f}초")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        print("기록:", a.out)


if __name__ == "__main__":
    main()
