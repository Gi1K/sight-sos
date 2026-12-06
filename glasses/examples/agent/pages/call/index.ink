<script def>
{ "navigationBarTitleText": "SIGHT SOS" }
</script>
<script setup>
  import { createAgoraVoiceSession, createHttpVoiceBackend } from '../../lib/agora-aiui/voice.js';
  import { getCallCopy } from './copy.js';
  import { createCallTools } from './tools.js';
  import wx from 'wx';
  import { AudioContext } from 'audio';
  import { createPcmPlayer } from '../../lib/sightsos/bridge-audio.js';
  import { createRouteMap } from '../../lib/sightsos/route-map.js';
  import { callLineFromStatus } from '../../lib/sightsos/hud.js';
  import { createSightSos } from '../../lib/sightsos/index.js';
  import { captureInkPhoto, capturePhoto, encodePhoto } from './photo.js';
  import configuration from '../../configuration.js';
  import { changedFields, createCaptionReader, presentCall } from './presentation.js';

  const copy = getCallCopy('sight-sos');

  // Give the mounted camera a short warm-up before asking the native context for one still.
  function waitForCamera(signal) {
    return new Promise((resolve) => {
      const cancel = () => {
        clearTimeout(timer);
        resolve(false);
      };
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', cancel);
        resolve(true);
      }, 700);
      signal.addEventListener('abort', cancel, { once: true });
    });
  }

  export default {
    data: {
      ...presentCall({}, false, {}, 'sight-sos'),
      copy,
      hud: { main: '', l2: '', l3: '', level: 'info', turn: null }, turnSize: 110, turnDim: false,
      link: 'connecting', incidentId: '', captureLabel: '', captureWaiting: false, sosCameraOpen: false, audioMode: configuration.glassesToken ? 'checking' : 'whip',
      miniMap: null, hudKind: '', callLine: '', evidenceHint: '', bridgeMic: 'off', bridgePlaybackIssue: false,
      photoFirstTrial: configuration.photoFirstTrial === true,
      inkCamera: configuration.cameraCapture === 'ink-camera' && !configuration.photoFirstTrial,
      cameraOpen: false,
      closing: false,
      trialStartLabel: '사진 찍고 대화',
      micMuted: false,
      micSuppressed: false,
      speakerMuted: false,
      clock: '00:00',
      pressed: '',
      captionSpeaker: '',
      captionLines: [],
      readingCaptions: false,
      controlFocus: 'photo',
      voiceFocus: 'end',
      captionPage: 0,
      captionTotal: 0,
      captionFollowing: true,
      reviewAfterCall: false,
      captionStatus: '',
      photoReady: false,
      photoBusy: false,
      photoStatus: '',
    },
    onLoad() {
      this.unloaded = false;
      this.readWindowInfo();
      this.nextStartAt = 0;
      this.nextControlAt = 0;
      this.readerClock = setInterval(() => {
        if (this.unloaded || this.pageHidden) return;
        const now = Date.now();
        if (this.photoNoticeUntil && now >= this.photoNoticeUntil) {
          this.photoNoticeUntil = 0;
          if (!this.data.photoBusy) this.setData({ photoStatus: '' });
        }
        if ((this.data.canControl || this.data.reviewAfterCall) && !this.data.cameraOpen && this.reader) this.renderCaptions(now);
      }, 100);
      if (configuration.glassesToken) {
        this.routeMap = createRouteMap({
          backendURL: configuration.backendURL,
          setMap: miniMap => { if (!this.unloaded) this.setData({ miniMap }); },
        });
        this.sightsos = createSightSos({ page: this, wx, config: configuration,
          onHud: hud => this.refreshMiniMap(hud),
          onFix: fix => this.routeMap.follow(fix),
          makePlayer: () => createPcmPlayer(new AudioContext()),
        });
        void this.syncAudioMode();
        this.sightsos.start();
      }
      this.backend = createHttpVoiceBackend({
        baseURL: configuration.backendURL,
        allowPrivateHttp: true,
        authorization: configuration.authorization,
      });
    },
    onKeyDown(event) {
      if (event.code === 'GlobalHook' && !this.pageHidden && !this.unloaded && !this.data.closing &&
          this.templeDownAt == null) this.templeDownAt = Date.now();
    },
    async syncAudioMode() {
      const callRevision = this.callRevision;
      const evidenceRevision = this.evidenceRevision;
      const previous = this.modeRequest;
      previous?.abort();
      const controller = new AbortController();
      this.modeRequest = controller;
      const timeout = setTimeout(() => controller.abort(), 5000);
      try {
        const r = await fetch(configuration.backendURL + '/api/state', {
          headers: { 'ngrok-skip-browser-warning': '1' }, signal: controller.signal,
        });
        if (!r.ok) throw new Error('Mode unavailable');
        const snapshot = await r.json();
        const mode = snapshot.settings?.glasses_audio;
        if (this.unloaded || controller.signal.aborted) return;
        if (!['browser', 'bridge', 'whip'].includes(mode)) throw new Error('Mode unavailable');
        if (mode !== 'whip' && this.data.active) this.stop();
        this.sightsos?.setAudioMode(mode);
        const patch = { audioMode: mode };
        if (this.callRevision === callRevision) patch.callLine = callLineFromStatus(snapshot.incident?.call?.status);
        if (this.data.evidenceHint && this.evidenceRevision === evidenceRevision &&
            snapshot.incident?.pending_question !== 'evidence_consent') {
          patch.evidenceHint = '';
          if (this.data.hudKind === 'evidence') {
            patch.hudKind = '';
            patch.hud = { main: '', l2: '', l3: '', level: 'info' };
          }
        }
        this.setData(patch);
      } catch {
        if (!this.unloaded && this.modeRequest === controller && ['checking','unavailable'].includes(this.data.audioMode))
          this.setData({ audioMode: 'unavailable' });
      } finally { clearTimeout(timeout); }
    },
    toggleBridgeMic() {
      if (this.pageHidden || this.unloaded || this.data.closing || this.data.active || this.data.audioMode !== 'bridge') return;
      if (Date.now() < this.nextControlAt) return;
      this.nextControlAt = Date.now() + 350;
      void this.sightsos?.toggleMic();
    },
    shareCaptureWithVoice(bytes) {
      if (!this.photoSessionId || !this.captionController || this.unloaded) return;
      void this.backend.sendPhoto({
        sessionId: this.photoSessionId, image: encodePhoto(bytes), signal: this.captionController.signal,
      }).catch(() => {}); // The card upload already succeeded. RTM only adds context to A.
    },
    resumePendingCapture() {
      if (!this.data.captureWaiting || this.pageHidden || this.unloaded || this.data.closing) return;
      this.nextControlAt = Date.now() + 450;
      this.sightsos?.resumeCapture();
    },
    onKeyUp(event) {
      if (this.unloaded || this.pageHidden) return;
      if (this.data.closing) {
        if (event.code !== 'Backspace' || this.closeThroughWindow) event.preventDefault();
        return;
      }
      if (event.code === 'Enter' && (this.data.captureWaiting || this.data.sosCameraOpen)) {
        event.preventDefault();
        this.resumePendingCapture();
        return;
      }
      if (event.code === 'Backspace') {
        // At the root Ink closes on an unhandled Back. Keep the JS context alive
        // while an active call releases its microphone, WHIP and cloud session.
        if (this.data.active || this.photoController || this.data.photoBusy) {
          this.closeThroughWindow = typeof window !== 'undefined' && typeof window.close === 'function';
          if (this.closeThroughWindow) event.preventDefault();
          this.setData({ closing: true });
          this.releaseForExit().then(() => {
            if (this.closeThroughWindow && !this.unloaded) window.close();
          });
        }
        return;
      }
      if ((event.code === 'ArrowUp' || event.code === 'ArrowDown') && this.reader && !this.data.cameraOpen &&
          ((this.data.canControl && this.data.photoReady) || this.data.reviewAfterCall)) {
        event.preventDefault();
        if (this.data.photoBusy) return;
        if (this.data.readingCaptions) {
          const now = Date.now();
          this.reader.move(event.code === 'ArrowUp' ? -1 : 1, now);
          this.renderCaptions(now);
        } else {
          const controls = this.data.reviewAfterCall ? ['start', 'captions'] : ['photo', 'captions', 'end'];
          const delta = event.code === 'ArrowUp' ? -1 : 1;
          const index = controls.indexOf(this.data.controlFocus);
          this.setData({ controlFocus: controls[(index + delta + controls.length) % controls.length] });
        }
        return;
      }
      if (this.data.active && !this.data.reviewAfterCall && !(this.data.canControl && this.data.photoReady)) {
        if ((event.code === 'ArrowUp' || event.code === 'ArrowDown') && this.data.canControl) {
          event.preventDefault();
          const controls = this.voiceControls();
          const delta = event.code === 'ArrowUp' ? -1 : 1;
          const index = controls.indexOf(this.data.voiceFocus);
          this.setData({ voiceFocus: controls[(index + delta + controls.length) % controls.length] });
          return;
        }
        if (event.code === 'Enter') {
          event.preventDefault();
          this.activateVoiceControl(this.data.voiceFocus);
          return;
        }
      }
      if (event.code === 'GlobalHook') {
        const held = this.templeDownAt != null && Date.now() - this.templeDownAt >= 800;
        this.templeDownAt = null;
        if (held && this.sightsos) {
          event.preventDefault();
          this.nextControlAt = Date.now() + 450;
          this.sightsos.sos('key');
        }
        return;
      }
      if (event.code !== 'Enter') return;
      if (this.data.audioMode === 'unavailable') {
        event.preventDefault();
        void this.syncAudioMode();
        return;
      }
      if (this.data.audioMode === 'bridge') {
        event.preventDefault();
        this.toggleBridgeMic();
        return;
      }
      if (this.data.readingCaptions || this.data.reviewAfterCall || (this.data.canControl && this.data.photoReady)) {
        event.preventDefault();
        this.activateSelection();
      } else if (!this.data.active && !this.data.busy) {
        event.preventDefault();
        void this.connect();
      }
    },
    activateSelection(requested) {
      if (this.unloaded || this.pageHidden || this.data.closing || this.data.cameraOpen || this.data.photoBusy || this.data.busy) return;
      if (Date.now() < this.nextControlAt || Date.now() < this.nextStartAt) return;
      if (this.data.readingCaptions) {
        this.leaveReading();
        return;
      }
      if (!this.data.reviewAfterCall && !(this.data.canControl && this.data.photoReady)) return;
      const control = typeof requested === 'string' ? requested : this.data.controlFocus;
      if (control === 'captions' && this.reader) {
        const now = Date.now();
        this.nextControlAt = now + 350;
        this.reader.hold(now);
        this.setData({ readingCaptions: true, controlFocus: 'captions' });
        this.renderCaptions(now);
      } else if (control === 'start' && !this.data.active) {
        void this.connect();
      } else if (control === 'end' && this.data.active) {
        this.nextControlAt = Date.now() + 350;
        this.stop();
      } else if (control === 'photo' && this.data.canControl) {
        if (this.data.controlFocus !== 'photo') this.setData({ controlFocus: 'photo' });
        this.activatePhotoControl();
      }
    },
    voiceControls() {
      if (!this.data.canControl) return ['end'];
      return this.data.micSuppressed ? ['end', 'sound'] : ['microphone', 'end', 'sound'];
    },
    activateVoiceControl(control) {
      const now = Date.now();
      if (this.unloaded || this.pageHidden || this.data.closing || !this.data.active || this.data.phase === 'stopping' ||
          now < this.nextStartAt || now < this.nextControlAt || !this.voiceControls().includes(control)) return;
      this.nextControlAt = now + 350;
      this.setData({ voiceFocus: control });
      if (control === 'end') this.stop();
      else if (control === 'microphone') this.toggleMicrophone();
      else if (this.data.canResume) void this.resumeAudio();
      else this.toggleSpeaker();
    },
    selectVoiceEnd() { this.activateVoiceControl('end'); },
    selectVoiceMic() { this.activateVoiceControl('microphone'); },
    selectVoiceSound() { this.activateVoiceControl('sound'); },
    selectEnd() { this.activateSelection('end'); },
    selectPhoto() { this.activateSelection('photo'); },
    selectCaptions() { this.activateSelection('captions'); },
    selectStart() { this.activateSelection('start'); },
    leaveReading() {
      const now = Date.now();
      this.nextControlAt = now + 350;
      if (this.data.canControl) this.reader.jumpToLatest(now);
      this.setData({ readingCaptions: false, controlFocus: 'captions' });
      this.renderCaptions(now);
    },
    activatePhotoControl() {
      if (this.unloaded || this.pageHidden || this.data.closing || !this.data.canControl || !this.data.photoReady) return;
      const now = Date.now();
      if (now < this.nextControlAt || now < this.nextStartAt || this.data.photoBusy) return;
      // A host can deliver both the confirmation key and a completed tap.
      this.nextControlAt = now + 450;
      if (this.data.canResume) void this.resumeAudio();
      else if (this.data.speakerMuted) this.toggleSpeaker();
      else void this.takePhoto();
    },
    closeViewfinder() {
      if (!this.unloaded && this.data.cameraOpen) this.setData({ cameraOpen: false });
    },
    updateTurnBlink(turn) {
      if (turn?.near && !this.pageHidden && !this.unloaded && !this.data.closing) {
        if (this.turnTimer == null) {
          this.turnTimer = setInterval(() => this.setData({ turnDim: !this.data.turnDim }), 500);
        }
        return;
      }
      if (this.turnTimer != null) clearInterval(this.turnTimer);
      this.turnTimer = null;
      if (this.data.turnDim && !this.unloaded) this.setData({ turnDim: false });
    },
    refreshMiniMap(hud) {
      this.updateTurnBlink(hud?.turn);
      if (!this.routeMap) return;
      const w = typeof window === 'undefined' ? null : window;
      const height = w?.innerHeight || this.windowInfo?.windowHeight || 352;
      const width = w?.innerWidth || this.windowInfo?.windowWidth || 480;
      const turnSize = Math.max(32, Math.min(110, height - 105, Math.floor(width / 4)));
      if (this.data.turnSize !== turnSize) this.setData({ turnSize });
      const reserve = hud?.turn ? 143 + turnSize : 205;
      const space = !this.pageHidden && !this.data.closing ? height - reserve : 0;
      void this.routeMap.update(hud, width - 44, space, this.sightsos?.lastFix);
    },
    readWindowInfo() {
      if (typeof window !== 'undefined' && window.innerWidth > 0 && window.innerHeight > 0) return;
      try {
        if (typeof wx !== 'undefined') this.windowInfo = wx.getWindowInfo?.();
      } catch {
        // Some hosts expose neither window size API.
      }
    },
    onShow() {
      this.readWindowInfo();
      this.pageHidden = false;
      this.refreshMiniMap(this.data.hud);
      this.sightsos?.setVisible?.(true);
      this.resumePhoto?.();
    },
    onHide() {
      // The native viewfinder or permission dialog can temporarily cover this page.
      this.pageHidden = true;
      this.updateTurnBlink(null);
      this.routeMap?.clear();
      this.sightsos?.setVisible?.(false);
      this.templeDownAt = null;
      if (this.data.inkCamera && (this.data.cameraOpen || this.photoController)) this.cancelPhoto();
    },
    onUnload() {
      this.unloaded = true;
      void this.releaseForExit();
    },
    releaseForExit() {
      this.updateTurnBlink(null);
      this.routeMap?.clear();
      this.modeRequest?.abort();
      this.sightsos?.stop();
      if (this.readerClock != null) clearInterval(this.readerClock);
      this.readerClock = null;
      this.reader = null;
      this.clearLevelTimer();
      if (this.pressTimer != null) clearTimeout(this.pressTimer);
      this.pressTimer = null;
      this.detachVoice();
      return this.stopVoice();
    },
    stopVoice() {
      if (!this.voice) return Promise.resolve();
      if (this.stoppingVoice !== this.voice) {
        this.stoppingVoice = this.voice;
        this.voiceCleanup = (async () => {
          try { await this.voice.stop(); } catch { /* The host must still be able to close. */ }
        })();
      }
      return this.voiceCleanup;
    },
    detachVoice() {
      if (this.voice && this.update) this.voice.removeEventListener('statechange', this.update);
    },
    clearLevelTimer(keepPhoto = false) {
      if (!keepPhoto) this.cancelPhoto();
      this.photoSessionId = null;
      if (this.levelTimer != null) clearInterval(this.levelTimer);
      this.levelTimer = null;
      this.captionController?.abort();
      this.captionController = null;
      if (this.captionTimer != null) clearInterval(this.captionTimer);
      if (this.captionRetry != null) clearTimeout(this.captionRetry);
      this.captionTimer = this.captionRetry = null;
    },
    photoNotice(message) {
      this.photoNoticeUntil = Date.now() + 4500;
      this.setData({ photoStatus: message });
    },
    cancelPhoto() {
      this.closeViewfinder();
      this.preCallImage = null;
      this.photoController?.abort();
      this.resumePhoto?.();
      this.resumePhoto = null;
      this.photoController = null;
      if (this.photoTimer != null) clearTimeout(this.photoTimer);
      this.photoTimer = null;
      if (!this.unloaded && this.data.photoBusy) this.setData({ photoBusy: false, photoStatus: '' });
    },
    async takePhoto(beforeCall = false) {
      if (this.unloaded || this.pageHidden || this.data.closing || this.photoController || this.data.sosCameraOpen || this.data.captureWaiting) return;
      if (beforeCall ? (!this.data.photoFirstTrial || this.data.active) : (!this.data.canControl || !this.photoSessionId)) return;
      let sessionId = this.photoSessionId;
      const useInk = this.data.inkCamera && !beforeCall;
      const controller = new AbortController();
      this.photoController = controller;
      const signal = controller.signal;
      this.press('photo');
      this.photoNoticeUntil = 0;
      this.setData({ photoBusy: true, cameraOpen: useInk, photoStatus: '촬영 중' });
      this.photoTimer = setTimeout(() => {
        if (this.photoController !== controller) return;
        this.cancelPhoto();
        if (beforeCall && this.voice?.getState().lifecycle === 'starting') void this.stopVoice();
        this.photoNotice('촬영 시간이 지났어요');
      }, 45000);
      let sending = false;
      try {
        if (useInk) {
          if (!await waitForCamera(signal) || signal.aborted) return;
          if (this.unloaded || this.pageHidden || !this.data.canControl || this.photoSessionId !== sessionId) {
            this.photoNotice('촬영을 취소했어요');
            return;
          }
        }
        let capturedAt;
        const onShutter = configuration.glassesToken ? (time) => { capturedAt = time; } : undefined;
        let image = useInk ? await captureInkPhoto(wx, signal, onShutter) : await capturePhoto(signal, onShutter);
        if (signal.aborted) return;
        if (useInk) {
          if (this.pageHidden || !this.data.canControl || this.photoSessionId !== sessionId) {
            this.photoNotice('촬영을 취소했어요');
            return;
          }
          this.closeViewfinder();
        }
        if (beforeCall) {
          // capturePhoto has released its video track. Only now may the voice session acquire audio.
          this.preCallImage = image;
          image = null;
          if (this.pageHidden) {
            await new Promise((resolve) => { this.resumePhoto = resolve; });
            if (signal.aborted) return;
            this.resumePhoto = null;
          }
          await this.startVoice(controller);
          if (signal.aborted) return;
          sessionId = this.photoSessionId;
          if (!sessionId) {
            this.photoNotice('사진 대화를 시작하지 못했어요');
            return;
          }
          image = this.preCallImage;
          this.preCallImage = null;
        }
        sending = true;
        this.setData({ photoStatus: '사진 전송 중' });
        await this.backend.sendPhoto({
          sessionId, image, signal, capturedAt,
          ...(useInk ? { capturePhase: 'ink-camera' } : this.data.photoFirstTrial ? { capturePhase: beforeCall ? 'before-call' : 'during-call' } : {}),
        });
        if (!signal.aborted) this.photoNotice('사진을 보냈어요');
      } catch (error) {
        if (signal.aborted) return;
        let message = sending ? '사진 전송을 확인하지 못했어요' : '사진을 찍지 못했어요';
        if (useInk && error?.code === 'PHOTO_DARK') message = '사진이 어두워요. 다시 찍어 주세요';
        else if (error?.name === 'NotAllowedError' || error?.name === 'SecurityError')
          message = '카메라 권한을 허용해 주세요';
        else if (!sending && error?.name === 'AbortError')
          message = '촬영을 취소했어요';
        else if (!sending && ['Photo too large. Try again.', 'Unsupported photo format.', 'Camera unavailable on this device.', 'Rokid camera unavailable.'].includes(error?.message))
          message = '카메라나 사진 형식을 확인해 주세요';
        this.photoNotice(message);
      } finally {
        if (this.photoController === controller) {
          if (useInk) this.closeViewfinder();
          this.preCallImage = null;
          clearTimeout(this.photoTimer);
          this.photoTimer = null;
          this.photoController = null;
          // Ignore the gesture that dismissed the system viewfinder.
          this.nextControlAt = Date.now() + 450;
          this.setData({ photoBusy: false });
        }
      }
    },
    showCaptions(messages, source) {
      if (!this.reader || !messages.length) return;
      this.reader.ingest(messages, source);
      if (this.data.captionStatus !== source && (source === 'live' || !this.relayLive))
        this.setData({ captionStatus: source });
      if (!this.pageHidden && !this.data.cameraOpen) this.renderCaptions(Date.now());
    },
    renderCaptions(now) {
      const width = typeof window !== 'undefined' && window.innerWidth || this.windowInfo?.windowWidth || 448;
      const height = typeof window !== 'undefined' && window.innerHeight || this.windowInfo?.windowHeight || 170;
      if (this.captionWidth !== width || this.captionHeight !== height) {
        this.captionWidth = width;
        this.captionHeight = height;
        // Reserve the status bar, speaker label and footer before paginating captions.
        this.reader.setLayout({
          columns: Math.max(8, Math.floor((width - 32) / 13)),
          lines: Math.max(1, Math.floor((height - 112) / 25)),
        });
      }
      const { speaker, lines, page, total, following } = this.reader.tick(now);
      const patch = changedFields(this.data, {
        captionSpeaker: speaker,
        captionPage: page,
        captionTotal: total,
        captionFollowing: following,
      });
      const displayed = this.data.captionLines;
      if (lines.length !== displayed.length || lines.some((line, index) => line !== displayed[index]))
        patch.captionLines = lines;
      if (Object.keys(patch).length) this.setData(patch);
    },
    async checkCaptionHistory(voice, signal) {
      if (signal.aborted || this.relayLive || this.captionRequest === voice) return;
      this.captionRequest = voice;
      try {
        const messages = await voice.getTranscripts({ signal });
        if (!signal.aborted) this.showCaptions(messages, 'history');
      } catch {
        if (!signal.aborted && !this.relayLive && !this.data.captionPage &&
            this.data.captionStatus !== 'Captions unavailable') {
          this.setData({ captionStatus: 'Captions unavailable' });
        }
      } finally {
        if (this.captionRequest === voice) this.captionRequest = null;
      }
    },
    async pollCaptions(sessionId, after, signal) {
      if (signal.aborted) return;
      let delay = 0;
      try {
        const frame = await this.backend.getCaptions({ sessionId, after, signal });
        if (signal.aborted) return;
        if (frame.revision > after && frame.messages.length) {
          this.liveRevision = frame.revision;
          this.showCaptions(frame.messages, 'live');
        }
        after = frame.revision;
        this.relayLive = this.liveRevision > 0 && frame.status === 'connected';
        if (frame.status === 'disconnected' || frame.status === 'failed') delay = 1000;
      } catch {
        if (signal.aborted) return;
        this.relayLive = false;
        delay = 1000;
      }
      // Keep just one request open. A new word returns immediately; silence returns a heartbeat.
      this.captionRetry = setTimeout(() => void this.pollCaptions(sessionId, after, signal), delay);
    },
    renderCall(state, speaking = false) {
      const elapsed = this.startedAt ? Math.floor((Date.now() - this.startedAt) / 1000) : 0;
      const minutes = String(Math.floor(elapsed / 60)).padStart(2, '0');
      const seconds = String(elapsed % 60).padStart(2, '0');
      const patch = changedFields(this.data, {
        ...presentCall(state, speaking, {}, 'sight-sos'),
        micMuted: state.microphoneMuted,
        micSuppressed: state.microphoneSuppressed,
        speakerMuted: state.speakerMuted,
        clock: `${minutes}:${seconds}`,
      });
      if (patch.canControl === false || (state.microphoneSuppressed && this.data.voiceFocus === 'microphone'))
        patch.voiceFocus = 'end';
      if (Object.keys(patch).length) this.setData(patch);
    },
    async connect() {
      if (this.data.audioMode !== 'whip') return;
      const now = Date.now();
      if (this.unloaded || this.pageHidden || this.data.closing || this.data.active || this.data.busy || this.photoController || now < this.nextStartAt || now < this.nextControlAt) return;
      // Some hosts deliver both a temple key and a tap for one press.
      this.nextStartAt = now + 350;
      if (this.data.photoFirstTrial) return this.takePhoto(true);
      return this.startVoice();
    },
    async startVoice(preCallController) {
      this.press('start');
      this.clearLevelTimer(Boolean(preCallController));
      this.detachVoice();
      this.liveRevision = 0;
      this.reader = createCaptionReader();
      this.captionWidth = this.captionHeight = 0;
      this.photoNoticeUntil = 0;
      this.relayLive = false;
      this.setData({
        captionSpeaker: '', captionLines: [], captionPage: 0, readingCaptions: false, controlFocus: 'photo', voiceFocus: 'end',
        captionTotal: 0, captionFollowing: true, reviewAfterCall: false, captionStatus: '', photoReady: false,
        photoStatus: preCallController ? '음성 연결 중' : '',
      });
      this.startedAt = 0;
      this.speakingUntil = 0;
      const backend = this.backend;
      let captionSessionId;
      const voice = createAgoraVoiceSession({
        backend: {
          ...backend,
          async createSession(options) {
            const reservation = await backend.createSession({ ...options, captionMode: 'relay' });
            if (reservation.captionMode === 'relay') captionSessionId = reservation.id;
            return reservation;
          },
        },
        timeout: 45000,
        microphoneMode: configuration.microphoneMode ?? 'full-duplex',
        ...(configuration.localTools
          ? {
              tools: createCallTools(),
            }
          : {}),
      });
      this.voice = voice;
      this.update = () => {
        if (this.unloaded || this.voice !== voice) return;
        const state = voice.getState();
        if (state.lifecycle !== 'running') {
          this.clearLevelTimer(state.lifecycle === 'starting' && preCallController != null && this.photoController === preCallController);
          this.speakingUntil = 0;
        }
        this.renderCall(state, Date.now() < this.speakingUntil);
      };
      voice.addEventListener('statechange', this.update);
      try {
        await voice.start();
        if (this.unloaded || this.voice !== voice || voice.getState().lifecycle !== 'running') return;
        this.startedAt = Date.now();
        this.levelTimer = setInterval(() => this.refreshAudio(voice), 160);
        this.captionController = new AbortController();
        const signal = this.captionController.signal;
        if (captionSessionId) {
          this.photoSessionId = captionSessionId;
          this.setData({ photoReady: true });
          void this.pollCaptions(captionSessionId, 0, signal);
        }
        this.captionTimer = setInterval(() => void this.checkCaptionHistory(voice, signal), 3000);
        this.refreshAudio(voice);
      } catch {
        if (this.voice === voice) this.update();
      }
    },
    refreshAudio(voice) {
      if (this.unloaded || this.voice !== voice) return;
      const state = voice.getState();
      const audible = state.audio === 'running' && state.media === 'connected';
      const levels = audible ? voice.getAudioLevels() : { local: -60, remote: -60 };
      if (audible && !state.speakerMuted && levels.remote > -46)
        this.speakingUntil = Date.now() + 450;
      if (!audible || state.speakerMuted) this.speakingUntil = 0;
      const speaking = Date.now() < this.speakingUntil;
      this.renderCall(state, speaking);
    },

    press(control) {
      if (this.pressTimer != null) clearTimeout(this.pressTimer);
      this.setData({ pressed: control });
      this.pressTimer = setTimeout(() => {
        this.pressTimer = null;
        if (!this.unloaded) this.setData({ pressed: '' });
      }, 220);
    },
    // The primary button also serves clients that bind the SDK’s original action.
    activateOrb() {
      if (this.data.canControl && this.data.photoReady) {
        this.activatePhotoControl();
        return;
      }
      const action = this.data.orbAction;
      if (!action || this.unloaded || this.data.closing) return;
      if (action === 'start') void this.connect();
      else if (action === 'resume') void this.resumeAudio();
      else if (action === 'soundOn') this.toggleSpeaker();
      else this.toggleMicrophone();
      this.press('orb');
    },
    toggleMicrophone() {
      if (!this.data.canControl || this.data.micSuppressed) return;
      this.press('microphone');
      this.voice?.setMicrophoneMuted(!this.data.micMuted);
    },
    toggleSpeaker() {
      if (!this.data.canControl) return;
      this.press('speaker');
      this.voice?.setSpeakerMuted(!this.data.speakerMuted);
    },
    async resumeAudio() {
      const voice = this.voice;
      if (!this.data.canResume || !voice) return;
      this.press('resume');
      try {
        await voice.resumeAudio();
      } catch {
        if (!this.unloaded && this.voice === voice && this.data.canResume)
          this.setData({ hint: copy.resumeHint });
      }
    },
    stop() {
      if (this.data.captionPage || this.data.readingCaptions) {
        this.setData({ reviewAfterCall: this.data.captionPage > 0, readingCaptions: false, controlFocus: 'start' });
      }
      this.press('end');
      this.clearLevelTimer();
      void this.stopVoice();
    },
  };
</script>
<page>
  <view ink:if="{{closing}}" class="screen closing"><text class="main">대화를 마치는 중</text></view>
  <view ink:else class="screen">
    <view class="header">
      <view class="chips">
      <view class="chip">
        <view class="dot {{link === 'open' ? 'dot-on' : ''}}"></view>
        <text class="chip-label">{{link === 'open' ? '안경 연결' : '서버 연결 중'}}</text>
      </view>
      <view ink:if="{{callLine && (hudKind !== 'call' || readingCaptions || (captionPage && canControl))}}" class="chip call-chip">
        <text class="chip-label">통화 · {{callLine}}</text>
      </view>
      </view>
      <text ink:if="{{evidenceHint && hudKind !== 'evidence'}}" class="notice">{{evidenceHint}}</text>
      <text ink:else class="meta">{{incidentId || 'SIGHT SOS'}}</text>
    </view>

    <view class="body">
      <view ink:if="{{hudKind === 'countdown' || hudKind === 'canceled'}}" class="block auto-notice {{hudKind === 'countdown' ? 'countdown' : 'canceled'}}">
        <text class="{{hudKind === 'countdown' ? 'countdown-title' : 'main'}}">{{hud.main}}</text>
        <text ink:if="{{hud.l2}}" class="secondary">{{hud.l2}}</text>
        <text ink:if="{{hud.l3}}" class="detail">{{hud.l3}}</text>
      </view>
      <view ink:if="{{captureWaiting}}" class="block hud-warn">
        <text class="eyebrow">촬영 대기</text>
        <text class="main">화면을 열어 주세요</text>
        <text class="secondary">SIGHT SOS로 돌아오면 촬영해요</text>
      </view>
      <view ink:elif="{{cameraOpen || sosCameraOpen}}" class="viewfinder">
        <text class="main">{{captureLabel || '사진 촬영'}}</text>
        <camera class="camera-preview"></camera>
      </view>
      <view ink:elif="{{hudKind === 'evidence'}}" class="block question">
        <text class="eyebrow">{{hud.main}}</text>
        <text class="main">{{hud.l2}}</text>
        <text class="secondary">{{hud.l3}}</text>
      </view>
      <view ink:elif="{{hudKind === 'call' && !readingCaptions && !(captionPage && canControl)}}" class="block call-status">
        <text class="eyebrow">모의 신고 통화</text>
        <text class="main">{{hud.main}}</text>
      </view>
      <view ink:elif="{{(hudKind !== 'countdown' && hudKind !== 'canceled') && (readingCaptions || ((hudKind === 'standby' || hudKind === 'call' || (!hud.main && !hud.l2 && !hud.l3)) && captionPage && (canControl || reviewAfterCall)))}}" class="block">
        <text class="eyebrow">{{captionSpeaker === 'user' ? '내가 한 말' : '동행 안내'}}</text>
        <text ink:for="{{captionLines}}" class="caption">{{item}}</text>
        <text ink:if="{{!captionPage}}" class="secondary">자막을 기다리고 있어요</text>
      </view>
      <view ink:elif="{{hudKind !== 'standby' && hudKind !== 'countdown' && hudKind !== 'canceled' && (hud.main || hud.l2 || hud.l3)}}" class="block hud-{{hud.level}} {{hud.turn ? 'with-turn' : ''}}">
        <view ink:if="{{hud.level === 'nav' && miniMap}}" class="map-panel">
          <view class="map-frame">
            <map class="mini-map" style="height: {{miniMap.height}}px" tile-url="{{miniMap.tiles}}" latitude="{{miniMap.lat}}" longitude="{{miniMap.lng}}" zoom="{{miniMap.zoom}}" map-style="{{miniMap.style}}">
              <template slot="overlays">
                <map-gpx ink:if="{{miniMap.pastGpx}}" data="{{miniMap.pastGpx}}" stroke-color="#237b31" stroke-width="2" start-color="#237b31" end-color="#237b31" point-radius="2" label-visible="{{false}}"></map-gpx>
                <map-gpx data="{{miniMap.gpx}}" stroke-color="#40ff5e" stroke-width="3" start-color="#40ff5e" end-color="#40ff5e" waypoint-color="#40ff5e" point-radius="3" label-visible="{{false}}"></map-gpx>
              </template>
            </map>
            <view ink:if="{{miniMap.located}}" class="position-dot"></view>
          </view>
          <text class="map-credit">OpenFreeMap · © OpenMapTiles · © OpenStreetMap</text>
        </view>
        <view class="guidance-row">
          <view class="guidance-copy">
            <text ink:if="{{hud.level === 'warn'}}" class="notice">△ 주의</text>
            <text ink:elif="{{hud.level === 'nav'}}" class="eyebrow">도보 안내</text>
            <text class="main">{{hud.main}}</text>
            <text ink:if="{{hud.l2}}" class="secondary">{{hud.l2}}</text>
            <text ink:if="{{hud.l3}}" class="detail">{{hud.l3}}</text>
          </view>
          <view ink:if="{{hud.turn}}" class="turn-panel" style="width: {{turnSize}}px">
            <view class="turn-symbol" style="width: {{turnSize}}px; height: {{turnSize}}px">
              <view ink:for="{{hud.turn.parts}}" class="turn-stroke {{hud.turn.near && turnDim ? 'stroke-dim' : ''}}" style="{{item}}"></view>
            </view>
            <text class="turn-distance">{{hud.turn.meters}}m</text>
          </view>
        </view>
      </view>
      <view ink:elif="{{hudKind !== 'countdown' && hudKind !== 'canceled'}}" class="block">
        <text class="main">{{audioMode === 'checking' ? '음성 설정 확인 중' : audioMode === 'unavailable' ? '음성 설정 확인 필요' : audioMode === 'browser' ? '브라우저 음성 모드' : audioMode === 'bridge' ? '동행 음성 안내' : phase === 'idle' ? '도움이 필요하면' : title}}</text>
        <text class="secondary">{{audioMode === 'checking' || audioMode === 'unavailable' ? '서버 연결 상태를 확인해 주세요' : audioMode === 'bridge' ? (bridgeMic === 'on' ? '지금 상황을 말해 주세요' : '마이크를 켜고 말씀해 주세요') : audioMode === 'browser' ? '사진·위치 안내를 표시해요' : captionStatus === 'Captions unavailable' ? copy.transcriptFailed : hint}}</text>
        <text ink:if="{{phase === 'idle'}}" class="detail">템플 버튼을 길게 눌러도 돼요</text>
      </view>
    </view>

    <text ink:if="{{photoStatus && !cameraOpen}}" class="notice">{{photoStatus}}</text>
    <view class="footer">
      <view ink:if="{{captureWaiting}}" class="action selected" catchtap="resumePendingCapture"><text class="cursor">&gt;</text><text class="action-label">촬영 계속</text></view>
      <text ink:elif="{{cameraOpen || sosCameraOpen}}" class="detail">카메라 사용 중</text>
      <view ink:elif="{{audioMode === 'bridge'}}" class="controls">
        <view class="action selected" catchtap="toggleBridgeMic"><text class="cursor">&gt;</text><text class="action-label">{{bridgeMic === 'on' ? '마이크 끄기' : bridgeMic === 'starting' ? '켜는 중' : '마이크 켜기'}}</text></view>
        <text ink:if="{{bridgeMic === 'error'}}" class="notice">마이크를 확인해 주세요</text>
        <text ink:elif="{{bridgePlaybackIssue}}" class="notice">소리를 다시 연결하세요</text>
      </view>
      <view ink:elif="{{readingCaptions}}" class="controls">
        <view class="action selected" catchtap="activateSelection"><text class="action-label">&gt; 돌아가기</text></view>
        <text class="detail">{{captionPage}} / {{captionTotal}}</text>
      </view>
      <view ink:elif="{{(canControl && photoReady) || (reviewAfterCall && !active)}}" class="controls">
        <view ink:if="{{active}}" class="action {{controlFocus === 'photo' ? 'selected' : ''}}" catchtap="selectPhoto">
          <text class="cursor">{{controlFocus === 'photo' ? '>' : ''}}</text>
          <text class="action-label">{{canResume || speakerMuted ? '소리 재개' : '사진 찍기'}}</text>
        </view>
        <view ink:else class="action {{controlFocus === 'start' ? 'selected' : ''}}" catchtap="selectStart"><text class="cursor">{{controlFocus === 'start' ? '>' : ''}}</text><text class="action-label">{{copy.restart}}</text></view>
        <view class="action {{controlFocus === 'captions' ? 'selected' : ''}}" catchtap="selectCaptions"><text class="cursor">{{controlFocus === 'captions' ? '>' : ''}}</text><text class="action-label">자막</text></view>
        <view ink:if="{{active}}" class="action {{controlFocus === 'end' ? 'selected' : ''}}" catchtap="selectEnd"><text class="cursor">{{controlFocus === 'end' ? '>' : ''}}</text><text class="action-label">{{copy.end}}</text></view>
      </view>
      <view ink:elif="{{active}}" class="controls">
        <view ink:if="{{canControl}}" class="action {{voiceFocus === 'microphone' ? 'selected' : ''}}" catchtap="selectVoiceMic"><text class="cursor">{{voiceFocus === 'microphone' ? '>' : ''}}</text><text class="action-label">{{micSuppressed ? copy.suppressed : micMuted ? copy.unmute : copy.mute}}</text></view>
        <view class="action {{voiceFocus === 'end' ? 'selected' : ''}}" catchtap="selectVoiceEnd"><text class="cursor">{{voiceFocus === 'end' ? '>' : ''}}</text><text class="action-label">{{phase === 'connecting' ? copy.cancel : copy.end}}</text></view>
        <view ink:if="{{canControl}}" class="action {{voiceFocus === 'sound' ? 'selected' : ''}}" catchtap="selectVoiceSound"><text class="cursor">{{voiceFocus === 'sound' ? '>' : ''}}</text><text class="action-label">{{canResume ? copy.resume : speakerMuted ? copy.soundOn : copy.sound}}</text></view>
      </view>
      <view ink:elif="{{audioMode === 'unavailable'}}" class="action selected" catchtap="syncAudioMode"><text class="action-label">설정 다시 확인</text></view>
      <view ink:elif="{{audioMode === 'whip'}}" class="action selected" catchtap="activateOrb"><text class="cursor">&gt;</text><text class="action-label">{{photoFirstTrial ? trialStartLabel : phase === 'failed' ? copy.retry : phase === 'stopped' ? copy.restart : copy.start}}</text></view>
      <text ink:if="{{active}}" class="meta">{{clock}}</text>
    </view>
  </view>
</page>
<style>
  .screen {
    --g100: #40ff5e; --g72: rgba(64,255,94,0.72); --g48: rgba(64,255,94,0.48);
    --g24: rgba(64,255,94,0.24); --g12: rgba(64,255,94,0.12);
    width: 100%; height: 100%; padding: 10px 16px; box-sizing: border-box;
    display: flex; flex-direction: column; background-color: #000; font-family: sans-serif;
    color: var(--g72);
  }
  .header, .chips, .chip, .footer, .controls, .action { display: flex; flex-direction: row; align-items: center; }
  .header, .footer { justify-content: space-between; flex-shrink: 0; }
  .header { height: 28px; border-bottom: 1px solid var(--g24); padding-bottom: 6px; }
  .chips { gap: 6px; }
  .call-chip { border-color: var(--g72); }
  .question { padding: 8px 12px; border: 1px solid var(--g72); border-radius: 6px; background-color: var(--g12); }
  .call-status, .auto-notice { padding: 6px 12px; border-left: 2px solid var(--g48); }
  .countdown { border-color: var(--g100); background-color: var(--g12); }
  .countdown-title { font-size: 26px; line-height: 30px; font-weight: 600; color: var(--g100); }
  .chip { height: 20px; padding: 0 8px; gap: 6px; border: 1px solid var(--g24); border-radius: 4px; }
  .chip-label, .eyebrow, .notice { font-size: 12px; line-height: 16px; color: var(--g72); }
  .dot { height: 6px; width: 6px; border-radius: 4px; border: 1px solid var(--g48); }
  .dot-on { background-color: var(--g100); }
  .meta { color: var(--g48); font-size: 12px; font-family: monospace; }
  .body { display: flex; flex-direction: column; flex: 1; min-height: 0; justify-content: center; }
  .block, .viewfinder { display: flex; flex-direction: column; gap: 4px; }
  .hud-warn { padding: 4px 10px; border-left: 1px dashed var(--g72); }
  .with-turn { flex: 1; justify-content: flex-end; }
  .guidance-row { display: flex; flex-direction: row; align-items: flex-end; gap: 12px; }
  .guidance-copy { display: flex; flex-direction: column; flex: 1; min-width: 0; gap: 4px; }
  .turn-panel { display: flex; flex-direction: column; align-items: center; flex-shrink: 0; }
  .turn-symbol { position: relative; }
  .turn-stroke { position: absolute; background-color: var(--g100); }
  .turn-distance { font-family: monospace; font-weight: 600; font-size: 20px; line-height: 24px; color: var(--g100); }
  .stroke-dim { background-color: var(--g24); }
  .map-panel { display: flex; flex-direction: column; margin-bottom: 3px; }
  .map-frame { position: relative; }
  .position-dot { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); width: 13px; height: 13px; box-sizing: border-box; border: 2px solid #061607; border-radius: 7px; background-color: var(--g100); }
  .mini-map { width: 100%; border: 1px solid var(--g24); }
  .map-credit { font-size: 11px; line-height: 14px; color: var(--g72); text-align: right; }
  .hud-nav { padding-left: 10px; border-left: 1px solid var(--g72); }
  .main { color: var(--g100); font-size: 22px; line-height: 26px; font-weight: 500; }
  .secondary { font-size: 16px; line-height: 20px; color: var(--g72); }
  .detail { font-size: 14px; line-height: 18px; color: var(--g48); }
  .notice { color: var(--g100); }
  .caption { font-size: 19px; line-height: 22px; color: var(--g100); }
  .viewfinder { flex: 1; min-height: 0; }
  .camera-preview { flex: 1; min-height: 0; width: 100%; }
  .footer { min-height: 32px; }
  .controls { gap: 8px; }
  .action { position: relative; justify-content: center; min-height: 30px; padding: 0 16px; border: 1px solid var(--g48); border-radius: 4px; }
  .action-label, .cursor { font-size: 14px; line-height: 18px; color: var(--g72); }
  .cursor { position: absolute; left: 4px; top: 5px; color: var(--g100); }
  .selected { border-color: var(--g72); background-color: var(--g12); }
  .selected .action-label { color: var(--g100); }
  .closing { justify-content: center; }
</style>
