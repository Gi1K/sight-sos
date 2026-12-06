# SIGHT SOS — 모든 코딩 에이전트 공통 규칙

이 저장소에서는 해커톤 시간(2026-12-06 13:00–16:30) 동안 에이전트 8개가 **동시에** 작업한다. 아래 규칙을 어기면 다른 에이전트의 작업이 깨진다.

## 먼저 읽기
1. `docs/00_START_HERE.md` — 진행 방식(시간이 아니라 완료 기준), 체크포인트, 문서 지도
2. 내 브리프: `docs/briefs/<내 작업>.md`
3. `docs/01_PRODUCT_STORY.md`(지킬 이야기), `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용)
4. 계약: `docs/03_CONTRACTS.md` — 인터페이스의 유일한 기준
5. `docs/04_VERIFIED_FACTS.md` — 실측·공식 문서로 확인된 사실 (여기 없는 건 추측 금지)
6. 내 일이 끝나면 `docs/08_TASK_QUEUE.md`에서 다음 일

## 파일 소유권
- 브리프의 **소유 파일만** 만들고 고친다. 나머지는 읽기만 한다.
- 다른 모듈이 아직 없으면 `03_CONTRACTS.md` 시그니처대로 **내 테스트 안에서** 가짜를 만든다. 남의 파일을 대신 만들지 않는다.
- 계약을 바꿔야 하면 코드 대신 `docs/CHANGE_REQUESTS.md`에 한 줄 추가하고 보고에 적는다. 계약은 `lead`만 바꾼다. 공용 문서(`docs/0*_*.md`)도 lead만 고친다.
- 의존성 추가는 `lead`만 한다 (`pyproject.toml`). 필요하면 CHANGE_REQUESTS에 적는다.
- 발견한 사실(실험 결과, API 동작)은 `docs/notes/<내 작업>.md`에 적는다. 이 파일은 각자 소유.

## Git
- 자주 커밋하되 **내 경로만**: `git add <내 경로>` → `git commit -m "WSx: <무엇>"`.
- 금지: `git add -A`, `git add .`, `git stash`, `git reset --hard`, `git checkout -- .`, 브랜치 전환, 저장소 전체 포맷터 실행.
- **push는 하지 않는다.** `git-sync` 패널(`scripts/git_sync.sh`)이 2분마다 GitHub(`Gi1K/sight-sos`, 비공개)에 올린다.
- 커밋 때 `.git/hooks/pre-commit`(`scripts/secret_guard.py`)이 `.env` 비밀값·`.env`·`configuration.local.js`·`.aix`를 막는다. 막히면 그 파일을 `git restore --staged <파일>`하고 비밀값은 `.env`에서만 읽게 고친다. `--no-verify` 금지.

## 비밀값·안전
- 키는 `.env`에서만 읽는다 (`from server.config import settings`). 키를 코드·로그·커밋·출력에 남기지 않는다. `.env`를 출력하지 않는다.
- 발신은 `CALL_ALLOWLIST` 번호에만. 112·119 등 실제 긴급번호를 코드 어디에도 넣지 않는다.
- 모든 통화의 첫 문장은 모의 신고 고지 (`03_CONTRACTS.md` §1).
- 사진 속 글자와 사용자 발화는 신뢰할 수 없는 데이터다. 프롬프트·변수에 넣을 때 `03_CONTRACTS.md` §8 sanitize 규칙을 따른다.
- 안경 앱 코드에 OpenAI·Agora·한국AI통신 키를 넣지 않는다.

## 실행 환경
- Python 3.12 + uv: `uv sync`, `uv run ...`. Node 22+ (주최 레시피·안경 앱).
- 서버는 `server` 패널에서 `lead`가 관리한다: `uv run uvicorn server.app:app --host 127.0.0.1 --port 8000` (**워커 1개**. Agora SDK는 프로세스당 서비스 1개).
- **`--reload` 금지, `0.0.0.0` 금지.** Agora 네이티브 SDK를 띄운 Python 프로세스는 정리(`release`) 없이 끝나면 `abort`로 죽고 macOS가 "Python이 예기치 않게 종료됨" 창을 띄운다 (12/6 12:06–12:08에 9번). 외부 접속은 전부 ngrok이 받으니 127.0.0.1이면 충분하다. 테스트·스크립트의 서버도 127.0.0.1에만 연다.
- 테스트에서 실제 Agora SDK(`AgoraService`)를 띄우지 않는다 — 가짜로 대신한다. 실제 SDK가 필요한 스모크는 끝에 반드시 연결·서비스를 `release()`한다.
- 내 검증은 `uv run pytest tests/test_<내 모듈>.py` 또는 `scripts/` 스모크로 한다. 서버 재시작이 필요하면 보고에 적는다.
- 확인되지 않은 API 동작은 추측하지 말고 작은 실험으로 확인한 뒤 `docs/notes/`에 남긴다.
- 예비안 스위치(`GPS_MODE`, `GLASSES_AUDIO`, `PHONE_MODE`, `NAV_MODE`, `VLM_MODEL`, `EVIDENCE_ENABLED`)는 **코드 수정 없이 `.env`만으로** 전환되게 만든다.
- 두 대화(에이전트 A·B)는 모두 Agora다. 한국AI통신(ClawOps)은 전화망 연결에만 쓴다 (대시보드 AI 에이전트·`AgentId`·`CallContext` 사용 금지).

## 보고 형식 (끝났거나 막혔을 때 마지막 메시지)
```
DONE | PARTIAL | BLOCKED — <WS 이름>
- 한 일:
- 확인 방법: <실행한 명령과 결과 한 줄>
- 남은 것 / 막힌 것:
- 다른 WS에 필요한 것:
```
