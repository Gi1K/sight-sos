<script setup>
import { AudioContext } from 'audio';
import { createPcmPlayer } from '../../lib/sightsos/bridge-audio.js';
import { createSightSos, createControlChannel } from '../../lib/sightsos/index.js';
import config from './bridge-config.js';

export default {
  data: { bridgeMic: 'off', bridgePlaybackIssue: false },
  onLoad() {
    this.samples = this.crossings = this.tail = 0;
    this.sos = createSightSos({
      page: this, config,
      channelFactory: (opts) => createControlChannel({ ...opts, geolocation: null }),
      makePlayer: () => {
        const context = new AudioContext();
        const analyser = context.createAnalyser();
        analyser.fftSize = 4096;
        analyser.connect(context.destination);
        const player = createPcmPlayer(context, analyser);
        this.outputHz = 0;
        this.peakDb = -Infinity;
        this.meter = setInterval(() => {
          const spectrum = new Float32Array(analyser.frequencyBinCount);
          analyser.getFloatFrequencyData(spectrum);
          for (let i = 0; i < spectrum.length; i++) {
            if (spectrum[i] > this.peakDb) {
              this.peakDb = spectrum[i];
              this.outputHz = i * context.sampleRate / analyser.fftSize;
            }
          }
        }, 50);
        return {
          play: player.play,
          destroy: () => { clearInterval(this.meter); analyser.disconnect(); player.destroy(); },
          append: (b) => {
            player.append(b);
            const samples = new DataView(b);
            for (let i = 0; i < b.byteLength; i += 2) {
              const value = samples.getInt16(i, true);
              if (this.tail <= 0 && value > 0) this.crossings++;
              this.tail = value;
            }
            this.samples += b.byteLength / 2;

          },
        };
      },
    });
    this.sos.start();
  },
  syncAudioMode() {
    this.sos.setAudioMode('bridge');
    this.postMessage({ ready: true });
  },
  async run() {
    await this.sos.toggleMic();
    await new Promise((r) => setTimeout(r, 3400));
    const mic = this.data.bridgeMic;
    const passed = mic === 'on' && !this.data.bridgePlaybackIssue && this.samples === 16000 &&
      this.crossings === 440 && this.peakDb > -60 && Math.abs(this.outputHz - 440) < 15;
    this.sos.stop();
    this.postMessage({passed, mic, samples: this.samples, toneHz: this.crossings, outputHz: this.outputHz, peakDb: this.peakDb});
  },
  onUnload() { this.unloaded = true; this.sos.stop(); },
};
</script>
<page><view style="width: 200px; height: 100px" bindtap="run"><text>마이크 점검</text></view></page>
