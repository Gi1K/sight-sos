// 서버 `hud` 메시지 → 화면 3줄 (docs/03_CONTRACTS.md §5: 최대 3줄, 줄당 한글 16자, level info|warn|nav).
// 시안: prep/hud_mock (1줄 22px 100% / 2줄 16px 72% / 3줄 14px 48%).

export const HUD_MAX_LINES = 3;
export const HUD_MAX_CHARS = 16;
const LEVELS = new Set(['info', 'warn', 'nav']);

export function clipLine(text, max = HUD_MAX_CHARS) {
  const chars = Array.from(
    String(text == null ? '' : text)
      .replace(/\s+/g, ' ')
      .trim(),
  );
  return chars.length <= max ? chars.join('') : `${chars.slice(0, max - 1).join('')}…`;
}

/** @returns {{ main: string, l2: string, l3: string, level: 'info'|'warn'|'nav' }} */
export function hudView(msg) {
  const lines = Array.isArray(msg && msg.lines) ? msg.lines.slice(0, HUD_MAX_LINES) : [];
  while (lines.length < HUD_MAX_LINES) lines.push('');
  const [main, l2, l3] = lines.map((l) => clipLine(l));
  const level = LEVELS.has(msg && msg.level) ? msg.level : 'info';
  return { main, l2, l3, level };
}

export const EMPTY_HUD = Object.freeze({ main: '', l2: '', l3: '', level: 'info' });

// The server owns the call lifecycle. Retain its last status as a small header
// label while the three main lines switch to navigation or an evidence question.
const CALL_LINES = new Map([
  ['테스트 신고 발신', '발신 요청'],
  ['신고 전화 연결 중', '연결 중'],
  ['신고 전화 연결됨', '연결됨'],
  ['전화 연결 실패', '연결 실패'],
  ['신고 전화 종료', '종료'],
]);

export function presentHud(msg) {
  const hud = hudView(msg);
  const callLine = CALL_LINES.get(hud.main);
  if (callLine) return { hud, hudKind: 'call', callLine };
  if (hud.level === 'warn' && /^자동 신고 [1-9]\d*초$/.test(hud.main))
    return { hud, hudKind: 'countdown' };
  if (hud.level === 'info' && hud.main === '자동 신고 취소됨') return { hud, hudKind: 'canceled' };
  if (hud.main === '전화 상대 질문' || hud.main === 'Caller asks')
    return { hud, hudKind: 'evidence' };
  if (hud.main === 'SIGHT SOS' && ['대기 중', 'Standing by'].includes(hud.l2))
    return { hud, hudKind: 'standby' };
  return { hud, hudKind: '' };
}

export function callLineFromStatus(status) {
  if (status === 'in-progress') return '연결됨';
  if (status === 'completed') return '종료';
  if (['failed', 'busy', 'no-answer', 'canceled', 'rejected'].includes(status)) return '연결 실패';
  if (status === 'ringing') return '연결 중';
  return ['requested', 'queued', 'initiated'].includes(status) ? '발신 요청' : '';
}
