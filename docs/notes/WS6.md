# WS6 노트 — 전화망 (한국AI통신 ⇄ 브리지 ⇄ Agora B)

## 상태 (12/6)
| 항목 | 상태 |
|---|---|
| F1 `koreaaitel.py` (`create_call`·`get_call`·`verify_signature`) | ✅ Node `verifyForm`과 같은 입력 → 같은 값 (테스트에 Node 결과 고정) |
| F2 `phone_call.place_call` (allowlist 첫 번호·중복 방지·`PHONE_MODE`) | ✅ |
| F3 `/phone/voiceml`, `/phone/status` | ✅ 실서버 + ngrok 경유 무발신 점검 통과 |
| F4 `/ws/phone` (160바이트 송신·지터 버퍼·640 push는 ws2 브리지가) | ✅ 실통화 90초 확인 (12:55) |
| F5 `scripts/smoke_call.py --mode say\|echo\|bridge` | ✅ say·bridge 실통화 1통씩 성공 (echo는 실통화로 안 해 봄) |
| F6 말 끊기(`clear`) | ✅ 구현·테스트. 실통화에서 B 끼어들기와 맞는지 미확인 |
| F7 녹음 끄는 옵션 | ✅ `Record:false` 적용, 실통화 2통 모두 `recording=False` |
| F8 통화 종료 요약 | lead가 `on_call_status(completed)`에서 이미 말함 → 중복 방지로 내 쪽 발화 없음. 문장만 `phone_call.summary_for_wearer` |

확인: `uv run pytest tests/test_phone.py` → 31 passed (전체 174 passed).

## 무발신 점검 (실서버 재시작 후, ngrok 고정 도메인 경유)
- 서명한 `POST /phone/voiceml` (모르는 CallId) → 200 `application/xml` `<Hangup/>` — 쿼리 없는 URL·`?mode=say` URL 둘 다 서명 통과 (쿼리 포함 URL로 검증됨)
- 틀린 서명 → 403 / 모르는 통화의 status → 200, 상태 변화 없음
- `wss://…/ws/phone`에 틀린 `start` → 닫힘 코드 **1008**
- `.env`: allowlist 1개(휴대전화 모양), `PHONE_MODE=agora_bridge`

## 구현에서 정한 것 (계약에 없던 세부)
- **고지 보장**: 고지문 `speak`(INTERRUPT, interruptable=False, 접속 1.5초 뒤, 1.5초 간격 3회)가 **성공하기 전에는 상대 음성을 B에게 넘기지 않는다** → B가 고지보다 먼저 답할 수 없다. 3회 모두 실패하면 소켓을 닫아 `<Hangup/>`으로 끊는다 (고지 없는 통화 없음).
- 고지문이 나가는 7초 동안은 말 끊기(`clear`)를 하지 않는다 (상대가 "여보세요" 해도 고지가 잘리지 않게).
- 1회용 토큰: VoiceML 응답 때 발급, 45초 안에 `start`에서 한 번만 통과. 같은 통화의 VoiceML 재요청은 `<Hangup/>`.
- 수신 번호는 allowlist 첫 번호 + 휴대전화 모양(`01x` 10–11자리)만. 아니면 발신도 에이전트 B 시작도 하지 않고 `failed`.
- 재발신은 앞 통화가 `failed/busy/no-answer/canceled/rejected`로 끝났을 때만, 인시던트당 최대 3번. `Idempotency-Key`는 첫 통화 `incident_id`, 재발신 `incident_id-2`….
- Stream 없이 끝난 통화(안 받음 등)는 status 콜백에서 B를 `leave`. Stream이 있었으면 소켓 종료 때 history → `runtime/logs/<incident>.jsonl`(`agent_b_history`) → `leave`.
- `PHONE_MODE=browser`: 발신 없이 B만 띄우고 `CallState(mode="browser", status="in-progress")`.
- 스모크용 `POST /phone/smoke?mode=say|echo|bridge` (헤더 `X-Tool-Secret`) 추가 — 통화 기록·토큰이 서버 안에 있어야 해서. CHANGE_REQUESTS에 적음.
- 로그: `phone_stream_start`, `phone_opening_spoken`, `phone_stream_end`(frames_in/out, clears, first_out_s, opened, secs).

## F7 녹음 (📄 공식 문서 createCall, 12/6 확인)
- 본문 `Record`(boolean, 선택): 생략하면 발신번호(`From`)의 녹음 설정을 따른다. **`false`면 이 통화는 녹음하지 않는다.** `true`면 번호 설정이 꺼져 있어도 녹음. 계정 녹음이 꺼져 있으면 어느 값이든 녹음 안 함. 실제 여부는 응답 `recording`.
- **적용됨 (lead 결정 12/6)**: 모든 발신(인시던트·스모크)에 `"Record": false`를 보낸다 (`phone_call._call_body`). 실제로 꺼졌는지는 첫 실통화의 createCall 응답 `recording` 값으로 확인한다 (서버 로그 `create_call … recording=`, `smoke_call.py` 종료 줄의 `녹음`). 실호출로는 아직 미확인.

## 실통화 대본 (사람이 테스트폰을 들고 있을 때, ws7 E2E와 겹치지 않게)
```bash
uv run python scripts/smoke_call.py --mode say
```
```bash
uv run python scripts/smoke_call.py --mode echo
```
```bash
uv run python scripts/smoke_call.py --mode bridge
```
- say: 고지문이 들리고 끊김. echo: 고지문 뒤 내 목소리가 되들림.
- bridge(G3): B의 고지문 → "어디예요? / 다친 사람 있어요? / 편의점 안이에요?" → 카드 사실·"확인이 안 됐어요". 스크립트가 상태 흐름·프레임 수·첫 음성 지연·B 대화 이력을 출력한다. **벨·재생만으로는 통과 아님.**
- G4: 같은 통화에서 "건물번호 보여요?" → B "잠깐만요…" → `tell_agent_b` 문장이 전화로 들리는지.
- 들으면서 볼 것: 고지문이 잘리지 않는지 / 내가 끼어들면 B가 멈추는지(`clears`) / 음성이 늘어지거나 끊기지 않는지.

## 가짜 전화 스트림 점검 (12/6, 발신 없음) — `scripts/stream_echo.py --fake-phone`
경로: `POST /phone/smoke?mode=fake`(B만 시작 + `FAKE-…` 통화 기록·1회용 토큰, 한국AI통신 호출 없음) → 로컬 클라이언트가 `ws://127.0.0.1:8000/ws/phone`에 `connected → start → media`(20ms μ-law를 20ms마다, 질문은 OpenAI TTS를 8k μ-law로) → **실제 Agora 에이전트 B**와 대화. 클라이언트는 통신사처럼 받은 media를 줄 세워 20ms씩 "재생"하고 그 재생 시각으로 잰다. 결과·B 음성 녹음은 `runtime/fake_phone/`.

| 항목 | 1회 (DEMO-002) | 2회 (DEMO-004, ws2 loadtest와 약 10초 겹침) |
|---|---|---|
| start → 고지문 첫 음성 | 2.67s | 2.66s (서버 `first_out_s` 2.64) |
| 질문 끝 → B 첫 음성 | 2.5 / 1.5 / 2.3s | 2.2 / 1.7 / 2.9s |
| 말 끊기: 끼어듦 → `clear` | 0.34s | 0.36s |
| `clear` 뒤 B 음성이 더 온 시간 | 0.25s | 0.27s (→ 두 번째 `clear`로 정리됨, 총 2회) |
| 송신 프레임 크기 | 전부 160바이트 | 전부 160바이트 |
| 재생 대기열 최대 | (미측정) | **7.64s** |
| 발화 중 끊김(대기열 40ms 이상 빔) | (미측정) | 5회 |

- 1회 차는 클라이언트가 "방금 받은 시각"으로 쟀다 → 질문 지연 값은 참고만. 2회 차부터 재생 시각 기준. 2회 차는 ws2 브리지 loadtest와 겹쳤으니 지연이 조금 부풀었을 수 있다.
- 고지문은 두 번 모두 B의 첫 문장으로 들렸고 대화 이력 첫 줄에도 남는다 (**`speak` 문장은 history에 남는다** — `04_VERIFIED_FACTS` C의 ❓ 답).
- B의 답: "지금 테헤란로 88길 10 근처로 보여요." / "다쳤는지는 아직 모르겠어요." / "가게 안에 있는지는 확인이 안 됐어요." — 카드 사실·미확인으로 답함 (전화망만 빼고 G3와 같은 경로).

### 발견 1 — Agora는 B의 TTS 음성을 **실시간보다 훨씬 빨리** 준다 (대기열 7.6초)
답 하나가 거의 한꺼번에 와서 통신사 쪽에 수 초 분량이 쌓인 채 재생된다. 그래서 "최근 450ms 안에 우리가 보냈는가"(Node 데모 기준)로는 **다 보내 놓고 아직 재생 중인 답**을 끊지 못한다.
→ `/ws/phone`이 재생 시계를 추정하게 고침: 보낸 프레임마다 `play_until = max(now, play_until) + 20ms`, 끊는 조건은 `now < play_until + 450ms`, `clear` 뒤 `play_until = 0`. `phone_stream_end`에 `backlog_max_s` 추가. 테스트 `test_barge_in_while_carrier_still_playing_burst`. (서버 재시작 뒤 반영 — 위 표는 고치기 전 코드로 잰 값이고, 그때는 음성이 아직 오는 중이라 clear가 됐다.)
- 두 번의 가짜 전화 실행 모두 브리지 로그 `phone_bridge_closed.dropped_in = 0`, 큐 대기 최대 1ms → B 음성이 브리지에서 잘린 적 없음. ws2가 수신 큐 상한을 5초 → 30초로 올림(펌프가 멈췄을 때만 걸리는 한도).
- 실통화에서 확인할 것: 통신사가 정말 받은 순서대로 쌓아 재생하는지(12/5 82초 통화가 같은 방식이라 그럴 가능성이 높음), 긴 답 도중에 끼어들면 바로 멈추는지.

### 3회 차 — 재생 시계 수정(06cdf76) 반영 서버에서 재실행 (재시작 직후라 인시던트 번호가 DEMO-001로 다시 시작)
- 고지문 첫 음성 2.88s / 질문 끝 → 답 2.0 / 2.6 / 2.6s / 끼어듦 → `clear` 0.35s, 그 뒤 B 음성 0.28s 더 옴(두 번째 `clear`로 정리) / 송신 전부 160바이트 / 재생 대기열 최대 7.2s / 발화 중 끊김 3회 / 브리지 `dropped_in` 0.
- 종료 때 가짜 통화가 `completed`를 내고 A 안내 "모의 신고 전화가 끝났어요. 55초쯤 통화했어요."가 로그에 남음 (lead F8 반영 확인).
- 이번에는 안경·GPS 없이 만든 인시던트라 B가 "지금은 위치 정보가 아직 확인이 안 됐어요."라고 답함 — 카드에 위치가 없을 때 지어내지 않는다는 확인. 1·2회 차는 카드에 위치·사진이 있었다.
- 한계: 세 번 모두 B 음성이 **아직 오는 중**에 끼어들었다. "다 보내 놓고 재생만 남은" 경우는 테스트(`test_barge_in_while_carrier_still_playing_burst`)로만 확인했고, 실통화에서 긴 답 끝부분에 끼어들어 봐야 한다.

### 발견 2 — 그 밖에
- 전화 음질(8k)에서 "편의점 안이에요?"가 두 번 다 "편의점 아니에요?"로 인식됨. B의 답은 맞았다. (ws3: ASR 단어 목록에 "안이에요" 추가 검토)
- 1회 차에 B가 "테헤란로 88길 10, **1 1 0호** 근처"라고 읽음 — 카드 주소의 "110호"가 숫자 하나씩 읽힘. (ws3·ws4: 호수는 빼거나 "백십 호"로)
- 2회 차에 빈 상대 발화 뒤 B가 묻지 않은 상황 요약을 먼저 말함 (고지 직후 무음 구간이 빈 턴으로 잡힌 듯). 실통화에서도 생기는지 볼 것.
- 발화 시작 부분에서 대기열이 5번 비었다(40ms 이상) — 160ms 지터 버퍼로 다 못 덮는 구간. 실통화에서 끊겨 들리면 `PRIME_FRAMES`를 8 → 12(240ms)로.

## 첫 음성 지연 줄이기 2 — 벨이 울리는 동안 미리 준비 (13:5x 사람 지시, 발신 없이 검증)
- 바꾼 것: 발신 접수 직후(`place_call`·`mode=fake`) 백그라운드로 **브리지를 미리 열고 0.5초 뒤 고지문 `speak`**. B의 고지문 음성은 브리지 큐에 쌓였다가 Stream이 열리는 순간 바로 나간다. `/ws/phone`은 미리 연 브리지를 그대로 쓰고 speak를 다시 하지 않는다.
- 안전장치: 준비가 실패하면(브리지·speak 오류) 예전 방식(Stream 시작 뒤 speak, 3회 재시도, 끝내 실패하면 끊음)으로 자동 복귀. 안 받고 끝난 통화는 status 콜백에서 미리 연 브리지를 닫고 B를 내보낸다. 고지 전에는 상대 음성을 B에 넘기지 않는 규칙은 그대로. 끄려면 서버를 `PHONE_PREPARE=0` 환경변수로 띄운다(기본 켬).
- 가짜 전화 실측 (전용 임시 서버 :8012, 실제 Agora B, `--ring N`으로 벨 시간 흉내):

| 받기까지 | Stream 시작 → 고지문 첫 음성 | 고지문 |
|---|---|---|
| 6초 (보통의 통화) | **0.00 / 0.02 / 0.00초** | 전체 수신 |
| 1초 | 1.28초 | 전체 수신 |
| 0초 (즉시) | 1.80초 | 전체 수신 |
| (이전) Stream 안에서 speak, 대기 1.5초 | 2.9–3.6초 | 전체 수신 |

- 실통화 환산: 12:55 통화는 받은 뒤 4.4초(Stream 시작까지 0.8초 + 3.6초)였다 → 벨이 2초 이상 울렸다면 **받은 뒤 약 1초**가 될 것으로 예상. 실통화로는 아직 재지 않음.
- 전체 대화(벨 6초)도 정상: 질문 3개 답, 끼어듦 → `clear` 0.35초, 160바이트 전부.

## 자동 신고 카운트다운 ↔ `place_call` (lead와 확인, 13:5x)
- lead 설계: `AUTO_CALL=1`이면 새 SOS마다 10초 카운트다운 → 0초에 `flow.request_call(True)` 한 곳으로만. "지금 걸어"도 같은 함수, "취소"는 `cancel_auto_call`/`request_call(False)`로 발신 없음. 기본 `AUTO_CALL=0`.
- 내 쪽 보장: `place_call`은 인시던트당 1통(진행 중이면 기존 상태 반환, 동시에 두 번 불려도 발신 1번 — `test_duplicate_call_prevented`), 실패로 끝났을 때만 최대 3번. 수신은 allowlist 첫 번호(휴대전화 모양)뿐. 발신 뒤 취소는 이번에 넣지 않음.
- B 프롬프트는 발신 순간의 카드로 만들어진다. 카운트다운 10초 안에 사진 판독(2–4초)이 보통 끝나므로 카드가 반영된다.

## 13:55 발신이 `queued`에서 멈춘 원인 (내 버그, 4182b6c에서 수정)
- 증상: 실안경 음성 SOS(DEMO-001)에서 동의 → createCall 201, callId `CA9bf20a…`, 이후 status 콜백 없음, 전화도 안 울림.
- 원인: `Idempotency-Key`가 `incident_id`뿐이었다. 서버를 다시 띄우면 인시던트 번호가 DEMO-001부터 다시 시작하므로, 13:55 요청의 키가 **13:45의 통화와 같아** 한국AI통신이 새로 걸지 않고 그 끝난 통화를 그대로 돌려줬다. `get_call` 결과도 `completed`, 64초, `normal_clearing`, `hangupSource: callee` = 13:45 통화(그 통화는 받은 뒤 2.1초에 첫 음성, 63초 정상 대화).
- 수정: 키 = `incident_id-인시던트 시작 시각(ms)`(재발신은 `-2`, `-3`). 응답이 이미 아는 callId거나 끝난 상태면 `failed`(`stale_call_returned`)로 알려서 조용히 멈추지 않는다. 테스트 2개 추가.
- ✅ 확인된 사실: 한국AI통신 `Idempotency-Key`는 **최소 10분 뒤에도** 같은 키면 예전 통화를 201로 그대로 돌려준다 (끝난 통화여도).

## F8 통화 종료 문장 제안 (lead에게) — `phone_call.summary_for_wearer(status, duration_s, told)`
| 상황 | 문장 |
|---|---|
| 끝남 + B가 상황을 전함 | "모의 신고 전화가 끝났어요. 55초쯤 통화했어요. 위치와 본인이 말한 상황을 전했어요." |
| 끝남 + 전하기 전에 끊김 | "모의 신고 전화가 연결됐지만, 상황을 전하기 전에 끊겼어요." |
| 끝남 (길이 모름) | "모의 신고 전화가 끝났어요." |
| 안 받음 / 통화 중 / 실패 | "상대가 모의 신고 전화를 받지 않았어요." / "상대가 통화 중이라 연결되지 않았어요." / "모의 신고 전화가 연결되지 않았어요." |
- 출동·접수는 말하지 않는다. `told`는 B 대화 이력에 B 발화가 2개 이상(고지문 + 답)인지로 정하면 된다. `duration_s`는 status 콜백의 `Duration`.
- 지금 `flow.on_call_status`가 "신고 전화가 끝났어요."를 말하므로 중복을 피하려고 내 쪽에서는 말하지 않는다. lead가 원하면 그 문장을 이 함수로 바꾸면 된다 (`on_call_status` 인자에 길이가 없어서 계약 변경이 필요).

## 실통화 결과 (12/6, 사람 승인 후 · 수신 = allowlist 첫 번호)
### 1통째 — `smoke_call.py --mode say` (12:54:41 발신)
- createCall 201, `status=queued`, **`recording=False`** → `Record:false`로 녹음이 실제로 꺼진다 (종료 뒤 `get_call`도 `recording: false`).
- 상태 흐름(StatusCallback, 모두 서명 통과): `initiated` +0.1s → `ringing` +2.7s → `in-progress` +9.1s(받음) → `completed` +19.3s, `normal_clearing`, 통화 10초.
- `/phone/voiceml`: 받은 지 0.2초 뒤 요청, 서명 통과(`?mode=say` 쿼리 포함 URL), `Direction=outbound`, `CallStatus=in-progress` → 고지문 `<Say>` + `<Hangup/>`.
- 고지문이 실제로 들렸는지는 수신자(사람) 확인 필요 — 서버에서는 통화 10초·정상 종료까지만 보인다.

### 2통째 — `smoke_call.py --mode bridge` (G3 + G4 역질의, 12:55:41 발신, 인시던트 DEMO-002 = ws7이 만든 SOS·CU 카드)
- createCall 201, **`recording=False`**. 상태 흐름: `initiated` 0s → `ringing` +2.1s → `in-progress` +8.1s(받음) → `completed` +98.4s, `normal_clearing`, **통화 90초**. 콜백·voiceml 서명 모두 통과.
- Stream: 받은 지 0.8초 뒤 `start` 검증 통과 → 고지문 `speak` 1번에 성공(+2.0s) → **첫 음성 송신은 Stream 시작 3.64초 뒤 = 전화를 받은 지 약 4.4초 뒤**. 수신 4,481 / 송신 2,552 프레임(51초 분량), 전부 160바이트.
- 브리지: 유실 0(`dropped_in` 0), 큐 대기 최대 5ms, 에이전트 프레임 최대 간격 284ms, 재생 대기열 최대 **10.7초**(B 음성이 실시간보다 빨리 옴 — 가짜 전화 때와 같은 현상). 말 끊기 `clear` 0회 (상대가 B 말 도중에 끼어든 적이 없었거나 조건에 안 걸림 — 수신자에게 확인 필요).
- 대화 (B 이력 그대로):
  - B "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 궁금한 거 물어보시면 확인된 것만 말씀드릴게요." ← **첫 문장 고지 OK**
  - "무슨 일이세요?" → "누가 계속 따라오는 것 같다는 분을 대신해서 연락드렸어요. 지금 테헤란로 88길 10 근처로 보여요."
  - "지금 정확히 어디예요?" → (`getLatestSituation`) "지금 테헤란로 88길 10 근처에 있는 걸로 보여요. 안경으로 찍힌 사진에 CU, 대치메트로칸점 간판이 보였어요."
  - "다친 데는 있어요?" → "다친 데가 있는지는 아직 모르겠어요."
  - **"건물 번호 같은 거 보여요?" → (`requestEvidence(building_number)`) "안경 사진에선 건물 번호는 아직 안 보였어요. 잠깐만요, 본인한테 확인해 볼게요." → 2.8초 뒤 서버 `tell_agent_b` → B "방금 찍은 사진에 건물번호 10이라고 적혀 있어요."** ← G4 역질의가 실통화에서 끝까지 동작 (A 동의·촬영은 ws7 가짜 안경)
- **판정 재료**: G3 기준(고지문 + 자유 질문 3개에 카드 사실·미확인으로 답) 충족, G4 역질의 1회 충족. 최종 판정은 lead, 음질·끊김은 수신자 귀로 확인.
- 고칠 점 (ws3에 전달):
  - ASR 단어 목록이 상대 발화에 섞여 인식됨: "편의점, 안심지킴이집, 테헤란로, 대치동, 다쳤어요, 위치, 경찰, 건물번호, 간판, 주변어...다 나간 사람 다친 데는 있어요?" (B의 답은 맞았음)
  - 마지막에 "그리고" → "더 궁금한 게 있으면 말씀해 주세요." — 상담원 맺음말 느낌
  - "CU, 대치메트로칸점"처럼 쉼표에서 끊어 읽음
- 전화를 받고 첫 음성까지 4.4초가 조용했다 → 아래 "고지문 대기 줄이기"로 개선.

### 고지문 대기 줄이기 (사람 지시, 발신 없음) — `OPENING_DELAY_S` 1.5 → **0.5초**
- 방법: 공유 :8000을 건드리지 않으려고 내 전용 임시 서버(:8012, 채널·인시던트 번호 901부터, Agora SDK 데이터 폴더 분리)를 띄우고 `scripts/stream_echo.py --fake-phone --opening-only --server http://127.0.0.1:8012`. 받은 고지문 음성을 받아써서 처음("안녕하세요")과 끝("…말씀드릴게요")이 다 있는지 본다.
- 0.5초: start → 첫 음성 **2.72 / 1.79 / 2.15초**(첫 번째는 서버를 막 띄운 직후), 3번 모두 고지문이 처음부터 끝까지 들어옴(8.7–9.8초 길이).
- 1.5초(기준): 3.17 / 2.85초, 고지문 전체.
- → 평균 약 0.8초 빨라지고 잘림 없음. 적용함. speak 실패 재시도 간격은 1.5초 그대로(`OPENING_RETRY_S`). 실통화로는 아직 확인 안 함(추가 발신 금지 중) — 예상은 "받은 뒤 약 3.5초".
- 덤: 8k 음질 받아쓰기가 0.5·1.5초 모두에서 "모의 **신고**"를 "신보/심보"로 4번 중 3번 틀림 — 대기 시간과 무관. 전화 음질에서 "신고" 발음이 덜 또렷할 수 있으니 수신자 귀로 확인 (ws3: 목소리·말 속도 참고).
