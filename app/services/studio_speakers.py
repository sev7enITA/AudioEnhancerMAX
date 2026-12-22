"""Generate signed, source-aligned speaker evidence without editing a project."""
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import Field
from scipy import __version__ as scipy_version
from scipy.signal import resample_poly
import soundfile as sf

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio, speech_screening, studio_file_identity as identity
from app.services.artifact_store import atomic_json, sha256_file
from app.services.studio_speaker_models import MODEL_ROOT, MODELS, RATE, SpeakerModels

SCHEMA = "audioenhancermax.studio-speaker-analysis/v1"
DECISION = "audioenhancermax.studio-speaker-decision/v1"
MAX_SECONDS = 60
MAX_REGIONS = 240
ASSIGN_MARGIN = 0.12
ASSIGN_MIN = 0.35
MATCH_MIN = 0.56
FRAME_RATIO = studio.RATE // RATE
LOCK = RLock()


class SpeakerAnalysis(studio.StudioModel):
    revision: int = Field(ge=1)
    asset_id: studio.IDENTITY
    start_seconds: studio.SECONDS
    end_seconds: studio.SECONDS
    language: Literal["en", "it", "other"]
    speaker_count: int | None = Field(default=None, ge=1, le=10)
    screen: bool = True
    suggest_profiles: bool = False


class SpeakerDecision(studio.StudioModel):
    revision: int = Field(ge=1)
    action: Literal["enroll", "confirm"]
    profile_id: studio.IDENTITY | None = None


def _root(project_id: str) -> Path:
    return studio.project_path(project_id) / "speaker-analysis"


def _signed(schema: str, claim: dict) -> dict:
    key = identity.signing_key(studio.studio_root() / "identity-signing")
    return {"schema": schema, "claim": claim, "signature": identity.sign(key, [schema, claim])}


def _load_signed(path: Path, schema: str) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report["schema"] != schema:
        raise ValueError("Unexpected speaker evidence version.")
    identity.verify(report["signature"], [schema, report["claim"]])
    return report


def _peaks(samples: np.ndarray) -> list:
    return [round(float(np.max(np.abs(part))), 4) for part in np.array_split(samples, 240)]


def _ranges(segments, length):
    turns = [(max(0, round(turn.start * RATE)), min(round(turn.end * RATE), length), int(turn.speaker))
             for turn in segments if 0 <= turn.speaker < 32]
    turns = [turn for turn in turns if turn[0] < turn[1]]
    points = sorted({0, length, *(value for a, b, _ in turns for value in (a, b))})
    if len(points) > MAX_REGIONS:
        raise ValueError("Too many speaker changes. Select a shorter interval.")
    ranges = []
    for first, last in zip(points, points[1:]):
        speakers = sorted({s for a, b, s in turns if a <= first and last <= b})
        if ranges and ranges[-1][2] == speakers:
            ranges[-1] = ranges[-1][0], last, speakers
        else:
            ranges.append((first, last, speakers))
    return ranges


def _anchor(samples, ranges, speaker, models):
    clean = [samples[a:b] for a, b, active in ranges if active == [speaker]]
    if not clean:
        return None
    return models.embed(np.concatenate(clean)[:RATE * 12])


def _decision_summary(status, reason=None, **extra):
    return {"status": status, **({"reason": reason} if reason else {}), **extra}


def _decode_overlap(samples, active, anchors, models):
    if len(active) > 2:
        return None, _decision_summary("unresolved", "more-than-two-overlapping-speakers")
    if len(samples) < RATE * 2 or any(anchors[s] is None for s in active):
        return None, _decision_summary("unresolved", "insufficient-clear-speech-for-attribution")
    # Give neighboring chunks 25 ms of shared context per side, within the four-second bound.
    padding = RATE // 40
    maximum_core = RATE * 4 - 2 * padding
    count = (len(samples) + maximum_core - 1) // maximum_core
    boundaries = np.linspace(0, len(samples), count + 1, dtype=int)
    aligned = np.zeros((2, len(samples)), dtype=np.float32)
    weights = np.zeros(len(samples), dtype=np.float32)
    margins = []
    try:
        for index, (first, last) in enumerate(zip(boundaries, boundaries[1:])):
            a, b = max(0, first - padding), min(len(samples), last + padding)
            chunk = samples[a:b]
            separated = models.separate(chunk)
            if separated is None:
                return None, _decision_summary("unresolved", "verified-separator-unavailable")
            vectors = [models.embed(candidate) for candidate in separated]
            if any(vector is None for vector in vectors):
                return None, _decision_summary("unresolved", "unattributed-separated-voice")
            matrix = np.dot(np.stack([anchors[s] for s in active]), np.stack(vectors).T)
            direct, swapped = float(matrix.trace()), float(np.fliplr(matrix).trace())
            order = [0, 1] if direct >= swapped else [1, 0]
            margin = abs(direct - swapped)
            if margin < ASSIGN_MARGIN or np.min(matrix[[0, 1], order]) < ASSIGN_MIN:
                return None, _decision_summary("unresolved", "ambiguous-speaker-attribution")
            margins.append(round(margin, 4))
            ramp = np.ones(len(chunk), dtype=np.float32)
            if index:
                ramp[:2 * padding] = np.linspace(0, 1, 2 * padding)
            if index < count - 1:
                ramp[-2 * padding:] = np.linspace(1, 0, 2 * padding)
            aligned[:, a:b] += separated[order] * ramp
            weights[a:b] += ramp
    except (RuntimeError, ValueError):
        return None, _decision_summary("unresolved", "local-separation-failed")
    return aligned / weights, _decision_summary("estimated-separation", assignment_margins=margins)



def _screen_segment(original, active, language, enabled, model, session):
    def status(reason):
        return _decision_summary("indeterminate", reason)

    if not enabled:
        return status("screening-disabled")
    if len(active) != 1:
        return status("overlapping-speakers" if active else "no-diarized-speech")
    if language != "en":
        return status("language-outside-pilot")
    result = speech_screening.screen_samples(original, {}, model, language, session_factory=session)
    screening = status(result.get("reason", "uncalibrated-model-score"))
    if result["windows"]:
        screening.update(windows=result["windows"], model=result.get("model"),
                         voiced_activity=result.get("voiced_activity"))
    return screening


def _registry_path() -> Path:
    directory = studio.studio_root() / "private-speaker-profiles"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise OSError("Speaker profiles require an owner-only local directory.")
    return directory / "profiles.json"


def _profiles() -> dict:
    path = _registry_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _suggest(vector, profiles, digest):
    if vector is None:
        return None
    scores = sorted(((float(np.dot(vector, item["embedding"])), profile_id)
                     for profile_id, item in profiles.items()
                     if item["source_sha256"] != digest and item["model_sha256"] == MODELS["embedding"][1]),
                    reverse=True)
    if not scores:
        return None
    score, profile_id = scores[0]
    if score < MATCH_MIN or (len(scores) > 1 and score - scores[1][0] < 0.08):
        return None
    return {"profile_id": profile_id, "similarity": round(score, 4), "status": "needs-review"}


def analyze(project: dict, body: SpeakerAnalysis) -> dict:
    asset = next((item for item in project["assets"] if item["id"] == body.asset_id), None)
    if asset is None:
        raise ValueError("Select an available source from the saved project.")
    first, last = (round(value * RATE) for value in (body.start_seconds, body.end_seconds))
    if not 2 * RATE <= last - first <= MAX_SECONDS * RATE:
        raise ValueError("Select a source interval between 2 and 60 seconds.")
    pcm = studio.checked_pcm(project["id"], asset)
    with sf.SoundFile(pcm) as source:
        if source.samplerate != studio.RATE or last * FRAME_RATIO > len(source):
            raise ValueError("The selection exceeds the source waveform.")
        source.seek(first * FRAME_RATIO)
        original = source.read((last - first) * FRAME_RATIO, dtype="float32", always_2d=True).mean(axis=1)
    if not np.isfinite(original).all():
        raise ValueError("The source contains invalid PCM.")
    samples = resample_poly(original, 1, FRAME_RATIO).astype(np.float32)
    models = SpeakerModels()
    ranges = _ranges(models.diarize(samples, body.speaker_count), len(samples))
    labels = sorted({speaker for _, _, active in ranges for speaker in active})
    if len(labels) > 10:
        raise ValueError("Select a shorter interval with up to 10 detected speakers.")
    anchors = {s: _anchor(samples, ranges, s, models) for s in labels}
    tracks = {s: np.zeros_like(samples) for s in labels}
    analysis_id = uuid4().hex
    source_digest = asset["sha256"]
    f18_path = MODEL_ROOT / "nes2net.onnx"
    f18_model = f18_path if body.screen and f18_path.is_file() else None

    @cache
    def load_f18(path):
        try:
            return speech_screening._session(path), None
        except (OSError, ValueError, RuntimeError) as error:
            return None, error

    def f18_session(path):
        engines, error = load_f18(path)
        if error is not None:
            raise error
        return engines

    intervals = []
    for a, b, active in ranges:
        if len(active) == 1:
            tracks[active[0]][a:b] = samples[a:b]
            separation = _decision_summary("source-single-speaker")
        elif active:
            split, separation = _decode_overlap(samples[a:b], active, anchors, models)
            if split is not None:
                for speaker, signal in zip(active, split):
                    tracks[speaker][a:b] = signal
        else:
            separation = _decision_summary("no-diarized-speech")
        intervals.append({
            "start_frame": first + a, "end_frame": first + b, "speakers": active, "separation": separation,
            "screening": _screen_segment(original[a * FRAME_RATIO:b * FRAME_RATIO], active,
                                         body.language, body.screen, f18_model, f18_session),
        })
    directory = _root(project["id"])
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK:
        profiles = _profiles() if body.suggest_profiles else {}
    with TemporaryDirectory(prefix=".pending-", dir=directory) as staging:
        stage = Path(staging)
        sf.write(stage / "source.wav", samples, RATE, subtype="FLOAT")
        voices = []
        for speaker, isolated in tracks.items():
            token = f"voice-{speaker}"
            path = stage / f"{token}.wav"
            sf.write(path, isolated, RATE, subtype="FLOAT")
            voices.append({"speaker": speaker, "id": token, "audio_sha256": sha256_file(path),
                           "peaks": _peaks(isolated), "can_enroll": anchors[speaker] is not None,
                           "profile_candidate": _suggest(anchors[speaker], profiles, source_digest)})
        document = {key: project[key] for key in studio.StudioDocument.model_fields}
        claim = {
            "id": analysis_id, "created_at": studio.now(), "project_id": project["id"],
            "revision": body.revision, "revision_sha256": sha256(identity.canonical(document)).hexdigest(),
            "app_version": APP_VERSION, "app_build": APP_BUILD,
            "source": {"id": body.asset_id, "original_sha256": source_digest,
                       "studio_pcm_sha256": asset.get("pcm_sha256"), "preview_sha256": sha256_file(stage / "source.wav")},
            "interval": {"start_frame": first, "end_frame": last, "sample_rate_hz": RATE, "end_exclusive": True},
            "source_peaks": _peaks(samples), "voices": voices, "regions": intervals,
            "models": models.evidence, "language": body.language, "language_basis": "operator-declared",
            "speaker_count_hint": body.speaker_count,
            "methods": {"mono": "mean-of-Studio-PCM-channels", "resampler": "scipy.signal.resample_poly",
                        "scipy": scipy_version, "decoder": "libsndfile " + sf.__libsndfile_version__,
                        "embedding_minimum_seconds": 2, "chunk_max_seconds": 4,
                        "crossfade_ms": 50, "assignment_cosine_floor": ASSIGN_MIN,
                        "assignment_margin_floor": ASSIGN_MARGIN, "profile_cosine_floor": MATCH_MIN,
                        "profile_margin_floor": 0.08},
            "screening_enabled": body.screen, "profile_suggestions_enabled": body.suggest_profiles,
            "review_status": "unreviewed-analysis",
        }
        _require_revision(project["id"], body.revision)
        report = _signed(SCHEMA, claim)
        atomic_json(stage / "report.json", report)
        stage.rename(directory / analysis_id)
    return report


def _require_revision(project_id, revision):
    if studio.get_project(project_id)["revision"] != revision:
        raise studio.StaleStudioProject("The saved project changed. Run a new speaker analysis.")


def report_for(project_id, analysis_id):
    return _load_signed(_root(project_id) / analysis_id / "report.json", SCHEMA)


def _voice(claim, token):
    voice = next((item for item in claim["voices"] if item["id"] == token), None)
    if voice is None:
        raise FileNotFoundError("The selected voice was not found.")
    return voice


def preview_path(project_id, analysis_id, token):
    claim = report_for(project_id, analysis_id)["claim"]
    wanted = claim["source"]["preview_sha256"] if token == "source" else _voice(claim, token)["audio_sha256"]
    path = _root(project_id) / analysis_id / f"{token}.wav"
    if sha256_file(path) != wanted:
        raise ValueError("The saved speaker audio no longer matches its evidence.")
    return path


def decide(project_id, analysis_id, token, body):
    _require_revision(project_id, body.revision)
    report = report_for(project_id, analysis_id)
    claim = report["claim"]
    if claim["revision"] != body.revision:
        raise studio.StaleStudioProject("Open the matching analysis revision before reviewing a profile.")
    voice = _voice(claim, token)
    destination = _root(project_id) / analysis_id / f"{token}.decision.json"
    with LOCK:
        if destination.exists():
            return _load_signed(destination, DECISION)
        profiles = _profiles()
        if body.action == "enroll":
            if not voice["can_enroll"] or len(profiles) >= 100:
                raise ValueError("Enrollment requires clear speech and space in the local profile list.")
            pcm, _ = sf.read(preview_path(project_id, analysis_id, token), dtype="float32")
            first = claim["interval"]["start_frame"]
            ranges = [(r["start_frame"] - first, r["end_frame"] - first, r["speakers"]) for r in claim["regions"]]
            vector = _anchor(pcm, ranges, voice["speaker"], SpeakerModels())
            if vector is None:
                raise ValueError("The source has insufficient clear speech for enrollment.")
            profile_id = uuid4().hex
            profiles[profile_id] = {"embedding": vector.tolist(), "source_sha256": claim["source"]["original_sha256"],
                                    "model_sha256": MODELS["embedding"][1]}
        else:
            candidate = voice.get("profile_candidate") or {}
            profile_id = body.profile_id
            if profile_id not in profiles or candidate.get("profile_id") != profile_id:
                raise ValueError("This profile is no longer an available match for the selected voice.")
        decision = _signed(DECISION, {"action": body.action, "profile_id": profile_id,
                                      "analysis_id": analysis_id, "voice_id": token,
                                      "analysis_signature": report["signature"]["value"],
                                      "revision": body.revision, "source_sha256": claim["source"]["original_sha256"],
                                      "confirmed_at": studio.now(), "actor": "local-operator"})
        if body.action == "enroll":
            atomic_json(_registry_path(), profiles)
        try:
            atomic_json(destination, decision)
        except OSError:
            if body.action == "enroll":
                profiles.pop(profile_id)
                atomic_json(_registry_path(), profiles)
            raise
        return decision


def list_profiles():
    with LOCK:
        return {"profiles": sorted(_profiles())}


def remove_profile(profile_id):
    with LOCK:
        profiles = _profiles()
        if profile_id not in profiles:
            raise FileNotFoundError("The local speaker profile was not found.")
        profiles.pop(profile_id)
        atomic_json(_registry_path(), profiles)
