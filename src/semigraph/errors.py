"""프로젝트 공통 예외."""


class SemigraphError(RuntimeError):
    """사용자에게 메시지만 보여주고 종료해도 되는 예상 가능한 오류."""


class ParseError(SemigraphError):
    """공시 원문 파싱 실패."""
