// Optional runtime check: INK_WEB_DIST=/absolute/path/to/ink-web/dist npm run test:ink
// Uses an isolated headless browser and a virtual microphone. No Agora/cloud requests are sent.
import { spawn } from 'node:child_process';
import { checkActionLabels, checkCallExit, localCallTransport } from './ink-action-labels.js';
import { existsSync } from 'node:fs';
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const ink = process.env.INK_WEB_DIST;
const binary =
  process.env.CHROME_BIN ||
  [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ].find(existsSync);
if (!ink || !existsSync(path.join(ink, 'index.js')))
  throw new Error('Set INK_WEB_DIST to a built Ink Web SDK containing WHIP support.');
if (!binary) throw new Error('Set CHROME_BIN to Chrome/Chromium.');
if (!existsSync(path.join(root, 'examples/agent/lib/agora-aiui/rtm-vendor.js')))
  throw new Error('Run npm run example:prepare before the Ink runtime check.');
const files = {};
async function collect(directory, prefix = '') {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    if (['node_modules', '.aix', 'configuration.local.js'].includes(entry.name)) continue;
    const key = `${prefix}${entry.name}`;
    if (entry.isDirectory()) await collect(path.join(directory, entry.name), `${key}/`);
    else files[key] = await readFile(path.join(directory, entry.name), 'utf8');
  }
}
await collect(path.join(root, 'examples/agent'));
// Render a server HUD in the reference-sized view without connecting to a real incident.
const navFrame = process.env.INK_HUD_FRAME
  ? JSON.parse(await readFile(process.env.INK_HUD_FRAME, 'utf8'))
  : {
      type: 'hud',
      level: 'nav',
      lines: ['→ 세븐일레븐 대치으뜸점', '보행자도로를 따라 56m 이동', '남은 408m'],
    };
const captionPreview = process.env.INK_WEARER_CAPTION;
const captionTransport =
  captionPreview &&
  localCallTransport.replace(
    'getCaptions() { return new Promise(() => {}); }',
    `getCaptions({after}) { return after ? new Promise(() => {}) : Promise.resolve({revision:1,status:'connected',messages:[{id:'assistant:1',role:'assistant',text:${JSON.stringify(captionPreview)},status:'final'}]}); }`,
  );
const navPreview = {
  'configuration.js':
    "export default { backendURL: 'PREVIEW_ORIGIN', glassesToken: 'preview', authorization: () => '' };",
  'lib/sightsos/control.js': `
    export function wsUrlFor() { return ''; }
    export function createControlChannel({onState, onMessage}) {
      return { start() {
        onState('open');
        for (const frame of ${JSON.stringify(Array.isArray(navFrame) ? navFrame : [navFrame])}) onMessage(frame);
      }, stop() {} };
    }`,
};
const probe = `
import { createAgoraVoiceSession } from '../../lib/agora-aiui/voice.js';
export default {
  onLoad() { this.postMessage({ ready: true }); },
  async run() {
    try {
    const captured = [];
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (options) => {
      const stream = await original(options); captured.push(stream); return stream;
    };
    const voice = createAgoraVoiceSession({ connection: {
      baseURL: 'https://whip.example.test', channel: 'runtime-probe', uid: 'aiui-runtime-probe',
      token: () => { throw new Error('Intentional pre-network cancellation.'); },
    }, timeout: 10000 });
    voice.addEventListener('statechange', () => this.postMessage({ progress: voice.getState() }));
    const watchdog = setTimeout(() => this.postMessage({ passed: false, error: 'Probe watchdog', state: voice.getState() }), 18000);
    try {
      let code;
      try { await voice.start(); } catch (error) { code = error.code; }
      const cleanup = await voice.stop();
      if (code !== 'MEDIA') throw new Error('Unexpected failure stage: ' + code);
      if (captured.length !== 1) throw new Error('Expected one real virtual-microphone capture.');
      if (captured[0].getTracks().some((track) => track.readyState !== 'ended')) throw new Error('Capture leaked.');
      if (cleanup.audio !== 'complete' || cleanup.media !== 'complete') throw new Error('Incomplete cleanup.');
      this.postMessage({ passed: true, runtime: 'Ink QuickJS/Wasm', captured: 1, state: voice.getState() });
    } catch (error) { this.postMessage({ passed: false, error: String(error), state: voice.getState() }); }
    finally { clearTimeout(watchdog); }
    } catch (error) { this.postMessage({ passed:false,error:String(error),stack:error.stack }); }
  },
};`;
files['pages/probe/index.ink'] =
  `<script setup>${probe}</script><page><view style="width: 200px; height: 100px;" bindtap="run"><text>Run runtime check</text></view></page>`;
const bridgeOrigin = process.env.INK_BRIDGE_URL;
if (bridgeOrigin) {
  if (new URL(bridgeOrigin).hostname !== '127.0.0.1' || new URL(bridgeOrigin).port === '8000')
    throw new Error('Use a private loopback port for the bridge test.');
  files['pages/probe/index.ink'] = await readFile(
    path.join(root, 'tests/ink/bridge-probe.ink'),
    'utf8',
  );
  files['pages/probe/bridge-config.js'] =
    'export default ' + JSON.stringify({ backendURL: bridgeOrigin, glassesToken: 'ws1-loopback' });
}
const manifest = JSON.parse(files['app.json']);
manifest.pages.push('pages/probe/index');
files['app.json'] = JSON.stringify(manifest);
const html = `<!doctype html><html><meta charset="utf-8"><style>body{margin:16px;background:#111;color:white;font:14px sans-serif}canvas{display:block;margin:16px 0}pre{max-width:900px;white-space:pre-wrap}</style>
<canvas id="color" width="448" height="170"></canvas><canvas id="green" width="448" height="170"></canvas><canvas id="large" width="480" height="352"></canvas><canvas id="probe" width="200" height="100"></canvas><pre id="result">Running…</pre>
<script type="module">
import { createInkView } from '/ink/index.js';
try {
const files = await (await fetch('/bundle')).json();
if (${Boolean(bridgeOrigin)}) {
  // An isolated 640 Hz browser MediaStream makes rate and PCM checks deterministic.
  navigator.mediaDevices.getUserMedia = async () => {
    const ctx = new AudioContext({ sampleRate: 48000 });
    const dest = ctx.createMediaStreamDestination();
    const source = ctx.createOscillator();
    source.frequency.value = 640;
    source.connect(dest); source.start(); await ctx.resume();
    return dest.stream;
  };
}
const views = [];
for (const [id,width,height,themeName] of [['color',448,170,'yodaos-sprite-color'],['green',448,170,'yodaos-sprite-greenonly'],['large',480,352,'yodaos-sprite-greenonly']]) {
  const view = await createInkView({ canvas: document.getElementById(id), width, height, themeName,
    scriptExecution: { timeoutMs: 10000 } });
  const bundle = id === 'green' ? {...files, 'lib/agora-aiui/voice.js': ${JSON.stringify(localCallTransport)}} :
    id === 'large' ? {...files, 'configuration.js': ${JSON.stringify(navPreview['configuration.js'])}.replace('PREVIEW_ORIGIN',location.origin), 'lib/sightsos/control.js': ${JSON.stringify(navPreview['lib/sightsos/control.js'])}} : files;
  if (id === 'large' && ${Boolean(captionPreview)}) bundle['lib/agora-aiui/voice.js'] = ${JSON.stringify(captionTransport || '')};
  view.startRendering(); view.openBundle({appId:'sdk-example-'+id,files:bundle}); views.push(view);
}
const probe = await createInkView({canvas:document.getElementById('probe'),width:200,height:100,permissionChecks:true,permissionRequests:true,
 hostCapabilities:{permissions:{request:({permissions})=>permissions.map(name=>({name,granted:true}))}},
 onMessage(event){(window.probeMessages ||= []).push(event.data);if(event.data.ready) window.probeReady=true;if('passed' in event.data) window.testResult=event.data;document.getElementById('result').textContent=JSON.stringify(event.data,null,2);}
});
probe.startRendering(); probe.openBundle({appId:'sdk-runtime-probe',files,initialPage:'pages/probe/index',hostOptions:{initialTarget:'_blank',initialFocus:'focus'}});
window.views=[...views,probe];
window.checkActionLabels=()=> (${checkActionLabels.toString()})(views[1],document.getElementById('green'));
window.checkCallExit=()=> (${checkCallExit.toString()})(views[1]);
window.runProbe=()=>{probe.dispatchPointer('pointerdown',50,50,1);probe.dispatchPointer('pointerup',50,50,1);};
} catch(error) { window.testResult={passed:false,error:String(error),stack:error.stack}; }
</script></html>`;
const mime = { '.js': 'text/javascript', '.wasm': 'application/wasm', '.json': 'application/json' };
const server = createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (url.pathname === '/') {
      response.setHeader('Content-Type', 'text/html');
      response.end(html);
      return;
    }
    if (url.pathname === '/api/state') {
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify({ settings: { glasses_audio: 'whip' }, incident: null }));
      return;
    }
    if (url.pathname === '/bundle') {
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify(files));
      return;
    }
    if (!url.pathname.startsWith('/ink/')) throw new Error('Unknown resource.');
    const local = path.resolve(ink, decodeURIComponent(url.pathname.slice(5)));
    if (!local.startsWith(`${path.resolve(ink)}${path.sep}`)) throw new Error('Invalid resource.');
    response.setHeader('Content-Type', mime[path.extname(local)] || 'application/octet-stream');
    response.end(await readFile(local));
  } catch {
    response.writeHead(404);
    response.end();
  }
});
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const profile = await mkdtemp(path.join(os.tmpdir(), 'agora-aiui-runtime-'));
const chrome = spawn(
  binary,
  [
    '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
    '--autoplay-policy=no-user-gesture-required',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    'about:blank',
  ],
  { stdio: 'ignore' },
);
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let socket;
try {
  let port;
  for (let i = 0; i < 100; i++) {
    try {
      port = Number(
        (await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0],
      );
      break;
    } catch {
      await delay(100);
    }
  }
  if (!port) throw new Error('Chrome startup failed.');
  const target = await (
    await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })
  ).json();
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true });
    socket.addEventListener('error', reject, { once: true });
  });
  let sequence = 0;
  const pending = new Map();
  const exceptions = [];
  const logs = [];
  socket.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) {
      const pair = pending.get(message.id);
      pending.delete(message.id);
      if (pair) {
        if (message.error) pair.reject(new Error(JSON.stringify(message.error)));
        else pair.resolve(message.result);
      }
    } else if (message.method === 'Runtime.exceptionThrown')
      exceptions.push(message.params.exceptionDetails);
    else if (message.method === 'Runtime.consoleAPICalled')
      logs.push(message.params.args.map((arg) => arg.value ?? arg.description).join(' '));
  });
  const call = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  await call('Runtime.enable');
  await call('Page.enable');
  await call('Emulation.setDeviceMetricsOverride', {
    width: 1000,
    height: 1100,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await call('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/` });
  let result;
  let activated = false;
  for (let i = 0; i < 150; i++) {
    await delay(200);
    if (!activated) {
      const activation = await call('Runtime.evaluate', {
        expression: 'window.probeReady && (window.runProbe(), true)',
        userGesture: true,
        returnByValue: true,
      });
      activated = activation.result?.value === true;
    }
    const state = await call('Runtime.evaluate', {
      expression: 'window.testResult || null',
      returnByValue: true,
    });
    result = state.result?.value;
    if (result) break;
  }
  console.log(
    JSON.stringify(
      {
        result,
        exceptions,
        messages: result?.passed
          ? []
          : (
              await call('Runtime.evaluate', {
                expression: 'window.probeMessages',
                returnByValue: true,
              })
            ).result?.value,
        logs: result?.passed ? [] : logs.slice(-25),
      },
      null,
      2,
    ),
  );
  if (captionPreview) {
    await call('Runtime.evaluate', {
      expression:
        "window.views[2].dispatchInput('keydown','Enter'); window.views[2].dispatchInput('keyup','Enter'); true",
      userGesture: true,
    });
    await delay(3800);
  }
  if (process.env.INK_HUD_SCREENSHOT) {
    const capture = await call('Runtime.evaluate', {
      expression: "document.getElementById('large').getBoundingClientRect().toJSON()",
      returnByValue: true,
    });
    const { x, y, width, height } = capture.result.value;
    const shot = await call('Page.captureScreenshot', {
      format: 'png',
      clip: { x, y, width, height, scale: 1 },
    });
    await writeFile(process.env.INK_HUD_SCREENSHOT, Buffer.from(shot.data, 'base64'));
  }
  if (process.env.INK_TEST_SCREENSHOT) {
    await delay(300);
    const screenshot = await call('Page.captureScreenshot', { format: 'png' });
    await writeFile(process.env.INK_TEST_SCREENSHOT, Buffer.from(screenshot.data, 'base64'));
  }
  if (!result?.passed || exceptions.length) process.exitCode = 1;
  if (result?.passed) {
    const controls = await call('Runtime.evaluate', {
      expression:
        '(async () => ({labels: await window.checkActionLabels(), exit: await window.checkCallExit()}))()',
      awaitPromise: true,
      returnByValue: true,
    });
    if (controls.exceptionDetails)
      throw new Error(
        controls.exceptionDetails.exception?.description || controls.exceptionDetails.text,
      );
    console.log('Green-only call controls', controls.result.value);
  }
} finally {
  socket?.close();
  chrome.kill('SIGTERM');
  server.closeAllConnections();
  server.close();
  await delay(300);
  await rm(profile, { recursive: true, force: true });
}
