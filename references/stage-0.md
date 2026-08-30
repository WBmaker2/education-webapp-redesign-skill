# Stage 0 운영 가이드

Stage 0은 `education-webapp-redesign`이 실제 리디자인 역할을 호출하기 전에 지원 Skill의 출처와 무결성을 확인하는 준비 단계입니다. 이 문서는 실행 중인 `SKILL.md`가 있는 패키지 디렉터리의 `scripts/stage0_bootstrap.py`와 같은 기준 경로에서 읽습니다.

## 실행 모드

대상 앱의 `AGENTS.md`, `EDUCATION_DESIGN.md`, `design-system/MASTER.md`를 읽기 전이라도 Stage 0의 모드 경계를 먼저 적용합니다.

```text
python3 <이 Skill 디렉터리>/scripts/stage0_bootstrap.py \
  --manifest <이 Skill 디렉터리>/references/stage-0-resources.json \
  --mode check \
  --scope user \
  --project-root <대상 앱> \
  --report <대상 앱>/work/education-webapp-redesign-stage0-report.md \
  --runtime-skill impeccable \
  --runtime-skill ui-ux-pro-max \
  --runtime-skill redesign-existing-projects \
  --runtime-skill imagegen
```

- `check`: 설치 경로와 버전·해시·필수 파일을 검사합니다. 네트워크와 설치를 하지 않습니다. 런타임 목록을 생략하면 파일 상태는 확인되지만 `runtime-unverified`로 기록되고 exit 2입니다.
- `--runtime-skill`: 현재 Codex의 Available skills 목록에 실제로 표시된 정확한 이름입니다. 이름을 추측하거나 파일 존재만으로 추가하지 않습니다. 반복해서 네 개의 관찰된 Skill 이름을 전달합니다.
- `install`: 누락된 고정 자원을 사용자 확인 뒤 캐시에 저장하고 선택한 범위에 설치합니다.
- `--scope user`: `CODEX_HOME/skills`와 사용자 `.agents/skills`를 대상으로 합니다.
- `--scope project`: 대상 앱의 `.agents/skills`만 대상으로 합니다.
- `--offline`: 캐시가 없는 자원은 실패 처리합니다. 네트워크를 시도하지 않습니다.
- `--yes`: 명령을 실행하기 전에 출력된 저장소·커밋·해시·경로를 사용자가 명시적으로 승인한 경우에만 사용합니다.

`plan-only`와 `audit-only` 상위 실행은 `check`만 사용합니다. `full`에서 누락 자원을 설치할 때는 다음처럼 실행 전 확인을 거칩니다.

```text
python3 <이 Skill 디렉터리>/scripts/stage0_bootstrap.py \
  --manifest <이 Skill 디렉터리>/references/stage-0-resources.json \
  --mode install \
  --scope user \
  --project-root <대상 앱> \
  --yes \
  --report <대상 앱>/work/education-webapp-redesign-stage0-report.md \
  --runtime-skill impeccable \
  --runtime-skill ui-ux-pro-max \
  --runtime-skill redesign-existing-projects \
  --runtime-skill imagegen
```

`<이 Skill 디렉터리>`와 `<대상 앱>`은 실제 경로로 바꿔 실행합니다. Stage 0 자체가 임의의 셸 명령을 원격에서 받아 실행하는 구조는 아닙니다.

## 고정 자원과 캐시

기본 자원은 `stage-0-resources.json`에 선언된 세 가지입니다.

| 자원 | 역할 | 기본 출처 |
| --- | --- | --- |
| `impeccable` | 초기 감사·최종 검수 | `pbakaus/impeccable` |
| `ui-ux-pro-max` | 디자인 시스템·UI 규칙 검색·CLI fallback | `nextlevelbuilder/ui-ux-pro-max-skill` |
| `redesign-existing-projects` | 기존 코드 기반 구현 | `Leonxlnx/taste-skill` |

각 자원은 40자리 커밋 SHA와 아카이브 SHA-256으로 고정됩니다. UI UX Pro Max에는 상위 Skill이 제공하는 `agents/openai.yaml` metadata overlay도 적용할 수 있습니다. 캐시는 다음처럼 버전별로 분리됩니다.

```text
<사용자 캐시>/education-webapp-redesign/<resource-id>/<commit-sha>/
├── <resource-id>.tar.gz
├── LICENSE.txt
├── resource.lock.json
└── payload/
```

유효한 같은 커밋 캐시는 네트워크 없이 재사용합니다. 다른 내용의 아카이브·payload·lock 파일은 덮어쓰지 않고 무결성 오류로 중지합니다.

## 안전 계약

- 다운로드 호스트는 manifest의 allowlist와 HTTPS URL 검사를 모두 통과해야 합니다.
- 아카이브는 임시 파일에 받은 뒤 SHA-256 확인 후에만 사용합니다.
- 선택한 Skill payload 안의 절대 경로, `..` 탈출, 역슬래시 경로, 심볼릭 링크·하드 링크·특수 파일을 거부합니다. 선택하지 않은 저장소 영역은 추출하지 않습니다.
- manifest의 `include`에 적힌 Skill 파일만 payload로 복사합니다. 저장소의 설치 스크립트나 대상 앱의 `npm install`은 실행하지 않습니다.
- `SKILL.md` frontmatter의 `name`이 manifest의 `skillName`과 다르면 설치하지 않습니다.
- 기존 Skill 디렉터리와 다른 파일은 보존하고 설치를 중단합니다. 자동 업데이트·삭제는 수행하지 않습니다.
- Stage 0은 GitHub API 토큰, OpenAI API 키, 대상 앱 소스 내용을 캐시·보고서에 기록하지 않습니다.
- `imagegen`은 Codex/OpenAI 제공 여부만 확인하며, 이미지 생성 패키지·API 키를 외부에서 받지 않습니다.

## 결과와 런타임 갱신

보고서는 기본적으로 대상 앱의 `work/education-webapp-redesign-stage0-report.md`에 기록합니다. 각 자원에 다음 상태가 나타납니다.

- `available`: 파일·metadata overlay·현재 런타임 목록을 모두 확인함
- `runtime-unverified`: 파일은 있지만 현재 Codex 런타임 목록을 전달하지 않아 호출 가능 여부를 확인하지 못함
- `runtime-missing`: 파일은 있지만 현재 Codex 런타임 목록에 Skill 이름이 없음
- `metadata-missing`: UI surface용 `agents/openai.yaml` overlay가 아직 없음
- `metadata-installed`: overlay만 새로 설치됨. `runtimeRefreshRequired: yes`를 확인해야 함
- `cached-not-installed`: 무결성 검증된 캐시는 있으나 선택한 런타임 경로에 설치되지 않음
- `installed`: 이번 실행에서 새로 설치됨. `runtimeRefreshRequired: yes`를 확인해야 함
- `available-preserved`: 기존 Skill을 덮어쓰지 않고 유지함
- `missing` 또는 `needs-action`: 오프라인·권한·네트워크·구조 문제로 다음 조치가 필요함
- `security-error`: 해시·경로·frontmatter·기존 파일 충돌 등 안전 게이트 실패

새 파일을 설치했다고 해서 현재 Codex 프로세스가 즉시 Skill 목록을 갱신한다는 보장은 없습니다. Stage 0은 파일 시스템과 런타임 목록을 별도 필드로 기록합니다. `impeccable`, `redesign-existing-projects`, `imagegen`이 런타임 목록에 없으면 구현·이미지 생성 단계로 넘어가지 않습니다. `ui-ux-pro-max`만 목록에 없고 `scripts/search.py`와 필수 `data/`가 완전하면 `scripts/uiux_design_system.py`를 `cli-fallback`으로 실행할 수 있으며, 결과에 하위 Skill을 로드했다고 기록하지 않습니다.

`ui-ux-pro-max` 디자인 시스템 fallback은 다음처럼 실행합니다.

```text
python3 <이 Skill 디렉터리>/scripts/uiux_design_system.py \
  --project-root <대상 앱> \
  --query "<제품 유형> <학습 주제> <대상 학년> <시각 톤>" \
  --project-name "<프로젝트 이름>" \
  --skill-dir <Stage 0이 확인한 ui-ux-pro-max/SKILL.md 또는 디렉터리> \
  --execution-mode cli-fallback \
  --runtime-status missing \
  --report <대상 앱>/work/education-webapp-redesign-uiux-report.json
```

실행기는 `--design-system --persist --json`을 내부적으로 사용하고 `--force`를 사용하지 않습니다. `status=success`, `masterExists=true`, 실제 `masterFile`이 확인될 때만 디자인 시스템 단계가 완료됩니다.

## 오프라인과 문제 해결

오프라인 환경에서는 먼저 고정 버전 캐시를 별도로 준비한 뒤 `--mode check --offline`으로 검사합니다. `check`의 exit 2는 앱 리디자인 실패가 아니라 Stage 0 준비 미완료를 뜻합니다. 해시 오류나 기존 충돌은 캐시를 자동 삭제하지 않으며, 사용자가 정확한 버전 디렉터리를 검토·정리한 뒤 재실행해야 합니다.
