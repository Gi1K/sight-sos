# WS6 노트 — 전화망 (한국AI통신 ⇄ 브리지 ⇄ Agora B)

## 상태 (12/6)
| 항목 | 상태 |
|---|---|
| F1 `koreaaitel.py` (`create_call`·`get_call`·`verify_signature`) | ✅ Node `verifyForm`과 같은 입력 → 같은 값 (테스트에 Node 결과 고정) |
| F2 `phone_call.place_call` (allowlist 첫 번호·중복 방지·`PHONE_MODE`) | ✅ |
| F3 `/phone/voiceml`, `/phone/status` | ✅ 실서버 + ngrok 경유 무발신 점검 통과 |
| F4 `/ws/phone` (160바이트 송신·지터 버퍼·640 push는 ws2 브리지가) | ✅ 가짜 브리지 테스트. **실통화 미확인** |
| F5 `scripts/smoke_call.py --mode say\|echo\|bridge` | ✅ 작성. **실통화는 사람이 테스트폰 준비됐다고 할 때** |
| F6 말 끊기(`clear`) | ✅ 구현·테스트. 실통화에서 B 끼어들기와 맞는지 미확인 |
| F7 녹음 끄는 옵션 | ✅ `Record:false` 기본 적용 (실통화 응답 `recording`으로 확인 예정) |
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

## 실통화 결과
(아직 없음 — 걸면 여기에 상태 흐름·지연·B 첫 문장 기록)
