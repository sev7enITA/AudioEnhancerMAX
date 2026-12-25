"""Resumable local chapter narration using the same verified takes as Studio."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from pydantic import BaseModel, ConfigDict, Field
import soundfile as sf

from app.config import DATA_DIR
from app.models.schemas import DialogueTurn
from app.models.studio_dialogue import TurnDraft
from app.release import APP_BUILD, APP_VERSION
from app.services import dialogue, studio_dubbing, studio_voice_checks
from app.services.artifact_store import atomic_json, sha256_file

ROOT = DATA_DIR / "longform"
ID = re.compile(r"[a-f0-9]{32}")
CHAPTER = re.compile(r"^#{1,2}\s+(.+)$")
CAST_TAG = re.compile(r"^\[voice:([^\]\r\n]{1,60})\]\s*")
JOBS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chapters")
LOCK = Lock()
ACTIVE: set[str] = set()


class BookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)
    script: str = Field(min_length=1, max_length=160_000)
    voice_id: str = Field(min_length=1, max_length=100)
    cast: dict[str, str] = Field(default_factory=dict, max_length=32)
    pronunciation: str = Field(default="", max_length=4000)


def chapter_plan(request: BookRequest, voices: dict) -> list[dict]:
    if request.voice_id not in voices or any(value not in voices for value in request.cast.values()):
        raise ValueError("Every narrator and character must use an installed voice.")
    chapters = []
    title, lines = request.title, []
    for number, line in enumerate(request.script.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        heading = CHAPTER.fullmatch(line)
        if heading:
            if lines:
                chapters.append({"title": title, "turns": lines})
            title, lines = heading[1][:120], []
            continue
        if line.startswith((r"\# ", r"\## ", r"\[voice:")):
            line = line[1:]
            tag = None
        else:
            tag = CAST_TAG.match(line)
        voice = request.voice_id
        if tag:
            if tag[1] not in request.cast:
                raise ValueError(f"Line {number}: assign a voice to {tag[1]}.")
            voice = request.cast[tag[1]]
            line = line[tag.end():]
        if len(line) > 2000:
            raise ValueError(f"Line {number} is longer than 2,000 characters. Break it into paragraphs.")
        if not line:
            raise ValueError(f"Line {number} needs text after its voice tag.")
        turn = DialogueTurn(text=line, voice_id=voice, language=voices[voice]["language"])
        draft = TurnDraft(turn=turn, pronunciation=request.pronunciation)
        dialogue.draft_plan(turn, draft.pronunciation, "")
        lines.append(draft.model_dump(mode="json"))
    if lines:
        chapters.append({"title": title, "turns": lines})
    if not chapters or len(chapters) > 100 or sum(len(chapter["turns"]) for chapter in chapters) > 800:
        raise ValueError("Use 1–100 chapters and no more than 800 paragraphs.")
    return chapters


def _project(identity: str) -> Path:
    if not ID.fullmatch(identity):
        raise ValueError("Invalid narration identity.")
    return ROOT / identity


def create(request: BookRequest) -> dict:
    chapters = chapter_plan(request, studio_dubbing.selected_voices())
    identity = uuid4().hex
    path = _project(identity)
    path.mkdir(parents=True, mode=0o700)
    atomic_json(path / "plan.json", {"id": identity, "title": request.title, "chapters": chapters,
                                     "build": APP_BUILD, "script_sha256": sha256(request.script.encode()).hexdigest()})
    enqueue(identity)
    return status(identity)


def _read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def status(identity: str) -> dict:
    path = _project(identity)
    plan = _read(path / "plan.json")
    state_path = path / "state.json"
    state = _read(state_path) if state_path.is_file() else {"status": "queued", "complete": 0}
    with LOCK:
        if identity not in ACTIVE and state["status"] in {"running", "queued"}:
            state["status"] = "interrupted"
    return {"id": identity, "title": plan["title"], "total": len(plan["chapters"]), **state}


def recent() -> list[dict]:
    return [status(path.parent.name) for path in sorted(ROOT.glob("*/plan.json"),
            key=lambda item: item.stat().st_mtime, reverse=True)[:20]]


def enqueue(identity: str) -> None:
    path = _project(identity)
    plan = _read(path / "plan.json")
    if plan["build"] != APP_BUILD:
        raise ValueError("This project is pinned to another build. Start a new narration with its manuscript.")
    with LOCK:
        if identity in ACTIVE:
            raise ValueError("This narration is already queued or running.")
        if (path / "book.zip").is_file() and (path / "report.json").is_file():
            raise ValueError("This narration is already complete.")
        ACTIVE.add(identity)
    JOBS.submit(_render, identity, plan)


def _render(identity: str, plan: dict) -> None:
    path = _project(identity)
    state = {"status": "running", "complete": 0}
    chapter_reports = []
    cache = ROOT / "take-cache"
    try:
        for index, chapter in enumerate(plan["chapters"], 1):
            final = path / f"chapter-{index:03d}.wav"
            proof = final.with_suffix(".json")
            previous = _read(proof) if proof.is_file() and final.is_file() else None
            if previous is None or previous["sha256"] != sha256_file(final):
                with TemporaryDirectory(prefix=".chapter-", dir=path) as temp:
                    staged = Path(temp) / "chapter.wav"
                    takes = []
                    with sf.SoundFile(staged, "w", samplerate=dialogue.RATE, channels=1, subtype="PCM_16") as audio:
                        for row, payload in enumerate(chapter["turns"]):
                            draft = TurnDraft.model_validate(payload)
                            record, report, frames, reused = studio_voice_checks.verified_turn(cache, draft, APP_VERSION, APP_BUILD)
                            if row:
                                audio.write(dialogue._silence(180))
                            audio.write(frames)
                            takes.append({"input_sha256": record["input_sha256"], "pcm_sha256": record["pcm_sha256"],
                                          "model": record["voice"], "render_id": report["render_id"], "reused": reused})
                        length = audio.tell()
                    previous = {"title": chapter["title"], "file": final.name, "sha256": sha256_file(staged),
                                "frames": length, "takes": takes}
                    staged.replace(final)
                    atomic_json(proof, previous)
            chapter_reports.append(previous)
            state["complete"] = index
            atomic_json(path / "state.json", state)
        report = {"schema": "aemax.narration.v1", "title": plan["title"], "build": APP_BUILD,
                  "script_sha256": plan["script_sha256"], "sample_rate": dialogue.RATE, "chapters": chapter_reports}
        with TemporaryDirectory(prefix=".book-", dir=path) as temp:
            staged = Path(temp) / "book.zip"
            cues = []
            position = 0
            for chapter in chapter_reports:
                seconds = position // dialogue.RATE
                cues.append(f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}\t{chapter['title']}")
                position += chapter["frames"]
            with ZipFile(staged, "w", compression=ZIP_STORED) as archive:
                for chapter in chapter_reports:
                    archive.write(path / chapter["file"], chapter["file"])
                archive.writestr("chapters.txt", "\n".join(cues) + "\n")
                archive.writestr("report.json", json.dumps(report, ensure_ascii=False, indent=2))
            report["archive_sha256"] = sha256_file(staged)
            staged.replace(path / "book.zip")
            atomic_json(path / "report.json", report)
        state["status"] = "complete"
    except (OSError, RuntimeError, ValueError) as error:
        state.update(status="error", error=str(error))
    except Exception:
        state.update(status="error", error="Narration could not finish. Check the local app log.")
        raise
    finally:
        try:
            atomic_json(path / "state.json", state)
        finally:
            with LOCK:
                ACTIVE.discard(identity)


def materialize_m4b(identity: str) -> Path:
    path = _project(identity)
    if status(identity)["status"] != "complete":
        raise ValueError("Finish the chapter narration before exporting a complete audiobook.")
    from app.services.studio_video_delivery import ffmpeg_binary

    binary = ffmpeg_binary()
    if not binary:
        raise ValueError("M4B chapter export requires a local FFmpeg installation. Chapter WAVs and cue sheet are ready in the ZIP.")
    report = _read(path / "report.json")
    chapters = report["chapters"]
    with TemporaryDirectory(prefix=".m4b-", dir=path) as temporary:
        work = Path(temporary)
        input_name = work / "chapters.txt"
        meta = work / "chapters.ffmetadata"
        staged = work / "book.m4b"
        for chapter in chapters:
            chapter_file = path / chapter["file"]
            if sha256_file(chapter_file) != chapter["sha256"]:
                raise ValueError("A chapter WAV changed. Generate it again before exporting.")
            (work / chapter_file.name).hardlink_to(chapter_file)
        input_name.write_text("".join(f"file {item['file']}\n" for item in chapters), encoding="utf-8")
        position = 0
        entries = [";FFMETADATA1"]
        for chapter in chapters:
            title = re.sub(r"([\\=;#])", r"\\\1", chapter["title"])
            entries.extend(("[CHAPTER]", f"TIMEBASE=1/{dialogue.RATE}", f"START={position}",
                            f"END={position + chapter['frames']}", f"title={title}"))
            position += chapter["frames"]
        meta.write_text("\n".join(entries) + "\n", encoding="utf-8")
        try:
            subprocess.run([binary, "-nostdin", "-v", "error", "-f", "concat", "-safe", "1", "-i", str(input_name),
                            "-f", "ffmetadata", "-i", str(meta), "-map", "0:a", "-map_chapters", "1",
                            "-c:a", "aac", "-b:a", "96k", "-f", "mp4", str(staged)],
                           check=True, capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("Could not assemble the chaptered audiobook. The WAV package is still available.") from error
        staged.replace(path / "book.m4b")
    return path / "book.m4b"


def download(identity: str) -> Path:
    path = _project(identity)
    evidence = _read(path / "report.json")
    package = path / "book.zip"
    if sha256_file(package) != evidence["archive_sha256"]:
        raise ValueError("Narration package has changed.")
    return package
