"""The data notice v2, the approved wording character for character (the server carries the same text).

A member accepts `NOTICE_TEXT` at `paddock login` in one of two ways: typing
`CONSENT_WORD` on their own terminal (`terminal`), or, when their agent runs the login, by saying so in the conversation
after the agent showed them this text unchanged (`paddock login --show-notice`); the agent passes those words with
`--said` and `--notice-digest` (`member_words`). `NOTICE_DIGEST` is the first 16 hex characters of the SHA-256 of the
text's UTF-8 bytes: the server refuses a login whose digest is not its own (409 `login.notice_outdated`), so a shortened
or reworded notice never starts one.

A changed text gets a new version (and a new consent). The version is defined once, in `paddock_member.config` (the
collector checks it there), and re-exported here next to the text it belongs to: change both together.
"""

from __future__ import annotations

import hashlib

from paddock_member.config import NOTICE_VERSION

__all__ = ["CONSENT_WORD", "NOTICE_DIGEST", "NOTICE_TEXT", "NOTICE_VERSION", "notice_digest"]

CONSENT_WORD = "동의"

NOTICE_TEXT = """\
Paddock 데이터 안내 (v2)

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
5. 그룹: 카드는 내가 고른 그룹에만 갑니다. 기본은 승인할 때 내가 속한 모든
   그룹이고, 그룹마다 끌 수 있습니다. 그룹을 나가면 그 그룹에서 내 카드는
   바로 쓰이지 않습니다. 이미 전해진 소개는 되돌릴 수 없습니다.
6. 같은 그룹 멤버에게 보이는 것: 내 handle, 이름, 한 줄 소개, 카드에서 뽑은
   주제 수준 프로필(무엇을 만들고, 탐구하고, 찾고, 도울 수 있는지). 카드 원문은
   다른 멤버와 그룹 관리자에게 보이지 않습니다. 원문은 커뮤니티 매니저(AI)와,
   기록이 남는 경로로 Paddock 운영자만 봅니다. paddock profile hide로 프로필을
   숨길 수 있습니다.
7. 그룹 관리자도 일반 멤버입니다. 가입 요청 때 내가 보여 주기로 한 주제 요약만
   봅니다. 이 요약은 내가 어느 그룹에든 공유한 카드에서 뽑으므로 비공개 그룹에만
   공유한 주제도 들어갈 수 있고, 보내기 전에 그대로 보여 드립니다.
8. 목록에 보이는 그룹에서는 3명 이상이 공유한 주제 이름과 그 수가 그룹 밖에도
   보입니다. 내 이름은 나오지 않습니다.
9. 로그인: WorkOS(미국 회사, 데이터는 미국)가 처리합니다. WorkOS는 이메일, 이름,
   프로필 사진 주소, 로그인 수단과 그쪽 사용자 id, 마지막 로그인 시각, 내 Paddock
   멤버 번호, 로그인 기록(IP 주소, 브라우저 정보)을 갖습니다.
   카드, 그룹, 주제 같은 Paddock 데이터는 WorkOS에 가지 않습니다. 로그인한
   이메일은 로그인과 알림에만 쓰고 다른 멤버에게 보이지 않습니다. 탈퇴하면
   WorkOS의 사용자 기록도 지웁니다.
10. 그만두거나 궁금한 점이 있으면 Paddock 담당자에게 알려 주세요.

동의하면 "동의"를 입력하세요.
"""


def notice_digest(text: str) -> str:
    """First 16 hex characters of the SHA-256 of `text` (UTF-8): the `notice_digest` of a `member_words` consent."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


NOTICE_DIGEST = notice_digest(NOTICE_TEXT)
