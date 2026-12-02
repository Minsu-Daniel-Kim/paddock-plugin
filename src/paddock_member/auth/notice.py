"""The launch-cut data notice v1 (security-data §12.6, approved by Daniel 2026-12-02).

`NOTICE_TEXT` is the §12.6 block verbatim; a member accepts it at `paddock login` by typing `CONSENT_WORD`, and
`consent.json` records `NOTICE_VERSION`. A changed text gets a new version (and a new consent), except the wording
fixes made before anyone accepted it.
"""

from __future__ import annotations

__all__ = ["CONSENT_WORD", "NOTICE_TEXT", "NOTICE_VERSION"]

NOTICE_VERSION = 1

CONSENT_WORD = "동의"

NOTICE_TEXT = """\
Paddock 파일럿 데이터 안내 (v1)

1. 읽는 것: 이 Mac의 Claude Code, Codex, Gemini CLI, Antigravity 세션 기록.
   끄기로 한 폴더와 그 아래 모든 폴더(안의 git 저장소 포함)는 읽지 않습니다.
2. 올리기 전: 세션에서 내 질문, 답의 마지막 부분, 도구 이름, 파일 경로만 남기고
   비밀 값은 가립니다. 이 글을 그 세션을 만든 에이전트에 내 구독으로 보내
   요약 초안을 만듭니다(Claude Code는 Anthropic, Codex는 OpenAI,
   Gemini CLI와 Antigravity는 Google). 이 단계는 내가 승인하기 전에 일어나고,
   각 회사의 내 계정 약관을 따릅니다.
3. 올리는 것: 내가 승인한 요약만 Paddock 서버로 갑니다. 원본 대화, 코드,
   도구 출력, 비밀 값은 보내지 않습니다. 처음에는 모든 초안을 보여 주고
   승인한 것만 올립니다.
4. 끄기와 내리기: paddock settings로 자동 수집과 "올리기 전에 묻기"를 바꾸고
   폴더를 끌 수 있습니다. 올린 기여는 paddock retract로 내립니다.
   그만두거나 궁금한 점이 있으면 Nitro Paddock 담당자에게 알려 주세요.

동의하면 "동의"를 입력하세요.
"""
