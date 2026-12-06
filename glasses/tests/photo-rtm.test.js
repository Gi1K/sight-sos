import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import puppeteer from 'puppeteer-core';
import { createPhotoSender } from '../examples/server/photo-rtm.js';

function fixture(timeout = 50) {
  let listener;
  const calls = [];
  const client = {
    addEventListener(name, callback) {
      listener = callback;
    },
    removeEventListener(name, callback) {
      if (listener === callback) listener = undefined;
    },
    async publish(...args) {
      calls.push(args);
    },
  };
  return {
    sender: createPhotoSender(client, { agentUserId: 'agent', channel: 'channel' }, timeout),
    calls,
    receipt(uuid, publisher = 'agent', object = 'message.info', module = 'context') {
      listener?.({
        publisher,
        channelName: 'channel',
        message: JSON.stringify({ object, module, message: JSON.stringify({ uuid }) }),
      });
    },
    client,
  };
}
test('photo requires the matching context receipt from the expected agent', async () => {
  const f = fixture(200);
  const first = f.sender.publish('abc');
  assert.equal(await f.sender.publish('another'), 'busy');
  const [uid, raw, options] = f.calls[0],
    body = JSON.parse(raw);
  assert.equal(uid, 'agent');
  assert.equal(body.image_base64, 'abc');
  assert.deepEqual(options, { channelType: 'USER', customType: 'image.upload' });
  f.receipt(body.uuid, 'other');
  f.receipt('wrong');
  f.receipt(body.uuid, 'agent', 'message.info', 'other-module');
  assert.equal(await f.sender.publish('still busy'), 'busy');
  f.receipt(body.uuid);
  assert.equal(await first, 'received');
  const second = f.sender.publish('def');
  await Promise.resolve();
  const next = JSON.parse(f.calls[1][1]).uuid;
  assert.notEqual(next, body.uuid);
  f.receipt(body.uuid);
  assert.equal(await f.sender.publish('busy'), 'busy');
  f.receipt(next, 'agent', 'message.error');
  assert.equal(await second, 'rejected');
  f.sender.close();
});
test('unconfirmed uploads time out, cancel on close, and recover from publish failures', async () => {
  const f = fixture(5);
  assert.equal(await f.sender.publish('abc'), 'timeout');
  const next = f.sender.publish('def');
  f.sender.close();
  assert.equal(await next, 'unavailable');
  assert.equal(await f.sender.publish('other'), 'unavailable');
  const g = fixture(100);
  g.client.publish = async () => {
    throw Error('offline');
  };
  assert.equal(await g.sender.publish('other'), 'unavailable');
  g.sender.close();
});

const chrome =
  process.env.CHROME_BIN ||
  [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ].find(existsSync);

test(
  'Ink camera rejects an empty frame before RTM but preserves sparse bright text on a dark WebP',
  { skip: !chrome },
  async (t) => {
    const browser = await puppeteer.launch({
      headless: true,
      executablePath: chrome,
      args: process.getuid?.() === 0 ? ['--no-sandbox'] : [],
    });
    t.after(() => browser.close());
    const page = await browser.newPage();
    const source = await readFile(new URL('../examples/server/photo-rtm.js', import.meta.url));
    const results = await page.evaluate(
      async (moduleUrl) => {
        const { deliverPhoto } = await import(moduleUrl);
        const canvas = document.createElement('canvas');
        canvas.width = 720;
        canvas.height = 1280;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = 'rgb(1,1,1)';
        ctx.fillRect(0, 0, 720, 1280);
        const input = () => canvas.toDataURL('image/webp', 0.93).split(',')[1];
        const black = input();
        ctx.font = 'bold 13px sans-serif';
        ctx.fillStyle = '#fafafa';
        ctx.fillText('7359 →', 75, 100);
        const darkSign = input();
        let uploads = 0,
          jpeg = false;
        const sender = {
          async publish(encoded) {
            uploads++;
            jpeg = atob(encoded).startsWith('\xff\xd8\xff');
            return 'received';
          },
        };
        const summaries = [];
        const report = (src, sent) => summaries.push([src, sent]);
        const blank = await deliverPhoto(black, 'image/webp', sender, { report, checkDark: true });
        const afterBlank = uploads;
        const sign = await deliverPhoto(darkSign, 'image/webp', sender, {
          report,
          checkDark: true,
        });
        const old = await deliverPhoto(black, 'image/webp', sender);
        const invalid = await deliverPhoto('bm90LXdlYnA=', 'image/webp', sender, {
          checkDark: true,
        });
        return { blank, afterBlank, sign, old, invalid, uploads, jpeg, summaries };
      },
      'data:text/javascript;base64,' + source.toString('base64'),
    );
    assert.deepEqual([results.blank, results.afterBlank], ['dark', 0]);
    assert.deepEqual(
      [results.sign, results.old, results.invalid, results.uploads, results.jpeg],
      ['received', 'received', 'invalid', 2, true],
    );
    assert.equal(results.summaries.length, 2);
    assert(results.summaries[0].every((s) => s.dark && s.mean === 1 && s.nearBlackPct === 100));
    assert(results.summaries[1].every((s) => !s.dark && s.p95 <= 3 && s.nearBlackPct >= 98));
  },
);
