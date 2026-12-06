<script def>
{
  "navigationBarTitleText": "SIGHT SOS 기기 점검"
}
</script>

<script setup>
// 기기 자가진단: 켜면 자동으로 7가지를 검사하고 결과를 서버(/api/device-report)에 남긴다.
// Enter(누르기) = 다시 검사, 아무 키나 누르면 키 코드가 기록된다 (템플 버튼 = GlobalHook 확인용).
// 상태 표시는 ASCII(OK/FAIL/LOOK)로 — 기기 글꼴에 기호가 없어도 읽히게. 기호·한글은 font 줄에서 눈으로 본다.
import wx from 'wx';
import config from '../../configuration.js';

const ROWS = [
  { id: 'font', name: '한글·기호' },
  { id: 'net', name: 'HTTP' },
  { id: 'ws', name: '웹소켓' },
  { id: 'gps', name: 'GPS' },
  { id: 'camera', name: '카메라' },
  { id: 'upload', name: '사진 업로드' },
  { id: 'perm', name: '권한' },
];
const MARK = { wait: '--', run: '..', ok: 'OK', fail: 'FAIL', look: 'LOOK' };
// 카메라가 실패해도 업로드 경로(multipart + 토큰)는 확인할 수 있게 넣은 8x8 시험 JPEG
const TEST_JPEG = '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAARCAAIAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDaoooryD5g/9k=';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function withTimeout(promise, ms, label) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`${label} ${ms / 1000}s 초과`)), ms); }),
  ]).finally(() => clearTimeout(timer));
}

function short(err) {
  const m = (err && (err.message || err.code || String(err))) || 'error';
  return String(m).slice(0, 40);
}

function base() {
  return String(config.backendURL || '').replace(/\/+$/, '');
}

function headers(extra) {
  return { 'ngrok-skip-browser-warning': '1', 'X-Glasses-Token': config.glassesToken || '', ...(extra || {}) };
}

function bytesOf(data) {
  if (!data) return new Uint8Array(0);
  return ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : new Uint8Array(data);
}

export default {
  data: {
    rows: ROWS.map((r) => ({ ...r, status: 'wait', mark: MARK.wait, detail: '' })),
    done: 0,
    total: ROWS.length,
    cameraOpen: false,
    lastKey: '-',
    report: '보고서 대기',
    host: '',
  },

  onLoad() {
    this.unloaded = false;
    this.keys = [];
    this.gpsUpdates = 0;
    this.photo = null;
    this.setData({ host: base().replace(/^https?:\/\//, '').slice(0, 32) });
  },

  onReady() {
    void this.runAll();
  },

  onUnload() {
    this.unloaded = true;
    if (this.watchId != null) navigator.geolocation.clearWatch(this.watchId);
    if (this.reportTimer) clearTimeout(this.reportTimer);
  },

  onKeyDown(event) {
    const code = event.code || event.key || 'unknown';
    if (!this.keys.includes(code)) this.keys.push(code);
    this.setData({ lastKey: code });
    if (this.data.done >= this.data.total) {
      if (this.reportTimer) clearTimeout(this.reportTimer);
      this.reportTimer = setTimeout(() => void this.sendReport(), 800);
    }
  },

  onKeyUp(event) {
    if (event.code === 'Enter' && !this.running) {
      event.preventDefault();
      void this.runAll();
    } else if (event.code === 'ArrowUp' || event.code === 'ArrowDown') {
      event.preventDefault();
    }
  },

  set(id, status, detail) {
    if (this.unloaded) return;
    const rows = this.data.rows.map((r) => (r.id === id ? { ...r, status, mark: MARK[status], detail: String(detail || '').slice(0, 44) } : r));
    const done = rows.filter((r) => r.status !== 'wait' && r.status !== 'run').length;
    this.setData({ rows, done });
  },

  async step(id, fn) {
    this.set(id, 'run', '');
    const t0 = Date.now();
    try {
      const out = await fn();
      this.set(id, out.status || 'ok', out.detail || `${Date.now() - t0}ms`);
    } catch (err) {
      this.set(id, 'fail', short(err));
    }
  },

  async runAll() {
    if (this.running) return;
    this.running = true;
    this.setData({
      rows: ROWS.map((r) => ({ ...r, status: 'wait', mark: MARK.wait, detail: '' })),
      done: 0, report: '검사 중',
    });
    this.device = this.readDevice();
    await this.step('font', async () => ({ status: 'look', detail: '가나다 → ✓ △ ● · 0123' }));
    await this.step('net', () => this.checkHttp());
    if (config.ws === false) this.set('ws', 'look', '이 빌드는 건너뜀(미리보기 런타임 문제)');
    else await this.step('ws', () => this.checkWs());
    await this.step('gps', () => this.checkGps());
    if (config.camera === false) this.set('camera', 'look', '이 빌드는 카메라 건너뜀(미리보기)');
    else await this.step('camera', () => this.checkCamera());
    await this.step('upload', () => this.checkUpload());
    await this.step('perm', () => this.checkPerms());
    this.running = false;
    await this.sendReport();
  },

  readDevice() {
    const d = {};
    try { d.ink = navigator.versions && navigator.versions.ink; } catch (e) { d.ink = null; }
    try { d.ua = navigator.userAgent; d.lang = navigator.language; d.region = navigator.region; } catch (e) { /* 없음 */ }
    try { d.w = window.innerWidth; d.h = window.innerHeight; } catch (e) { /* 없음 */ }
    try {
      const c = navigator.connection;
      d.conn = c ? { type: c.type, validated: c.validated, transport: c.transport, rtt: c.rtt } : null;
    } catch (e) { d.conn = null; }
    try { d.online = navigator.onLine; } catch (e) { d.online = null; }
    return d;
  },

  async checkHttp() {
    const t0 = Date.now();
    const r = await withTimeout(fetch(`${base()}/healthz`, { headers: headers() }), 9000, 'HTTP');
    const ms = Date.now() - t0;
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const body = await r.json();
    if (!body || body.ok !== true) throw new Error('응답 형식 다름');
    return { detail: `${ms}ms` };
  },

  checkWs() {
    const url = `${base().replace(/^http/, 'ws')}/ws/diag?token=${encodeURIComponent(config.glassesToken || '')}`;
    return withTimeout(new Promise((resolve, reject) => {
      const t0 = Date.now();
      let ws;
      try { ws = new WebSocket(url); } catch (e) { reject(e); return; }
      ws.onopen = () => ws.send('ping');
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          ws.close();
          if (msg.type === 'pong') resolve({ detail: `왕복 ${Date.now() - t0}ms` });
          else reject(new Error('pong 아님'));
        } catch (e) { reject(e); }
      };
      ws.onerror = () => reject(new Error('연결 오류'));
      ws.onclose = (ev) => { if (ev.code === 4401) reject(new Error('토큰 거부')); };
    }), 9000, '웹소켓');
  },

  checkGps() {
    if (!navigator.geolocation) return Promise.reject(new Error('geolocation 없음'));
    return withTimeout(new Promise((resolve, reject) => {
      const t0 = Date.now();
      navigator.geolocation.getCurrentPosition((pos) => {
        const c = pos.coords;
        this.gps = { lat: c.latitude, lng: c.longitude, accuracy_m: c.accuracy, first_fix_ms: Date.now() - t0 };
        if (this.watchId == null) {
          this.watchId = navigator.geolocation.watchPosition(() => { this.gpsUpdates += 1; }, () => {}, { enableHighAccuracy: true });
        }
        resolve({ detail: `${c.latitude.toFixed(5)},${c.longitude.toFixed(5)} ±${Math.round(c.accuracy)}m` });
      }, (err) => reject(new Error(`GPS 오류 ${err && err.code}`)), { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
    }), 22000, 'GPS');
  },

  async checkCamera() {
    const t0 = Date.now();
    let bytes;
    const ctxFactory = wx && wx.media && wx.media.createCameraContext;
    if (ctxFactory) {
      this.setData({ cameraOpen: true });
      await sleep(700); // 레시피와 같은 예열 시간
      try {
        const camera = wx.media.createCameraContext();
        if (!camera || !camera.takePhoto) throw new Error('카메라 컨텍스트 없음');
        const photo = await withTimeout(camera.takePhoto({ quality: 'high', enableSystemPreview: false }), 15000, '촬영');
        bytes = bytesOf(photo && photo.data);
      } finally {
        if (!this.unloaded) this.setData({ cameraOpen: false });
      }
    } else if (navigator.mediaDevices && typeof ImageCapture === 'function') {
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      try {
        const blob = await new ImageCapture(stream.getVideoTracks()[0]).takePhoto({ mode: 'default', quality: 'normal' });
        bytes = new Uint8Array(await blob.arrayBuffer());
      } finally {
        for (const t of stream.getTracks()) t.stop();
      }
    } else {
      throw new Error('카메라 API 없음');
    }
    if (!bytes || !bytes.length) throw new Error('빈 사진');
    const jpeg = bytes[0] === 0xff && bytes[1] === 0xd8;
    this.photo = { bytes, capturedAt: Date.now(), type: jpeg ? 'image/jpeg' : 'image/png' };
    return { detail: `${Math.round(bytes.length / 1024)}KB ${jpeg ? 'jpeg' : '기타'} ${Date.now() - t0}ms` };
  },

  async checkUpload() {
    let note = '';
    if (!this.photo) {
      const raw = window.atob(TEST_JPEG);
      const bytes = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
      this.photo = { bytes, capturedAt: Date.now(), type: 'image/jpeg' };
      note = '시험이미지 ';
    }
    const form = new FormData();
    form.append('request_id', 'diag');
    form.append('captured_at', String(this.photo.capturedAt));
    form.append('source', 'rokid_camera');
    form.append('file', new File([this.photo.bytes], 'diag.jpg', { type: this.photo.type }));
    const t0 = Date.now();
    const r = await withTimeout(fetch(`${base()}/api/device-report/photo`, { method: 'POST', headers: headers(), body: form }), 16000, '업로드');
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const body = await r.json();
    return { detail: `${note}${body.bytes}B ${body.format} ${Date.now() - t0}ms` };
  },

  async checkPerms() {
    if (!navigator.permissions || !navigator.permissions.query) return { status: 'look', detail: 'permissions API 없음' };
    const out = {};
    for (const name of ['microphone', 'camera', 'geolocation']) {
      try { out[name] = (await navigator.permissions.query({ name })).state; } catch (e) { out[name] = 'error'; }
    }
    this.perms = out;
    const all = Object.values(out).every((s) => s === 'granted');
    return { status: all ? 'ok' : 'look', detail: `mic ${out.microphone} cam ${out.camera} gps ${out.geolocation}` };
  },

  async sendReport() {
    const report = {
      app: 'device-check',
      t: Date.now(),
      backend: this.data.host,
      device: this.device,
      checks: this.data.rows.map((r) => ({ id: r.id, status: r.status, detail: r.detail })),
      gps: this.gps || null,
      gps_updates: this.gpsUpdates,
      perms: this.perms || null,
      keys: this.keys,
    };
    try {
      const r = await withTimeout(fetch(`${base()}/api/device-report`, {
        method: 'POST', headers: headers({ 'Content-Type': 'application/json' }), body: JSON.stringify(report),
      }), 9000, '보고서');
      if (!this.unloaded) this.setData({ report: r.ok ? '보고서 전송 OK' : `보고서 FAIL ${r.status}` });
    } catch (err) {
      if (!this.unloaded) this.setData({ report: `보고서 FAIL ${short(err)}` });
    }
  },
};
</script>

<page>
  <view class="screen">
    <view class="header">
      <text class="title">기기 점검</text>
      <text class="meta">{{done}}/{{total}} · {{host}}</text>
    </view>
    <view class="divider"></view>
    <view ink:if="{{cameraOpen}}" class="body">
      <camera class="camera-preview"></camera>
    </view>
    <view ink:else class="body">
      <view ink:for="{{rows}}" class="row">
        <text class="mark mark-{{item.status}}">{{item.mark}}</text>
        <text class="name">{{item.name}}</text>
        <text class="detail">{{item.detail}}</text>
      </view>
    </view>
    <view class="footer">
      <text class="hint">키 {{lastKey}} · 누르기 = 다시</text>
      <text class="report">{{report}}</text>
    </view>
  </view>
</page>

<style>
.screen {
  --g100: #40ff5e;
  --g72: rgba(64, 255, 94, 0.72);
  --g48: rgba(64, 255, 94, 0.48);
  --g24: rgba(64, 255, 94, 0.24);
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 12px 16px;
  box-sizing: border-box;
  background-color: #000000;
  color: var(--g72);
}
.header { display: flex; flex-direction: row; justify-content: space-between; align-items: center; height: 22px; flex-shrink: 0; }
.title { font-size: 16px; font-weight: 500; color: var(--g100); }
.meta { font-family: monospace; font-size: 11px; color: var(--g48); }
.divider { height: 1px; background-color: var(--g24); margin-top: 6px; margin-bottom: 4px; flex-shrink: 0; }
.body { flex: 1; display: flex; flex-direction: column; justify-content: center; }
.row { display: flex; flex-direction: row; align-items: center; height: 32px; border-bottom: 1px solid var(--g24); }
.mark { width: 48px; font-family: monospace; font-size: 13px; color: var(--g48); }
.mark-ok { color: var(--g100); }
.mark-fail { color: var(--g100); }
.mark-look { color: var(--g72); }
.name { width: 96px; font-size: 14px; color: var(--g72); }
.detail { flex: 1; font-family: monospace; font-size: 12px; color: var(--g48); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.camera-preview { width: 100%; height: 100%; }
.footer { display: flex; flex-direction: row; justify-content: space-between; align-items: center; height: 24px; flex-shrink: 0; }
.hint { font-family: monospace; font-size: 11px; color: var(--g48); }
.report { font-size: 12px; color: var(--g100); }
</style>
