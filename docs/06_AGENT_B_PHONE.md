# 06 · AGENT B — 전화 에이전트 (한국AI통신 ⇄ 브리지 ⇄ Agora)

> 담당: **ws6**(한국AI통신·VoiceML·`/ws/phone`), **ws2**(브리지·코덱), **ws3**(에이전트 B 설정·B 도구·프롬프트), **lead**(`request_call`, 카드, 역질의 중계).
> **12/5 밤에 이 경로 전체가 실통화로 동작했다.** 기준 구현은 `prep/phone_test.py` — 사전 코드 규정이 허용하면 그대로 옮기고, 아니면 같은 방식으로 다시 쓴다.

## 구조
```
flow.request_call(consent=True)
  └▶ phone_call.place_call(incident)
       ├▶ agora_agents.start_agent_b(incident)   # 채널 sos-phone-<seq>, uid 2000, remote ["9001"], 카드 프롬프트, B 도구
       └▶ koreaaitel.create_call({To, From, Url:/phone/voiceml, StatusCallback:/phone/status ...}, Idempotency-Key=incident_id)
상대가 받음
  └▶ POST /phone/voiceml (서명 검증) → <Connect><Stream url="wss://…/ws/phone"><Parameter name="token" …/>
       └▶ WS /ws/phone
            start  → 검증(callId·accountId·1회용 token·mediaFormat) → bridge = open_phone_bridge(seq) → speak(B, 고지문)
            media  → μ-law 8k → PCM16 16k → bridge.push (640바이트 단위, bytearray)
            pump   ← bridge.recv (에이전트 uid 2000만) → PCM16 16k → μ-law 8k → 160바이트씩 media 송신 (지터 버퍼 160ms)
            stop   → close bridge, history 저장, leave(B)
POST /phone/status (서명) → flow.on_call_status → A에게 알림(상호작용 ③)
```

## 반드시 지킬 것 (실측에서 나온 것)
1. 발신 권한 있는 API 키 (`KAT_API_KEY`). 문자 전용 키는 403.
2. `To`는 `010xxxxxxxx` 그대로. 수신 번호는 **`CALL_ALLOWLIST` 첫 번호만**, 인시던트당 통화 1개, `Idempotency-Key = incident_id`.
3. 서명은 **쿼리 포함 전체 URL**로. 발신 요청은 `Direction=outbound`.
4. VoiceML은 **즉시**(10초 제한) XML. 에이전트 B 시작은 VoiceML 전에 끝나 있거나 백그라운드로.
5. 송신 media는 **정확히 160바이트(20ms)**. 에이전트 발화 시작(직전 프레임과 300ms+ 간격) 때 **160ms 모았다가** 보냄.
6. Agora 브리지 push는 **`bytearray`, 640바이트 단위** (`04_VERIFIED_FACTS.md` D).
7. 고지 첫 문장은 `speak(B, "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. …", priority="INTERRUPT", interruptable=False)` — 브리지 접속 후 1.5초 뒤, 실패하면 1.5초 간격 3회 재시도.
8. 말 끊기: 상대가 말하기 시작했는데(유성 12프레임) 우리 음성을 최근 450ms 안에 보냈다면 `{"event":"clear"}` + 브리지 수신 큐 비우기.
9. 통화 최대 120초, 종료 시 `GET /agents/{id}/history`를 인시던트 로그에 저장 (발표 증거).
10. 터널은 ngrok 고정 도메인. 무료 터널(localhost.run)은 끊김.
11. 계정이 통화를 기본 녹음한다 → 경찰 역할 참가자에게 미리 알린다.

## 에이전트 B 설정 (ws3, 12/5에 동작한 값)
- ASR `openai` / `gpt-4o-mini-transcribe` / `language:"ko"` / `prompt`는 **단어 목록** ("편의점, 안심지킴이집, 테헤란로, 대치동, 다쳤어요, 위치, 건물번호, 경찰").
- LLM `gpt-4o-mini`(또는 `AGENT_LLM_MODEL`), `max_history: 20`, 시스템 프롬프트 = `server/prompts/agent_b.ko.md` + `card.card_to_prompt_block(card, "ko", now)`.
- TTS `gpt-4o-mini-tts`, `voice: settings.AGENT_B_TTS_VOICE`(기본 `cedar`), `instructions: settings.tts_instructions("b")` — 전화(8kHz) 음질에서 또렷함과 자연스러움을 실측해 고름 (`04_VERIFIED_FACTS.md` J). A(`marin`)와 다른 목소리라 시연에서 두 에이전트가 귀로 구분된다.
- 도구(B): `getSituation`, `getLatestSituation`, `requestEvidence(kind)` — URL `{PUBLIC_BASE_URL}/tools/b/<name>?incident=<id>`.
- 인사말 없음 (고지문은 `speak`로).

## B의 말투 (`03_CONTRACTS.md` §9)
라벨·괄호를 읽지 않는다. 좋은 답의 결:
- "지금 위치는 테헤란로 88길 10 근처로 보여요. 1분쯤 전 기준이에요."
- "다쳤는지는 아직 모르겠어요."
- "안경 사진에 CU 대치메트로칸점 간판이 보였는데, 가게 안에 있는지는 확인이 안 됐어요."
- 역질의: "잠깐만요, 본인한테 확인해 볼게요." → (서버 speak) "방금 찍은 사진에 건물번호 10이 보였어요."

## 테스트 순서 (`scripts/smoke_call.py`)
1. `--mode say`: 발신·서명·고지 (✅ 12/5)
2. `--mode echo`: Stream 양방향 (✅ 12/5)
3. `--mode bridge`: 실제 서버로 B 질의응답 (✅ 12/5 테스트 서버로, 오늘은 실제 서버로 다시)
4. G4: A와 동시에 + 역질의 1회

## 예비안
`PHONE_MODE=browser`: 발신 없이 B를 띄우고 브라우저 클라이언트(`/static/rtc_client.html`, role=b)가 uid 9001로 대화. 발표에서 "PSTN 발신 미완성" 명시. (12/5 검증 덕분에 쓸 가능성은 낮다.)
