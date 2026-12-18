"""에이전트 그림 두 장을 만든다(Graphviz `dot` 필요).

  structure: 컴파일된 LangGraph에서 노드·엣지를 읽어 구조도를 그린다(코드와 항상 일치).
  trace:     평가 실행 기록(jsonl) 한 문항이 각 단계에서 만든 값을 한 장으로 그린다(실제 실행 결과만 사용).

사용:
  python scripts/render_agent_figures.py structure --out docs/img/agent_structure
  python scripts/render_agent_figures.py trace --run eval/runs/agent_golden.jsonl --id G18 --out docs/img/agent_trace_G18
출력은 .svg와 .png. 한글 글꼴은 --font로 바꾼다(맥: "Apple SD Gothic Neo", 리눅스: "Noto Sans CJK KR").
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROLES = {
    "plan": ("plan", "LLM이 기업·유형·주제·상대·날짜·범위\n칸만 추출(LLM이 없으면 건너뜀)", "llm"),
    "ground": ("ground", "코드가 칸을 검증하고\n구할 값(의도)을 규칙으로 결정", "code"),
    "refine": ("refine", "규칙이 못 읽은 칸만 LLM이 보완\n(LLM 사용 시, 조건부)", "llm"),
    "retrieve": ("retrieve", "그래프 조회(Neo4j 또는 CSV)\n정정 관계 따라가기", "code"),
    "compute": ("compute", "건수·합계·날짜·비율을\n코드로 계산", "code"),
    "abstain": ("abstain", "조건에 맞는 공시 0건 →\n'근거에 없음'(LLM 없음)", "code"),
    "validate": ("validate", "답·인용 접수번호가 조회한\n공시에 있는지 검증", "code"),
}
FILL = {"llm": "#FFE9C7", "code": "#DDEBFF"}


def esc(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def run_dot(dot: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    for fmt, extra in (("svg", []), ("png", ["-Gdpi=170"])):
        subprocess.run(["dot", f"-T{fmt}", *extra, "-o", f"{out}.{fmt}"], input=dot.encode(), check=True)
    print(f"저장: {out}.svg, {out}.png")


def structure(out: Path, font: str) -> None:
    from semigraph.agent.agent import SemiGraphAgent

    class _Empty:  # 구조만 필요하므로 데이터 없이 컴파일한다
        def find_events(self, *a, **k):
            return []

    app = SemiGraphAgent(_Empty())._app
    if app is None:
        sys.exit("langgraph가 설치되어 있지 않습니다.")
    g = app.get_graph()
    lines = ["digraph G {", f'rankdir=LR; bgcolor="white"; node [shape=box, style="rounded,filled", fontname="{font}", fontsize=12, margin="0.18,0.1"]; edge [fontname="{font}", fontsize=10];']
    lines.append('"__start__" [label="질문", shape=oval, fillcolor="#EEEEEE"];')
    lines.append('"__end__" [label="답변", shape=oval, fillcolor="#EEEEEE"];')
    for name in g.nodes:
        if name in ROLES:
            title, desc, kind = ROLES[name]
            lines.append(f'"{name}" [label="{esc(title)}\\n{esc(desc)}", fillcolor="{FILL[kind]}"];')
    for e in g.edges:
        style = ', style=dashed, label="조건부"' if e.conditional else ""
        lines.append(f'"{e.source}" -> "{e.target}" [{style.lstrip(", ")}];' if style else f'"{e.source}" -> "{e.target}";')
    legend = f'subgraph cluster_legend {{ label="범례"; fontname="{font}"; fontsize=10; color="#BBBBBB"; '
    legend += f'l1 [label="LLM 사용", fillcolor="{FILL["llm"]}", fontsize=10]; l2 [label="코드(규칙·계산)", fillcolor="{FILL["code"]}", fontsize=10]; l1 -> l2 [style=invis]; }}'
    lines.append(legend)
    lines.append("}")
    run_dot("\n".join(lines), out)


def trace(run: Path, qid: str, out: Path, font: str) -> None:
    rec = next((json.loads(x) for x in run.read_text(encoding="utf-8").splitlines() if x.strip() and json.loads(x)["q_id"] == qid), None)
    if rec is None:
        sys.exit(f"{run}에 {qid}가 없습니다.")
    plan = {k: v for k, v in (rec.get("plan") or {}).items() if v}
    intent = rec.get("intent") or {}
    ids = rec.get("retrieved_ids") or []
    shown = ", ".join(ids[:3]) + (f" 외 {len(ids) - 3}건" if len(ids) > 3 else "")
    steps = [
        ("질문", rec["question"], "#EEEEEE"),
        ("plan (LLM)", "추출한 칸: " + (json.dumps(plan, ensure_ascii=False) if plan else "없음"), FILL["llm"]),
        ("ground (코드)", f"구할 값: {', '.join(intent.get('outputs', []))}\\n고르는 공시: {intent.get('select')} / {intent.get('pick') or '전부'}\\n의도 결정: {rec.get('intent_source', 'rules')}", FILL["code"]),
        ("retrieve (그래프)", f"조회된 공시 {len(ids)}건\\n{shown}", FILL["code"]),
        ("compute (코드)", rec["answer"], FILL["code"]),
        ("validate (코드)", f"인용 접수번호가 조회 결과 안에 있음: {rec['checks']['ids_in_retrieved']}", FILL["code"]),
    ]
    lines = ["digraph T {", f'rankdir=TB; bgcolor="white"; node [shape=box, style="rounded,filled", fontname="{font}", fontsize=12, margin="0.2,0.12", width=6.2]; edge [fontname="{font}"];']
    for i, (title, body, fill) in enumerate(steps):
        body = body if "\\n" in body and title != "질문" and title != "compute (코드)" else esc(body)
        lines.append(f'n{i} [label="{esc(title)}\\n{body}", fillcolor="{fill}"];')
        if i:
            lines.append(f"n{i - 1} -> n{i};")
    lines.append("}")
    run_dot("\n".join(lines), out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["structure", "trace"])
    p.add_argument("--run", type=Path, default=Path("eval/runs/agent_golden.jsonl"))
    p.add_argument("--id", default="G18")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--font", default="Apple SD Gothic Neo")
    a = p.parse_args()
    if a.what == "structure":
        structure(a.out or Path("docs/img/agent_structure"), a.font)
    else:
        trace(a.run, a.id, a.out or Path(f"docs/img/agent_trace_{a.id}"), a.font)


if __name__ == "__main__":
    main()
