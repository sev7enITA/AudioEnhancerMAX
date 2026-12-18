"""Stateful local voice activity detection for live Dialogue microphone blocks."""
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from struct import Struct

import numpy as np
from scipy.signal import resample_poly

from app.services.artifact_store import sha256_file

RATE = 24000
BLOCK = 768  # 32 ms, resampled to Silero's 512 samples at 16 kHz.
HEADER = Struct("<II")
PACKET_BYTES = HEADER.size + BLOCK * 2
START_SCORE = 0.55
END_SCORE = 0.35
MIN_RMS = 0.0025
START_BLOCKS = 2
END_BLOCKS = 14


@lru_cache(maxsize=1)
def resources():
    from faster_whisper.vad import get_assets_path, get_vad_model

    folder = Path(get_assets_path())
    files = ("silero_encoder_v5.onnx", "silero_decoder_v5.onnx")
    return get_vad_model(), {
        "engine": "silero-v5-onnx-cpu", "faster_whisper_version": version("faster-whisper"),
        "weights_sha256": {name: sha256_file(folder / name) for name in files},
        "block_ms": 32, "start_threshold": START_SCORE, "end_threshold": END_SCORE,
        "min_rms": MIN_RMS, "min_start_ms": START_BLOCKS * 32, "quiet_to_resume_ms": END_BLOCKS * 32,
    }


class VoiceActivity:
    def __init__(self):
        self.model, self.policy = resources()
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros(64, dtype=np.float32)
        self.expected = None
        self.speaking = False
        self.consecutive = 0
        self.blocks = 0
        self.echo_blocks = 0

    def detect(self, packet: bytes) -> dict | None:
        if len(packet) != PACKET_BYTES:
            raise ValueError("Invalid live microphone block length.")
        frame, echo = HEADER.unpack_from(packet)
        if echo not in (0, 1) or (self.expected is not None and frame != self.expected):
            raise ValueError("Live microphone blocks must be consecutive.")
        self.expected = frame + BLOCK
        self.blocks += 1
        self.echo_blocks += echo
        if echo:
            pcm = np.zeros(512, dtype=np.float32)
        else:
            samples = np.frombuffer(packet, dtype="<i2", offset=HEADER.size).astype(np.float32) / 32768
            pcm = resample_poly(samples, 2, 3)
        encoded = self.model.encoder_session.run(
            None, {"input": np.concatenate((self.context, pcm))[None, :]},
        )[0].reshape(1, 128)
        score, self.state = self.model.decoder_session.run(None, {"input": encoded, "state": self.state})
        self.context = pcm[-64:].copy()
        present = not echo and float(np.sqrt(np.mean(pcm * pcm))) >= MIN_RMS and float(score.item()) >= (
            END_SCORE if self.speaking else START_SCORE
        )
        self.consecutive = 0 if self.speaking == present else self.consecutive + 1
        required = END_BLOCKS if self.speaking else START_BLOCKS
        if self.consecutive < required:
            return None
        self.consecutive = 0
        self.speaking = present
        return {
            "edge": "speech_start" if present else "speech_end",
            "candidate_graph_frame": self.expected - required * BLOCK,
            "detected_graph_frame": self.expected,
        }
