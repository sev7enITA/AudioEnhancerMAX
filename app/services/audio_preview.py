"""Bounded local audio streaming with ordered PCM and render evidence."""
import asyncio
from base64 import b64encode
from concurrent.futures import TimeoutError
from hashlib import sha256
import json
import logging
from threading import BoundedSemaphore, Event
from time import perf_counter
from uuid import uuid4

from fastapi.responses import StreamingResponse
import numpy as np

from app.services.tts import LocalSpeechUnavailable

LOG = logging.getLogger(__name__)
WORKERS = BoundedSemaphore(2)
FORMAT = "pcm_s16le"
SIGNAL_THRESHOLD = 33  # Approximately -60 dBFS, distinguished from silent transport.


class PreviewStopped(Exception):
    pass


class AudioPreview:
    def __init__(self, push, cancelled, started, rate, channels, scope, version, build, target, *, writable=None):
        self.push = push
        self.cancelled = cancelled
        self.writable = writable
        self.started = started
        self.rate = rate
        self.channels = channels
        self.scope = scope
        self.version = version
        self.build = build
        self.target = target
        self.id = uuid4().hex
        self.frames = 0
        self.chunks = 0
        self.first_chunk_ms = self.first_signal_ms = self.first_signal_frame = None
        self.digest = sha256()
        self.receipt = None

    def elapsed(self) -> float:
        return round((perf_counter() - self.started) * 1000, 2)

    def check(self):
        if self.cancelled.is_set():
            raise PreviewStopped()
        if self.writable is not None:
            while not self.writable.wait(timeout=0.1):
                if self.cancelled.is_set():
                    raise PreviewStopped()
            if self.cancelled.is_set():
                raise PreviewStopped()

    def pcm(self, frames: np.ndarray):
        # Split even a long speech passage into bounded transport packets.
        step = self.rate // 10
        for offset in range(0, len(frames), step):
            self.check()
            block = frames[offset:offset + step].astype("<i2", copy=False)
            signal = None
            if self.first_signal_ms is None:
                rows = (np.abs(block.astype(np.int32)) >= SIGNAL_THRESHOLD).reshape(-1, self.channels)
                hits = np.flatnonzero(rows.any(axis=1))
                if hits.size:
                    signal = int(hits[0])
                    self.first_signal_ms = self.elapsed()
                    self.first_signal_frame = self.frames + signal
            if self.first_chunk_ms is None:
                self.first_chunk_ms = self.elapsed()
            data = block.tobytes()
            self.digest.update(data)
            self.push({"type": "audio", "offset": self.frames, "frames": len(block), "first_signal": signal,
                       "pcm": b64encode(data).decode("ascii")})
            self.frames += len(block)
            self.chunks += 1

    def evidence(self) -> dict:
        if self.receipt is None:
            self.receipt = self._evidence()
        return self.receipt

    def _evidence(self) -> dict:
        return {
            "schema": "aemax.audio-preview.v1", "preview_id": self.id, "scope": self.scope,
            "version": self.version, "build": self.build, "execution": "local-loopback",
            "target": self.target,
            "format": FORMAT, "sample_rate": self.rate, "channels": self.channels,
            "frame_count": self.frames, "chunks": self.chunks, "pcm_sha256": self.digest.hexdigest(),
            "signal_threshold_pcm": SIGNAL_THRESHOLD, "first_chunk_ms": self.first_chunk_ms,
            "first_signal_ms": self.first_signal_ms, "first_signal_frame": self.first_signal_frame,
            "elapsed_ms": self.elapsed(),
        }


def stream(render, *, rate: int, channels: int, scope: str, version: str, build: str,
           target: dict | None = None) -> StreamingResponse:
    started = perf_counter()

    async def events():
        if not WORKERS.acquire(blocking=False):
            yield '{"type":"error","message":"Two local previews are already running. Stop one or wait until it finishes."}\n'
            return
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue(maxsize=4)
        cancelled = Event()

        def push(message):
            if cancelled.is_set():
                raise PreviewStopped()
            packet = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            pending = asyncio.run_coroutine_threadsafe(queue.put((message["type"], packet + "\n")), loop)
            while not cancelled.is_set():
                try:
                    pending.result(timeout=0.1)
                    return
                except TimeoutError:
                    continue
            pending.cancel()
            raise PreviewStopped()

        def produce():
            try:
                push({"type": "start", "preview_id": preview.id, "format": FORMAT,
                      "sample_rate": rate, "channels": channels})
                result = render(preview)
                preview.check()
                push({"type": "complete", "result": result, "stream": preview.evidence()})
            except PreviewStopped:
                pass
            except Exception as error:
                if isinstance(error, (ValueError, LocalSpeechUnavailable, FileNotFoundError)):
                    message = str(error)
                else:
                    LOG.exception("Local audio preview %s failed", preview.id)
                    message = "The audio preview could not finish. Check the local app log."
                try:
                    push({"type": "error", "message": message, "preview_id": preview.id})
                except PreviewStopped:
                    pass
            finally:
                WORKERS.release()

        preview = AudioPreview(push, cancelled, started, rate, channels, scope, version, build, target)
        try:
            loop.run_in_executor(None, produce)
        except RuntimeError:
            WORKERS.release()
            raise
        try:
            while True:
                event_type, packet = await queue.get()
                yield packet
                if event_type in {"complete", "error"}:
                    break
        finally:
            cancelled.set()

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Accel-Buffering": "no",
    })
