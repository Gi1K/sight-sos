import assert from 'node:assert/strict';
import test from 'node:test';
import { captureInkPhoto, capturePhoto } from '../examples/agent/pages/call/photo.js';

function useCamera(t, acquire, take) {
  const media = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices');
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
  const previousCapture = Object.getOwnPropertyDescriptor(globalThis, 'ImageCapture');
  const replace = (object, key, value) =>
    Object.defineProperty(object, key, { value, configurable: true });
  replace(navigator, 'mediaDevices', { getUserMedia: acquire });
  replace(globalThis, 'window', { btoa });
  replace(
    globalThis,
    'ImageCapture',
    class {
      takePhoto = take;
    },
  );
  t.after(() => {
    for (const [object, key, original] of [
      [navigator, 'mediaDevices', media],
      [globalThis, 'window', previousWindow],
      [globalThis, 'ImageCapture', previousCapture],
    ]) {
      if (original) Object.defineProperty(object, key, original);
      else delete object[key];
    }
  });
}

test('a requested still uses video only and preserves JPEG bytes across base64 chunks', async (t) => {
  const bytes = Buffer.alloc(15001, 74);
  bytes.set([0xff, 0xd8, 0xff]);
  const track = { stop: t.mock.fn() };
  useCamera(
    t,
    async (options) => {
      assert.deepEqual(options, { video: true, audio: false });
      return { getTracks: () => [track], getVideoTracks: () => [track] };
    },
    async (settings) => {
      assert.deepEqual(settings, { mode: 'default', quality: 'normal', enableSystemPreview: true });
      return new Blob([bytes], { type: 'image/jpeg' });
    },
  );
  assert.deepEqual(Buffer.from(await capturePhoto(new AbortController().signal), 'base64'), bytes);
  assert.equal(track.stop.mock.callCount(), 1);
});

test('leaving the app while the camera opens releases the late video track', async (t) => {
  const track = { stop: t.mock.fn() };
  const acquired = Promise.withResolvers();
  useCamera(
    t,
    () => acquired.promise,
    () => assert.fail('Cancelled capture took a photo'),
  );
  const controller = new AbortController();
  const photo = capturePhoto(controller.signal);
  controller.abort();
  acquired.resolve({ getTracks: () => [track] });
  await assert.rejects(photo, /cancelled/);
  assert.equal(track.stop.mock.callCount(), 1);
});

test('the native scanner path uses high quality and validates the WebP container', async (t) => {
  useCamera(
    t,
    () => assert.fail(),
    () => assert.fail(),
  );
  const valid = Buffer.from(
    'UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoCAAIAAUAmJaQAA3AA/vz0AAA=',
    'base64',
  );
  let data = new Uint8Array(valid);
  const wx = {
    media: {
      createCameraContext: () => ({
        takePhoto(options) {
          assert.deepEqual(options, { quality: 'high', enableSystemPreview: false });
          return { data, mimeType: 'image/webp' };
        },
      }),
    },
  };
  const signal = new AbortController().signal;
  assert.deepEqual(Buffer.from(await captureInkPhoto(wx, signal), 'base64'), valid);
  for (const corrupt of [0, 4, 8, 12]) {
    data = new Uint8Array(valid);
    data[corrupt] ^= 42;
    await assert.rejects(captureInkPhoto(wx, signal), /Unsupported photo format/);
  }
  data = new Uint8Array(8 * 1024 * 1024 + 1);
  await assert.rejects(captureInkPhoto(wx, signal), /too large/);
  await assert.rejects(captureInkPhoto({ media: {} }, signal), /Rokid camera unavailable/);
});
