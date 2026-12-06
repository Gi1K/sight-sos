// SIGHT SOS 안경 ⇄ 서버 제어 채널 (docs/03_CONTRACTS.md §5, `/ws/glasses?token=…`).
// bridge에서는 같은 소켓의 바이너리 프레임으로 PCM을 전달한다. 제어 메시지만 재접속 큐에 남긴다.
// 기기 API(WebSocket, geolocation, 타이머)는 주입할 수 있게 해서 Node 테스트로 검증한다.

const RECONNECT_MS = [1000, 2000, 5000];
const GPS_INTERVAL_MS = 1000;

export function wsUrlFor(backendURL, token) {
  const base = String(backendURL || '')
    .replace(/\/+$/, '')
    .replace(/^http/, 'ws');
  return `${base}/ws/glasses?token=${encodeURIComponent(token || '')}`;
}

/**
 * @param {object} o
 * @param {string} o.backendURL  예: https://xxx.ngrok-free.dev
 * @param {string} o.token       GLASSES_TOKEN
 * @param {(msg: object) => void} o.onMessage  서버 → 안경 JSON (hello_ack, capture, hud, audio_reset, ping)
 * @param {(state: string) => void} [o.onState] 'connecting' | 'open' | 'closed' | 'stopped'
 */
export function createControlChannel({
  backendURL,
  token,
  appVersion = '0.1.0',
  onMessage = () => {},
  onAudio = () => {},
  onFix = () => {},
  onState = () => {},
  log = () => {},
  WebSocketImpl = globalThis.WebSocket,
  geolocation = globalThis.navigator && globalThis.navigator.geolocation,
  timers = { setTimeout, clearTimeout, setInterval, clearInterval },
  now = () => Date.now(),
} = {}) {
  let ws = null;
  let stopped = true;
  let attempt = 0;
  let reconnectTimer = null;
  let gpsTimer = null;
  let watchId = null;
  let fix = null;
  let sentFixTs = 0;
  const queue = [];

  function setState(s) {
    try {
      onState(s);
    } catch (e) {
      log('onState error', e);
    }
  }

  function writeFrame(frame) {
    const sock = ws;
    if (!sock || sock.readyState !== 1) return false;
    try {
      sock.send(frame);
      return true;
    } catch {
      // The radio can disconnect between readyState and send.
      ws = null;
      try {
        sock.close();
      } catch {
        /* already closed */
      }
      setState('closed');
      scheduleReconnect();
      return false;
    }
  }

  function send(obj) {
    if (writeFrame(JSON.stringify(obj))) return true;
    if (obj.type === 'sos' || obj.type === 'capture_done') queue.push(obj); // 중요한 건 다시 붙으면 보낸다
    return false;
  }

  function flush() {
    while (queue.length && writeFrame(JSON.stringify(queue[0]))) queue.shift();
  }

  function connect() {
    if (stopped) return;
    setState('connecting');
    let sock;
    try {
      sock = new WebSocketImpl(wsUrlFor(backendURL, token));
    } catch (e) {
      log('ws create failed', e);
      scheduleReconnect();
      return;
    }
    ws = sock;
    sock.binaryType = 'arraybuffer';
    sock.onopen = () => {
      if (ws !== sock) return;
      attempt = 0;
      setState('open');
      if (!writeFrame(JSON.stringify({ type: 'hello', device: 'rokid', app_version: appVersion })))
        return;
      flush();
      sentFixTs = 0; // 다시 붙으면 마지막 위치를 한 번 더 보낸다
    };
    sock.onmessage = (ev) => {
      if (ws !== sock) return;
      if (typeof ev.data !== 'string') {
        if (ev.data instanceof ArrayBuffer) onAudio(ev.data);
        return;
      }
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch (e) {
        log('bad json');
        return;
      }
      if (!msg || typeof msg.type !== 'string') return;
      try {
        onMessage(msg);
      } catch (e) {
        log('onMessage error', e);
      }
    };
    sock.onerror = () => {
      /* onclose에서 처리 */
    };
    sock.onclose = () => {
      if (ws !== sock) return;
      ws = null;
      setState('closed');
      scheduleReconnect();
    };
  }

  function scheduleReconnect() {
    if (stopped || reconnectTimer) return;
    const delay = RECONNECT_MS[Math.min(attempt, RECONNECT_MS.length - 1)];
    attempt += 1;
    reconnectTimer = timers.setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, delay);
  }

  function startGps() {
    if (typeof geolocation?.watchPosition !== 'function' || watchId != null) return;
    watchId = geolocation.watchPosition(
      (pos) => {
        const c = pos && pos.coords;
        if (!c || (c.latitude === 0 && c.longitude === 0)) {
          // The glasses can report (0, 0) with 1 m accuracy before the first fix.
          // Clear the cached fix so reconnect cannot replay an obsolete position.
          fix = null;
          onFix(fix);
          return;
        }
        fix = {
          lat: c.latitude,
          lng: c.longitude,
          accuracy_m: c.accuracy,
          ts: pos.timestamp || now(),
        };
        onFix(fix);
      },
      (err) => log('gps error', err && err.code),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 2000 },
    );
    gpsTimer = timers.setInterval(() => {
      if (fix && fix.ts !== sentFixTs && send({ type: 'gps', ...fix })) sentFixTs = fix.ts;
    }, GPS_INTERVAL_MS);
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      attempt = 0;
      connect();
      try {
        startGps();
      } catch {
        log('gps unavailable');
      }
    },
    stop() {
      stopped = true;
      if (reconnectTimer) timers.clearTimeout(reconnectTimer);
      reconnectTimer = null;
      if (gpsTimer) timers.clearInterval(gpsTimer);
      gpsTimer = null;
      if (watchId != null && geolocation) geolocation.clearWatch(watchId);
      watchId = null;
      queue.length = 0;
      fix = null;
      const sock = ws;
      ws = null;
      if (sock)
        try {
          sock.close();
        } catch (e) {
          /* 이미 닫힘 */
        }
      setState('stopped');
    },
    sendAudio(buffer) {
      // Never queue speech across a lost/slow connection.
      return ws?.readyState === 1 && !(ws.bufferedAmount > 8000) && writeFrame(buffer);
    },
    sos(source = 'key') {
      return send({ type: 'sos', source });
    },
    captureDone(requestId, ok, error = null) {
      return send({
        type: 'capture_done',
        request_id: requestId,
        ok: !!ok,
        error: error ? String(error).slice(0, 120) : null,
      });
    },
    log(msg) {
      return send({ type: 'log', msg: String(msg).slice(0, 200) });
    },
    get connected() {
      return !!(ws && ws.readyState === 1);
    },
    get lastFix() {
      return fix;
    },
  };
}
