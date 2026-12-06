# SIGHT SOS HUD 시안 (Rokid Monochrome-Green)

`pages/sos/index.ink` 한 장에 안경 화면 7개 상태를 넣은 **실제 AIUI 페이지**다. 위아래 스와이프(또는 탭)로 넘긴다.
캡처: `prep/hud_shots/sheet.png` (공식 미리보기 Ink 런타임 0.21.1에서 렌더링한 원본 960×704).

| # | 상태 | 서버 이벤트 |
|---|---|---|
| 1 | 대기 | `hello_ack` |
| 2 | SOS 시작 — "같이 있을게요 / 사진·위치 확인 중" | `start_sos` → `capture` |
| 3 | 사진 판독 + 전화 제안 | `on_photo` → 카드 → "전화 걸까요?" |
| 4 | 통화 중 + 길안내 (다음 안내 / 목적지 / 남은 거리 + 진행 막대) | `on_call_status(in-progress)`, `nav.progress` |
| 5 | 전화 상대의 사진 요청 (강조 패널, 찍기 / 지금은 안 돼, 60초) | `request_evidence` |
| 6 | 도착 — "도착은 구조 완료가 아니에요" | `confirm_arrival` |
| 7 | GPS 약함 예비 (점선 경고 패널) | 정확도 50m 초과 |

## 규칙 (공식 가이드 `glasses/.agents/skills/aiui-dev/references/design/monochrome-green.md`)
- 480×352, 여백 좌우 16 / 위아래 12, 검정 = 투명, 녹색 한 색.
- 밝기: 가장 중요한 값 100% (`#40ff5e`) / 본문 72% / 보조 48% / 선 24%. 넓은 면적 채움은 12% 이하.
- 본문 3줄 = 계약 `hud.lines` (3줄 × 16자): 1줄 22px 100%, 2줄 16px 72%, 3줄 14px 48%.
- 위 칩: 상태는 글자 + 모양(● 진행, ○ 대기, ✓ 완료, △ 주의) 두 가지로 — 색으로만 구분하지 않는다.
- 버튼: 1px 테두리, 4px 모서리, 포커스는 `>` + 12% 채움 + 72% 테두리.

## 실행
```bash
aix check prep/hud_mock
aix preview prep/hud_mock --dev
```
안경 연결 후 (개발 모드 필요하면 `aix device set-dev`):
```bash
aix launch-page prep/hud_mock pages/sos/index.ink
```
**실기기에서 먼저 볼 것:** 한글, `→ ✓ △ ● ·` 기호가 나오는지 (미리보기는 브라우저 글꼴이라 기기와 다를 수 있다). 안 나오면 기호는 `view` 도형으로, 한글은 `app.json` `fonts`에 글꼴을 넣는다 (`wxss.md` Bundled Fonts).
