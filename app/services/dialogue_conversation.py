"""Half-duplex speech turns on the local Dialogue WebSocket."""
import asyncio
from base64 import b64encode
from collections import deque
from contextlib import aclosing, suppress
from hashlib import sha256
import json
import logging
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models.ai_governance import VoiceLicenseDeclaration
from app.services import dialogue_governance
from app.services import conversation_engine as engine
from app.services import dialogue_conversation_receipt as receipt_signing
from app.services import dialogue_live, dialogue_voice_activity as vad
from app.services.artifact_store import atomic_json
from app.utils.audio_io import get_output_path

LOG = logging.getLogger(__name__)
RATE = vad.RATE
PACKET_FRAMES = RATE // 10
PRE_ROLL = 12
UTTERANCE_BLOCKS = 24 * RATE // vad.BLOCK
INTERIM_BLOCKS = 65
MAX_TURNS = 24
MAX_HISTORY = 8


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["start"]
    language: Literal["it", "en"]
    context: str = Field(default="", max_length=1200)
    echo_cancellation: bool | None = None
    voice_license: VoiceLicenseDeclaration | None = None


def digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


class Reply:
    def __init__(self, record: dict):
        self.record = record
        self.id = record["turn"]
        self.sent = self.played = 0
        self.finished = False
        self.text = ""
        self.hash = sha256()


class Conversation:
    def __init__(self, socket, config, version, build):
        self.socket, self.config = socket, config
        self.version, self.build = version, build
        self.id = uuid4().hex
        self.started = perf_counter()
        self.changed = asyncio.Condition()
        self.detector = self.models = None
        self.pre_roll = deque(maxlen=PRE_ROLL)
        self.capture = self.interim = self.working = self.reply = None
        self.records, self.history = [], []
        self.pending = set()
        self.over_limit = False

    def millis(self):
        return round((perf_counter() - self.started) * 1000, 2)

    async def send(self, packet):
        async with self.changed:
            await self.socket.send_json(packet)

    def launch(self, job):
        task = asyncio.create_task(job)
        self.pending.add(task)
        task.add_done_callback(self.job_done)
        return task

    def job_done(self, task):
        self.pending.discard(task)
        if not task.cancelled() and (error := task.exception()):
            LOG.error("Local conversation background task failed", exc_info=error)

    def remember(self, role, content):
        self.history.append({"role": role, "text": content})
        self.history = self.history[-MAX_HISTORY:]
        while sum(len(item["text"]) for item in self.history) > 3700:
            self.history.pop(0)
        # A clipped history can start at a heard answer without its question.
        if self.history and self.history[0]["role"] == "assistant":
            self.history.pop(0)

    async def interrupt(self):
        reply = self.reply
        if reply is not None:
            async with self.changed:
                reply.record.update(status="interrupted", interrupted_ms=self.millis(), played_frames=reply.played,
                                    sent_frames=reply.sent, pcm_sha256=reply.hash.hexdigest())
                self.reply = None
                if self.working:
                    self.working.cancel()
                await self.socket.send_json({"type": "discard", "turn": reply.id})
                self.changed.notify_all()

    async def interim_text(self, turn, audio):
        try:
            text = await asyncio.to_thread(engine.recognize, audio, self.config.language)
            if self.capture is not None and turn == len(self.records) and text:
                await self.send({"type": "transcript", "turn": turn, "text": text, "final": False})
        except (RuntimeError, ValueError):
            LOG.warning("Interim conversation transcription unavailable")

    async def microphone(self, packet):
        edge = await asyncio.to_thread(self.detector.detect, packet)
        start, echo = vad.HEADER.unpack_from(packet)
        block = bytes(vad.BLOCK * 2) if echo else packet[vad.HEADER.size:]
        self.pre_roll.append((start, block))
        if edge and edge["edge"] == "speech_start":
            if len(self.records) >= MAX_TURNS:
                return "turn_limit"
            await self.interrupt()
            self.over_limit = False
            record = {"turn": len(self.records) + 1, "status": "listening", "speech_start_graph_frame": edge["candidate_graph_frame"]}
            self.records.append(record)
            self.capture = list(self.pre_roll)
            self.interim = None
            await self.send({"type": "listening", "turn": record["turn"]})
        elif self.capture is not None:
            self.capture.append((start, block))
            if len(self.capture) > UTTERANCE_BLOCKS:
                self.capture = None
                self.over_limit = True
                self.records[-1]["status"] = "utterance_limit"
                if self.interim:
                    self.interim.cancel()
                await self.send({"type": "notice", "message": "That utterance was too long. Pause, then try a shorter turn."})
            elif self.interim is None and len(self.capture) >= INTERIM_BLOCKS and self.detector.speaking:
                self.interim = self.launch(self.interim_text(len(self.records), b"".join(pcm for _, pcm in self.capture)))

        if edge and edge["edge"] == "speech_end":
            if self.over_limit:
                self.over_limit = False
                await self.send({"type": "ready"})
            elif self.capture is not None:
                if self.interim:
                    self.interim.cancel()
                capture, self.capture = self.capture, None
                record = self.records[-1]
                end = edge["candidate_graph_frame"]
                record.update(quiet_graph_frame=end, speech_edge_graph_frame=edge["detected_graph_frame"],
                              speech_end_ms=self.millis(), status="transcribing")
                # Keep the trailing phoneme context, then discard the deliberate silence.
                audio = b"".join(pcm for frame, pcm in capture if frame < end + 4 * vad.BLOCK)
                self.reply = Reply(record)
                self.working = self.launch(self.respond(self.reply, audio))
        return None

    async def audio(self, reply, pcm):
        width = 2 * PACKET_FRAMES
        for offset in range(0, len(pcm), width):
            block = pcm[offset:offset + width]
            frames = len(block) // 2
            async with self.changed:
                await self.changed.wait_for(lambda: reply is not self.reply
                                             or reply.sent + frames <= reply.played + dialogue_live.WINDOW)
                if reply is not self.reply:
                    return
                reply.record.setdefault("first_pcm_ms", self.millis())
                encoded = b64encode(block).decode("ascii")
                await self.socket.send_json({"type": "audio", "turn": reply.id, "offset": reply.sent,
                                             "frames": frames, "pcm": encoded})
                reply.hash.update(block)
                reply.sent += frames

    async def respond(self, reply, audio):
        record = reply.record
        try:
            await self.send({"type": "working", "turn": reply.id})
            text = await asyncio.to_thread(engine.recognize, audio, self.config.language)
            record["transcript_ms"] = self.millis()
            if not text:
                record["status"] = "no_clear_speech"
                self.reply = None
                await self.send({"type": "notice", "message": "I couldn't make out that turn. Please try again."})
                return
            record["transcript_sha256"] = digest(text)
            await self.send({"type": "transcript", "turn": reply.id, "text": text, "final": True})
            prior = len(self.history)
            self.remember("user", text)
            context = engine.prompt(self.config.context, self.history[-MAX_HISTORY:])
            record.update(context_sha256=digest(context), prior_messages=prior, status="responding")
            await self.send({"type": "reply", "turn": reply.id})
            async with aclosing(engine.response_sentences(self.config.language, context)) as sentences:
                async for sentence in sentences:
                    record.setdefault("first_text_ms", self.millis())
                    reply.text = " ".join(filter(None, (reply.text, sentence)))
                    await self.send({"type": "answer", "turn": reply.id, "text": reply.text})
                    audio, voice = await asyncio.to_thread(engine.speak, sentence, self.config.language)
                    observed = dialogue_governance.model_evidence(voice)
                    if record.get("voice") and (record["voice"] != voice or record["governance"]["speech_model"] != observed):
                        raise engine.ConversationUnavailable("The installed voice changed during the response.")
                    record["voice"] = voice
                    declaration = self.config.voice_license
                    record["governance"] = {
                        "role": "speech-synthesis",
                        "speech_model": observed,
                        "voice_license": dialogue_governance.voice_license(declaration.model_dump() if declaration else None),
                        "human_review": "unreviewed",
                    }
                    if reply.sent:
                        await self.audio(reply, bytes(round(RATE * 0.12) * 2))
                    await self.audio(reply, audio)
            async with self.changed:
                if self.reply is reply:
                    reply.finished = True
                    record.update(status="playing", response_sha256=digest(reply.text), sent_frames=reply.sent,
                                  pcm_sha256=reply.hash.hexdigest())
                    await self.socket.send_json({"type": "reply_end", "turn": reply.id, "frames": reply.sent})
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if self.reply is reply:
                message = str(error) if isinstance(error, engine.ConversationUnavailable) else "The local turn could not finish. Please try again."
                if not isinstance(error, engine.ConversationUnavailable):
                    LOG.exception("Local conversation turn %s failed", reply.id)
                record.update(status="failed", played_frames=reply.played, sent_frames=reply.sent,
                              pcm_sha256=reply.hash.hexdigest())
                self.reply = None
                with suppress(WebSocketDisconnect, RuntimeError, OSError):
                    await self.send({"type": "discard", "turn": reply.id})
                    await self.send({"type": "notice", "message": message})

    async def playback(self, packet):
        async with self.changed:
            reply = self.reply
            if reply is None or packet.get("turn") != reply.id:
                return  # A worklet acknowledgement for a reply just discarded.
            action = packet["type"]
            if action == "played" or action == "finished":
                frame = packet.get("frame")
                if type(frame) is not int or not reply.played <= frame <= reply.sent:
                    raise ValueError("Invalid conversation playback cursor.")
                reply.played = frame
                if action == "finished" and reply.finished and reply.played == reply.sent:
                    reply.record.update(status="complete", played_frames=frame, played_end_ms=self.millis())
                    self.remember("assistant", reply.text)
                    self.reply = None
                    await self.socket.send_json({"type": "ready", "turn": reply.id})
            elif action == "first_audio" and "first_audio_graph_frame" not in reply.record:
                frame = packet.get("graph_frame")
                quiet = reply.record["quiet_graph_frame"]
                if type(frame) is not int or not quiet <= frame <= quiet + RATE * 60:
                    raise ValueError("Invalid conversation audio timestamp.")
                reply.record.update(first_audio_graph_frame=frame, first_audio_ack_ms=self.millis(),
                                    quiet_to_first_audio_ms=round((frame - quiet) / 24, 2))
            self.changed.notify_all()

    def report(self, status):
        return {
            "schema": receipt_signing.REPORT_SCHEMA, "session_id": self.id, "status": status,
            "execution": "local-loopback", "version": self.version, "build": self.build,
            "language": self.config.language, "notes_sha256": digest(self.config.context),
            "models": self.models, "turns": self.records, "duration_ms": self.millis(),
            "governance": {"roles": ["speech-recognition", "response-generation", "speech-synthesis"],
                           "human_review": "unreviewed"},
            "microphone": {"raw_audio_saved": False, "conversation_text_saved": False,
                           "echo_cancellation": self.config.echo_cancellation,
                           "blocks": self.detector.blocks if self.detector else 0,
                           "echo_suppressed_blocks": self.detector.echo_blocks if self.detector else 0},
        }

    async def run(self):
        status, message = "stopped", None
        try:
            await self.send({"type": "preparing", "session_id": self.id})
            self.models, self.detector = await asyncio.gather(
                asyncio.to_thread(engine.prepare, self.config.language), asyncio.to_thread(vad.VoiceActivity),
            )
            self.models["activity"] = self.detector.policy
            await self.send({"type": "start", "session_id": self.id, "sample_rate": RATE, "setup_ms": self.millis()})
            while self.millis() < 15 * 60 * 1000:
                packet = await dialogue_live.read_message(self.socket, 512, microphone=True)
                if isinstance(packet, bytes):
                    if outcome := await self.microphone(packet):
                        status = outcome
                        break
                elif packet.get("type") == "stop":
                    break
                elif packet.get("type") in {"first_audio", "played", "finished"}:
                    await self.playback(packet)
                else:
                    raise ValueError("Invalid local conversation command.")
            else:
                status = "time_limit"
        except WebSocketDisconnect:
            status = "disconnected"
        except TimeoutError:
            status = "timed_out"
        except (ValueError, engine.ConversationUnavailable) as error:
            status, message = "failed", str(error)
        except Exception:
            LOG.exception("Local conversation session %s failed", self.id)
            status, message = "failed", "The local conversation could not continue."
        finally:
            jobs = list(self.pending)
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            if self.reply is not None:
                reply = self.reply
                reply.record.update(status="ended", played_frames=reply.played, sent_frames=reply.sent,
                                    pcm_sha256=reply.hash.hexdigest())
            if self.records and self.records[-1]["status"] == "listening":
                self.records[-1]["status"] = "ended"
            self.capture = None
            self.pre_roll.clear()
            self.history.clear()

        receipt = self.report(status)
        try:
            receipt = await asyncio.to_thread(receipt_signing.sign, receipt)
        except OSError:
            LOG.exception("Could not sign local conversation evidence")
        path = get_output_path(self.id, "_conversation", ".json")
        try:
            await asyncio.to_thread(atomic_json, path, receipt)
        except OSError:
            LOG.exception("Could not save local conversation evidence")
            path = None
        if status != "disconnected":
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self.send({"type": "receipt", "report": receipt, "message": message,
                                 "report_json": json.dumps(receipt, indent=2, ensure_ascii=False),
                                 "report_url": f"/outputs/{path.name}" if path else None})
                await self.socket.close()


async def serve(socket: WebSocket, version: str, build: str):
    if not dialogue_live.authorized(socket):
        await socket.close(code=1008)
        return
    if not dialogue_live.SESSIONS.acquire(blocking=False):
        await socket.close(code=1013)
        return
    try:
        await socket.accept(subprotocol=dialogue_live.PROTOCOL)
        envelope = await dialogue_live.read_message(socket, 12000)
        config = Configuration.model_validate(envelope)
        await Conversation(socket, config, version, build).run()
    except WebSocketDisconnect:
        pass
    except (ValidationError, ValueError, TimeoutError):
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.send_json({"type": "error", "message": "Set a supported language and session context."})
            await socket.close(code=1008)
    finally:
        dialogue_live.SESSIONS.release()
