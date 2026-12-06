// The control channel stays available even when WHIP is idle or the browser handles audio.
import { createControlChannel } from './control.js';
import { hudView } from './hud.js';
import { takeStill, uploadPhoto } from './photo.js';

export { EMPTY_HUD, hudView } from './hud.js';
export { createControlChannel, wsUrlFor } from './control.js';

export function createSightSos({
  page,
  wx,
  config,
  channelFactory = createControlChannel,
  still = takeStill,
  upload = uploadPhoto,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
}) {
  let activeCapture;
  let activeRequest;
  const delivered = new Set();
  let stopped = false;
  const set = (patch) => {
    if (!page.unloaded && !stopped) page.setData(patch);
  };

  async function capture(msg) {
    const requestId = msg.request_id;
    if (!requestId || stopped || requestId === activeRequest) return;
    if (delivered.has(requestId)) {
      channel.captureDone(requestId, true, null);
      return;
    }
    if (activeCapture || page.photoController || page.pageHidden || page.data.closing) {
      channel.captureDone(requestId, false, 'camera busy');
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    activeCapture = controller;
    activeRequest = requestId;
    const timeout = setTimeout(() => controller.abort(), 15000);
    set({
      sosCameraOpen: true,
      captureLabel: msg.purpose === 'evidence' ? '추가 확인 촬영' : 'SOS · 촬영 중',
    });
    try {
      await sleep(700);
      if (signal.aborted) throw new Error('capture cancelled');
      // Some native camera calls never settle after a permission prompt is dismissed.
      const cancelled = new Promise((_, reject) => {
        signal.addEventListener('abort', () => reject(new Error('capture cancelled')), {
          once: true,
        });
      });
      const { bytes, capturedAt } = await Promise.race([still(wx), cancelled]);
      if (signal.aborted) throw new Error('capture cancelled');
      set({ sosCameraOpen: false });
      await Promise.race([
        upload({
          backendURL: config.backendURL,
          token: config.glassesToken,
          requestId,
          capturedAt,
          bytes,
          signal,
        }),
        cancelled,
      ]);
      if (signal.aborted) throw new Error('capture cancelled');
      delivered.add(requestId);
      if (delivered.size > 32) delivered.delete(delivered.values().next().value);
      channel.captureDone(requestId, true, null);
      // This is the same exposure. Its separate RTM receipt must not delay the card.
      void Promise.resolve()
        .then(() => page.shareCaptureWithVoice?.(bytes))
        .catch(() => {});
    } catch (error) {
      if (!stopped)
        channel.captureDone(requestId, false, signal.aborted ? 'capture cancelled' : error.message);
    } finally {
      clearTimeout(timeout);
      if (page.data.sosCameraOpen) set({ sosCameraOpen: false });
      set({ captureLabel: '' });
      activeCapture = undefined;
      activeRequest = undefined;
    }
  }

  const channel = channelFactory({
    backendURL: config.backendURL,
    token: config.glassesToken,
    onState: (link) => {
      if (link === 'closed')
        set({
          link,
          hud: hudView({ lines: ['서버 연결이 끊겼어요', '다시 연결하고 있어요'], level: 'warn' }),
        });
      else set({ link });
    },
    onMessage: (msg) => {
      if (msg.type === 'hud') set({ hud: hudView(msg) });
      else if (msg.type === 'capture') void capture(msg);
      else if (msg.type === 'hello_ack') {
        // A new connection does not establish that old navigation advice is still current.
        set({ incidentId: msg.incident_id || '', hud: hudView({}) });
        void page.syncAudioMode?.();
      }
    },
  });

  return {
    start: () => channel.start(),
    stop() {
      stopped = true;
      activeCapture?.abort();
      channel.stop();
    },
    cancelCapture: () => activeCapture?.abort(),
    sos: (source = 'key') => channel.sos(source),
    get connected() {
      return channel.connected;
    },
    _capture: capture,
  };
}
