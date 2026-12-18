"""Loopback duplex Dialogue session with flow control and frame-bound interruption."""
import asyncio
from base64 import b64decode
from contextlib import suppress
from hashlib import sha256
import json
import logging
from threading import BoundedSemaphore, Event
from time import perf_counter

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.config import APP_STORE_MODE
from app.models.schemas import DialogueRequest
from app.services import audio_preview, dialogue, dialogue_voice_activity
from app.services.artifact_store import atomic_json
from app.services.tts import LocalSpeechUnavailable
from app.utils.audio_io import get_output_path

LOG = logging.getLogger(__name__)
PROTOCOL = "aemax-dialogue.v1"
SESSIONS = BoundedSemaphore(2)
WINDOW = 6 * (dialogue.RATE // 10)
SOURCE_QUEUE_BLOCKS = 12
IDLE_SECONDS = 120
LIMIT = 256
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def authorized(socket: WebSocket) -> bool:
    url = socket.url
    scheme = "https" if url.scheme == "wss" else "http"
    return (
        socket.client is not None and socket.client.host in {"127.0.0.1", "::1"}
        and url.hostname in LOOPBACK
        and socket.headers.get("origin") == f"{scheme}://{url.netloc}"
        and PROTOCOL in socket.scope.get("subprotocols", [])
    )


async def read_message(socket: WebSocket, limit: int, *, microphone: bool = False) -> dict | bytes:
    packet = await asyncio.wait_for(socket.receive(), timeout=IDLE_SECONDS)
    if packet["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(packet.get("code", 1006))
    if microphone and packet.get("bytes") is not None:
        return packet["bytes"]
    raw = packet.get("text")
    if raw is None or len(raw) > limit:
        raise ValueError("Invalid live Dialogue message size or format.")
    try:
        body = json.loads(raw)
    except ValueError as error:
        raise ValueError("Invalid live Dialogue message.") from error
    if not isinstance(body, dict):
        raise ValueError("Invalid live Dialogue message.")
    return body


class Session:
    def __init__(self, socket, draft, version, build):
        self.socket = socket
        self.draft = draft
        self.queue = asyncio.Queue(maxsize=SOURCE_QUEUE_BLOCKS)
        self.changed = asyncio.Condition()
        self.cancelled = Event()
        self.writable = Event()
        self.writable.set()
        self.loop = asyncio.get_running_loop()
        self.preview = audio_preview.AudioPreview(
            self.enqueue, self.cancelled, perf_counter(), dialogue.RATE, 1, "dialogue-live", version, build,
            {"turns": len(draft.turns), "delivery": "synthesis-passage"}, writable=self.writable,
        )
        self.sent = self.played = self.command_id = 0
        self.cut = None
        self.interruption = None
        self.events = []
        self.digest = sha256()
        self.rendered = None
        self.detector = None
        self.microphone_runs = []
        self.voice_edges = []
        self.last_voice_command = 0

    def enqueue(self, packet):
        if self.cancelled.is_set():
            raise audio_preview.PreviewStopped()
        pending = asyncio.run_coroutine_threadsafe(self.queue.put(packet), self.loop)
        while not self.cancelled.is_set():
            try:
                pending.result(timeout=0.1)
                return
            except TimeoutError:
                continue
        pending.cancel()
        raise audio_preview.PreviewStopped()

    def produce(self):
        try:
            result = dialogue.render_dialogue(
                self.draft, version=self.preview.version, build=self.preview.build, preview=self.preview,
            )
            self.preview.check()
            self.enqueue({"type": "rendered", "result": result, "stream": self.preview.evidence()})
        except audio_preview.PreviewStopped:
            pass
        except Exception as error:
            message = str(error) if isinstance(error, (ValueError, LocalSpeechUnavailable)) else "Local dialogue could not finish."
            if not isinstance(error, (ValueError, LocalSpeechUnavailable)):
                LOG.exception("Local dialogue session %s failed", self.preview.id)
            with suppress(audio_preview.PreviewStopped):
                self.enqueue({"type": "error", "message": message})
        finally:
            audio_preview.WORKERS.release()

    async def send_audio(self):
        while True:
            packet = await self.queue.get()
            kind = packet["type"]
            if kind == "error":
                return "failed", packet["message"]
            async with self.changed:
                if kind == "audio":
                    end = packet["offset"] + packet["frames"]
                    await self.changed.wait_for(lambda: self.writable.is_set() and end <= self.played + WINDOW)
                    await self.socket.send_json(packet)
                    self.sent = end
                    self.digest.update(b64decode(packet["pcm"]))
                else:
                    self.rendered = packet
                    await self.socket.send_json({"type": "rendered", "frames": self.sent})
                    return None

    def cursor(self, packet) -> int:
        frame = packet.get("frame")
        if type(frame) is not int or not self.played <= frame <= self.sent:
            raise ValueError("The live audio cursor is outside the delivered samples.")
        return frame

    async def acknowledge(self, kind, packet, received_ms):
        command_id = packet.get("id")
        if type(command_id) is not int or command_id != self.command_id + 1 or command_id > LIMIT:
            raise ValueError("Live commands must be ordered and within the session limit.")
        self.command_id = command_id
        receipt = {"type": kind, "id": command_id, "received_ms": received_ms,
                   "ack_ms": self.preview.elapsed(), "sent_frame": self.sent, "reported_played_frame": self.played}
        source = packet.get("source", "manual")
        if source == "voice":
            edge_id = packet.get("edge_id")
            expected = "speech_start" if kind == "interrupt" else "speech_end"
            if (type(edge_id) is not int or not self.last_voice_command < edge_id <= len(self.voice_edges)
                    or self.voice_edges[edge_id - 1]["edge"] != expected
                    or kind == "resume" and self.interruption["source"] != "voice"):
                raise ValueError("The live command does not match local speech activity.")
            self.last_voice_command = edge_id
            receipt["edge_id"] = edge_id
        elif source != "manual":
            raise ValueError("The live command has an invalid source.")
        receipt["source"] = source
        if kind == "interrupt":
            self.interruption = receipt
        else:
            receipt.update(resume_frame=self.cut, interrupted_command=self.interruption["id"])
        self.events.append(receipt)
        await self.socket.send_json({"type": "ack", "event": receipt})

    def close_microphone(self, reason):
        if self.detector is not None:
            self.microphone_runs[-1].update(
                ended_ms=self.preview.elapsed(), end_reason=reason,
                blocks=self.detector.blocks, echo_suppressed_blocks=self.detector.echo_blocks,
            )
            self.detector = None

    async def open_microphone(self, packet):
        if self.detector is not None or len(self.microphone_runs) >= 32:
            raise ValueError("The microphone must be off before enabling voice interruption.")
        capture_id = packet.get("capture_id")
        if type(capture_id) is not int or capture_id < 1:
            raise ValueError("The microphone capture identifier is invalid.")
        try:
            self.detector = await asyncio.to_thread(dialogue_voice_activity.VoiceActivity)
        except Exception:
            LOG.exception("Local voice activity detector unavailable")
            async with self.changed:
                await self.socket.send_json({"type": "microphone_unavailable", "capture_id": capture_id})
            return
        echo = packet.get("echo_cancellation")
        self.microphone_runs.append({
            "capture_id": capture_id, "started_ms": self.preview.elapsed(),
            "echo_cancellation": echo if type(echo) is bool else None,
            "policy": self.detector.policy,
        })
        async with self.changed:
            await self.socket.send_json({"type": "microphone_ready", "capture_id": capture_id, "policy": self.detector.policy})

    async def microphone_block(self, packet):
        if self.detector is None:
            raise ValueError("Enable live voice interruption before sending microphone audio.")
        capture_id = self.microphone_runs[-1]["capture_id"]
        try:
            edge = await asyncio.to_thread(self.detector.detect, packet)
        except ValueError:
            raise
        except Exception:
            LOG.exception("Local voice activity inference stopped")
            async with self.changed:
                self.close_microphone("detector_error")
                await self.socket.send_json({"type": "microphone_unavailable", "capture_id": capture_id})
            return
        if edge:
            if len(self.voice_edges) >= LIMIT:
                async with self.changed:
                    self.close_microphone("event_limit")
                    await self.socket.send_json({"type": "microphone_unavailable", "capture_id": capture_id})
                return
            edge.update(id=len(self.voice_edges) + 1, capture_id=capture_id, elapsed_ms=self.preview.elapsed())
            self.voice_edges.append(edge)
            async with self.changed:
                await self.socket.send_json({"type": "voice_edge", "event": edge})

    async def commands(self) -> tuple[str, str | None]:
        while True:
            packet = await read_message(self.socket, 512, microphone=True)
            if isinstance(packet, bytes):
                await self.microphone_block(packet)
                continue
            received_ms = self.preview.elapsed()
            action = packet.get("type")
            if action == "microphone_on":
                await self.open_microphone(packet)
                continue
            async with self.changed:
                if action == "microphone_off":
                    self.close_microphone("disabled")
                    await self.socket.send_json({"type": "microphone_off"})
                elif action == "played":
                    frame = self.cursor(packet)
                    if self.cut is not None and frame != self.cut:
                        raise ValueError("The live audio cursor changed during interruption.")
                    self.played = frame
                elif action == "interrupt" and self.writable.is_set():
                    self.writable.clear()
                    await self.acknowledge("interrupt", packet, received_ms)
                elif (action == "checkpoint" and self.interruption is not None and self.cut is None
                      and packet.get("id") == self.interruption["id"]):
                    self.cut = self.played = self.cursor(packet)
                    self.interruption["cut_frame"] = self.cut
                    self.interruption["checkpoint_ms"] = received_ms
                elif action == "resume" and self.cut is not None:
                    if self.cursor(packet) != self.cut:
                        raise ValueError("Resume must use the exact interruption cursor.")
                    await self.acknowledge("resume", packet, received_ms)
                    self.cut = self.interruption = None
                    self.writable.set()
                elif action == "finish" and self.rendered and self.cursor(packet) == self.sent:
                    self.played = self.sent
                    return "complete", None
                elif action == "stop":
                    return "stopped", None
                else:
                    raise ValueError("This live command is invalid in the current playback state.")
                self.changed.notify_all()

    def receipt(self, status: str) -> dict:
        return {
            "schema": "aemax.dialogue-live.v1", "session_id": self.preview.id, "status": status,
            "execution": "local-loopback", "protocol": PROTOCOL,
            "version": self.preview.version, "build": self.preview.build,
            "sample_rate": dialogue.RATE, "flow_window_frames": WINDOW, "source_queue_blocks": SOURCE_QUEUE_BLOCKS,
            "sent_frames": self.sent, "reported_played_frames": self.played,
            "delivered_pcm_sha256": self.digest.hexdigest(), "events": self.events,
            "voice_interruption": {
                "transport": "loopback_in_memory", "microphone_audio_saved": False,
                "captures": self.microphone_runs, "edges": self.voice_edges,
            },
            "elapsed_ms": self.preview.elapsed(),
            "render": self.rendered if status == "complete" else None,
        }

    async def run(self):
        status, message = "disconnected", None
        tasks = set()
        try:
            await self.socket.send_json({"type": "start", "session_id": self.preview.id,
                                         "sample_rate": dialogue.RATE, "format": audio_preview.FORMAT,
                                         "window_frames": WINDOW})
            if not audio_preview.WORKERS.acquire(blocking=False):
                raise ValueError("Two local previews are already running. Stop one or wait until it finishes.")
            try:
                self.loop.run_in_executor(None, self.produce)
            except RuntimeError:
                audio_preview.WORKERS.release()
                raise
            tasks = {asyncio.create_task(self.send_audio()), asyncio.create_task(self.commands())}
            while tasks:
                done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                outcomes = await asyncio.gather(*done, return_exceptions=True)
                for outcome in outcomes:
                    if isinstance(outcome, BaseException):
                        raise outcome
                terminal = next((outcome for outcome in outcomes if outcome is not None), None)
                if terminal:
                    status, message = terminal
                    break
        except WebSocketDisconnect:
            pass
        except TimeoutError:
            status, message = "timed_out", "Dialogue closed the inactive live session."
        except ValueError as error:
            status, message = "failed", str(error)
        except Exception:
            LOG.exception("Live Dialogue connection %s failed", self.preview.id)
            status, message = "failed", "The live Dialogue session could not finish."
        finally:
            self.cancelled.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        self.close_microphone(status)
        report = self.receipt(status)
        path = get_output_path(self.preview.id, "_dialogue_live", ".json")
        try:
            await asyncio.to_thread(atomic_json, path, report)
        except OSError:
            LOG.exception("Could not save live Dialogue evidence %s", self.preview.id)
            path = None
        if status != "disconnected":
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self.socket.send_json({"type": "receipt", "report": report, "message": message,
                                             "report_url": f"/outputs/{path.name}" if path else None})
                await self.socket.close()


async def serve(socket: WebSocket, version: str, build: str):
    if not authorized(socket):
        await socket.close(code=1008)
        return
    if not SESSIONS.acquire(blocking=False):
        await socket.close(code=1013)
        return
    try:
        await socket.accept(subprotocol=PROTOCOL)
        envelope = await read_message(socket, 196608)
        if envelope.get("type") != "start":
            raise ValueError("Start a live Dialogue session before sending commands.")
        try:
            draft = DialogueRequest.model_validate(envelope.get("request"))
        except ValidationError as error:
            raise ValueError("Check the dialogue script and voice selections.") from error
        if APP_STORE_MODE and any(turn.voice_profile_id for turn in draft.turns):
            raise ValueError("Select a system voice in this build.")
        await Session(socket, draft, version, build).run()
    except WebSocketDisconnect:
        pass
    except (ValueError, TimeoutError) as error:
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.send_json({"type": "error", "message": str(error) or "Live Dialogue did not start in time."})
            await socket.close(code=1008)
    finally:
        SESSIONS.release()
