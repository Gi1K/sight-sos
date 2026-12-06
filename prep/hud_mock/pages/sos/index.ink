<script def>
{
  "navigationBarTitleText": "SIGHT SOS"
}
</script>

<script setup>
// SIGHT SOS HUD 시안 — Rokid Monochrome-Green 규칙 (480x352, 녹색 단색, 검정=투명).
// 본문 3줄은 계약 hud.lines(3줄 x 16자)와 같은 자리다: main(22px) / l2(16px) / l3(14px).
// 위아래 스와이프(ArrowUp/ArrowDown) 또는 탭으로 상태를 넘긴다.
const SCREENS = [
  {
    key: 'idle', chips: [{ t: '대기', dot: 'hollow' }], tag: '',
    eyebrow: '', main: '도움이 필요하면', l2: '"도와줘"라고 말하세요', l3: '템플 버튼을 눌러도 돼요',
    progress: -1, panel: '', actions: [{ t: 'SOS 시작', focus: true }], hint: '',
  },
  {
    key: 'sos', chips: [{ t: 'SOS', dot: 'solid', on: true }], tag: 'DEMO-001',
    eyebrow: 'SOS 시작', main: '같이 있을게요', l2: '사진·위치 확인 중', l3: '말로 상황을 알려 주세요',
    progress: 35, panel: '', actions: [], hint: '',
  },
  {
    key: 'observe', chips: [{ t: 'SOS', dot: 'solid', on: true }], tag: 'DEMO-001',
    eyebrow: '사진 판독', main: 'CU 대치메트로칸점', l2: '안심지킴이집 목록과 일치', l3: '테헤란로 88길 10 근처',
    progress: -1, panel: '', actions: [{ t: '전화 걸기', focus: true }, { t: '나중에' }], hint: '"응"이라고 말해도 돼요',
  },
  {
    key: 'nav', chips: [{ t: 'SOS', dot: 'solid', on: true }, { t: '통화 중 01:23', dot: 'solid' }], tag: '',
    eyebrow: '세븐일레븐 대치으뜸점', main: '→ 50m 후 우회전', l2: '삼성로76길 방향', l3: '남은 408m · 약 5분',
    progress: 22, panel: '', actions: [], hint: '"다른 데"라고 말하면 목적지를 바꿔요',
  },
  {
    key: 'evidence', chips: [{ t: 'SOS', dot: 'solid', on: true }, { t: '통화 중 02:05', dot: 'solid' }], tag: '',
    eyebrow: '전화 상대가 물어요', main: '건물 번호 보여요?', l2: '안전할 때만 앞쪽을 한 번', l3: '뒤돌아 찍지 마세요',
    progress: -1, panel: 'focus', actions: [{ t: '찍기', focus: true }, { t: '지금은 안 돼' }], hint: '60초 뒤 자동 취소',
  },
  {
    key: 'arrived', chips: [{ t: '도착', dot: 'check', on: true }, { t: '통화 중 06:40', dot: 'solid' }], tag: '',
    eyebrow: '세븐일레븐 대치으뜸점', main: '도착했어요', l2: '안에 계신 분께 도움 요청', l3: '도착은 구조 완료가 아니에요',
    progress: 100, panel: '', actions: [{ t: '도움 받았어요', focus: true }, { t: '아직이요' }], hint: '',
  },
  {
    key: 'gps-weak', chips: [{ t: 'SOS', dot: 'solid', on: true }, { t: '통화 중 03:12', dot: 'solid' }], tag: '',
    eyebrow: '', main: '안내를 잠시 멈출게요', l2: '넓은 길로 나가면 다시 안내', l3: '위치 정확도 80m',
    progress: -1, panel: 'error', warn: '주의 · GPS 약함', actions: [], hint: '"어디로 가?"라고 물어보세요',
  },
];

export default {
  data: { i: 0, total: SCREENS.length, s: SCREENS[0] },
  show(i) {
    const n = (i + SCREENS.length) % SCREENS.length;
    this.setData({ i: n, s: SCREENS[n] });
  },
  next() { this.show(this.data.i + 1); },
  onKeyUp(event) {
    if (event.code === 'ArrowDown' || event.code === 'Enter') {
      event.preventDefault();
      this.show(this.data.i + 1);
    } else if (event.code === 'ArrowUp') {
      event.preventDefault();
      this.show(this.data.i - 1);
    }
  },
};
</script>

<page>
  <view class="screen" bindtap="next">
    <view class="header">
      <view class="chips">
        <view ink:for="{{s.chips}}" class="chip {{item.on ? 'chip-on' : ''}}">
          <view ink:if="{{item.dot === 'solid'}}" class="dot dot-solid"></view>
          <view ink:elif="{{item.dot === 'hollow'}}" class="dot dot-hollow"></view>
          <text ink:elif="{{item.dot === 'check'}}" class="chip-glyph">✓</text>
          <text class="chip-text">{{item.t}}</text>
        </view>
      </view>
      <text ink:if="{{s.tag}}" class="tag">{{s.tag}}</text>
      <text ink:else class="brand">SIGHT SOS</text>
    </view>
    <view class="divider"></view>

    <view class="body">
      <view ink:if="{{s.panel === 'error'}}" class="warn-row">
        <text class="warn-glyph">△</text>
        <text class="warn-text">{{s.warn}}</text>
      </view>
      <view class="block {{s.panel === 'focus' ? 'block-focus' : ''}} {{s.panel === 'error' ? 'block-error' : ''}}">
        <text ink:if="{{s.eyebrow}}" class="eyebrow">{{s.eyebrow}}</text>
        <text class="main">{{s.main}}</text>
        <text class="l2">{{s.l2}}</text>
        <text class="l3">{{s.l3}}</text>
      </view>
      <view ink:if="{{s.progress >= 0}}" class="track">
        <view class="fill" style="width: {{s.progress}}%"></view>
        <view class="marker" style="left: {{s.progress}}%"></view>
      </view>
    </view>

    <view class="footer">
      <view class="actions">
        <view ink:for="{{s.actions}}" class="btn {{item.focus ? 'btn-focus' : ''}}">
          <text class="cursor">{{item.focus ? '>' : ''}}</text>
          <text class="btn-text">{{item.t}}</text>
        </view>
        <text ink:if="{{s.hint}}" class="hint">{{s.hint}}</text>
      </view>
      <text class="page">{{i + 1}}/{{total}}</text>
    </view>
  </view>
</page>

<style>
.screen {
  --g100: #40ff5e;
  --g72: rgba(64, 255, 94, 0.72);
  --g48: rgba(64, 255, 94, 0.48);
  --g24: rgba(64, 255, 94, 0.24);
  --g12: rgba(64, 255, 94, 0.12);
  --g06: rgba(64, 255, 94, 0.06);
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 12px 16px;
  box-sizing: border-box;
  background-color: #000000;
  color: var(--g72);
  font-family: sans-serif;
}
.header { display: flex; flex-direction: row; justify-content: space-between; align-items: center; height: 24px; flex-shrink: 0; }
.chips { display: flex; flex-direction: row; gap: 6px; align-items: center; }
.chip {
  display: flex; flex-direction: row; align-items: center; gap: 5px;
  height: 22px; padding: 0 8px; border: 1px solid var(--g24); border-radius: 4px;
}
.chip-on { border-color: var(--g72); }
.chip-text { font-size: 11px; line-height: 14px; color: var(--g48); }
.chip-on .chip-text { color: var(--g100); }
.chip-glyph { font-size: 11px; line-height: 14px; color: var(--g100); }
.dot { width: 6px; height: 6px; border-radius: 9999px; }
.dot-solid { background-color: var(--g100); }
.dot-hollow { border: 1px solid var(--g48); width: 5px; height: 5px; }
.tag { font-family: monospace; font-size: 11px; color: var(--g48); }
.brand { font-size: 11px; color: var(--g48); }
.divider { height: 1px; background-color: var(--g24); margin-top: 8px; flex-shrink: 0; }

.body { flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 10px; }
.block { display: flex; flex-direction: column; gap: 6px; }
.block-focus { padding: 12px; border: 1px solid var(--g72); border-radius: 6px; background-color: var(--g12); }
.block-error { padding: 12px; border: 1px dashed var(--g72); border-radius: 4px; background-color: var(--g06); }
.eyebrow { font-size: 12px; line-height: 16px; color: var(--g48); }
.main { font-size: 22px; line-height: 26px; font-weight: 500; color: var(--g100); }
.l2 { font-size: 16px; line-height: 20px; color: var(--g72); }
.l3 { font-size: 14px; line-height: 20px; color: var(--g48); }
.warn-row { display: flex; flex-direction: row; gap: 6px; align-items: center; }
.warn-glyph { font-size: 14px; color: var(--g100); }
.warn-text { font-size: 12px; color: var(--g100); }

.track { position: relative; height: 1px; background-color: var(--g24); }
.fill { position: absolute; left: 0; top: 0; height: 1px; background-color: var(--g72); }
.marker { position: absolute; top: -2px; width: 5px; height: 5px; border-radius: 9999px; background-color: var(--g100); }

.footer { display: flex; flex-direction: row; justify-content: space-between; align-items: center; min-height: 32px; flex-shrink: 0; }
.actions { display: flex; flex-direction: row; gap: 8px; align-items: center; }
.btn {
  display: flex; flex-direction: row; align-items: center; gap: 4px;
  min-height: 32px; padding: 0 12px; border: 1px solid var(--g48); border-radius: 4px;
}
.btn-focus { border-color: var(--g72); background-color: var(--g12); }
.cursor { font-size: 13px; color: var(--g100); }
.btn-text { font-size: 13px; color: var(--g72); }
.btn-focus .btn-text { color: var(--g100); }
.hint { font-size: 12px; color: var(--g48); }
.page { font-family: monospace; font-size: 10px; color: var(--g24); }
</style>
