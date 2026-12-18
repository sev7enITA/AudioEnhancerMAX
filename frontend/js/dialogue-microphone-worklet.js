const BLOCK = 768;
const STRIDE = 6;
const WINDOW = BLOCK / STRIDE;
const HISTORY = 2048;
const DELAY = 1024;

export class DialogueMicrophone {
    constructor() {
        this.reference = new Float32Array(HISTORY);
        this.refCursor = 0;
        this.refLow = this.refHigh = 0;
        this.enabled = false;
    }

    enable(value) {
        this.enabled = value;
        this.count = this.micCursor = 0;
        this.micLow = this.micHigh = 0;
        if (value) {
            this.mic = new Float32Array(WINDOW);
            this.packet = new DataView(new ArrayBuffer(8 + BLOCK * 2));
        } else {
            this.mic = this.packet = null;
        }
    }

    explainedByPlayback() {
        let micPower = 0;
        for (const sample of this.mic) micPower += sample * sample;
        if (micPower < WINDOW * 0.00000025) return false;
        const maxDelay = Math.min(DELAY, this.refCursor - WINDOW);
        for (let delay = 0; delay <= maxDelay; delay += 2) {
            const start = this.refCursor - WINDOW - delay;
            let correlation = 0, power = 0;
            for (let i = 0; i < WINDOW; i++) {
                const sample = this.reference[(start + i) & (HISTORY - 1)];
                correlation += sample * this.mic[i];
                power += sample * sample;
            }
            if (power > WINDOW * 0.00000025 && correlation * correlation >= 0.64 * micPower * power) return true;
        }
        return false;
    }

    process(microphone, output, frame, port) {
        for (let i = 0; i < output.length; i++) {
            const reference = output[i];
            this.refLow += 0.024 * (reference - this.refLow);
            this.refHigh += 0.16 * (reference - this.refHigh);
            const decimate = (frame + i) % STRIDE === STRIDE - 1;
            if (decimate) this.reference[this.refCursor++ & (HISTORY - 1)] = this.refHigh - this.refLow;
            if (!this.enabled) continue;
            const sample = microphone?.[i] ?? 0;
            if (this.count === 0) this.packet.setUint32(0, frame + i, true);
            this.micLow += 0.024 * (sample - this.micLow);
            this.micHigh += 0.16 * (sample - this.micHigh);
            if (decimate) this.mic[this.micCursor++] = this.micHigh - this.micLow;
            this.packet.setInt16(8 + this.count++ * 2, Math.max(-32768, Math.min(32767, sample * 32768)), true);
            if (this.count === BLOCK) {
                if (this.explainedByPlayback()) {
                    this.packet.setUint32(4, 1, true);
                    new Uint8Array(this.packet.buffer, 8).fill(0);
                }
                const data = this.packet.buffer;
                port.postMessage({type:'microphone', data}, [data]);
                this.packet = new DataView(new ArrayBuffer(8 + BLOCK * 2));
                this.count = this.micCursor = 0;
            }
        }
    }
}
