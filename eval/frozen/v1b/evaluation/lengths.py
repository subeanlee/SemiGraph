"""프롬프트 길이 점검. 모델 없이 글자 수만 재서, 골든셋 실행 중 문맥(4096토큰)이 넘칠 위험이 있는지 미리 본다.

토큰 수는 모델이 알려 준 값(연습 질문 실행 기록의 prompt_tokens)에서 '글자당 토큰 비율'을 구해 추정한다.
이 점검은 검색·조회 결과의 길이만 보며 모델의 답이나 점수는 보지 않는다.
"""

from __future__ import annotations


def token_ratio(chars: int, tokens: int) -> float:
    if chars <= 0 or tokens <= 0:
        raise ValueError("글자 수와 토큰 수는 양수여야 합니다.")
    return tokens / chars


def predicted_tokens(chars: int, ratio: float, margin: float = 0.25) -> tuple[int, int]:
    """(예상 토큰, 여유 margin을 더한 보수적 토큰)."""
    base = int(chars * ratio)
    return base, int(base * (1 + margin))


def verdict(chars: int, ratio: float, num_ctx: int = 4096, reserve: int = 150, margin: float = 0.25) -> str:
    base, safe = predicted_tokens(chars, ratio, margin)
    if safe + reserve <= num_ctx:
        return f"여유 있음 (예상 {base}, 보수적 {safe} + 생성 {reserve} ≤ {num_ctx})"
    if base + reserve <= num_ctx:
        return f"빠듯함 (예상 {base}토큰은 들어가지만 보수적 {safe}토큰이면 넘칩니다)"
    return f"넘칠 것으로 예상 (예상 {base} + 생성 {reserve} > {num_ctx})"
