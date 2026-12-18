import {DialogueMicrophone} from './dialogue-microphone-worklet.js';

class DialogueAudio extends AudioWorkletProcessor {
    constructor(options) {
        super();
        this.conversation = Boolean(options?.processorOptions?.conversation);
        this.resetPlayback(null);
        this.controls = [];
        this.microphone = new DialogueMicrophone();
        this.port.onmessage = ({data}) => {
            if (data.type === 'reply' && this.conversation) {
                this.resetPlayback(data.turn);
            } else if (data.type === 'discard' && this.conversation) {
                if (data.turn === this.turn) this.resetPlayback(null);
            } else if (data.type === 'pcm') {
                if (this.conversation && data.turn !== this.turn) return;
                this.queue.push(data.pcm);
                this.buffered += data.pcm.length;
            } else if (data.type === 'end') {
                if (!this.conversation || data.turn === this.turn) this.finalFrame = data.frame;
            } else if (data.type === 'microphone') {
                this.microphone.enable(data.enabled);
            } else if (!this.conversation) {
                this.controls.push(data);
            }
        };
    }

    resetPlayback(turn) {
        this.turn = turn;
        this.queue = [];
        this.buffered = 0;
        this.offset = 0;
        this.cursor = 0;
        this.lastReported = 0;
        this.state = 'playing';
        this.primed = false;
        this.firstSignal = false;
        this.waiting = false;
        this.underruns = 0;
        this.finalFrame = null;
        this.ended = false;
    }

    process(inputs, outputs) {
        const channel = outputs[0]?.[0];
        if (!channel || this.ended && !this.conversation) return true;
        for (const control of this.controls.splice(0)) {
            this.state = control.type === 'interrupt' ? 'paused' : 'playing';
            this.port.postMessage({type:'control', id:control.id, frame:this.cursor, graphFrame:currentFrame});
        }
        if (this.state === 'playing' && !this.ended && (!this.conversation || this.turn !== null)) this.play(channel);
        this.microphone.process(inputs[0]?.[0], channel, currentFrame, this.port);
        return true;
    }

    play(channel) {
        if (!this.primed) {
            if (this.buffered < sampleRate / 10 && this.finalFrame === null) return;
            this.primed = true;
        }
        let written = 0;
        while (written < channel.length && this.queue.length) {
            const block = this.queue[0];
            const count = Math.min(channel.length - written, block.length - this.offset);
            const samples = block.subarray(this.offset, this.offset + count);
            channel.set(samples, written);
            if (!this.firstSignal) {
                const signal = samples.findIndex(value => Math.abs(value) >= 33 / 32768);
                if (signal >= 0) {
                    this.firstSignal = true;
                    this.port.postMessage({type:'signal', turn:this.turn, graphFrame:currentFrame + written + signal});
                }
            }
            this.offset += count;
            this.cursor += count;
            this.buffered -= count;
            written += count;
            if (this.offset === block.length) {
                this.queue.shift();
                this.offset = 0;
            }
        }
        if (this.cursor - this.lastReported >= sampleRate / 10) {
            this.lastReported = this.cursor;
            this.port.postMessage({type:'played', turn:this.turn, frame:this.cursor});
        }
        if (this.finalFrame === this.cursor) {
            this.ended = true;
            this.port.postMessage({type:'finish', turn:this.turn, frame:this.cursor, underruns:this.underruns,
                                   graphFrame:currentFrame + written});
        } else {
            const empty = written < channel.length;
            if (empty && !this.waiting && this.firstSignal) this.underruns++;
            this.waiting = empty;
        }
    }
}

registerProcessor('aem-dialogue-audio', DialogueAudio);
