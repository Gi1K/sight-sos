import assert from 'node:assert/strict';
import test from 'node:test';
import { createBridgeAudio, createMicFrames } from '../examples/agent/lib/sightsos/bridge-audio.js';
import { createControlChannel } from '../examples/agent/lib/sightsos/control.js';
import { callLineFromStatus, presentHud } from '../examples/agent/lib/sightsos/hud.js';

function wave(rate, samples, channels = 1, sample = () => -1200) {
  const length = samples * channels * 2;
  const bytes = Buffer.alloc(44 + length);
  bytes.write('RIFF', 0);
  bytes.writeUInt32LE(36 + length, 4);
  bytes.write('WAVEfmt ', 8);
  bytes.writeUInt32LE(16, 16);
  bytes.writeUInt16LE(1, 20);
  bytes.writeUInt16LE(channels, 22);
  bytes.writeUInt32LE(rate, 24);
  bytes.writeUInt32LE(rate * channels * 2, 28);
  bytes.writeUInt16LE(channels * 2, 32);
  bytes.writeUInt16LE(16, 34);
  bytes.write('data', 36);
  bytes.writeUInt32LE(length, 40);
  for (let i = 0; i < samples; i++)
    for (let c = 0; c < channels; c++)
      bytes.writeInt16LE(sample(i, c), 44 + 2 * (i * channels + c));
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
}

test('16/44.1/48 kHz and stereo become ten stable little-endian mono frames per second, across uneven chunks', () => {
  for (const rate of [16000, 44100, 48000]) {
    const sent = [];
    const write = createMicFrames((frame) => sent.push(Buffer.from(frame)));
    let n = 0;
    while (n < rate) {
      const count = Math.min(rate - n, 763);
      write(wave(rate, count, 2, (_, channel) => (channel ? -100 : -300)));
      n += count;
    }
    assert.equal(sent.length, 10);
    for (const pcm of sent) {
      assert.equal(pcm.length, 3200);
      for (let i = 0; i < pcm.length; i += 2) assert.equal(pcm.readInt16LE(i), -200);
    }
  }
  const write = createMicFrames(() => assert.fail('invalid data must not be sent'));
  assert.throws(() => write(new ArrayBuffer(50)));
});

function rig(getMic) {
  const updates = {},
    played = [],
    sent = [],
    players = [],
    tracks = [],
    recorders = [];
  class Recorder extends EventTarget {
    static isTypeSupported(type) {
      return type === 'audio/wav';
    }
    constructor() {
      super();
      this.state = 'inactive';
      recorders.push(this);
    }
    start(ms) {
      assert.equal(ms, 100);
      this.state = 'recording';
    }
    stop() {
      this.state = 'inactive';
      this.dispatchEvent(new Event('stop'));
    }
    data(buffer) {
      this.dispatchEvent(Object.assign(new Event('dataavailable'), { data: new Blob([buffer]) }));
    }
  }
  const stream = () => {
    const track = {
      stop() {
        this.stopped = true;
      },
    };
    tracks.push(track);
    return { getTracks: () => [track] };
  };
  const audio = createBridgeAudio({
    getMic: getMic || (async () => stream()),
    Recorder,
    send: (b) => sent.push(b),
    update: (patch) => Object.assign(updates, patch),
    makePlayer() {
      const p = {
        play() {},
        append(b) {
          played.push(b.byteLength);
        },
        destroy() {
          this.destroyed = true;
        },
      };
      players.push(p);
      return p;
    },
  });
  return { audio, updates, sent, played, players, tracks, recorders, stream };
}

test('only bridge plays first tone, final short chunk and mic frames; reset/hide/disconnect release audio', async () => {
  const r = rig();
  r.audio.receive(new ArrayBuffer(3200)); // hello / mode-response race
  r.audio.setMode('whip');
  r.audio.receive(new ArrayBuffer(3200));
  await r.audio.toggleMic();
  r.audio.setMode('browser');
  r.audio.receive(new ArrayBuffer(3200));
  await r.audio.toggleMic();
  assert.deepEqual(r.played, []);
  assert.equal(r.tracks.length, 0);
  r.audio.setMode(null);
  for (let i = 0; i < 11; i++) r.audio.receive(new ArrayBuffer(3200));
  r.audio.setMode('bridge');
  assert.equal(r.played.length, 10);
  r.audio.receive(new ArrayBuffer(640));
  r.audio.receive(new ArrayBuffer(3));
  assert.equal(r.played.at(-1), 640);
  assert.equal(r.tracks.length, 0);
  r.audio.resetOutput();
  assert.equal(r.players[0].destroyed, true);
  await r.audio.toggleMic();
  r.recorders[0].data(wave(48000, 4800));
  await new Promise(setImmediate);
  assert.equal(r.sent[0].byteLength, 3200);
  r.audio.receive(new ArrayBuffer(3200));
  r.audio.setVisible(false);
  assert.equal(r.tracks[0].stopped, true);
  assert.equal(r.players[1].destroyed, true);
  r.audio.setVisible(true);
  await r.audio.toggleMic();
  r.audio.setMode(null);
  assert.equal(r.tracks[1].stopped, true);
  r.recorders[1].data(wave(48000, 4800));
  await new Promise(setImmediate);
  assert.equal(r.sent.length, 1);
});

test('pending permission or rejected capture cannot retain mic or submit audio after a mode switch', async () => {
  const granted = Promise.withResolvers();
  const r = rig(() => granted.promise);
  r.audio.setMode('bridge');
  const pending = r.audio.toggleMic();
  r.audio.setMode('browser');
  granted.resolve(r.stream());
  await pending;
  assert.equal(r.tracks[0].stopped, true);
  assert.equal(r.recorders.length, 0);
  const rejected = rig(async () => {
    throw new Error('denied');
  });
  rejected.audio.setMode('bridge');
  await rejected.audio.toggleMic();
  assert.equal(rejected.updates.bridgeMic, 'error');
});

test('control socket uses binary frames, mixed with JSON, and drops congested audio', () => {
  let socket;
  const sent = [],
    got = [];
  class WS {
    constructor() {
      socket = this;
      this.readyState = 1;
    }
    send(value) {
      sent.push(value);
    }
    close() {}
  }
  const ch = createControlChannel({
    backendURL: 'http://localhost',
    token: 't',
    WebSocketImpl: WS,
    geolocation: null,
    onAudio: (b) => got.push(b),
  });
  ch.start();
  socket.onopen();
  assert.equal(socket.binaryType, 'arraybuffer');
  assert.equal(JSON.parse(sent[0]).type, 'hello');
  const bytes = new ArrayBuffer(3200);
  assert.equal(ch.sendAudio(bytes), true);
  assert.equal(sent[1], bytes);
  socket.bufferedAmount = 9000;
  assert.equal(ch.sendAudio(bytes), false);
  socket.onmessage({ data: bytes });
  assert.deepEqual(got, [bytes]);
  ch.stop();
  assert.equal(ch.sendAudio(bytes), false);
  assert.equal(sent.length, 2);
});

test('live call labels persist through navigation; evidence uses all three server lines verbatim', () => {
  for (const [line, status] of [
    ['신고 전화 연결 중', 'ringing'],
    ['신고 전화 연결됨', 'in-progress'],
    ['전화 연결 실패', 'failed'],
    ['신고 전화 종료', 'completed'],
  ]) {
    const view = presentHud({ lines: [line, '', ''] });
    assert.equal(view.hud.main, line);
    assert.equal(view.callLine, callLineFromStatus(status));
    assert.equal(view.hudKind, 'call');
  }
  const wording = ['전화 상대 질문', '건물번호 확인', '찍어도 될까요?'];
  const view = presentHud({ lines: wording, level: 'warn' });
  assert.deepEqual([view.hud.main, view.hud.l2, view.hud.l3], wording);
  assert.equal(view.hudKind, 'evidence');
  assert.equal('callLine' in view, false);
  assert.equal('callLine' in presentHud({ lines: ['다음 안내'], level: 'nav' }), false);
});

test('automatic call countdown, cancellation and dialing display the original server frames', () => {
  const hint = "취소: '취소'라고 말하기";
  for (let seconds = 10; seconds > 0; seconds--) {
    const lines = [`자동 신고 ${seconds}초`, hint, ''];
    const view = presentHud({ type: 'hud', lines, level: 'warn' });
    assert.equal(view.hudKind, 'countdown');
    assert.deepEqual([view.hud.main, view.hud.l2, view.hud.l3], lines);
  }
  const canceled = presentHud({ type: 'hud', lines: ['자동 신고 취소됨', '', ''], level: 'info' });
  assert.equal(canceled.hudKind, 'canceled');
  assert.equal(canceled.hud.main, '자동 신고 취소됨');
  const dial = presentHud({ type: 'hud', lines: ['테스트 신고 발신', '', ''], level: 'warn' });
  assert.equal(dial.hudKind, 'call');
  assert.equal(dial.hud.main, '테스트 신고 발신');
});

test('a navigation update retains both the caller question and the last confirmed call state until the server clears them', async () => {
  const { createSightSos } = await import('../examples/agent/lib/sightsos/index.js');
  let receive;
  const page = {
    data: {},
    setData(patch) {
      Object.assign(this.data, patch);
    },
  };
  const app = createSightSos({
    page,
    config: {},
    channelFactory(opts) {
      receive = opts.onMessage;
      return { stop() {} };
    },
  });
  try {
    const hud = (lines, level = 'info') => receive({ type: 'hud', lines, level });
    hud(['신고 전화 연결됨']);
    hud(['전화 상대 질문', '건물번호 확인', '찍어도 될까요?'], 'warn');
    hud(['→ 세븐일레븐 대치으뜸점', '보행자도로를 따라 56m 이동', '남은 408m'], 'nav');
    assert.equal(page.data.hud.level, 'nav');
    assert.equal(page.data.callLine, '연결됨');
    assert.equal(page.data.evidenceHint, '건물번호 확인 · 찍어도 될까요?');
    hud(['', '', '']);
    assert.equal(page.data.evidenceHint, '');
    hud(['신고 전화 종료']);
    assert.equal(page.data.callLine, '종료');
    hud(['SIGHT SOS', '대기 중', '']);
    assert.equal(page.data.callLine, '');
  } finally {
    app.stop();
  }
});
