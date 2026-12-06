# 04 · VERIFIED FACTS — 실측·공식 문서로 확인된 것만

> 여기에 없는 API 동작은 추측하지 말고 작은 실험으로 확인한 뒤 `docs/notes/<레인>.md`에 적는다.
> 표시: ✅ 12/5 밤 우리가 직접 실행해 확인 · 📄 공식 문서 · 🧩 주최 레시피 코드에서 확인 · ❓ 미확인

## A. 12/5 밤 전화 실측 요약 (기준 구현 `prep/phone_test.py`, 기록 `prep/phone_test_log.jsonl`)

| # | 테스트 | 결과 |
|---|---|---|
| 1 | 한국AI통신 발신 `createCall(Url)` → `<Say>` 고지 | ✅ 벨 → 응답 → 고지 → 정상 종료 |
| 2 | 발신 + `<Connect><Stream>` 양방향 에코 | ✅ 1,427 수신 / 1,426 송신, 사람 귀로 확인 |
| 3 | Agora 에이전트 B join → Python 브리지 → `speak` 수신 | ✅ Mac에서 동작 |
| 4 | 전화 ⇄ 브리지 ⇄ Agora B (localhost.run 터널) | ⚠️ 대화는 됐지만 끊김 (무료 터널 대역폭 제한) |
| 5 | 같은 구성 + Cloudflare 터널 + 160바이트 프레임 + 지터 버퍼 | ✅ **82초 안정**, 에이전트 프레임 최대 간격 287ms, 전화 수신 최대 간격 83ms |
| 6 | 같은 구성 + **ngrok 고정 도메인** + 자연스러운 말투 프롬프트 + 단어 목록 ASR 프롬프트 (12/6 00:41) | ✅ **54초 안정**, 전화 수신 최대 간격 46ms. 라벨 없이 자연스럽게 답함, ASR 섞임 없음 |

6번 통화 답: "어디에요?" → "현재 위치는 테헤란로 88길 10 근처로 보여요. 1분쯤 전 기준이에요." / "다친 사람은 있어요?" → "다쳤는지는 아직 모르겠어요." / "편의점 아니에요?" → "안경 사진에서 CU 대치메트로칸점 간판이 보였어요. 가게 안에 있는지는 확인이 안 됐어요." — **이 말투가 기준이다.**

5번 통화에서 B는 "다친 사람 있어?" → "부상 여부는 미확인", "위치는?" → "테헤란로88길 10 부근", "편의점 안이야?" → "CU 대치메트로칸점 표지… 내부 여부는 미확인"으로 답했다. 다만 "(출처: …)"를 소리 내어 읽었고(→ 말투 규칙으로 수정), ASR 지시문이 사용자 발화에 섞였다(→ 단어 목록 프롬프트로 수정).

## B. 한국AI통신 (ClawOps) — 전화망
- ✅ 발신 `POST https://api.koreaaitel.com/v1/accounts/{accountId}/calls`, `Content-Type: application/json`, `Authorization: Bearer <키>`, 선택 `Idempotency-Key`.
- ✅ 본문: `To`(`"010xxxxxxxx"` 그대로), `From`(계정의 070), `Url`, `Method:"POST"`, `StatusCallback`, `StatusCallbackEvent:"initiated ringing answered completed"`, `Timeout:30`. 응답 201 `{callId, status:"queued", recording:true …}`.
- ✅ **키 권한**: 문자 전용 키는 `403 api_key_scope_denied`. 발신 권한 키 필요.
- ✅ **이 계정은 통화가 기본 녹음**(`recording: true`). 수신자에게 고지하거나 녹음 끄는 옵션 확인(❓ 파라미터 미확인).
- ✅ 상태 `queued → ringing → in-progress → completed(normal_clearing)`. VoiceML 서버가 오류를 내면 `app_error`로 즉시 끊김.
- ✅ `Url` 요청(발신): 상대가 받은 뒤 form POST, 키 `AccountId, CallId, CallStatus(in-progress), Direction(outbound), From, To`.
- ✅ **서명** `X-Signature = base64(HMAC-SHA256(Webhook Signing Secret, 요청URL(쿼리 포함) + 정렬된 키마다 키+값))` 통과.
- ✅ StatusCallback: form + 서명, 키 `AccountId, CallId, CallStatus, Direction, From, Timestamp, To` (+completed: `Duration, HangupCause, HangupCauseQ850, HangupSource`).
- ✅ VoiceML 응답: `application/xml`, `<Response><Connect><Stream url="wss://…"><Parameter name="token" value="…"/></Stream></Connect><Hangup/></Response>`, 10초 안에.
- ✅ Stream `start` 키: `accountId, callId, customParameters, mediaFormat{encoding:"audio/x-mulaw", sampleRate:8000, channels:1}, streamId, tracks`. `media` 키: `chunk, payload, timestamp, track(inbound)`, payload base64 216자(160바이트, 20ms).
- ✅ 송신 `{"event":"media","media":{"payload":"<base64 μ-law>"}}` (streamSid 없음). **정확히 160바이트(20ms)씩** 보내야 정상 속도.
- ✅ (낮 Node 데모) 말 끊기 `{"event":"clear"}`, 재생 완료 확인 `mark`. 유성 판정: μ-law 바이트 `(b & 0x7f) < 91` 비율 ≥ 16%가 12프레임 연속 + 최근 450ms 안에 송신.
- 📄 동시 통화: 체험 2 / 개인 5. 📄 SIP(PBX→`<accountId>.sip.claw-ops.com` TLS 5061 Digest)는 Agora 트렁크(IP ACL)와 호환 미확인 → **사용 안 함**.

## C. Agora Conversational AI
- ✅ CLI: `agora login`(크롬 세션) → `agora project use YdBfXR7gD`("Default Project") → `agora project doctor`(rtc·rtm·convoai OK) → `agora project env write prep/agora.env` (`AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`).
- ✅ **duplex WHIP 켜져 있음 (12/6 새벽, `prep/whip_test.py`)** — CLI 기능 목록엔 안 나오지만 실제로 동작한다. Mac의 aiortc가 안경 역할:
  - `POST https://ap-webrtc-whip.ap.sd-rtn.com/pub/{channel}?stringuid={uid}&duplex=true`, `Authorization: Bearer <레시피 createWhipToken JWT>`(claims `appID, streamID=channel, exp, action:"pub", enableSubAuth:true`), `Content-Type: application/sdp` → **201 + SDP answer**, `Location` 헤더 있음, 종료 `DELETE` 200.
  - WebRTC `connected`까지 0.2–0.4초. 받는 오디오 트랙 생성.
  - 같은 채널의 에이전트(`enable_string_uid:true`, `agent_rtc_uid:"agent-whip"`, `remote_rtc_uids:["aiui-whiptest"]`, 한국어 BYOK OpenAI)와 **양방향 확인**: 송신 109KB·수신 77KB, 에이전트가 한국어 질문 2번을 정확히 인식("지금 들리세요? 제 위치가 어디인지 알려주세요.")하고 2번 답함, 인사·답 음성 수신.
  - 주의: macOS `say`의 한국어 음성은 설치돼 있지 않으면 빈 파일을 만든다 → 테스트 음성은 OpenAI TTS로.
- ✅ REST 베이스 `https://api.agora.io/api/conversational-ai-agent/v2/projects/{APP_ID}`. **인증 `Authorization: agora token=<토큰>`** — 토큰은 npm `agora-token`의 `ConvoAITokenBuilder.buildToken(appId, cert, channel, agentUid, ttl, ttl)`, 같은 토큰을 `properties.token`에도. Customer Secret 불필요.
- ✅ `/join` → 1–2초 만에 `RUNNING`, 응답 `agent_id`. `/agents/{id}/speak` 200. `GET /agents/{id}/history` → `contents[{role, content}]`. `/agents/{id}/leave` 200.
- ✅ 동작한 B 설정: `agent_rtc_uid:"2000"`, `remote_rtc_uids:["9001"]`, `idle_timeout:120`, ASR `{vendor:"openai", language:"ko-KR", params:{api_key, input_audio_transcription:{model:"gpt-4o-mini-transcribe", language:"ko", prompt}}}`, LLM `{url:"https://api.openai.com/v1/chat/completions", api_key, system_messages, max_history:20, params:{model:"gpt-4o-mini"}}`, TTS `{vendor:"openai", params:{url:"https://api.openai.com/v1/audio/speech", api_key, model:"gpt-4o-mini-tts", voice:"coral", instructions}}`.
- ✅ **ASR `prompt`는 단어 목록으로** (지시문을 넣으면 인식 결과에 섞임).
- 📄 `speak`: `text` ≤ 512바이트(한글 약 170자), `priority` INTERRUPT|APPEND|IGNORE. 📄 `remote_rtc_uids`는 1명. 📄 도구 최대 32, sync, GET/POST, `timeout_ms` 1000–100000, 이름 `^[a-zA-Z][a-zA-Z0-9]{0,63}$`, Custom LLM·Dify에선 도구 불가. 📄 요금 분당 $0.10, 처음 300분 무료.
- 🧩 도구 정의 형식(레시피 `examples/server/tools.js`): `{type:"function", function:{name, description, parameters}, execution:{mode:"sync"}, server:{method:"POST", url, headers, body:{id:"{{tool_call_id}}", name, arguments:{키:"{{args.키}}"}}}}`.
- 📄 SIP 발신은 콘솔 Campaign(CSV)만, 단건 발신 REST 없음 → **사용 안 함**.
- ❓ `speak` 문장이 대화 이력에 남는지, `think` 동작.

## D. Agora Python 서버 SDK (브리지)
- ✅ `agora_python_server_sdk` 2.4.11, Python 3.12, **macOS 동작**. 첫 import 때 네이티브 SDK를 download.agora.io에서 받음 → 서버 시작 시 미리 초기화.
- ✅ 순서: `AgoraServiceConfig(appid, log_path, data_dir…)` → `AgoraService().initialize(cfg)` → `create_rtc_connection(RTCConnConfig(auto_subscribe_audio=1, client_role_type=BROADCASTER, channel_profile=LIVE_BROADCASTING, audio_subs_options=AudioSubscriptionOptions(pcm_data_only=1, bytes_per_sample=2, number_of_channels=1, sample_rate_hz=16000)), RtcConnectionPublishConfig(audio_scenario=AI_SERVER, audio_publish_type=PCM))` → `connect(token, channel, "9001")` → `get_local_user().set_playback_audio_frame_before_mixing_parameters(1, 16000)` → `register_audio_frame_observer(obs, 0, None)` → `publish_audio()`.
- ✅ 브리지 토큰: `RtcTokenBuilder.buildTokenWithUid(appId, cert, channel, 9001, PUBLISHER, ttl, ttl)`.
- ✅ **`push_audio_pcm_data(bytearray, 16000, 1)`** — bytes면 TypeError, 길이가 1ms(32바이트) 배수가 아니면 `-1002` → **640바이트(20ms)씩 모아서**.
- ✅ 수신 `IAudioFrameObserver.on_playback_audio_frame_before_mixing(self, agora_local_user, channelId, uid, frame, vad_result_state, vad_result_bytearray)` — `str(uid)=="2000"`만 골라 `bytes(frame.buffer)`를 `loop.call_soon_threadsafe(queue.put_nowait, …)`. 콜백 안에서는 복사만.
- ✅ 프로세스당 서비스 1개, 연결 여러 개 → uvicorn 워커 1개.
- ✅ 지터 버퍼: 에이전트 발화 시작(직전 프레임과 300ms+ 간격) 때 160ms 모았다가 보내고 이후 20ms씩.

## E. 터널
- ✅ localhost.run 무료: "1분에 60초 지연"까지 대역폭 제한 → 통화 끊김. **사용 금지.**
- ✅ Cloudflare 임시 터널: 밤 11시대 `429`, 자정쯤 풀려 5번 통화를 깨끗하게 처리 → 언제든 다시 막힐 수 있음.
- ✅ **ngrok 고정 도메인 `https://laptop-struggle-crafter.ngrok-free.dev`** (12/6 00:40, `scripts/tunnel_up.sh`): healthz OK, 웹훅형 form POST 200, WebSocket 왕복 OK, **실통화 6번 성공**. 무료 계정은 터널(에이전트 세션) 1개만 — 한 곳에서만 띄운다.
- ✅ ngrok 무료는 **브라우저 User-Agent 요청에 경고 HTML**을 돌려준다 (확인함). 안경 앱·브라우저 클라이언트 요청에는 헤더 `ngrok-skip-browser-warning: 1`. 서버 간 웹훅·WebSocket·Agora 도구 호출은 영향 없음.
- 토큰 오류 `ERR_NGROK_107`(형식은 맞지만 무효)은 대시보드 Your Authtoken 페이지의 Copy 버튼으로 다시 등록해서 해결.

## F. 주최 레시피 `rokid-agora-seoul-guide` 🧩
- 위치 `/Users/gwk/Documents/Codex/2026-12-05/new-chat-4/outputs/rokid-agora-seoul-guide` (원격 `github.com/shczhen/rokid-agora-seoul-guide`). `docs/init-prompt.md`: "Start from the Seoul Guide recipe supplied by the organizers".
- 안경 음성 = **Rokid 내장 WHIP 세션** → Agora. 사진 = 레시피 Node 서버 → Agora Signaling(RTM)으로 에이전트에 전달. 라이브 캡션.
- Node 22+, `npm ci`, `examples/server/.env`(`AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `AGORA_AREA=AP`, `AGORA_WHIP_BASE_URL`, `BACKEND_API_TOKEN`, `VOICE_TOOLS_PUBLIC_URL`, `PORT=8787`), `npm run example:server`, `npm run example:pack` → `seoul-guide.aix` → Rokid AIUI Studio Global 업로드 → Hi Rokid 앱 동기화.
- 에이전트 시작: `examples/server/sessions.js`(`createAgent({... tools})` → `record.agent.start()`), `examples/server/agora.js`(`client.agents.start({appid, name, preset|properties})`, 인증 `agora token=`, `enable_string_uid:true`, 영어 preset: deepgram nova3 / gpt-4o-mini / minimax).
- 레시피의 도구는 안경 앱에서 실행되는 로컬 도구 중계 방식(`tools.js`의 `createToolRelay`). 우리 도구는 FastAPI 서버 도구라 **정의를 따로 합쳐서** 넘긴다.

- ✅ **레시피 전체 흐름을 안경 없이 끝까지 실행 (12/6 아침, `prep/recipe_sim.py`)** — `glasses/`의 레시피 서버(:8787) + Mac aiortc가 안경 역할: `POST /voice/sessions` 201(본문 없이 보내야 함, `{}`는 400 `INVALID_SESSION_OPTIONS`) → WHIP 201·connected → `POST /voice/sessions/:id/start` 200 `{"agent":"running"}` → Seoul Guide 인사 + 우리 질문 인식 + 답 → `/transcripts` 200 → `/stop` 200. **남은 건 실제 안경 동기화뿐.**
- ✅ **FastAPI `/voice/*` 프록시 경유로도 레시피 세션 전체 흐름 통과 (12/6 아침)** — 예약 201 → WHIP 201·connected → start 200 → 대화 → stop 200. ngrok 도메인 하나에 FastAPI(:8000)와 레시피(:8787)를 같이 둘 수 있다.
- ✅ 레시피 `npm test` 138개 통과, `npm run example:pack` → `glasses/seoul-guide.aix`(456KB) 빌드됨 (데모 토큰이 들어 있으니 비공개로).

## G. Rokid AIUI (공식 문서) 📄
- `npm create @yodaos-pkg/aiui-agent@latest`, `aix preview .`, 실기기 `adb devices` → `aix device set-dev` → `aix install` → `aix launch-page`.
- 권한 `CAMERA`, `GEOLOCATION`, `RECORD_AUDIO`, `INTERNET`. 운영 요청 HTTPS. Wi-Fi가 꺼지면 폰 블루투스 중계.
- `fetch`(Blob/FormData), `WebSocket`(`arraybuffer`), `navigator.geolocation.watchPosition`.
- 촬영 `ImageCapture.takePhoto({quality, mode})` → Blob (레시피는 Rokid 네이티브 카메라 컨텍스트를 씀).
- HUD: WXML `<text>`, 녹색 단색 480px, 본문 15px. 입력 `onKeyDown`, `onVoiceWakeup`. 안경 자체 WebRTC 없음.
- 📄 **Rokid 시스템 내비** (`.agents/skills/aiui-dev/references/apis/geo/maps.md`, open.rokid.com/aiui/api/geo-data/maps): `await navigator.maps.getCapabilities()` → `supported`, `travelModes`(walking·cycling·driving, 환경마다 다름). `await navigator.maps.navigate({destination, travelMode})`, destination은 `{type:'address', address}` 또는 `{type:'poi', provider:'amap', id}`. 세션: `reroute()`, `end()`, `finished` → `{reason: requested|user|arrived|interrupted|error}`, 이벤트 `statechange/error/end`, 한 번에 1개, 페이지를 바꿔도 안 끝남. 거절 사유 `destination-not-found`, `unsupported`, `busy`.
  - ✅ **한국에서는 쓸 수 없다 (Rokid 공식, 12/6 새벽 확인).** 글로벌판 내비는 Google 지도 기반(중국판은 가오더). Rokid 한국 제품 페이지(kr.rokid.com/rokid-ai-glasses): "구글 지도가 한국에서는 제한적으로 서비스되어, 국내에서는 내비게이션 기능이 작동하지 않습니다." 글로벌 FAQ(global.rokid.com/pages/faq): 한국에서는 하이로키드 앱 내비가 "원활하게 작동하지 않거나 오작동할 수 있습니다… 해결책을 모색하고 있습니다." → **우리 TMAP + 공공데이터 안내가 유일한 길.**
- ✅ **Rokid 공식 AIUI 개발 skill이 레시피에 이미 있다** — `glasses/.agents/skills/aiui-dev/` (yodaos-project/AIUI, `skills-lock.json`): 37개 기본 컴포넌트, 지원 WXSS 목록(제한적: flex/grid, 색·테두리·글자·transform·animation, `calc()`는 두 항만), 키 이벤트(`ArrowUp/Down`=스와이프, `Enter`, `Backspace`, `GlobalHook`=템플 버튼), 디자인 가이드 `monochrome-green.md`(480×352, 녹색 밝기 100/72/48/24/12%)·`full-color.md`. **`aiui-debug`(실기기 오류·로그 진단)는 12/6 오전 저장소 루트에 설치** — `.agents/skills/aiui-debug/`(Codex) + `.claude/skills/aiui-debug` 심볼릭 링크(Claude Code), `skills-lock.json` (commit 819342a). 내용은 markdown 3개(실행 코드 없음): 증상 → 가장 이른 실패 지점 추적, `adb logcat -b all -v threadtime '*:V' > aiui-repro.log`(전체) / `adb logcat -b main -v threadtime 'Ink:V' '*:S'`(Ink만), 로그 버퍼를 지우지 말 것, 시뮬레이터 성공 ≠ 실기기 성공. Snyk 감사 MEDIUM 1건 = W011(해결책을 찾느라 외부 웹 글을 읽을 때의 간접 프롬프트 주입 위험, 점수 0.10). `aiui-cloud-integration`은 쓰지 않는다(서버→안경은 우리 `/ws/glasses`).
- ✅ **HUD 시안 `prep/hud_mock/`** (12/6 오전): `aix check` 진단 0건, `aix preview` (Ink 런타임 0.21.1)에서 한글 포함 7개 화면 정상 렌더링. 미리보기는 브라우저 글꼴이라 **실기기 한글·기호는 미확인**. 로컬 `.ink`는 `aix launch-page <dir> <path>`로 기기에서 바로 띄울 수 있다.
- 📄 `<map>` 컴포넌트: MVT 벡터 타일 지도 + `<map-gpx>`로 GPX 경로 겹치기, `GPXDocument`로 좌표 → GPX 생성. **기본 타일 없음** — `tile-url`을 개발자가 직접 넣어야 한다. `AbsoluteOrientationSensor`(방향) 있음.

## H. TMAP · 공공데이터 · VLM
- ✅ **TMAP 보행자 경로 실호출 성공 (12/6 00:49)** — `POST https://apis.openapi.sk.com/tmap/routes/pedestrian?version=1`, 헤더 `appKey`, JSON 본문 `startX/startY/endX/endY`(X=경도) + `startName/endName`(UTF-8 URL 인코딩) + `reqCoordType/resCoordType:"WGS84GEO"` + `searchOption`.
  - 응답 = **GeoJSON FeatureCollection**. 테헤란로88길 10 → 삼성역: 14개 피처(Point 7 / LineString 7), 첫 피처 `totalDistance: 511`(m), `totalTime: 451`(초).
  - Point 속성: `description, direction, facilityName, facilityType, index, intersectionName, name, nearPoiName, nearPoiX, nearPoiY, pointIndex, pointType(SP 출발/GP 안내/EP 도착), turnType`. LineString 속성: `categoryRoadType, description, distance, facilityName, facilityType, index, lineIndex, name, roadType, time`.
  - 실제 안내 예: `turnType 200` "보행자도로를 따라 74m 이동" / `213` "삼흥제2빌딩에서 우측 횡단보도 후 …" / `11` "직진 후 테헤란로를 따라 232m 이동" / `211` "횡단보도 후 …". → **HUD·음성 안내는 `description`을 그대로 쓰면 된다.**
  - `searchOption=4`(추천+대로우선) 200 확인 (이 구간은 0과 같은 경로).
  - 샘플: `data/fixtures/tmap_sample.json`(옵션 0), `tmap_sample_opt4.json`(옵션 4).
- ✅ **앱키만으로는 403 `INVALID_API_KEY`** — SK open API(openapi.sk.com) → PRODUCTS → TMAP → **API 사용 요금 → Free "사용하기"** → 앱 선택·약관 동의 → 사용 신청. 신청 후 약 10초 뒤부터 통과.
- ✅ TMAP 장소 검색 `GET /tmap/pois?version=1&searchKeyword=…`: "세븐일레븐 메트로칸점" → `37.50685148, 127.05979309`(서울 강남구 테헤란로88길 10), "삼성역" → `37.50824028, 127.06379268`. → `.env`의 `MOCK_LAT/LNG`에 반영.
- 📄 전국안심지킴이집표준데이터(2026-07-03): `점포명, 시도명, 시군구명, 소재지도로명주소, 위도, 경도, 여성안심지킴이집전화번호, 관할경찰서명, 지정연도, 운영여부`. 📄 강남구 목록에 CU 대치메트로칸점(테헤란로88길 10, 110호)·세븐일레븐 메트로칸점(테헤란로88길 10).
- ✅ **강남구 안심지킴이집 116곳 + 좌표 (12/6 오전, `prep/build_safehouse_seed.py`)** — 출처 강남구청 여성안전 페이지(`gangnam.go.kr/contents/womansafe/2/view.do?mid=ID06_04162204`, 담당 가족정책과). 열: 브랜드·점포명·행정동·주소 → TMAP `GET /tmap/geo/fullAddrGeo?version=1&coordType=WGS84GEO&fullAddr=…`로 좌표(입구 좌표 `newLatEntr/newLonEntr` 우선). 116곳 모두 좌표 매칭(`N51`). 저장 `data/raw/safety_houses_gangnam.csv` — **열 이름을 표준데이터와 같게**(`점포명, 시도명, 시군구명, 소재지도로명주소, 위도, 경도, …`) 해서 같은 코드로 읽힌다. 운영여부·전화·관할서는 이 목록에 없어 빈 칸.
  - TMAP 무료는 **초당 요청 수 제한(429)**이 있다 → 하나씩 + 0.35초 간격 + 429면 물러났다 재시도. 일일 한도와는 별개(직후 보행자 경로 200).
  - 모의 위치(테헤란로88길 10)에서 가까운 순: CU 대치메트로칸점·세븐일레븐 메트로칸점 **12m(같은 건물)** → 세븐일레븐 대치으뜸점 311m(보행 408m·약 5분) → CU 대치동부점 426m → 세븐일레븐 대치6호점 430m → GS25 강남동원점 470m. → "다른 데 알려줘"는 같은 건물을 빼야 의미가 있다 (`03_CONTRACTS.md` `findHelpPlace`).
- ✅ **VLM 비교 (12/6 아침, `prep/vlm_compare.py`, 훈련용 표지 이미지 4장 — CU / 세븐일레븐 / 주소판 / 가림)**:
  - `gpt-6-luna` + `reasoning.effort:"none"`: **4/4 통과, 장당 1.7–2.0초.** 가린 표지에서 "CU"만 읽고 지점명을 지어내지 않음, 주소판에서 `building_number:"10"`.
  - `gpt-6.2-sol`: `effort:"none"`은 **400 미지원** → `"low"`로 4/4 통과, 장당 2.7–3.2초.
  - → **기본 `VLM_MODEL=gpt-6-luna`(effort none), 예비 `gpt-6.2-sol`(effort low).** Responses API + `text.format` json_schema(strict) 구조화 출력이 두 모델 모두 동작. 결과 fixture `data/fixtures/vlm_*.json`. 실제 사진은 렌더링 이미지보다 어려우니 오늘 실기기 사진으로 한 번 더 확인.

## J. 에이전트 목소리 (12/6 오전 실측)
- ✅ OpenAI `gpt-4o-mini-tts` 목소리 10개(marin, cedar, coral, sage, nova, shimmer, alloy, ash, ballad, verse) 모두 한국어 동작. 같은 문장으로 비교 (`prep/voice_samples.py` → `prep/voices/`).
  - B(전화)는 8kHz μ-law 왕복으로 전화 음질을 만든 뒤 받아쓰기 일치율: ash·ballad·verse 100%, cedar·sage 98.3%, marin·coral·alloy 96.6%, shimmer 94.8%, **nova 86.5%(마지막 문장 누락 → 제외)**.
  - 오디오 모델(`gpt-audio`) 청취 평가(`prep/voice_judge.py`, 2회 평균): **marin** 원어민스러움 9 / 따뜻함 8 / 전화 음질 원어민스러움 9 — 1위. ash 9/8, shimmer 8.5/7.5, cedar 8/7, 나머지 7–8.
- ✅ **Agora 실경유 확인** (`prep/voice_agora_check.py`, 에이전트 `greeting_message`로 말하게 해 채널에서 받아 녹음): `voice:"marin"`·`"cedar"`·`"ash"` 모두 join 200 + 음성 수신. 받아쓰기 일치 marin(A 문장) 98.2%, cedar(B) 96.6%, ash(B) 93.1%. → Agora는 OpenAI 목소리 이름을 그대로 넘긴다.
- → **A = `marin`(곁에서 안심시키는 친구), B = `cedar`(전화로 차분히 전하는 사람, A와 귀로 구분됨), 예비 B = `ash`.** `instructions`는 `server/config.py`의 `TTS_INSTRUCTIONS`(실측에 쓴 문장 그대로). 바꾸려면 `.env`의 `AGENT_A_TTS_VOICE`·`AGENT_B_TTS_VOICE`만.
- 주의: 주최 레시피의 영어 preset은 MiniMax `English_captivating_female1` + Deepgram en-US다 → 한국어로 쓰려면 반드시 `/api/agent-a-config`의 OpenAI TTS/ASR로 덮어써야 한다 (`05_AGENT_A_RECIPE.md`).

## K. 에이전트 프롬프트·대화 모델 (12/6 오전 실측)
- 초안 `prep/prompts/agent_a.ko.md`, `agent_b.ko.md` (§9 규칙 + 좋은 답의 결). 시험 `prep/prompt_eval.py` — 시나리오 20개(위험 진술, 전화 동의, 숨을 곳, 목적지 변경, 역질의 동의/거절, 도착, 무슨 일·위치·부상·가게 안·건물번호·인상착의·출동 언급·결과 재질문·진짜냐, 다른 장소·다른 카드로 예시 베끼기 확인)을 계약 모양의 가짜 도구 결과로 돌리고 라벨 읽기·긴급번호·숨으라는 말·안전 단정·상담원 맺음말·3문장 초과·도구 누락을 자동 검사.
- 결과: **`gpt-4.1` 80/80 통과, 첫 응답 p50 약 0.9–1.1초** → `AGENT_LLM_MODEL=gpt-4.1`. `gpt-4.1-mini`는 B가 "다른 궁금한 점 있으세요?"를 약 5% 붙임, `gpt-4o-mini`는 예시 문장을 베끼고(B10) 도구를 빠뜨림(A7).
- 시험으로 고친 점: ① 예시에 실제 가게 이름을 넣으면 A가 **도구 없이 예시 장소를 말함** → A 예시는 `<이름>`, `<거리>` 자리표시 ② "전화 걸어줘"는 그 자체가 동의 ③ 역질의 답에 길안내를 덧붙임 → "getStatus는 pending 확인용" ④ "무슨 일이세요?"에 4문장 → 두 문장 ⑤ 결과 재질문에 `requestEvidence` 반복 → `getLatestSituation` ⑥ 역질의 질문은 `speak`라 A의 대화 기록에 없을 수 있음 → 짧은 "응/싫어"는 `getStatus`로 `pending_question` 확인 후 `answerEvidenceRequest` (맥락 없이도 통과).
- 프롬프트를 고치면 `uv run python prep/prompt_eval.py --model gpt-4.1 --rounds 2`로 다시 돌린다.

## I. 아직 모르는 것 (확인하면 `docs/notes/`에 기록)
| 항목 | 누가 |
|---|---|
| 실제 Rokid 안경의 `WHIPSession`이 레시피대로 붙는지 (서버·Agora 쪽은 12/6 새벽 Mac 시험으로 확인됨) | ws1 (가장 먼저) |
| 실기기에서 한국어 BYOK 구성의 음성 품질 (Mac 시험에선 인식 정확) | ws1·ws3 |
| 녹음 끄는 파라미터 | ws6 |
| `speak` 문장이 대화 이력에 남는지 / `think` | ws3 |
| VLM 두 모델 정확도·지연 | ws4 |
| AIUI 한글 폰트, 개발 모드 도메인 등록 | ws1 |
