// Batch small render quanta without ever routing the microphone to the speakers.
class ReviewPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.live = true;
    this.samples = new Float32Array(2048);
    this.offset = 0;
    this.total = 0;
    this.port.onmessage = () => this.finish();
  }

  finish() {
    if (!this.live) return;
    this.live = false;
    if (this.offset) this.port.postMessage(this.samples.slice(0, this.offset));
    this.port.postMessage(null);
  }

  process(inputs) {
    if (!this.live) return false;
    const input = inputs[0][0];
    if (!input) return true;
    let i = 0;
    while (i < input.length) {
      const n = Math.min(input.length - i, this.samples.length - this.offset,
        60 * sampleRate - this.total);
      this.samples.set(input.subarray(i, i+n), this.offset);
      i += n;
      this.offset += n;
      this.total += n;
      if (this.offset === this.samples.length) {
        this.port.postMessage(this.samples, [this.samples.buffer]);
        this.samples = new Float32Array(2048);
        this.offset = 0;
      }
      if (this.total >= 60 * sampleRate) {
        this.finish();
        return false;
      }
    }
    return true;
  }
}
registerProcessor('review-pcm', ReviewPCM);
