"""Ollama 모델의 입력 처리 속도와 생성 속도를 잰다. 사용: python scripts/bench_llm.py [모델이름] [num_ctx]"""

import json
import sys
import urllib.request

model = sys.argv[1] if len(sys.argv) > 1 else "llama3-open-ko-8b"
num_ctx = int(sys.argv[2]) if len(sys.argv) > 2 else 4096
line = "한미반도체는 반도체 후공정 장비를 만드는 기업이며 공급계약과 시설투자를 공시한다. "
prompt = line * 40 + "\n[질문] 한미반도체의 주요 사업은?\n[답]"
body = {"model": model, "prompt": prompt, "raw": True, "stream": False,
        "options": {"temperature": 0, "seed": 0, "num_ctx": num_ctx, "num_predict": 64}}
url = "http://localhost:11434/api/generate"
req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=600) as r:
    out = json.load(r)
pe, pd = out["prompt_eval_count"], out["prompt_eval_duration"] / 1e9
ge, gd = out["eval_count"], out["eval_duration"] / 1e9
print(f"입력 {pe}토큰 {pd:.1f}초 -> {pe / pd:.0f} 토큰/초")
print(f"생성 {ge}토큰 {gd:.1f}초 -> {ge / gd:.1f} 토큰/초")
print(f"모델 로드 {out['load_duration'] / 1e9:.1f}초, 전체 {out['total_duration'] / 1e9:.1f}초")
print("이제 다른 터미널에서 `ollama ps`로 PROCESSOR(GPU 비율)를 확인하세요.")
