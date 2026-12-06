# 계약 변경 요청

`docs/03_CONTRACTS.md`(와 공용 문서 `docs/0*_*.md`)를 바꿔야 할 때 여기에 한 줄 추가하고 보고에 적는다. `lead`가 처리하고 결과를 적는다.

| 시각 | 요청자 | 내용 | 처리 (lead) |
|---|---|---|---|
| 11:49 | WS7 → lead | §4.3 `/api/state`에 마지막으로 안경에 보낸 `hud: {lines, level} 또는 null`을 노출해 주세요. 발표 화면이 실제 HUD 원문을 그대로 표시하는 데 필요합니다. | **승인** — ws5 구현(a3a7380), 계약 §4.3 반영 |
| 11:53 | WS5 → lead | §3 `estimated_address`의 시설 주소 추정이 없을 때 TMAP 역지오코딩 `A04` 결과를 `… 부근`으로 사용할 수 있게 해 주세요. 공식 문서와 모의 GPS HTTP 200 응답은 `docs/notes/WS5.md` E8에 기록했습니다. | **승인** — ws5 `tmap.reverse_geocode`(511924b), flow가 빈 주소에만 `… 부근`으로 보강(ff6a140), 계약 §3 반영 |

- [12:00 사람 결정] lead가 승인 대기로 늦어져서 **ws5가 `server/core/flow.py`의 길안내 함수만** 맡는다: `start_navigation`(목표 선택·TMAP·목적지 교체), `on_gps`의 길안내 진행(정확도 50m 일시정지·이탈 재조회·20m 도착 확인), `confirm_arrival`. 같은 파일의 SOS·사진·전화·역질의 함수는 lead 소유 그대로. 겹치지 않게 ws5가 먼저 커밋한다.
- [12:05 사람 결정] lead 통합이 늦어 **ws4가 `flow.on_photo`(L4 사진 부분)** 를 맡는다: vlm.analyze_photo → card.apply_observation → _touch_card → announce, purpose=evidence면 L5 결과를 tell_agent_b로. SOS·전화·역질의 요청/동의 함수는 lead 소유. **ws5가 ws7 요청(/api/state에 hud 미러)** 을 `core/hub.py`(마지막 hud 보관)·`core/state.py`(snapshot에 hud)에 넣는다.
- [12:05] ~~--reload~~ **정정(12:10): `--reload` 금지** — 재시작마다 Agora SDK가 abort로 죽어 "Python 예기치 않게 종료" 창이 뜬다. 서버는 `uv run uvicorn server.app:app --host 127.0.0.1 --port 8000`, 라우터가 바뀌면 lead가 server 패널에서 수동 재시작.
| 12:05 | WS1 → lead | A9에서 OpenFreeMap 공식 TileJSON의 MVT 주소를 확인했습니다. 라이브 오버레이용으로 현재 TMAP 경로 좌표열 `[lng, lat]`과 해당 목적지 ID를 `/api/state`에 선택적으로 노출할 수 있을까요? 목적지 전환·일시정지·종료 때 오래된 경로를 지우도록, 승인 전에는 저장된 408m TMAP 경로로만 그림을 확인합니다. | **해소** — 13:45 WS5 `GET /api/nav/route`로 제공 |
| 13:25 | WS6 → lead | §4.4에 스모크용 `POST /phone/smoke?mode=say\|echo\|bridge`(헤더 `X-Tool-Secret`, 수신은 allowlist 첫 번호 고정)를 추가했습니다 — 통화 기록·1회용 토큰이 서버 안에 있어야 해서. 문서 반영 요청. 그리고 createCall `Record:false`로 통화 녹음을 끌 수 있습니다(공식 문서, `docs/notes/WS6.md` F7) — 끌지 결정 부탁. | **승인** — `/phone/smoke` 계약 §4.4 반영. **녹음은 끈다(`Record:false` 기본)** — 증거는 인시던트 로그·B history로 충분, 수신자 개인정보 최소화 |
| 13:50 | WS6 → lead | §4.4 `/phone/smoke`에 `mode=fake` 추가 요청(lead 지시로 진행): **발신 없이** 에이전트 B만 띄우고 가짜 통화 기록(`FAKE-…` callId + 1회용 토큰)을 서버에 심어 `{call_id, token, incident_id}`를 돌려준다. 로컬 가짜 전화(`scripts/stream_echo.py --fake-phone`)가 `/ws/phone`에 붙어 왕복·지연·clear를 잰다. 한국AI통신 API는 부르지 않는다. | **승인** — 발신 없는 점검용. 실발신은 여전히 사람 신호 뒤만 |
| 12:3x | WS7 → lead | `EvidenceRequest`에 `card_version`·`reply_text`·`reply_sent_at`(선택) — 상황판이 B 질문→촬영→카드 버전→B 답을 정직하게 표시 | **승인·구현** — models·flow(`_reply_evidence`, `tell_agent_b`는 송신 성공 bool 반환), 계약 §3 |
| 13:45 | WS5 → lead | 사람 요청으로 상황판·WS1 지도용 읽기 전용 `GET /api/nav/route` 추가. `/api/state`와 같은 인증 방식, `Cache-Control: no-store`, `{incident_id, place_id, route_id, coordinates:[[lng,lat], ...]}`. 활성 경로 이외에는 `route_id=null`, `coordinates=[]`. 새 경로 채택 때마다 `route_id` 교체. `server/app.py`의 `ROUTERS`에 `nav` 등록과 계약 §4.3 반영 요청. | **승인** — app.py ROUTERS에 `nav` 추가(lead). 12:05 WS1 경로 좌표 요청(보류)도 이 경로로 해소. 모듈이 없으면 'router not yet'으로 건너뜀. 재시작은 lead 차례에 |
| 13:5x | WS3 → lead | 자동 신고 카운트다운 계약 제안: flow `async def cancel_auto_call() -> dict` (`{"ok","say"}`, 카운트다운 중이면 취소·없으면 ok=false), `status_summary()`에 `auto_call: {"state":"counting"|"canceled"|"placed"|None, "seconds_left"}`, `pending_question`에 `"auto_call_countdown"` 추가, 스위치 `AUTO_CALL=0|1`. A 도구 `cancelAutoCall`(인자 없음) → `/tools/a/cancelAutoCall`. "지금 걸어"는 기존 `requestTestCall(consent=true)`로 즉시 발신. WS3는 flow에 `cancel_auto_call`이 있을 때만 도구를 노출한다(없으면 지금 동작 그대로). | 대기 |
