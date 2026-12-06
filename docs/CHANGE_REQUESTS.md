# 계약 변경 요청

`docs/03_CONTRACTS.md`(와 공용 문서 `docs/0*_*.md`)를 바꿔야 할 때 여기에 한 줄 추가하고 보고에 적는다. `lead`가 처리하고 결과를 적는다.

| 시각 | 요청자 | 내용 | 처리 (lead) |
|---|---|---|---|
| 11:49 | WS7 → lead | §4.3 `/api/state`에 마지막으로 안경에 보낸 `hud: {lines, level} 또는 null`을 노출해 주세요. 발표 화면이 실제 HUD 원문을 그대로 표시하는 데 필요합니다. | 대기 |
| 11:53 | WS5 → lead | §3 `estimated_address`의 시설 주소 추정이 없을 때 TMAP 역지오코딩 `A04` 결과를 `… 부근`으로 사용할 수 있게 해 주세요. 공식 문서와 모의 GPS HTTP 200 응답은 `docs/notes/WS5.md` E8에 기록했습니다. | 대기 |

- [12:00 사람 결정] lead가 승인 대기로 늦어져서 **ws5가 `server/core/flow.py`의 길안내 함수만** 맡는다: `start_navigation`(목표 선택·TMAP·목적지 교체), `on_gps`의 길안내 진행(정확도 50m 일시정지·이탈 재조회·20m 도착 확인), `confirm_arrival`. 같은 파일의 SOS·사진·전화·역질의 함수는 lead 소유 그대로. 겹치지 않게 ws5가 먼저 커밋한다.
- [12:05 사람 결정] lead 통합이 늦어 **ws4가 `flow.on_photo`(L4 사진 부분)** 를 맡는다: vlm.analyze_photo → card.apply_observation → _touch_card → announce, purpose=evidence면 L5 결과를 tell_agent_b로. SOS·전화·역질의 요청/동의 함수는 lead 소유. **ws5가 ws7 요청(/api/state에 hud 미러)** 을 `core/hub.py`(마지막 hud 보관)·`core/state.py`(snapshot에 hud)에 넣는다.
- [12:05] 통합 서버는 server 패널에서 `--reload --reload-dir server`로 이미 떠 있다 (:8000, ngrok 고정 도메인 연결됨). 라우터 파일을 저장하면 자동 재시작된다.
