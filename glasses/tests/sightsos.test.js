// SIGHT SOS 안경 쪽 모듈 — 기기 없이 가짜 WebSocket·GPS·타이머로 계약(§5) 동작을 확인한다.
import assert from 'node:assert/strict';
import test from 'node:test';

import { createControlChannel, wsUrlFor } from '../examples/agent/lib/sightsos/control.js';
import { clipLine, hudView } from '../examples/agent/lib/sightsos/hud.js';
import { photoType, uploadPhoto } from '../examples/agent/lib/sightsos/photo.js';
import { createSightSos } from '../examples/agent/lib/sightsos/index.js';

class FakeTimers {
  constructor() {
    this.t = 0;
    this.items = [];
    this.id = 0;
  }
  setTimeout = (fn, ms) => {
    const id = ++this.id;
    this.items.push({ id, at: this.t + ms, fn, every: 0 });
    return id;
  };
  setInterval = (fn, ms) => {
    const id = ++this.id;
    this.items.push({ id, at: this.t + ms, fn, every: ms });
    return id;
  };
  clearTimeout = (id) => {
    this.items = this.items.filter((i) => i.id !== id);
  };
  clearInterval = (id) => this.clearTimeout(id);
  advance(ms) {
    const end = this.t + ms;
    for (;;) {
      const next = this.items.filter((i) => i.at <= end).sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      this.t = next.at;
      if (next.every) next.at += next.every;
      else this.clearTimeout(next.id);
      next.fn();
    }
    this.t = end;
  }
}

function fakeWsClass() {
  const sockets = [];
  class FakeWs {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.sent = [];
      sockets.push(this);
    }
    send(d) {
      this.sent.push(JSON.parse(d));
    }
    close() {
      this.readyState = 3;
      this.onclose && this.onclose({});
    }
    open() {
      this.readyState = 1;
      this.onopen && this.onopen();
    }
    drop() {
      this.readyState = 3;
      this.onclose && this.onclose({ code: 1006 });
    }
    recv(obj) {
      this.onmessage &&
        this.onmessage({ data: typeof obj === 'string' ? obj : JSON.stringify(obj) });
    }
  }
  return { FakeWs, sockets };
}

function fakeGeo() {
  const g = { cb: null, cleared: false };
  g.watchPosition = (cb) => {
    g.cb = cb;
    return 7;
  };
  g.clearWatch = () => {
    g.cleared = true;
  };
  g.emit = (lat, lng, acc, ts) =>
    g.cb({ coords: { latitude: lat, longitude: lng, accuracy: acc }, timestamp: ts });
  return g;
}

test('wsUrlFor builds wss URL with encoded token', () => {
  assert.equal(
    wsUrlFor('https://a.ngrok-free.dev/', 't k'),
    'wss://a.ngrok-free.dev/ws/glasses?token=t%20k',
  );
  assert.equal(wsUrlFor('http://127.0.0.1:8000', 'x'), 'ws://127.0.0.1:8000/ws/glasses?token=x');
});

test('hello on open, gps once per second only when new, messages dispatched', () => {
  const timers = new FakeTimers();
  const { FakeWs, sockets } = fakeWsClass();
  const geo = fakeGeo();
  const got = [];
  const ch = createControlChannel({
    backendURL: 'https://h',
    token: 't',
    WebSocketImpl: FakeWs,
    geolocation: geo,
    timers,
    onMessage: (m) => got.push(m),
  });
  ch.start();
  sockets[0].open();
  assert.deepEqual(sockets[0].sent[0], { type: 'hello', device: 'rokid', app_version: '0.1.0' });
  geo.emit(37.5, 127.06, 12, 1000);
  timers.advance(1000);
  timers.advance(1000); // 같은 위치는 다시 보내지 않는다
  geo.emit(37.6, 127.07, 8, 2000);
  timers.advance(1000);
  const gps = sockets[0].sent.filter((m) => m.type === 'gps');
  assert.equal(gps.length, 2);
  assert.deepEqual(gps[0], { type: 'gps', lat: 37.5, lng: 127.06, accuracy_m: 12, ts: 1000 });
  sockets[0].recv({ type: 'hud', lines: ['SOS 시작'], level: 'warn' });
  sockets[0].recv('not json');
  assert.equal(got.length, 1);
  ch.stop();
  assert.ok(geo.cleared);
});

test('reconnects 1s, 2s, 5s, 5s and re-sends hello; queued sos is flushed', () => {
  const timers = new FakeTimers();
  const { FakeWs, sockets } = fakeWsClass();
  const ch = createControlChannel({
    backendURL: 'https://h',
    token: 't',
    WebSocketImpl: FakeWs,
    geolocation: null,
    timers,
  });
  ch.start();
  sockets[0].drop();
  assert.equal(ch.sos('key'), false); // 끊긴 동안 누른 SOS는 줄에 넣는다
  timers.advance(999);
  assert.equal(sockets.length, 1);
  timers.advance(1);
  assert.equal(sockets.length, 2);
  sockets[1].drop();
  timers.advance(2000);
  assert.equal(sockets.length, 3);
  sockets[2].drop();
  timers.advance(5000);
  assert.equal(sockets.length, 4);
  sockets[3].drop();
  timers.advance(5000);
  assert.equal(sockets.length, 5);
  sockets[4].open();
  assert.deepEqual(
    sockets[4].sent.map((m) => m.type),
    ['hello', 'sos'],
  );
  ch.stop();
  timers.advance(60000);
  assert.equal(sockets.length, 5); // 멈춘 뒤에는 다시 붙지 않는다
});

test('hud view clips to 3 lines x 16 chars and normalizes level', () => {
  const v = hudView({ lines: ['가'.repeat(20), 'b', 'c', 'd'], level: 'weird' });
  assert.equal(Array.from(v.main).length, 16);
  assert.ok(v.main.endsWith('…'));
  assert.deepEqual([v.l2, v.l3, v.level], ['b', 'c', 'info']);
  assert.equal(clipLine('  a   b  '), 'a b');
});

test('upload posts multipart to /api/photo with token header', async () => {
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3]);
  assert.equal(photoType(jpeg), 'image/jpeg');
  let seen;
  const fetchImpl = async (url, init) => {
    seen = { url, init };
    return { ok: true, json: async () => ({ ok: true }) };
  };
  await uploadPhoto({
    backendURL: 'https://h/',
    token: 'tk',
    requestId: 'r1',
    capturedAt: 123,
    bytes: jpeg,
    fetchImpl,
  });
  assert.equal(seen.url, 'https://h/api/photo');
  assert.equal(seen.init.headers['X-Glasses-Token'], 'tk');
  assert.equal(seen.init.body.get('request_id'), 'r1');
  assert.equal(seen.init.body.get('captured_at'), '123');
  assert.equal(seen.init.body.get('file').type, 'image/jpeg');
});

test('capture command: open camera, take, close, upload, report capture_done', async () => {
  const sent = [];
  let handlers;
  const channelFactory = (o) => {
    handlers = o;
    return {
      start() {},
      stop() {},
      sos() {},
      connected: true,
      captureDone: (id, ok, err) => sent.push({ id, ok, err }),
    };
  };
  const page = {
    data: {},
    setData(d) {
      Object.assign(this.data, d);
    },
  };
  const states = [];
  const origSet = page.setData.bind(page);
  page.setData = (d) => {
    if ('sosCameraOpen' in d) states.push(d.sosCameraOpen);
    origSet(d);
  };
  const s = createSightSos({
    page,
    wx: {},
    config: { backendURL: 'https://h', glassesToken: 't' },
    channelFactory,
    still: async () => ({ bytes: new Uint8Array([0xff, 0xd8, 0xff]), capturedAt: 5 }),
    upload: async (a) => {
      assert.equal(a.requestId, 'r9');
      return { ok: true };
    },
    sleep: async () => {},
  });
  await s._capture({ type: 'capture', request_id: 'r9', purpose: 'evidence' });
  assert.deepEqual(states, [true, false]);
  assert.deepEqual(sent, [{ id: 'r9', ok: true, err: null }]);
  handlers.onMessage({ type: 'hud', lines: ['A', 'B', 'C'], level: 'nav' });
  assert.deepEqual(page.data.hud, { main: 'A', l2: 'B', l3: 'C', level: 'nav', turn: null });
});

test('capture failure reports ok=false with reason and closes camera', async () => {
  const sent = [];
  const channelFactory = () => ({
    start() {},
    stop() {},
    captureDone: (id, ok, err) => sent.push({ id, ok, err }),
  });
  const page = {
    data: {},
    setData(d) {
      Object.assign(this.data, d);
    },
  };
  const s = createSightSos({
    page,
    wx: {},
    config: { backendURL: 'https://h', glassesToken: 't' },
    channelFactory,
    still: async () => {
      throw new Error('camera unavailable');
    },
    sleep: async () => {},
  });
  await s._capture({ type: 'capture', request_id: 'r1', purpose: 'initial' });
  assert.equal(page.data.sosCameraOpen, false);
  assert.deepEqual(sent, [{ id: 'r1', ok: false, err: 'camera unavailable' }]);
});

test('evidence takes one fresh photo, keeps the newer server HUD and shares the same bytes with voice', async () => {
  let handlers;
  const done = [];
  const uploads = [];
  const images = [];
  const shutter = Promise.withResolvers();
  const page = {
    data: {},
    setData(patch) {
      Object.assign(this.data, patch);
    },
    shareCaptureWithVoice(bytes) {
      images.push(bytes);
    },
  };
  const app = createSightSos({
    page,
    wx: {},
    config: { backendURL: 'https://example.test', glassesToken: 'test' },
    sleep: async () => {},
    still: async () => shutter.promise,
    upload: async (photo) => {
      uploads.push(photo);
      return { ok: true };
    },
    channelFactory(options) {
      handlers = options;
      return { captureDone: (...args) => done.push(args) };
    },
  });
  const pending = app._capture({ request_id: 'e2', purpose: 'evidence' });
  assert.equal(page.data.captureLabel, '추가 확인 촬영');
  await app._capture({ request_id: 'e2', purpose: 'evidence' });
  const colliding = app._capture({ request_id: 'i3', purpose: 'initial' });
  await colliding;
  handlers.onMessage({
    type: 'hud',
    level: 'nav',
    lines: ['50m 후 우회전', '삼성로 방향', '통화 중'],
  });
  const bytes = new Uint8Array([255, 216, 255, 224]);
  shutter.resolve({ bytes, capturedAt: 12345 });
  await pending;
  assert.deepEqual(done, [
    ['i3', false, 'camera busy'],
    ['e2', true, null],
  ]);
  assert.equal(uploads[0].requestId, 'e2');
  assert.equal(uploads[0].capturedAt, 12345);
  assert.equal(uploads[0].bytes, images[0]);
  assert.equal(page.data.hud.l3, '통화 중');
  await app._capture({ request_id: 'e2', purpose: 'evidence' });
  assert.deepEqual(done.at(-1), ['e2', true, null]);
  assert.equal(uploads.length, 1);
  assert.equal(images.length, 1);
});

test('explicit cancellation or unloading discards a slow shutter result', async () => {
  const page = {
    data: {},
    setData(patch) {
      Object.assign(this.data, patch);
    },
  };
  for (const exit of ['cancelCapture', 'stop']) {
    const shot = Promise.withResolvers();
    const done = [];
    const app = createSightSos({
      page,
      wx: {},
      config: {},
      sleep: async () => {},
      still: () => shot.promise,
      upload: () => assert.fail('cancelled photo must not upload'),
      channelFactory: () => ({ captureDone: (...args) => done.push(args), stop() {} }),
    });
    const pending = app._capture({ request_id: 'r1', purpose: 'initial' });
    assert.equal(page.data.captureLabel, 'SOS · 촬영 중');
    await new Promise(setImmediate);
    app[exit]();
    await pending;
    shot.resolve({ bytes: new Uint8Array([255, 216, 255]), capturedAt: 17 });
    await new Promise(setImmediate);
    assert.deepEqual(done, exit === 'stop' ? [] : [['r1', false, 'capture cancelled']]);
  }
});

test('a socket write failure retains the SOS until the next hello succeeds', () => {
  const timers = new FakeTimers();
  const { FakeWs, sockets } = fakeWsClass();
  const ch = createControlChannel({
    backendURL: 'https://host',
    token: 't',
    WebSocketImpl: FakeWs,
    geolocation: null,
    timers,
  });
  ch.start();
  sockets[0].open();
  sockets[0].send = () => {
    throw new Error('disconnected');
  };
  assert.equal(ch.sos(), false);
  timers.advance(1000);
  sockets[1].open();
  assert.deepEqual(
    sockets[1].sent.map((msg) => msg.type),
    ['hello', 'sos'],
  );
  ch.stop();
});

test('a zero pair is never sent or replayed; either zero coordinate alone and the next fix remain valid', () => {
  const timers = new FakeTimers();
  const { FakeWs, sockets } = fakeWsClass();
  const geo = fakeGeo();
  const ch = createControlChannel({
    backendURL: 'https://host',
    token: 't',
    WebSocketImpl: FakeWs,
    geolocation: geo,
    timers,
  });
  ch.start();
  sockets[0].open();
  geo.emit(0, 0, 1, 100);
  timers.advance(1000);
  assert.equal(ch.lastFix, null);
  geo.emit(0, 127, 1, 200);
  timers.advance(1000);
  geo.emit(0, 0, 1, 300);
  sockets[0].drop();
  timers.advance(1000);
  sockets[1].open();
  timers.advance(1000);
  geo.emit(37.5, 0, 5, 400);
  timers.advance(1000);
  geo.emit(37.5, 127.06, 5, 500);
  timers.advance(1000);
  const sent = sockets.flatMap((s) => s.sent).filter((m) => m.type === 'gps');
  assert.deepEqual(
    sent.map((m) => [m.lat, m.lng, m.ts]),
    [
      [0, 127, 200],
      [37.5, 0, 400],
      [37.5, 127.06, 500],
    ],
  );
  ch.stop();
});

test('turn indications accept all eight maneuvers and hide stale or out-of-range turns', () => {
  const view = (dir, dist_m, level = 'nav') => hudView({ level, turn: { dir, dist_m } }).turn;
  const dirs = [
    'left',
    'right',
    'straight',
    'uturn',
    'slight_left',
    'slight_right',
    'crosswalk',
    'arrive',
  ];
  const signs = dirs.map((dir) => view(dir, 60));
  assert.equal(new Set(signs.map((turn) => turn.parts.join(' '))).size, 8);
  assert.ok(signs.every((turn) => turn.parts.length >= 3 && turn.meters === 60 && !turn.near));
  assert.equal(view('right', 16).near, false);
  assert.equal(view('right', 15).near, true);
  assert.equal(view('arrive', 0).meters, 0);
  for (const meters of [61, -1, '12', 1.5, null, Infinity])
    assert.equal(view('left', meters), null);
  for (const level of ['info', 'warn']) assert.equal(view('arrive', 0, level), null);
  assert.equal(view('unknown', 12), null);
  for (const turn of [undefined, null]) assert.equal(hudView({ level: 'nav', turn }).turn, null);
});
