import assert from 'node:assert/strict';
import test from 'node:test';
import { createSightSos } from '../examples/agent/lib/sightsos/index.js';

const inactive = 'CameraContext.takePhoto() is unavailable while InkView is non-interactive';
const tick = () => new Promise(setImmediate);
const shot = { bytes: new Uint8Array([255, 216, 255]), capturedAt: 123 };
const request = { type: 'capture', request_id: 'same-photo', purpose: 'initial' };

function device({ hidden = false, still, upload, sleep = async () => {} } = {}) {
  const receipts = [],
    uploads = [];
  let shutters = 0;
  const page = {
    pageHidden: hidden,
    data: {},
    setData(patch) {
      Object.assign(this.data, patch);
    },
  };
  const app = createSightSos({
    page,
    config: {},
    sleep,
    still: () => {
      shutters++;
      return still ? still(shutters) : shot;
    },
    upload: (body) => {
      uploads.push(body);
      return upload?.(body);
    },
    channelFactory: () => ({ captureDone: (...args) => receipts.push(args), stop() {} }),
  });
  return {
    app,
    page,
    receipts,
    uploads,
    shutters: () => shutters,
    show(visible) {
      page.pageHidden = !visible;
      app.setVisible(visible);
    },
  };
}

test('hidden initial/evidence requests keep their ID and wait for the page; duplicate commands and shows take one still', async () => {
  for (const purpose of ['initial', 'evidence']) {
    const d = device({ hidden: true });
    const msg = { ...request, purpose };
    const job = d.app._capture(msg);
    await d.app._capture(msg);
    assert.equal(d.page.data.captureWaiting, true);
    assert.equal(d.shutters(), 0);
    assert.deepEqual(d.receipts, []);
    d.show(true);
    d.show(true);
    await job;
    assert.deepEqual(d.receipts, [[msg.request_id, true, null]]);
    assert.equal(d.shutters(), 1);
    assert.equal(d.uploads.length, 1);
    assert.equal(d.uploads[0].requestId, msg.request_id);
    assert.equal(d.uploads[0].capturedAt, shot.capturedAt);
    assert.equal(d.page.data.captureWaiting, false);
  }
});

test('the reported InkView rejection waits without a failed receipt and retries once on show or HUD tap', async () => {
  for (const event of ['show', 'tap']) {
    const d = device({
      still(n) {
        if (n === 1) throw new Error(inactive);
        return shot;
      },
    });
    const job = d.app._capture(request);
    await tick();
    assert.equal(d.page.data.captureWaiting, true);
    assert.equal(d.page.data.sosCameraOpen, false);
    assert.deepEqual(d.receipts, []);
    if (event === 'show') d.show(true);
    else d.app.resumeCapture();
    await job;
    d.app.resumeCapture();
    assert.equal(d.shutters(), 2);
    assert.equal(d.uploads.length, 1);
    assert.deepEqual(d.receipts, [[request.request_id, true, null]]);
  }
});

test('a second non-interactive rejection is final, and show during the first shutter is not lost', async () => {
  const first = Promise.withResolvers();
  const d = device({
    still(n) {
      if (n === 1) return first.promise;
      throw new Error(inactive);
    },
  });
  const job = d.app._capture(request);
  await tick();
  d.show(false);
  d.show(true);
  first.reject(new Error(inactive));
  await job;
  d.show(true);
  assert.equal(d.shutters(), 2);
  assert.deepEqual(d.receipts, [[request.request_id, false, inactive]]);
  await d.app._capture(request);
  assert.equal(d.shutters(), 2);
  assert.deepEqual(d.receipts.at(-1), [request.request_id, false, inactive]);
  assert.equal(d.uploads.length, 0);
});

test('hiding during camera warmup waits; hiding after a successful shutter allows only its upload', async () => {
  const warmup = Promise.withResolvers(),
    receipt = Promise.withResolvers();
  const d = device({ sleep: () => warmup.promise, upload: () => receipt.promise });
  const job = d.app._capture(request);
  d.show(false);
  warmup.resolve();
  await tick();
  assert.equal(d.page.data.captureWaiting, true);
  assert.equal(d.shutters(), 0);
  d.show(true);
  await tick();
  assert.equal(d.uploads.length, 1);
  d.show(false);
  d.show(true);
  receipt.resolve();
  await job;
  assert.equal(d.shutters(), 1);
  assert.deepEqual(d.receipts, [[request.request_id, true, null]]);
});

test('timeout or unloading a hidden page discards the request before a later show', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 1000 });
  for (const [purpose, budget] of [
    ['initial', 15000],
    ['evidence', 25000],
  ]) {
    const d = device({ hidden: true });
    const job = d.app._capture({ ...request, purpose });
    t.mock.timers.tick(budget - 1);
    assert.deepEqual(d.receipts, []);
    t.mock.timers.tick(1);
    await job;
    d.show(true);
    assert.deepEqual(d.receipts, [[request.request_id, false, 'foreground wait timed out']]);
    assert.equal(d.shutters(), 0);
  }
  const d = device({ hidden: true });
  const job = d.app._capture(request);
  d.app.stop();
  await job;
  d.show(true);
  assert.equal(d.shutters(), 0);
  assert.deepEqual(d.receipts, []);
});
