"""LLM 호출. 로컬 Ollama(기본)와 테스트용 가짜 LLM.

`beomi/Llama-3-Open-Ko-8B`는 지시 학습을 하지 않은 base 모델이라 채팅 틀(템플릿)을 쓰지 않고,
예시를 앞에 붙인 "이어쓰기" 프롬프트로 답하게 한다(Ollama의 raw 모드). 출력 형식은 JSON 스키마로 제한한다.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Protocol

from semigraph.errors import SemigraphError

DEFAULT_MODEL = "llama3-open-ko-8b"
DEFAULT_HOST = "http://localhost:11434"


class LLM(Protocol):
    name: str

    def complete(self, prompt: str, *, schema: dict | None = None, max_tokens: int = 300) -> str: ...


class OllamaLLM:
    """Ollama HTTP API(/api/generate, raw=true). temperature 0·seed 고정."""

    def __init__(self, model: str | None = None, host: str | None = None, num_ctx: int | None = None, timeout: int = 900):
        self.model = model or os.environ.get("SEMIGRAPH_LLM_MODEL", DEFAULT_MODEL)
        self.host = (host or os.environ.get("OLLAMA_HOST", DEFAULT_HOST)).rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        # 8GB 메모리에서는 문맥 길이가 곧 메모리다. 4096이면 모델(약 5GB) 옆에 KV 캐시 0.5GB 안팎이 더 든다
        self.num_ctx = num_ctx or int(os.environ.get("SEMIGRAPH_NUM_CTX", "4096"))
        self.timeout = timeout
        self.name = f"ollama:{self.model}"
        self.max_prompt_tokens = 0  # 지금까지 가장 길었던 입력(토큰)
        self.truncated = 0  # 문맥을 넘겨 앞부분이 잘렸을 가능성이 있는 호출 수
        self.window_max = 0  # 질문 하나를 푸는 동안(여러 번 호출할 수 있다) 가장 길었던 입력 토큰. 실행기가 질문마다 0으로 되돌린다

    def complete(self, prompt: str, *, schema: dict | None = None, max_tokens: int = 300) -> str:
        body = {
            "model": self.model,
            "prompt": prompt,
            "raw": True,
            "stream": False,
            "options": {"temperature": 0, "seed": 0, "num_ctx": self.num_ctx, "num_predict": max_tokens},
        }
        if schema is not None:
            body["format"] = schema
        req = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                out = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as e:
            raise SemigraphError(
                f"Ollama에 연결하지 못했습니다({self.host}): {e}. `ollama serve`가 실행 중인지, "
                f"`ollama list`에 '{self.model}'이 있는지 확인하세요."
            ) from e
        used = int(out.get("prompt_eval_count") or 0)
        self.max_prompt_tokens = max(self.max_prompt_tokens, used)
        self.window_max = max(self.window_max, used)
        gen = int(out.get("eval_count") or 0)
        if used >= self.num_ctx - 16 or used + gen >= self.num_ctx:  # Ollama는 문맥을 넘으면 오류 없이 앞부분(예시·지시)을 버린다
            self.truncated += 1
            print(f"[경고] 입력 {used}토큰 + 생성 {gen} ≥ 문맥 {self.num_ctx}: 프롬프트가 잘렸을 수 있습니다", file=sys.stderr)
        return out.get("response", "")


class FakeLLM:
    """테스트용. 프롬프트에 포함된 키워드로 정해 둔 답을 돌려준다(앞에서부터 먼저 맞는 규칙)."""

    def __init__(self, rules: list[tuple[str, str]], default: str = '{"answer": "근거에 없음", "cited": []}'):
        self.rules, self.default, self.name = rules, default, "fake"
        self.prompts: list[str] = []

    def complete(self, prompt: str, *, schema: dict | None = None, max_tokens: int = 300) -> str:
        self.prompts.append(prompt)
        tail = prompt.rsplit("[질문]", 1)[-1]
        for key, out in self.rules:
            if key in tail:
                return out
        return self.default


def parse_json(text: str) -> dict:
    """모델 출력에서 첫 JSON 객체를 읽는다. 실패하면 빈 dict(호출한 쪽이 '형식 오류'로 센다)."""
    start = text.find("{")
    if start < 0:
        return {}
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            try:
                obj = json.loads(text[start : i + 1])
                return obj if isinstance(obj, dict) else {}
            except json.JSONDecodeError:
                return {}
    return {}
