# education-webapp-redesign

기존 교육용 React/Next.js 웹앱을 안전하게 리디자인하기 위한 Codex 상위 Skill입니다. 다음 역할을 하나의 계획 우선 흐름으로 연결합니다.

- Impeccable: 초기 UI/UX 감사와 최종 검수
- UI UX Pro Max: 교육 목표에 맞는 디자인 시스템 설계
- redesign-existing-projects: 기존 코드 기반 구현
- OpenAI/Codex `imagegen`: 일반 장식·개념 이미지의 맥락 기반 생성·편집

사실성·출처·정체성이 중요한 역사 사진, 실제 인물·장소, 과학 도식, 지도, 차트, 스크린샷, 로고와 문서는 자동 생성·교체하지 않습니다. 기존 이미지는 기본적으로 보존하고, 허용된 일반 자산만 `-v2`와 같은 버전 파일명으로 추가한 뒤 참조를 갱신합니다.

## 설치

이 저장소의 Skill 폴더 전체를 Codex가 탐색하는 사용자 전역 경로에 복사합니다. `CODEX_HOME`을 설정한 환경에서는 그 경로를 우선 사용합니다.

```bash
git clone https://github.com/WBmaker2/education-webapp-redesign-skill.git education-webapp-redesign-skill
REPO_DIR="$PWD/education-webapp-redesign-skill"
INSTALL_DIR="${CODEX_HOME:-$HOME/.codex}/skills/education-webapp-redesign"
mkdir -p "$INSTALL_DIR"
cp "$REPO_DIR/SKILL.md" "$REPO_DIR/LICENSE" "$REPO_DIR/README.md" "$INSTALL_DIR/"
cp -R "$REPO_DIR/agents" "$REPO_DIR/references" "$REPO_DIR/scripts" "$INSTALL_DIR/"
```

또는 저장소를 받은 뒤 `SKILL.md`, `agents/`, `references/`, `scripts/`가 함께 있는 이 패키지 디렉터리를 사용자 전역 Skill 경로에 설치합니다. 프로젝트에만 적용하려면 대상 앱의 `.agents/skills/education-webapp-redesign/` 아래에 복사할 수 있습니다.

Codex가 새 파일을 즉시 탐색하지 않으면 Codex를 재시작하거나 새 작업을 시작한 뒤 `$education-webapp-redesign`을 다시 호출합니다. 파일이 존재하는 것과 현재 런타임에서 Skill이 검색되는 것은 별개의 확인 항목입니다. 이 패키지는 하위 Skill의 중첩 호출을 보장하지 않으므로, UI UX Pro Max는 런타임 Skill 호출 또는 검증된 CLI fallback으로 실행합니다.

## 호출

```text
$education-webapp-redesign

이 기존 교육용 React/Next.js 앱을 리디자인해 주세요. 먼저 Stage 0 자원 확인과
프로젝트의 AGENTS.md, EDUCATION_DESIGN.md, design-system/MASTER.md를 읽고,
계획 → 초기 감사 → 디자인 시스템 → 기존 코드 구현 → 안전한 이미지 자산 처리
→ 최종 검수 → lint/typecheck/tests/build/브라우저 흐름 검증 순서로 진행해 주세요.
사실성·출처가 중요한 이미지는 자동 교체하지 말고 사람 검토 대기로 남겨 주세요.
커밋·푸시·배포는 하지 마세요.
```

`plan-only`는 계획과 검사에서 멈추고, `audit-only`는 초기 감사 결과만 남깁니다. 두 모드 모두 Stage 0 다운로드를 하지 않습니다.

## Stage 0 — 최초 실행 준비

이 패키지는 세 외부 지원 Skill의 고정 커밋·아카이브 SHA-256·라이선스·허용 파일을 [references/stage-0-resources.json](references/stage-0-resources.json)에 기록합니다. `imagegen`은 Codex/OpenAI 제공 Skill인지 확인하는 대상이며 Stage 0에서 API 키나 임의의 이미지 패키지를 받지 않습니다.

먼저 대상 앱에서 검사합니다. `<설치된 Skill 디렉터리>`는 이 패키지의 실제 절대 경로로 바꿉니다.

```bash
python3 "<설치된 Skill 디렉터리>/scripts/stage0_bootstrap.py" \
  --manifest "<설치된 Skill 디렉터리>/references/stage-0-resources.json" \
  --mode check \
  --scope user \
  --project-root "$PWD" \
  --report "$PWD/work/education-webapp-redesign-stage0-report.md" \
  --runtime-skill impeccable \
  --runtime-skill ui-ux-pro-max \
  --runtime-skill redesign-existing-projects \
  --runtime-skill imagegen
```

`--runtime-skill` 값은 현재 Codex의 Available skills 목록에 실제 표시된 이름만 전달합니다. 값을 생략하면 파일 상태는 확인되지만 런타임 상태는 `unverified`로 기록되고 Stage 0은 통과하지 않습니다. 누락된 자원이 표시되면 보고서의 저장소·커밋·해시·라이선스·설치 경로를 확인한 뒤에만 설치합니다.

```bash
python3 "<설치된 Skill 디렉터리>/scripts/stage0_bootstrap.py" \
  --manifest "<설치된 Skill 디렉터리>/references/stage-0-resources.json" \
  --mode install \
  --scope user \
  --project-root "$PWD" \
  --yes \
  --report "$PWD/work/education-webapp-redesign-stage0-report.md" \
  --runtime-skill impeccable \
  --runtime-skill ui-ux-pro-max \
  --runtime-skill redesign-existing-projects \
  --runtime-skill imagegen
```

`--yes`는 위 범위를 사용자가 확인한 뒤에만 사용합니다. 기본 설치는 `CODEX_HOME/skills`와 사용자 `.agents/skills`이며, 프로젝트 범위는 `--scope project`를 명시할 때만 사용합니다. `--offline`은 이미 검증된 캐시만 사용합니다.

Stage 0은 다음을 보장합니다.

- 고정된 HTTPS GitHub codeload URL과 allowlist만 사용
- 다운로드 아카이브 SHA-256 확인 후 임시 경로에서 선택 파일만 복사
- `..`, 절대 경로, 역슬래시 경로, 심볼릭 링크·하드 링크·특수 파일 차단
- 외부 설치 스크립트, 원격 셸, 대상 앱의 `npm install` 미실행
- 기존 Skill과 다른 내용은 덮어쓰지 않고 충돌 보고
- 커밋별 캐시와 라이선스·upstream NOTICE 사본 보존
- 새 Skill 설치 후 `runtimeRefreshRequired` 보고 및 실제 런타임 재검색 요구

상세 규칙은 [references/stage-0.md](references/stage-0.md)를 참고합니다. Stage 0 명령의 exit code `0`은 파일·metadata·런타임 확인 완료, `2`는 추가 조치 또는 재시작 필요, `3`은 무결성·보안 게이트 실패를 뜻합니다.

## UI UX Pro Max 실행 계약

상위 Skill 본문에 `$ui-ux-pro-max`를 적는 것만으로 하위 Skill이 중첩 호출되지는 않습니다. Stage 0에서 UI UX Pro Max의 `SKILL.md`, `scripts/search.py`, `scripts/design_system.py`, 필수 `data/` 파일을 확인한 뒤 다음 실행기를 사용합니다.

```bash
python3 "<설치된 Skill 디렉터리>/scripts/uiux_design_system.py" \
  --project-root "$PWD" \
  --query "<제품 유형> <학습 주제> <대상 학년> <시각 톤>" \
  --project-name "<프로젝트 이름>" \
  --skill-dir "<확인된 ui-ux-pro-max/SKILL.md 또는 디렉터리>" \
  --execution-mode cli-fallback \
  --runtime-status missing \
  --report "$PWD/work/education-webapp-redesign-uiux-report.json"
```

실행기는 UI UX Pro Max의 `search.py`에 `--design-system --persist --json`을 전달하고, 기존 `design-system/<project-slug>/MASTER.md`는 `--force` 없이 보존합니다. `uiux-report.json`에서 `status=success`, `masterExists=true`, 실제 `masterFile`을 확인해야 다음 단계로 진행합니다.

## 개발자 검증

Python 3.10 이상에서 외부 Python 패키지 없이 실행할 수 있습니다.

```bash
python3 -m unittest discover -s scripts/tests -v
python3 -m compileall -q scripts
python3 scripts/validate_skill_package.py .
python3 scripts/stage0_bootstrap.py \
  --manifest references/stage-0-resources.json \
  --mode check --offline --project-root "$PWD"
```

이 저장소의 CI는 manifest, Skill frontmatter, 경로 안전 규칙, Stage 0 테스트와 Python 문법을 검증합니다. 실제 앱 리디자인의 lint/typecheck/build/브라우저 검증은 Stage 0 통과 후 대상 앱에서 별도로 실행합니다.

## 라이선스와 외부 자원

이 오케스트레이션 패키지는 MIT License로 배포됩니다. Stage 0이 받는 외부 자원은 각 원본 저장소의 라이선스를 따르며, manifest의 라이선스 URL과 커밋을 확인해야 합니다. 현재 고정 자원은 Apache-2.0인 Impeccable과 MIT인 UI UX Pro Max, Taste의 `redesign-existing-projects`입니다.

보안 문제나 잘못된 고정 자원은 공개 이슈보다 먼저 저장소 관리자가 지정한 보안 연락처로 알려 주세요. 이 패키지는 API 키나 대상 프로젝트 소스 내용을 보고서에 기록하지 않습니다.
