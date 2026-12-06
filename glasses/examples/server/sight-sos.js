import { ServiceError } from './errors.js';

export function createSightSosApi(token, baseURL = 'http://127.0.0.1:8000') {
  async function request(path, options = {}) {
    const response = await fetch(new URL(path, baseURL), {
      ...options,
      redirect: 'error',
      signal: AbortSignal.timeout(8000),
      headers: {
        'X-Glasses-Token': token,
        'ngrok-skip-browser-warning': '1',
        ...options.headers,
      },
    });
    if (!response.ok) throw new ServiceError(response.status, 'SIGHT_SOS_REQUEST_FAILED');
    return response.json();
  }
  return {
    async agentConfig() {
      const config = await request('/api/agent-a-config');
      if (!config?.asr || !config.llm || !config.tts || !Array.isArray(config.tools))
        throw new ServiceError(502, 'INVALID_AGENT_CONFIG');
      return config;
    },
    async register(agent_id, channel, agent_uid) {
      const result = await request('/api/agent-a/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ agent_id, channel, agent_uid }),
      });
      if (result?.ok !== true) throw new ServiceError(502, 'AGENT_REGISTRATION_FAILED');
    },
    async uploadPhoto(bytes, type, requestId, capturedAt) {
      const form = new FormData();
      const ext = type.split('/')[1];
      form.set('file', new Blob([bytes], { type }), 'photo.' + ext);
      form.set('request_id', requestId);
      form.set('captured_at', String(capturedAt));
      form.set('source', 'rokid_camera');
      const result = await request('/api/photo', { method: 'POST', body: form });
      if (result?.ok !== true) throw new ServiceError(502, 'PHOTO_UPLOAD_FAILED');
    },
  };
}
