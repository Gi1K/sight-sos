# lead 노트 — 체크포인트 판정·사람 메모

## 사람 메모 (아침·워크숍에서 확인한 것)
- [x] ngrok 토큰 등록 → 고정 도메인 `https://laptop-struggle-crafter.ngrok-free.dev` (12/6 00:41 실통화 성공)
- [x] `.env` 채움 — 빈 칸 없음 (TMAP Free 상품 신청 후 보행자 경로 실호출 성공, 모의 GPS = 테헤란로88길 10 `37.50685148, 127.05979309`)
- [x] duplex WHIP 활성화 — 12/6 새벽 Mac 시험(`prep/whip_test.py`)으로 확인, 한국어 양방향 OK
- [x] 레시피 AIX 빌드 `glasses/seoul-guide.aix`, Mac 시뮬레이션 통과 → AIUI Studio 업로드·Hi Rokid 동기화만 남음
- [x] VLM 기본 `gpt-6-luna`(effort none) — 훈련용 표지 4/4, 장당 약 2초
- [x] lead 골격 L1–L3 준비 (`server/`, 테스트 8개, `/voice` 프록시 실검증) — **사전 코드 허용 여부 확인 후 사용**
- [x] 목소리 A `marin` / B `cedar` (예비 `ash`) — Agora 경유 녹음·받아쓰기 확인 (`prep/voices/pick.html`)
- [x] 대화 모델 `gpt-4.1` + A·B 프롬프트 초안 시험 80/80 (`prep/prompts/`, `prep/prompt_eval.py`)
- [x] 강남구 안심지킴이집 116곳 + TMAP 입구 좌표 (`data/raw/safety_houses_gangnam.csv`)
- [x] 행사장 네트워크: ngrok 고정 도메인 외부 `/healthz` 200, Agora 에이전트 음성 수신 OK
- [x] `.env` `KAT_API_KEY=` 뒤 공백 제거 (셸에서 source 가능)
- [x] HUD 시안 `prep/hud_mock/` — `aix check` 통과, 미리보기 렌더링 확인 (실기기 한글·기호는 안경 연결 후)
- [ ] 훈련용 표지 출력 `data/print/training_signs.pdf`
- [ ] 사전 코드 허용 범위 (Discord):
- [ ] 경찰 역할 수신자 동의 + 녹음 고지:

## 체크포인트
| 체크포인트 | 시각 | 결과 | 메모 |
|---|---|---|---|
| G1 착용자 음성 | 13:30– | 🔄 진행 중 (실기기) | 13:30 실안경 /ws/glasses 연결(AIUI Studio 새 SIGHT SOS 동기화). 서버 SOS 시험 DEMO-001: 촬영 실패 'InkView is non-interactive'(앱이 앞에 없음) → ws1 대응 중. GPS (0,0) 수신 → 무효 처리 커밋(서버 재시작 전까지는 (0,0)이 last_gps에 들어감 — 길안내·카드 위치 쓰지 말 것). 한국어 대화 시험 진행 중 |
| G2 관측 → 카드 | 12:2x 벤치 → 12:4x | ✅ 기기 없이 PASS (지점명 회귀 수정 68bc790, 주소판 두 모델 9/9, 6컷 스모크) · 실안경 촬영은 대본 | 이전: ⚠️ 부분 | 기기 없이 flow.on_photo+실 VLM: 3장 모두 2초 안팎·카드 v2·call_consent 정상. **지점명 누락 회귀**(CU·세븐 브랜드만, 공식 대조 None) → ws4 수정 중. ws1이 실 업로드 JPEG 4/4 확인 |
| G3 전화 대화 | 12:54–12:57 | ✅ 실통화 PASS (고지 청취는 수신자 확인 대기) | say 1통 + bridge 1통, recording=False, 아래 기록 |
| G4 동시 실행 + 역질의 | 12:56 | ✅ 실통화 중 역질의 PASS (A 동의는 가짜 안경·도구 호출로 대신) | 요청→B 송신 3.8초, 아래 기록 |
| 길안내 | 12:2x | ✅ 가짜 GPS PASS | 목적지 교체·도착 확인 실서버(ws7), 실 TMAP(ws5). 실외 보행은 대본 |
| 동결 | | | |

## 진행 기록 (lead)
- [완료] L4 SOS(15초 사진 타임아웃·위치로 계속)·발신(place_call 백그라운드, 모듈 없으면 사실대로 실패)·통화 상태 알림·길안내 제안, L5 역질의(동의 질문·중복 방지·60초 만료·거절·촬영 실패·판독 결과 tell_agent_b) — ff6a140, tests/test_flow.py 6개
- [완료] CR: hud 미러(ws5)·역지오코딩(ws5+flow) 승인, 경로 좌표 노출 보류 — 6dc03f9
- [분담] on_photo=ws4, 길안내 함수=ws5 (CHANGE_REQUESTS 12:00·12:05 결정)
- [대기] /ws/glasses(ws2), /tools(ws3), phone(ws6) 라우터 → 커밋되면 G1·G3·G4
- 현재 스위치: GPS_MODE=live, NAV_MODE=tmap, PHONE_MODE=agora_bridge, GLASSES_AUDIO=whip, EVIDENCE_ENABLED=1, VLM gpt-6-luna
- [완료] POST /api/reset(리허설 초기화, seq 유지), 종료 시 Agora release_service — 1c8e150. 서버는 127.0.0.1·재시작 없음(사람 결정, Agora abort 방지)
- [게이트 진행] ws7 무발신 키 SOS 실서버 PASS(hello/GPS→capture→JPEG→카드 v2→call_consent, HUD 미러 일치). ws1 실제 안경 제어 모듈 실서버 PASS(hello_ack→key SOS→capture→capture_done 실패→'사진 못 받음/위치로 계속' HUD). G1(음성)·G3·G4는 ws3 /tools·agora_agents, ws6 phone 대기
- [게이트 진행] ws1 DEMO-002 실안경 제어 모듈 스모크 재통과(hello_ack→key SOS→capture 97ffa0dd→SOS HUD·카메라 없음 경고, 연결 종료). ws7 차례
- [게이트] 12:2x 전체 라우터 무발신 E2E 3/3 PASS (ws7, DEMO-003 4.93초): SOS→CU 카드 v2→B 건물번호 역질의→주소판 v3→B 재조회→목적지 교체(대치으뜸점→CU 대치메트로칸점, 카드·HUD)→arrived_pending_confirm→confirmed, 발신 없음. 로그 runtime/ws7-no-call-1217/. → **G4 역질의 경로 무발신 PASS**, 길안내 E2E(가짜 GPS) PASS. 남은 것: G1 실음성, G3 실통화(사람이 테스트폰 받을 때), G4 실통화 동시
- [완료] 키 SOS 뒤 음성 startSOS 진술을 카드에 반영(같은 진술은 버전 유지) — 서버 재시작 반영
- [배정 12:2x] 실통화 보류(사람 신호 대기). ws3 브라우저 role=b G3 예비·C8·C9 / ws6 가짜 전화 스트림 왕복·F6·F8 / ws2 브리지 지표·B6·A7 형식 / ws1 A6·A7 / ws4 D8·D9 / ws5 길안내 패널·리플레이 시나리오 / ws7 G5 상황판·G7 대본·G6
- [게이트] B6 실서버 브리지 selftest PASS(ws2): 전화 왕복 158ms·수신 최대 간격 91ms, 안경 왕복 128ms, 브리지 대기 ≤1ms, 루프 지연 3ms, 버림 0 — ws6 가짜 통화(DEMO-004)와 10초 겹침
- [게이트] G2 지점명 회귀 수정(ws4 68bc790), D8 주소판 9/9(두 모델)·D9 완료(3d76d4d). 서비스 변경은 ws3 차례 끝난 뒤 재시작 1회에 ws6·ws2·ws4·lead F8 함께 반영
- [게이트] G3 예비(무발신) PASS: ws3 browser/B smoke — 고지 인사 1.1초, 위치·부상·가게 안 답, B requestEvidence→동의→주소판→'방금 찍은 사진에 10, 테헤란로 88길 글자가 보여요'. ws6 /ws/phone↔실제 B: 고지 첫 음성 2.7초, 답 1.5–2.9초, clear 0.35초
- [게이트] ws6 실서버 재실행(06cdf76): 고지 첫 음성 2.9초, 답 2.0–2.6초, clear 0.35초, 유실 0, 종료 F8 안내 확인. GPS·사진 없는 인시던트에서 B가 '위치 아직 확인 안 됨'(지어내지 않음). 남은 것: 실통화(사람 신호), G1 실안경
- [게이트] ws7 최신 코드 무발신 전체 E2E + 1920×1080 상황판 PASS(DEMO-001, 10.15초): 카드 v2→v3, B 문구 미전송 표시, 목적지 교체, 도착 HUD 일치. G6 check_all 5 PASS/0 FAIL/1 SKIP. 캡처 runtime/ws7-projector/. 공유 서버 비어 있음 — 실안경 G1·실통화 대기
- [완료] ws1 A6·A7(341a515) — 통화 4상태·역질의·한국어 자막 HUD, bridge 예비 48k→16k·440Hz 출력. 10_DEVICE_TEST §4에 링크

### 12:54–12:57 실통화 G3·G4 (사람 직접 승인, 수신자 본인·허용 목록 첫 번호)
- 1통째 say (ws6): 12:54:41 발신, createCall 201 **recording=False**, initiated→ringing +2.7s→in-progress +9.1s→completed +19.3s normal_clearing, 10초. StatusCallback·voiceml 서명 통과
- 2통째 bridge, DEMO-002 (ws7 가짜 안경: SOS→CU 사진→카드 v2 "CU 대치메트로칸점", 공식 목록 일치):
  - SOS→카드 v2 3.5초 / 발신 queued→ringing 2.1초→in-progress 8.1초 / B 고지 첫 음성: 받은 지 약 4.4초(스트림 시작 +3.64초, ws6 측정 — 서버 로그 opening_spoken +2.0초는 speak 요청 시점)
  - 역질의: B `requestEvidence(building_number)` → A 동의(ws7이 `/tools/a/answerEvidenceRequest` 대신 호출 — 실안경·A 음성 아님) → 증거 촬영·업로드 → 카드 v7 "10 테헤란로88길" (판독 2.8초) → B에게 "방금 찍은 사진에 건물번호 10이라고 적혀 있어요." **speak 성공(reply_sent_at)**. 요청→B 송신 3.8초
  - completed normal_clearing, 약 90초. A에게 "모의 신고 전화가 끝났어요. 90초쯤 통화했어요." (F8), B history 저장
- 수신자 확인 필요: 1통째 고지문 청취, 2통째 B 말투·역질의 답이 통화에서 들렸는지
- 발견·조치: 스모크 bridge는 request_call을 거치지 않아 통화 중에도 pending_question=call_consent가 남음 → in-progress 때 비우도록 수정(다음 재시작 반영)
- 리스크: 서버 재시작마다 seq가 1부터라 `runtime/logs/DEMO-00n.jsonl`에 여러 회차가 이어 붙음 → 발표 지표는 `metrics.py --last`, 녹화 회차 전 로그 폴더 비우기(사람)
  - 증거 보관(ws7): runtime/ws7-call-20261206-125522/{state-final.json,incident.jsonl}, 요청 id 700f7250, reply_sent_at=1796529416010
  - ws6 추가: 질문 4개에 카드 사실·'아직 모르겠어요'로 답, 역질의 '잠깐만요, 본인한테 확인해 볼게요.' → 2.8초 뒤 답, 브리지 유실 0·160바이트·clear 0회. 상세 docs/notes/WS6.md '실통화 결과'
  - B 다듬을 것(ws3에 전달): ASR 단어 목록이 상대 발화에 섞임, '더 궁금한 게 있으면 말씀해 주세요' 맺음말, 'CU, 대치메트로칸점' 쉼표 끊김
- [완료] ws3 63fab85(ASR 힌트 제거·맺음말 금지·say 조각 정리) + lead 21c43e4(연결 시 call_consent 정리) 서버 반영 재시작
- [완료] ws6 고지문 speak 전 대기 1.5→0.5초(가짜 전화 첫 음성 3.0→2.2초, 잘림 0/3) 반영 재시작
- [완료] ws3 bb39635 B ASR 힌트 '편의점, 경찰'만(8k 오인식 6/6 해결), A 힌트 없음 — 반영 재시작
- [G1 진행] ws1 실기기 피드백 수정: (0,0) GPS 안경 쪽 전송 차단(a623fb9), 숨은 상태 capture는 같은 ID 보류+'화면을 열어 주세요' 안내 후 onShow 때 1회 재시도(55f30b8). 업로드 파일 glasses/sight-sos-55f30b8.aix. 서버는 15초 지나도 늦게 온 사진을 카드에 반영(요약만 말함)

## 14:05 출발 전 점검표 (서버 13:52 최종 재시작 6d9be29, 127.0.0.1·재시작 없음, pytest 218)

최종 코드 무발신 전체 E2E **PASS 5.34초** (ws7, DEMO-001, AUTO_CALL=0): 카드→B 역질의·주소판 재조회→다른 건물 목적지/HUD→도착 confirmed, 종료 call=none. 증거 `runtime/ws7-outdoor-check/final-{e2e.txt,state.json,reset.json}`

| 기능 | 상태 | 근거 / 스위치 |
|---|---|---|
| SOS (키·음성 startSOS, 진술 반영) | ✅ 켜짐 | 실서버 무발신 E2E(ws7 13:51 5.09초), 실안경 제어 모듈 SOS |
| 사진 → 카드 (CU·세븐·주소판) | ✅ 켜짐 | VLM gpt-6-luna 1280px 14/14, 중앙값 1.64초. 앱이 화면 뒤면 보류 후 재시도(ws1 55f30b8) |
| 안심지킴이집 후보 | ✅ 켜짐 | 행사장 입구 기준 대치으뜸점 414m(직선) |
| TMAP 도보 길안내 + HUD | ✅ 켜짐 (`NAV_MODE=tmap`) | 실 TMAP 대치으뜸점 454m·CU 640m, 가짜 GPS로 진행·이탈·도착. 실외 보행은 오늘 처음 |
| 목적지 변경(말로) | ✅ 켜짐 | E2E 다른 건물 목적지·HUD 교체 PASS |
| 상황판 지도 | ✅ 켜짐 | `/api/nav/route` 200, 상황판 지도(ws5 e2d949c) |
| 자동 신고 카운트다운 | ⏸ 꺼 둠 (`AUTO_CALL=0`) | 코드·테스트·A 프롬프트(취소 10/10) 완료, 실음성 '취소' 미확인. 켜려면 `.env AUTO_CALL=1` + 재시작 → SOS마다 10초 뒤 허용 번호로 실발신 |
| 실통화 B (PSTN) | ✅ 켜짐, 사람 신호 때만 | 13:54 재시작(af62688)에 ws6 벨 울리는 동안 브리지·고지문 미리 준비 반영(가짜 전화 첫 음성 0.0–1.8초, 실PSTN 미확인 — 이상하면 `PHONE_PREPARE=0` + 재시작).  12:55 실통화 PASS, recording=False, 고지 첫 음성 ≈2.2–4.4초 |
| 역질의 (B 질문→A 동의→촬영→B 답) | ✅ 켜짐 (`EVIDENCE_ENABLED=1`) | 실통화 중 PASS(요청→B 송신 3.8초). 실안경 음성 동의는 오늘 처음 |
| 도착 확인 | ✅ 켜짐 | E2E arrived_pending_confirm→confirmed |
| GPS | `GPS_MODE=live` | (0,0)·범위 밖은 무시(서버·안경 둘 다). 밖에서 좌표가 안 오면 예비: `GPS_MODE=mock MOCK_LAT=37.505071 MOCK_LNG=127.064157` + 재시작 |
| 안경 연결 자리 규칙 | ✅ | 실기기(device=rokid) 우선, 시뮬레이터 켜지 말 것(ws2 ef953d3) |
| 안경 빌드 (13:53 동결) | ✅ | `glasses/sight-sos-17ceaa9.aix` — 촬영 복귀 재시도, GPS (0,0) 제외, 서버 원문 카운트다운·취소, 통화·역질의 HUD, 길안내 미니맵(경로·타일 실패 시 텍스트). 테스트 171개. 현장 확인: 실안경 재촬영·야외 가독성 |
- [G2 실기기] 13:54:47 실안경 첫 사진 도착(71f2c46a, rokid_camera JPEG 1080×1440) → 카드 v3, OCR 1.88초·촬영→카드 2.70초. **경로 PASS**. 판독 불가·미일치는 정상(간판 없는 실내 전경, ws4 4245bee). 촬영 요청→업로드 6.32초, OCR 1.88초. 표지 일치는 야외에서 확인
- [14:00 출발 직전] 서버 재시작(12b1cc3, `.env AUTO_CALL=1 AUTO_CALL_DELAY_S=5`, GPS live). 무발신 확인 PASS: 행사장 입구 GPS → `/tools/a/startSOS` 0.26초 → say "같이 있을게요. 가장 가까운 안심지킴이집은 세븐일레븐 대치으뜸점, 414미터예요. 역삼로를 따라 399m 이동 신고 전화는 제가 따로 걸게요. 원치 않으면 취소라고 하세요." → 길안내 active, HUD ['→ 세븐일레븐 대치으뜸점','역삼로를 따라 399m 이동','신고 전화 4초 · 취소'] → cancelAutoCall → 5초 뒤 call=none, HUD 3번째 줄 '자동 신고 취소됨'. 5초 뒤 자동 발신 경로는 단위 테스트(가짜 전화)로 확인. 서버 reset 완료
- [관찰] 13:55 실안경 음성 SOS(DEMO-001)에서 착용자 동의로 실발신 1건(CA9bf…, allowlist) → 상태가 queued에서 멈춤(StatusCallback 미수신 추정) → ws6 확인 요청
- [VLM] 13:57 ws7 스모크 '세븐일레븐 메트로칸점→메트로큰점'(high) 간헐 오독 FAIL, ws4 독립 재검 PASS(1.75초, 공식 일치). 오독이면 브랜드만·공식 일치 없음 — 제품 코드 변경 없음(77143be)
- [14:01 출발 전 필수 재시작] ws6 4182b6c(발신 Idempotency-Key에 인시던트 시작 시각 — 재시작 뒤 같은 DEMO 번호가 예전 통화로 되돌아와 **실제로 안 걸리던** 버그. 13:55 '실발신'은 실제로는 13:45 통화가 반환된 것) + ws3 bfb6a01(마침표) 반영. AUTO_CALL=1 유지
- [14:1x 재시작] cab1f18까지(ws5 08c1d5a 화살표·근거리 음성·GPS 80/150, lead 4addc5b 통화 요약·출동, DISPATCH_RELAY=1·AUTO_CALL=1·NAV_VOICE=1), pytest 242. ws6 미커밋 phone.py 페이싱 포함(미검증)
- [정리] ws6 페이싱 커밋(운용 코드와 동일): 가짜 전화+실제 B로 통신사 대기열 최대 9.1→1.02초, 고지문 6/6, 말 끊기 0.45초 clear·꼬리 0ms. 실통화 미검증 — 이상하면 phone.py를 eb83a8d 이전으로
- [통화 음질] ws6 정리(WS6.md '통화 음질 디벨롭'): 페이싱 운용 반영, 말 끊기 ~450ms·꼬리 0ms(조정 없음), '모의 신고'→'신보' 받아쓰기 오인식은 16k 원본에서도 1–2/6 → 코덱 아님(TTS 발음). ws2 코덱·ws3 지시문 해 없음(글자 일치 0.975→0.986). 귀로 또렷한지는 다음 실통화
- [결정] '모의 신고' 받아쓰기 오인식: ws3 TTS 지시문 시험 개선 없음(35/48 동일, ballad 더 나쁨) → 지시문·고지문 문장 그대로 유지. 판정은 사람 귀 기준(다음 실통화). 사람이 실제로 잘못 들으면 그때 고지문 변경(계약) 검토
- [14:2x] DEMO-001(실내 14:21:30) 자동 발신 성공: SOS→5초→발신→ringing→in-progress 14:21:54→completed 14:21:55(1초, normal_clearing) — 통화가 1초라 요약 빈 게 정상. /api/reset(재시작 없음, 안경 연결 유지)
- [14:26] 실발신 차단: .env PHONE_MODE=browser(PSTN 없음, B만 뜸)로 재시작. AUTO_CALL=1 유지(발신 대신 B만). ws6 PHONE_MODE=sim 커밋 대기 → sim으로 재시작·E2E 예정. 실제 전화 시연 때 PHONE_MODE=agora_bridge로 복귀
- [역질의 보강] ws3 3c7a689: B는 건물번호·간판·주소판·주변이 정보에 없으면(판독 불가·사진 없음 포함) 먼저 requestEvidence, '확인이 안 됐어요'는 ok=false일 때만. prompt_eval 구판 6/15 실패 재현 → 신판 15/15, 전체 46/46. 프롬프트는 B 생성 때 읽어 재시작 없이 다음 통화부터
- [야외 1회차 DEMO-003 대응] 역질의 '찍어도 될까요?' 뒤 A 도구 0건→60초 만료. 수정(커밋, 운용 미반영 — 재시작은 사람 허락 때): ① evidence_consent·call_consent 대기 중 일상 길안내 음성 보류(목적지 변경 안내는 유지, HUD 유지) ② 10초 무응답이면 '찍어도 되면 응이라고 말해 주세요' 1회 ③ 동의 전(asked_wearer) 다른 ID로 들어온 사진을 역질의 답으로 채택(이미 특정 촬영 요청 중이면 그 사진만). pytest 248
- [안경 빌드] glasses/sight-sos-4df69a4.aix (Studio 전체 업로드용, 4df69a4): 미니맵이 유효 GPS를 따라 이동, 지난 경로·현재 위치 표시. 서버 재시작 불필요
- [14:55:56 재시작] b331134(ws5 반대 방향·복귀) + a6cc62e(역질의 대기 중 길안내 음성 보류·10초 재질문·동의 전 사진 채택), PHONE_MODE=sim·AUTO_CALL=1·DISPATCH_RELAY=1, pytest 250. 재시작 전부터 안경 끊김(14:53 키 SOS 직후) → 재연결 대기. DEMO-004(키, 실수)는 sim 통화·역질의·출동 알림·요약까지 정상 완료 후 재시작. 키 SOS 대피 길안내 동등화는 커밋(다음 재시작)
- [15:2x 실내 발표 자동 시연] ws7 `uv run python scripts/auto_demo.py` 공유 서버 1회 PASS(DEMO-001, 134.5초): 454m/120초 GPS 재생·CU→주소판 역질의 answered('건물번호 10')·모의 통화 SIM completed·출동 알림·통화 요약 3줄·도착 confirmed, 네 역할 음성 26개 순차 재생, 실발신 0. 증거 runtime/auto_demo/shared-*. 요약 1줄째에 같은 문장이 2·3줄째와 겹침(ws4 요약 다듬기 여지)
- [15:4x] 실전화 시연 모드 재시작(15:43:46, PHONE_MODE=agora_bridge·AUTO_CALL=1 5초·DISPATCH=1). ws7 안경 자동 시연 `uv run python scripts/auto_demo.py --glasses` 커밋 e12ce13(격리 19/19, 공유 서버 0건) — 실안경 회차는 실전화 시연 끝·PHONE_MODE=sim 복구·사람 신호 뒤
- [15:57:42 재시작] ws6 494c053 통화 wav 녹음(PHONE_RECORD_WAV=1, runtime/calls/<call_id>.wav, 왼쪽 수신자·오른쪽 B, 통신사 Record=false 그대로) + ws3 8892108(B ASR 힌트 제거). PHONE_MODE=agora_bridge. 직전 DEMO-003 실통화(역질의 '건물번호 10' 전달)는 completed 확인 후 재시작
