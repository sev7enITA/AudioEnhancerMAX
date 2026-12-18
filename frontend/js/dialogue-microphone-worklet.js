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
        this.echo = null;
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
        let best = null, bestScore = 0;
        for (let delay = 0; delay <= maxDelay; delay++) {
            const start = this.refCursor - WINDOW - delay;
            let correlation = 0, power = 0;
            for (let i = 0; i < WINDOW; i++) {
                const sample = this.reference[(start + i) & (HISTORY - 1)];
                correlation += sample * this.mic[i];
                power += sample * sample;
            }
            if (power <= WINDOW * 0.00000025) continue;
            const score = correlation * correlation / (micPower * power);
            if (score > bestScore) {
                bestScore = score;
                best = {delay, ratio:micPower / power};
            }
        }
        const previous = this.echo;
        if (bestScore >= 0.58) {
            const stable = previous && Math.abs(previous.delay - best.delay) <= 64
                && this.refCursor - previous.cursor <= 5 * WINDOW
                && best.ratio >= previous.ratio / 4 && best.ratio <= previous.ratio * 4;
            this.echo = {delay:best.delay, cursor:this.refCursor,
                ratio:stable ? 0.75 * previous.ratio + 0.25 * best.ratio : best.ratio,
                hits:stable ? previous.hits + 1 : 1};
            return true;
        }
        if (!previous || previous.hits < 2 || this.refCursor - previous.cursor > 5 * WINDOW) return false;
        // A short echo hold tolerates capture jitter. A stronger close voice
        // still reaches the speech detector while Dialogue is playing.
        let recentPower = 0;
        const left = Math.max(0, previous.delay - 96);
        const right = Math.min(maxDelay, previous.delay + 96);
        for (let delay = left; delay <= right; delay += 16) {
            let power = 0;
            for (let i = 0; i < WINDOW; i++) {
                const sample = this.reference[(this.refCursor - WINDOW - delay + i) & (HISTORY - 1)];
                power += sample * sample;
            }
            recentPower = Math.max(recentPower, power);
        }
        return recentPower > WINDOW * 0.00000025 && micPower <= 1.65 * previous.ratio * recentPower;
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
