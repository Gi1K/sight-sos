// The control channel stays available even when WHIP is idle or the browser handles audio.
import { createControlChannel } from './control.js';
import { createBridgeAudio } from './bridge-audio.js';
import { hudView, presentHud } from './hud.js';
import { takeStill, uploadPhoto } from './photo.js';

export { EMPTY_HUD, hudView } from './hud.js';
export { createControlChannel, wsUrlFor } from './control.js';

export function createSightSos({
  page,
  wx,
  config,
  makePlayer,
  onHud = () => {},
  onFix = () => {},
  channelFactory = createControlChannel,
  still = takeStill,
  upload = uploadPhoto,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
}) {
  let activeCapture;
  let activeRequest;
  let visible = !page.pageHidden;
  let showVersion = 0;
  let resumeCapture;
  let evidenceTimer;
  const receipts = new Map();
  let stopped = false;
  const set = (patch) => {
    if (!page.unloaded && !stopped) page.setData(patch);
  };

  const audio = createBridgeAudio({
    makePlayer,
    send: (buffer) => channel.sendAudio(buffer),
    update: set,
  });

  function finishCapture(id, error) {
    receipts.set(id, error);
    if (receipts.size > 32) receipts.delete(receipts.keys().next().value);
    channel.captureDone(id, error == null, error);
  }

  async function capture(msg) {
    const requestId = msg.request_id;
    if (!requestId || stopped || requestId === activeRequest) return;
    if (receipts.has(requestId)) {
      const error = receipts.get(requestId);
      channel.captureDone(requestId, error == null, error);
      return;
    }
    if (activeCapture || page.photoController || page.data.closing) {
      channel.captureDone(requestId, false, 'camera busy');
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    activeCapture = controller;
    activeRequest = requestId;
    // Keep a single deadline across the foreground wait, shutter and upload.
    const budget = msg.purpose === 'evidence' ? 25000 : 15000;
    const deadline = Date.now() + budget;
    const timeout = setTimeout(() => controller.abort(), budget);
    const cancelled = new Promise((_, reject) => {
      signal.addEventListener('abort', () => reject(new Error('capture cancelled')), {
        once: true,
      });
    });
    const checkDeadline = () => {
      // Background pages can resume before their overdue timer has run.
      if (signal.aborted || Date.now() >= deadline) throw new Error('capture cancelled');
    };

    async function waitForForeground() {
      const opened = new Promise((resolve) => {
        resumeCapture = resolve;
      });
      set({ sosCameraOpen: false, captureWaiting: true });
      try {
        await Promise.race([opened, cancelled]);
      } finally {
        resumeCapture = undefined;
      }
    }

    async function takeInForeground() {
      let retryUsed = false;
      for (;;) {
        checkDeadline();
        if (!visible || page.pageHidden) {
          await waitForForeground();
          continue;
        }
        if (page.photoController || page.data.closing) throw new Error('camera busy');
        const version = showVersion;
        set({
          sosCameraOpen: true,
          captureWaiting: false,
          captureLabel: msg.purpose === 'evidence' ? '추가 확인 촬영' : 'SOS · 촬영 중',
        });
        await Promise.race([sleep(700), cancelled]);
        checkDeadline();
        if (!visible || page.pageHidden || version !== showVersion) continue;
        try {
          return await Promise.race([still(wx), cancelled]);
        } catch (error) {
          const reason = String(error?.message || error?.errMsg || error);
          if (signal.aborted || retryUsed || !/InkView is non-interactive/i.test(reason))
            throw error;
          retryUsed = true;
          // onShow can arrive before the host settles the failed shutter.
          if (!visible || version === showVersion) await waitForForeground();
        }
      }
    }

    try {
      const { bytes, capturedAt } = await takeInForeground();
      checkDeadline();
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
      finishCapture(requestId, null);
      // This is the same exposure. Its separate RTM receipt must not delay the card.
      void Promise.resolve()
        .then(() => page.shareCaptureWithVoice?.(bytes))
        .catch(() => {});
    } catch (error) {
      if (!stopped) {
        const reason =
          page.data.captureWaiting && Date.now() >= deadline
            ? 'foreground wait timed out'
            : signal.aborted
              ? 'capture cancelled'
              : String(error?.message || error?.errMsg || error);
        finishCapture(requestId, reason);
      }
    } finally {
      clearTimeout(timeout);
      if (page.data.sosCameraOpen) set({ sosCameraOpen: false });
      set({ captureLabel: '', captureWaiting: false });
      activeCapture = undefined;
      activeRequest = undefined;
    }
  }

  function cancelEvidenceTimer() {
    if (evidenceTimer != null) clearTimeout(evidenceTimer);
    evidenceTimer = null;
  }

  const channel = channelFactory({
    backendURL: config.backendURL,
    token: config.glassesToken,
    onAudio: (buffer) => audio.receive(buffer),
    onFix,
    onState: (link) => {
      if (link === 'closed') {
        page.modeRequest?.abort();
        onHud(null);
        audio.setMode(null);
        cancelEvidenceTimer();
        set({
          link,
          hudKind: '',
          evidenceHint: '',
          callLine: '',
          hud: hudView({ lines: ['서버 연결이 끊겼어요', '다시 연결하고 있어요'], level: 'warn' }),
        });
      } else set({ link });
    },
    onMessage: (msg) => {
      if (msg.type === 'hud') {
        const patch = presentHud(msg);
        if (patch.hudKind === 'evidence') {
          cancelEvidenceTimer();
          page.evidenceRevision = (page.evidenceRevision || 0) + 1;
          patch.evidenceHint = [patch.hud.l2, patch.hud.l3].filter(Boolean).join(' · ');
          // Expiry does not emit a blank HUD. Ask the server whether consent is still pending.
          evidenceTimer = setTimeout(() => {
            evidenceTimer = null;
            void page.syncAudioMode?.();
          }, 60500);
        } else if (
          patch.hudKind === 'standby' ||
          !(patch.hud.main || patch.hud.l2 || patch.hud.l3)
        ) {
          cancelEvidenceTimer();
          patch.evidenceHint = '';
        }
        if (patch.callLine !== undefined) page.callRevision = (page.callRevision || 0) + 1;
        if (patch.hudKind === 'standby' && page.data.callLine) {
          patch.callLine = '';
          void page.syncAudioMode?.();
        }
        set(patch);
        onHud(patch.hud);
      } else if (msg.type === 'audio_reset') audio.resetOutput();
      else if (msg.type === 'capture') {
        if (msg.purpose === 'evidence') {
          cancelEvidenceTimer();
          set({ evidenceHint: '' });
        }
        void capture(msg);
      } else if (msg.type === 'hello_ack') {
        onHud(null);
        // A new connection does not establish that old navigation advice is still current.
        cancelEvidenceTimer();
        set({
          incidentId: msg.incident_id || '',
          hud: hudView({}),
          hudKind: '',
          callLine: '',
          evidenceHint: '',
        });
        void page.syncAudioMode?.();
      }
    },
  });

  return {
    start: () => channel.start(),
    stop() {
      stopped = true;
      cancelEvidenceTimer();
      audio.setVisible(false);
      activeCapture?.abort();
      channel.stop();
    },
    setAudioMode: (mode) => audio.setMode(mode),
    setVisible(value) {
      visible = value;
      if (visible) {
        showVersion++;
        resumeCapture?.();
      }
      audio.setVisible(value);
    },
    resumeCapture: () => {
      if (visible && !page.pageHidden) resumeCapture?.();
    },
    toggleMic: () => {
      if (channel.connected) return audio.toggleMic();
    },
    cancelCapture: () => activeCapture?.abort(),
    sos: (source = 'key') => channel.sos(source),
    get lastFix() {
      return channel.lastFix;
    },
    get connected() {
      return channel.connected;
    },
    _capture: capture,
  };
}
