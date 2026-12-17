/* DSoundPro Real-Time Stereo Granular Pitch Shifter AudioWorkletProcessor
 * Shifts pitch (-12 to +12 semitones) without changing playback tempo.
 * Uses dual Hann-windowed delay-line read heads (180° out of phase) with linear interpolation.
 * Performs zero-latency direct passthrough when disabled or at 0 semitones.
 */

class DSoundPitchShifterProcessor extends AudioWorkletProcessor {
  static get parameterDescriptors() {
    return [
      {
        name: "pitchRatio",
        defaultValue: 1.0,
        minValue: 0.5,
        maxValue: 2.0,
        automationRate: "k-rate",
      },
      {
        name: "enabled",
        defaultValue: 0.0,
        minValue: 0.0,
        maxValue: 1.0,
        automationRate: "k-rate",
      },
    ];
  }

  constructor() {
    super();
    this._bufSize = 8192;
    this._bufMask = this._bufSize - 1;
    // ~55ms grain window at 48kHz (or ~60ms at 44.1kHz): clean for vocals and music
    this._windowSize = Math.min(2688, Math.max(1024, Math.round(sampleRate * 0.056)));
    this._buffers = [new Float32Array(this._bufSize), new Float32Array(this._bufSize)];
    this._writeIdx = 0;
    this._phase = 0.0;
    this._wetMix = 0.0;
    this._smoothRatio = 1.0;
  }

  _readSample(buf, readPos) {
    const wrapped = ((readPos % this._bufSize) + this._bufSize) % this._bufSize;
    const i0 = wrapped | 0;
    const i1 = (i0 + 1) & this._bufMask;
    const frac = wrapped - i0;
    return buf[i0] + (buf[i1] - buf[i0]) * frac;
  }

  process(inputs, outputs, parameters) {
    const input = inputs[0];
    const output = outputs[0];
    if (!output || output.length === 0) return true;
    const outChannels = output.length;
    const blockSize = output[0].length;

    if (!input || input.length === 0) {
      for (let ch = 0; ch < outChannels; ch++) {
        output[ch].fill(0);
      }
      return true;
    }

    const enabledParam = parameters.enabled[0] >= 0.5;
    const targetRatio = Math.max(0.5, Math.min(2.0, parameters.pitchRatio[0] || 1.0));
    const isActive = enabledParam && Math.abs(targetRatio - 1.0) > 0.001;
    const targetWet = isActive ? 1.0 : 0.0;

    // Fast zero-overhead passthrough when completely bypassed
    if (!isActive && this._wetMix < 0.0005) {
      this._wetMix = 0.0;
      for (let ch = 0; ch < outChannels; ch++) {
        const src = input[Math.min(ch, input.length - 1)];
        const dst = output[ch];
        for (let i = 0; i < blockSize; i++) {
          const s = src[i];
          if (ch < 2) this._buffers[ch][(this._writeIdx + i) & this._bufMask] = s;
          dst[i] = s;
        }
      }
      this._writeIdx = (this._writeIdx + blockSize) & this._bufMask;
      return true;
    }

    const winSize = this._windowSize;
    const invWin = 1.0 / winSize;
    const twoPi = Math.PI * 2.0;

    // Ensure enough channel buffers
    while (this._buffers.length < outChannels) {
      this._buffers.push(new Float32Array(this._bufSize));
    }

    for (let i = 0; i < blockSize; i++) {
      // Smooth wet crossfade & pitch ratio to avoid clicks when toggling or dragging slider
      this._wetMix += (targetWet - this._wetMix) * 0.004;
      this._smoothRatio += (targetRatio - this._smoothRatio) * 0.002;

      const phaseInc = (1.0 - this._smoothRatio) * invWin;
      this._phase += phaseInc;
      if (this._phase >= 1.0) this._phase -= 1.0;
      else if (this._phase < 0.0) this._phase += 1.0;

      const p1 = this._phase;
      const p2 = p1 >= 0.5 ? p1 - 0.5 : p1 + 0.5;

      // Hann windows sum to 1.0 when 0.5 cycles apart: 0.5*(1 - cos(2*pi*p))
      const w1 = 0.5 * (1.0 - Math.cos(twoPi * p1));
      const w2 = 0.5 * (1.0 - Math.cos(twoPi * p2));

      const d1 = p1 * winSize + 4.0;
      const d2 = p2 * winSize + 4.0;
      const r1 = this._writeIdx - d1;
      const r2 = this._writeIdx - d2;

      const wet = this._wetMix;
      const dry = 1.0 - wet;

      for (let ch = 0; ch < outChannels; ch++) {
        const src = input[Math.min(ch, input.length - 1)];
        const s = src[i];
        const buf = this._buffers[ch];
        buf[this._writeIdx] = s;

        const shifted = this._readSample(buf, r1) * w1 + this._readSample(buf, r2) * w2;
        output[ch][i] = s * dry + shifted * wet;
      }

      this._writeIdx = (this._writeIdx + 1) & this._bufMask;
    }

    return true;
  }
}

registerProcessor("dsound-pitch-shifter", DSoundPitchShifterProcessor);
