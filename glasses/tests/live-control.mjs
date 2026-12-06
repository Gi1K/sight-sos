// Exercise the shipped glasses module against the lead server (no camera on the Mac).
// Run from the project root: uv run python glasses/scripts/sight_sos.py control-smoke
import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import { createSightSos, createControlChannel } from '../examples/agent/lib/sightsos/index.js';

const base = 'http://127.0.0.1:8000';
const state = async () => {
  const response = await fetch(base + '/api/state', { signal: AbortSignal.timeout(3000) });
  assert.equal(response.status, 200);
  return response.json();
};
const before = await state();
if (before.glasses_connected || before.incident)
  throw new Error(
    'Another glasses connection or incident is active. Coordinate a fresh run with lead.',
  );

let receivedAck = false;
let requestId;
const hud = [];
const page = {
  data: {},
  setData(patch) {
    Object.assign(this.data, patch);
    if (patch.hud?.main) hud.push(patch.hud);
  },
};
const glasses = createSightSos({
  page,
  config: { backendURL: base, glassesToken: process.env.GLASSES_TOKEN },
  channelFactory(options) {
    return createControlChannel({
      ...options,
      onMessage(message) {
        options.onMessage(message);
        if (message.type === 'hello_ack' && !receivedAck) {
          receivedAck = true;
          assert.equal(message.incident_id, null);
          glasses.sos('key');
        }
        if (message.type === 'capture') {
          assert.equal(message.purpose, 'initial');
          requestId = message.request_id;
        }
      },
    });
  },
});

try {
  glasses.start();
  const deadline = Date.now() + 16000;
  let result;
  while (Date.now() < deadline) {
    await delay(200);
    if (!requestId || !hud.length) continue;
    result = await state();
    if (result.incident?.capture_status === 'failed' && hud.at(-1)?.main === result.hud?.lines[0])
      break;
  }
  assert.equal(receivedAck, true);
  assert.ok(requestId);
  assert.ok(hud.some((frame) => frame.level === 'warn' && /^SOS (시작|started)$/.test(frame.main)));
  assert.equal(result?.incident?.capture_request_id, requestId);
  assert.equal(result?.incident?.trigger, 'key');
  const last = hud.at(-1);
  assert.deepEqual([last.main, last.l2, last.l3], result.hud.lines);
  assert.equal(result?.incident?.capture_status, 'failed');
  console.log(
    JSON.stringify({
      hello_ack: receivedAck,
      request_id: requestId,
      incident: result.incident.incident_id,
      capture_status: result.incident.capture_status,
      hud,
    }),
  );
} finally {
  glasses.stop();
}
