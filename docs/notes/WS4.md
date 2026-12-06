# WS4 · 사진 판독과 상황 카드

- D1–D6 완료. `/api/photo`는 토큰·JPEG·촬영 메타데이터를 확인하고 `runtime/photos/`에 원본을 저장한 뒤 `flow.on_photo`를 호출한다. 안경 클라이언트와 같은 8 MiB 제한을 적용한다. 같은 인시던트와 촬영 요청의 재전송은 최초 파일을 유지한다.
- 카드 대조에는 high/medium OCR의 브랜드와 지점명이 모두 필요하다. 위치 추정은 공식 일치 시설 주소 또는 GPS 100m 이내 시설 주소를 쓴다. 최신 사진은 기기의 `captured_at`으로 결정한다. 버전과 상태 미러링은 `core.flow`가 처리한다.
- WS7 점검의 세 이미지 판독 불가를 재현했다. 수신한 구조화 응답에 세 컷 모두 `texts=[]`였다. `prep/vlm_compare.py`에서 검증한 판독 문구를 사용하고, 훈련용 안내 문구 제외와 브랜드만 남은 가림 판정은 서버에서 적용했다. 후속 통합 점검에서 한 차례 `메트로큰점` 오독이 나와 이미지 `detail=high`와 한글 음절별 획 확인 지시를 적용했다. Luna로 같은 세븐일레븐 시안을 8회 다시 판독해 8회 모두 `메트로칸점`을 읽었다.

## D7–D9 확인

| 모델 | CU | 세븐일레븐 | 가림 | 주소판 `10` |
|---|---:|---:|---:|---:|
| `gpt-6-luna` (`none`) | 1927 ms | 2014 ms | 1918 ms | 1994 ms |
| `gpt-6.2-sol` (`low`) | 2622 ms | 2456 ms | 2837 ms | 2958 ms |

- `uv run --no-sync python scripts/smoke_vlm.py --evidence` 및 `--model gpt-6.2-sol --evidence` 실호출. 두 모델 모두 CU·세븐일레븐을 읽고 가림은 `판독 불가`로 처리했다. `$VLM_MODEL` 기본 `gpt-6-luna` 유지. 위 표는 PNG 훈련용 시안을 JPEG로 전처리한 1회 지연이며 실기기 체감에는 촬영·업로드 시간이 더해진다.
- D8. 기존 `sign_addr.png`와 두 모델의 `vlm_*_addr.json`을 역질의 스모크·테스트에 연결했다. 두 모델 모두 `purpose=evidence` 요청에서 `10`을 독립 OCR 항목으로 반환했다. 카드의 `purpose`, 촬영 시각과 입력 소스도 검증했다.
- D9. 줄바꿈, 역할·구획 이름 위조, 방향 제어 문자, 템플릿·태그 입력을 추가했다. 정제 후 OCR과 사용자 진술이 한 줄씩 데이터 구획에 남는지와 최대 길이·OCR 항목 수를 확인했다.
- 로컬 FastAPI ASGI에 `phone_camera` JPEG 4장을 업로드하고 실제 VLM과 WS5 시설 목록으로 대조했다. `flow.on_photo`만 계약과 동일한 인자의 시험 함수로 교체했다. 같은 모의 GPS에서 CU와 세븐일레븐은 각각 다른 시설에 일치, 가림은 판독 불가 및 일치 없음, 주소판은 `10` 판독 및 일치 없음. 촬영 시각과 출처 유지, 관측 이력 4건 확인.
- 수정 후 `bash scripts/check_all.sh` 결과 pytest 70개, VLM, TMAP 통과. `PASS 3 / FAIL 0 / SKIP 3`.

## `10_DEVICE_TEST.md` §4 뒤에 넣을 G2·G4 확인 순서

1. lead가 완성된 `flow.on_photo`가 포함된 서버를 올리고 `GPS_MODE=mock`으로 테헤란로88길 10을 고정한다. 앱에서 초기 촬영 요청마다 CU → 세븐일레븐 → 가림을 놓고, 새 `request_id`로 한 장씩 **실기기**로 촬영한다. 각 컷에 SOS를 새로 시작할 수 있도록 인시던트 리셋을 준비한다.
2. `/api/state` 또는 `/demo`에서 세 번 모두 `visual.source=rokid_camera`, 전 컷과 다른 `request_id`와 `captured_at`을 확인한다. 공식 일치 결과는 `CU 대치메트로칸점` → `세븐일레븐 메트로칸점` → 없음. 가림은 `readable=false`, 관측에 지점명이 없고 주소가 남으면 GPS 추정으로 표시한다. `inside_store=미확인` 유지.
3. 동의된 G4 시험 통화에서 숫자를 묻고, 착용자가 동의한 뒤 주소판을 새로 촬영한다. 최신 카드 `visual.purpose=evidence`, 해당 촬영 요청 ID와 시각, 독립 OCR `10`, B의 새 관측 답변을 확인한다. 동의 거절·판독 불가 시 확인되지 않았다는 답을 확인한다.
4. 기기에서 실패하면 컷별 촬영 시각, 업로드 HTTP 상태, 카드의 `model/latency_ms`를 기록한다. 폰 사진 경로로 대체할 때는 `phone_camera` 출처를 확인하고 발표에서 실기기 카메라 미연동을 표시한다.

통합 의존성은 lead 소유 `core.flow`의 L4/L5다. `on_photo`에서 캡처 요청/인시던트 유효성 확인, `purpose` 전달, 최신 GPS로 `apply_observation`, 버전 갱신을 연결한다. 사용자 진술 저장 시 `sanitize`를 적용하고 도구 응답·프롬프트에는 관측/진술 데이터 구획으로 제공한다. 현재 WS4 장치 없는 시험에서 이 의존성은 시험 함수로 대체했다.
