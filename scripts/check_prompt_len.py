"""골든셋을 돌리기 전에 프롬프트가 문맥(4096토큰)에 들어가는지 모델 없이 점검한다.

사용: python scripts/check_prompt_len.py <연습 질문 rag 실행 기록.jsonl>
  - 실행 기록의 prompt_tokens(모델이 센 값)와 같은 프롬프트의 글자 수로 '글자당 토큰 비율'을 구한다.
  - rag: 골든셋 질문마다 검색 결과(저장된 질문 벡터 사용)로 프롬프트를 만들어 길이를 잰다.
  - graph: 근거 상한(3000자)까지 찼을 때의 최악 길이를 잰다.
모델의 답과 점수는 보지 않는다.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from semigraph.evaluation import prompts, runner  # noqa: E402
from semigraph.evaluation.index import Retriever  # noqa: E402
from semigraph.evaluation.lengths import token_ratio, verdict  # noqa: E402
from semigraph.evaluation.systems import EVIDENCE_CHARS, _clip  # noqa: E402

eval_dir = Path("eval")
recs = [json.loads(x) for x in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if x]
retriever = Retriever(eval_dir / "index", allow_encode=False)

dev_prompts = {r["q_id"]: prompts.answer_prompt(r["question"], r["evidence"], style="rag") for r in recs}
worst = max(recs, key=lambda r: r["prompt_tokens"])
ratio = token_ratio(len(dev_prompts[worst["q_id"]]), worst["prompt_tokens"])
print(f"글자당 토큰 비율(연습 질문 {worst['q_id']} 기준): {ratio:.2f}  ({worst['prompt_tokens']}토큰)")

print("\n[rag] 골든셋 질문별 프롬프트 길이")
longest = 0
for q in runner.load_questions(eval_dir, "golden"):
    chunks = retriever.search(q["question"], 4)
    evidence = _clip("\n---\n".join(c["text"] for c in chunks))
    n = len(prompts.answer_prompt(q["question"], evidence, style="rag"))
    longest = max(longest, n)
    print(f"  {q['q_id']}: {n}자")
print("  가장 긴 것:", longest, "자 →", verdict(longest, ratio))

worst_graph = len(prompts.answer_prompt("가" * 60, "가" * EVIDENCE_CHARS, style="graph"))
print(f"\n[graph] 근거가 상한({EVIDENCE_CHARS}자)까지 찼을 때: {worst_graph}자 → {verdict(worst_graph, ratio)}")
