# CLAUDE.md

이 저장소에서 Claude Code로 작업할 때 지키는 규칙입니다.

## 모델 역할

| 역할 | 모델 | 하는 일 | 어떻게 지켜지나 |
|---|---|---|---|
| 작업 | Sonnet | 코드, 문서, 테스트 작업 | `.claude/settings.json`의 `"model": "sonnet"` |
| 조언, 방향 | Opus | 프로젝트 방향, 설계 판단, 막혔을 때 조언 | `.claude/settings.json`의 `"advisorModel": "opus"` (`/advisor`와 같음) |
| 자료 찾기, 확인 | Haiku | 파일, 문서, 웹 자료 찾기, 결과 확인 | mod `.claude/skills/model-roles` (Explore, web-fetch, claude-code-guide 에이전트를 haiku로) |

- **방향이나 조언이 필요하면 반드시 advisor(Opus)를 부른다.** 새 작업을 시작해 접근법을 정하기 전, 접근법을 바꾸려 할 때, 같은 오류가 되풀이될 때, 작업이 끝났다고 보기 전.
- **자료 찾기, 확인은 직접 길게 읽지 말고 Explore, web-fetch 에이전트에 맡긴다.** mod가 이 에이전트들을 Haiku로 띄운다. 코드를 고치는 일은 맡기지 않는다.
- 계획을 세우는 Plan 에이전트는 Opus로 뜬다.

## 작업 단위

- **작업 하나가 끝나면 새 세션에서 다음 작업을 시작한다.** 한 세션에 여러 작업을 이어 붙이지 않는다.
- 작업 하나 = 브랜치 하나 → PR → CI 통과 → main에 합침.
- 끝낼 때 다음 세션이 이어받을 수 있게 `docs/notes/PROGRESS.md`와 해당 설계 기록(`docs/notes/`)을 갱신한다.

## 글쓰기, git

- 사용자에게 하는 말과 문서는 한국어로 쓴다.
- 항목을 나열할 때 가운뎃점(·)을 쓰지 않고 쉼표(,)로 쓴다. 예: `코드 · 문서 · 테스트`가 아니라 `코드, 문서, 테스트`. 대화, 문서, 주석, 커밋, PR 모두 같다.
- 커밋, PR 제목은 짧은 명사형으로 쓴다. 끝은 `추가`, `수정`, `변경`, `삭제`, `정리`, `갱신`처럼 명사로 맞추고, 한 제목에 한 가지 일만 적는다.
  - 좋은 예: `Tableau 통합 문서 생성 스크립트 추가`, `상권 유형 색 목록 이름 수정`
  - 피할 것: `~을 고치고 ~을 넣음`처럼 동사로 끝나거나 두 가지 일을 묶은 제목, Phase 꼬리표, 콜론 나열, `feat:` 같은 접두어, 영어 Merge 제목
  - 병합 제목은 `○○ 브랜치 합침 (#N)`.
- 커밋 메시지, PR 본문에 Claude 작업자 표시(Co-Authored-By, Generated with Claude Code)를 넣지 않는다.
- PR 본문은 `## 작업 사항`, `## 확인 사항` 두 절에 한 줄 명사형 항목만 쓴다. 예: `- 노트 목차, 작업 일지 갱신`, `- 문서만 변경, 코드 변경 없음`.
  - 이유나 배경 설명은 PR 본문에 쓰지 않고 설계 기록(`docs/notes/`)에 쓴다.
- 개인 메모는 `private/`(git 제외)에 둔다. 이 PC에서만 쓰는 추가 규칙은 `CLAUDE.local.md`(git 제외)에 있다.

## 데이터

- 원본 카드 결제 데이터와 그 상세 집계는 저장소, 공개 화면(Tableau Public, README 캡처)에 넣지 않는다. 공개용은 합성 데이터(`--synthetic`, `synthetic_*` 스키마)만 쓴다.
- 비밀값은 `.env`에만 둔다.

## 자주 쓰는 명령 (저장소 루트, PowerShell)

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\python -m future_stress.pipeline --synthetic
```

```powershell
.venv\Scripts\python -m future_stress.ops.health
```

더 자세한 실행 방법은 [시작하기](docs/getting_started.md), 운영은 [운영 매뉴얼](docs/operations.md)에 있습니다.
