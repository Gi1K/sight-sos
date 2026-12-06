import assert from 'node:assert/strict';
import test from 'node:test';
import { createAgoraAgentFactory } from '../examples/server/agora.js';
import { createSessionService } from '../examples/server/sessions.js';
import { createSightSosApi } from '../examples/server/sight-sos.js';
import { createCallTools } from '../examples/agent/pages/call/tools.js';
import { toolDefinitions } from '../src/tool-schema.js';

function harness(t, { rejectRegistration = false, refuseConfig = false } = {}) {
  const trace = [];
  const logs = [];
  const uploads = [];
  const credentials = { appId: '1'.repeat(32), certificate: '2'.repeat(32) };
  const api = createSightSosApi('private-device-token');
  const cloudTool = {
    type: 'function',
    function: { name: 'startSOS', parameters: { type: 'object', properties: {} } },
    execution: { mode: 'sync' },
    server: {
      method: 'POST',
      url: 'https://example.test/tools/a/startSOS',
      headers: { 'X-Tool-Secret': 'private-tools' },
      body: { id: '{{tool_call_id}}', name: 'startSOS' },
    },
  };
  const config = {
    asr: { vendor: 'openai', language: 'ko-KR', params: { api_key: 'private-asr' } },
    llm: {
      url: 'https://example.test/chat/completions',
      api_key: 'private-llm',
      system_messages: [{ role: 'system', content: '착용자를 도와주세요.' }],
      greeting_message: '어떤 도움이 필요하세요?',
      params: { model: 'gpt-4.1' },
      max_history: 12,
    },
    tts: { vendor: 'openai', params: { api_key: 'private-tts', voice: 'marin' } },
    tools: [cloudTool],
  };
  let join, registered;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const path = new URL(url).pathname;
    const step = path.split('/').at(-1);
    trace.push(step);
    if (new URL(url).origin === 'http://127.0.0.1:8000') {
      assert.equal(options.headers['X-Glasses-Token'], 'private-device-token');
      assert.equal(options.headers['ngrok-skip-browser-warning'], '1');
    }
    if (step === 'agent-a-config')
      return Response.json(config, { status: refuseConfig ? 503 : 200 });
    if (step === 'join') {
      join = JSON.parse(options.body);
      return Response.json({ agent_id: 'agent-test' });
    }
    if (step === 'register') {
      registered = JSON.parse(options.body);
      return Response.json({ ok: !rejectRegistration }, { status: rejectRegistration ? 503 : 200 });
    }
    if (step === 'photo') {
      uploads.push(options.body);
      return Response.json({ ok: true });
    }
    if (step === 'leave') return Response.json({});
    throw new Error('unexpected request');
  });
  const log = (event, data) => logs.push(JSON.stringify({ event, data }));
  const voiceImages = [];
  const sessions = createSessionService({
    ...credentials,
    baseURL: 'https://whip.example.test',
    toolsPublicURL: 'https://example.test',
    maxSessions: 1,
    log,
    sightSos: api,
    createAgent: createAgoraAgentFactory({
      ...credentials,
      useSightSos: true,
      enableRtm: true,
      log,
    }),
    captionBrowser: {
      subscribe(_account, observer) {
        observer.onState('connected');
        return {
          ready: Promise.resolve(),
          close: async () => {},
          sendPhoto: async (image) => {
            voiceImages.push(image);
            return 'received';
          },
        };
      },
    },
  });
  const localTools = toolDefinitions(createCallTools(() => {}));
  const session = sessions.createSession('wearer', { tools: localTools, captionMode: 'relay' });
  t.after(() => sessions.close());
  return {
    trace,
    logs,
    uploads,
    config,
    localTools,
    sessions,
    session,
    voiceImages,
    join: () => join,
    registration: () => registered,
  };
}

test('WHIP loads current Korean config, appends tools and registers once after the Agora join', async (t) => {
  const h = harness(t);
  assert.throws(() => h.sessions.createSession('second'), { code: 'SESSION_LIMIT' });
  const { id, whip, rtm } = h.session;
  assert.deepEqual([whip.channel, whip.uid, rtm.agentUserId], ['sos-glasses', '8001', '1000']);
  await Promise.all([h.sessions.startAgent(id, 'wearer'), h.sessions.startAgent(id, 'wearer')]);
  assert.deepEqual(h.trace, ['agent-a-config', 'join', 'register']);
  const join = h.join();
  assert.equal(join.preset, undefined);
  assert.equal(join.pipeline_id, undefined);
  const { llm, asr, tts, advanced_features, enable_string_uid } = join.properties;
  assert.equal(enable_string_uid, true);
  assert.equal(advanced_features.enable_tools, true);
  assert.equal(advanced_features.enable_rtm, true);
  assert.deepEqual(asr, h.config.asr);
  assert.deepEqual(tts, h.config.tts);
  assert.deepEqual(llm.system_messages, h.config.llm.system_messages);
  assert.equal(llm.api_key, h.config.llm.api_key);
  assert.equal(llm.greeting_message, h.config.llm.greeting_message);
  assert.deepEqual(llm.input_modalities, ['text', 'image']);
  assert.deepEqual(
    llm.tools.map((tool) => tool.function.name),
    [...h.localTools.map((tool) => tool.name), 'startSOS'],
  );
  assert.deepEqual(llm.tools.at(-1), h.config.tools[0]);
  assert.deepEqual(h.registration(), {
    agent_id: 'agent-test',
    channel: 'sos-glasses',
    agent_uid: '1000',
  });
  assert.doesNotMatch(h.logs.join(' '), /private-|도와주세요/);
  await h.sessions.stopSession(id, 'wearer');
  assert.equal(h.trace.at(-1), 'leave');
});

test('a failed config fetch cannot start an English session and a failed registration releases the joined agent', async (t) => {
  for (const mode of ['refuseConfig', 'rejectRegistration'])
    await t.test(mode, async (t) => {
      const h = harness(t, { [mode]: true });
      await assert.rejects(h.sessions.startAgent(h.session.id, 'wearer'), {
        code: 'AGENT_START_FAILED',
      });
      await h.sessions.stopSession(h.session.id, 'wearer');
      assert.deepEqual(
        h.trace,
        mode === 'refuseConfig'
          ? ['agent-a-config']
          : ['agent-a-config', 'join', 'register', 'leave'],
      );
    });
});

test('manual shutter bytes and device time reach both RTM and multipart photo, auto copy only goes to RTM', async (t) => {
  const h = harness(t);
  const { id } = h.session;
  await h.sessions.startAgent(id, 'wearer');
  const bytes = Buffer.from([255, 216, 255, 224, 1, 2]);
  const image = bytes.toString('base64');
  for (const at of [1670000001000, undefined])
    await h.sessions.sendPhoto(id, 'wearer', image, '1.0.10/ink-camera', at);
  assert.deepEqual(h.voiceImages, [image, image]);
  assert.equal(h.uploads.length, 1);
  const [form] = h.uploads;
  assert.equal(form.get('source'), 'rokid_camera');
  assert.equal(form.get('captured_at'), '1670000001000');
  assert.ok(form.get('request_id'));
  assert.equal(form.get('file').type, 'image/jpeg');
  assert.deepEqual(Buffer.from(await form.get('file').arrayBuffer()), bytes);
});
