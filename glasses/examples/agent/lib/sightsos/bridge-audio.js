// Ink may capture at 48 kHz even when 16 kHz is requested. Each audio/wav Blob
// reports its actual format. Only headerless 100 ms PCM16LE frames go on the wire.
const RATE = 16000;
const FRAME_BYTES = 3200;

function wavPcm(buffer) {
  const v = new DataView(buffer);
  const tag = (i) => v.getUint32(i, false);
  if (v.byteLength < 12 || tag(0) !== 0x52494646 || tag(8) !== 0x57415645)
    throw new Error('Invalid recording container');
  let rate, channels;
  for (let i = 12; i + 8 <= v.byteLength;) {
    const chunk = tag(i);
    const n = v.getUint32(i + 4, true);
    i += 8;
    if (n > v.byteLength - i) break;
    if (chunk === 0x666d7420 && n >= 16) {
      // fmt
      rate = v.getUint32(i + 4, true);
      channels = v.getUint16(i + 2, true);
      if (
        v.getUint16(i, true) !== 1 ||
        v.getUint16(i + 14, true) !== 16 ||
        ![1, 2].includes(channels) ||
        rate < 8000 ||
        rate > 192000
      )
        throw new Error('Unsupported recording format');
    }
    if (chunk === 0x64617461 && rate && n % (2 * channels) === 0)
      // data
      return { samples: new DataView(buffer, i, n), rate, channels };
    i += n + (n % 2);
  }
  throw new Error('Invalid recording chunks');
}

export function createMicFrames(send) {
  let output = new DataView(new ArrayBuffer(FRAME_BYTES));
  let offset = 0,
    weight = 0,
    sum = 0,
    previousRate = 0;
  return (buffer) => {
    const { samples, rate, channels } = wavPcm(buffer);
    if (previousRate !== rate) {
      weight = sum = 0;
      previousRate = rate;
    }
    for (let i = 0; i < samples.byteLength; i += 2 * channels) {
      let sample = samples.getInt16(i, true);
      if (channels === 2) sample = (sample + samples.getInt16(i + 2, true)) / 2;
      // Average the input interval belonging to each output sample. Integer
      // weights preserve fractional phase across callbacks (including 44.1 kHz).
      let left = RATE;
      while (left > 0) {
        const share = Math.min(left, rate - weight);
        sum += share * sample;
        weight += share;
        left -= share;
        if (weight === rate) {
          output.setInt16(offset, Math.round(sum / rate), true);
          offset += 2;
          sum = weight = 0;
          if (offset === FRAME_BYTES) {
            const ready = output.buffer;
            output = new DataView(new ArrayBuffer(FRAME_BYTES));
            offset = 0;
            send(ready);
          }
        }
      }
    }
  };
}

// Use the audio clock for adjacent binary messages, including a short final chunk.
export function createPcmPlayer(context, destination = context.destination) {
  let next = 0;
  const sources = new Set();
  return {
    play: () => context.resume(),
    append(bytes) {
      if (next - context.currentTime > 1.2) return; // Do not play old speech after a network stall.
      const view = new DataView(bytes);
      const floats = new Float32Array(bytes.byteLength / 2);
      for (let i = 0; i < floats.length; i++) floats[i] = view.getInt16(i * 2, true) / 32768;
      const audio = context.createBuffer(1, floats.length, RATE);
      audio.copyToChannel(floats, 0);
      const source = context.createBufferSource();
      source.buffer = audio;
      source.connect(destination);
      source.onended = () => {
        sources.delete(source);
        source.disconnect();
      };
      sources.add(source);
      const at = Math.max(next, context.currentTime + 0.015);
      source.start(at);
      next = at + floats.length / RATE;
    },
    destroy() {
      for (const source of sources) {
        source.onended = null;
        source.disconnect();
      }
      sources.clear();
      void context.close().catch(() => {});
    },
  };
}

export function createBridgeAudio({
  send,
  makePlayer,
  update,
  getMic = () =>
    navigator.mediaDevices.getUserMedia({
      audio: { sampleRate: RATE, channelCount: 1 },
      video: false,
    }),
  Recorder = typeof MediaRecorder === 'function' ? MediaRecorder : undefined,
}) {
  let mode = null,
    visible = true,
    mic = null,
    player = null;
  let early = [],
    earlyBytes = 0;
  let playbackFailed = false;

  function resetOutput() {
    early = [];
    earlyBytes = 0;
    const old = player;
    player = null;
    try {
      old?.destroy();
    } catch {
      /* The host may have already released playback. */
    }
    playbackFailed = false;
    update({ bridgePlaybackIssue: false });
  }

  function playbackError(current) {
    if (current !== player) return;
    resetOutput();
    playbackFailed = true;
    update({ bridgePlaybackIssue: true });
  }

  function resumeOutput() {
    try {
      player ??= makePlayer();
      const current = player;
      Promise.resolve(current.play()).catch(() => playbackError(current));
    } catch {
      playbackError(player);
    }
  }

  function play(buffer) {
    if (!visible || mode !== 'bridge' || playbackFailed) return;
    if (!player) resumeOutput();
    try {
      player?.append(buffer);
    } catch {
      playbackError(player);
    }
  }

  function stopMic(state = 'off') {
    const old = mic;
    mic = null;
    if (old?.recorder && old.recorder.state !== 'inactive') {
      try {
        old.recorder.stop();
      } catch {
        /* The host may already have stopped it. */
      }
    }
    for (const track of old?.stream?.getTracks() || []) track.stop();
    update({ bridgeMic: state });
  }

  async function startMic() {
    if (!visible || mode !== 'bridge' || mic) return;
    const run = {};
    mic = run;
    update({ bridgeMic: 'starting' });
    try {
      if (!Recorder?.isTypeSupported('audio/wav')) throw new Error('WAV capture unavailable');
      // getUserMedia must be called from the actual temple/tap handler.
      const stream = await getMic();
      if (mic !== run) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      run.stream = stream;
      const recorder = new Recorder(stream, { mimeType: 'audio/wav' });
      run.recorder = recorder;
      const frame = createMicFrames((bytes) => {
        if (mic === run) send(bytes);
      });
      let delivery = Promise.resolve();
      let queued = 0;
      recorder.addEventListener('dataavailable', ({ data }) => {
        if (mic !== run || !data.size || queued >= 3) return;
        queued++;
        delivery = delivery
          .then(async () => {
            if (mic !== run) return;
            const buffer = await data.arrayBuffer();
            if (mic === run) frame(buffer);
          })
          .catch(() => {
            if (mic === run) stopMic('error');
          })
          .finally(() => {
            queued--;
          });
      });
      recorder.addEventListener('error', () => {
        if (mic === run) stopMic('error');
      });
      recorder.addEventListener('stop', () => {
        if (mic === run) stopMic();
      });
      recorder.start(100);
      update({ bridgeMic: 'on' });
    } catch {
      if (mic === run) stopMic('error');
    }
  }

  return {
    setMode(next) {
      if (next === mode && next !== null) return;
      mode = next;
      if (mode === 'bridge') {
        const pending = early;
        early = [];
        earlyBytes = 0;
        for (const buffer of pending) play(buffer);
      } else {
        stopMic();
        resetOutput();
      }
    },
    receive(buffer) {
      if (!visible || !buffer.byteLength || buffer.byteLength % 2) return;
      if (mode === null) {
        // DEBUG_TONE and the first words may precede the /api/state reply.
        if (buffer.byteLength > 32000) return;
        early.push(buffer);
        earlyBytes += buffer.byteLength;
        while (earlyBytes > 32000) earlyBytes -= early.shift().byteLength;
      } else play(buffer);
    },
    toggleMic() {
      if (!visible || mode !== 'bridge') return;
      if (mic) return stopMic();
      if (playbackFailed) resetOutput();
      resumeOutput(); // Some hosts only resume the output from a user gesture.
      return startMic();
    },
    setVisible(value) {
      visible = value;
      if (!visible) {
        stopMic();
        resetOutput();
      }
    },
    resetOutput,
  };
}
