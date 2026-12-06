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
