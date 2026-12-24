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
from app.services import project_studio as studio, speech_screening, studio_speaker_labels, transcription, studio_file_identity as identity
from app.services.artifact_store import atomic_json, sha256_file
from app.services.studio_speaker_models import MODEL_ROOT, MODELS, RATE, SpeakerModels

SCHEMA = "audioenhancermax.studio-speaker-analysis/v1"
DECISION = "audioenhancermax.studio-speaker-decision/v1"
TRANSCRIPT = "audioenhancermax.studio-speaker-transcript/v1"
MAX_SECONDS = 60
MAX_REGIONS = 240
ASSIGN_MARGIN = 0.12
ASSIGN_MIN = 0.35
OVERLAP_MIN_FRAMES = round(0.20 * RATE)
ATTRIBUTION_MIN_SECONDS = 0.65
CONTEXT_FRAMES = RATE
CHUNK_MAX_FRAMES = 4 * RATE
SEPARATOR_PADDING = RATE // 40
SEPARATOR_PEAK = 0.5
MAX_SEPARATOR_GAIN = 64
MAX_RELATIVE_MIX_RESIDUAL = 0.70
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


def _overlap_context(samples, ranges, index):
    first, last, active = ranges[index]
    allowed = set(active)
    left, right = first, last
    for start, _, speakers in reversed(ranges[:index]):
        if not allowed.issuperset(speakers) or first - left >= CONTEXT_FRAMES:
            break
        left = max(start, first - CONTEXT_FRAMES)
    for _, end, speakers in ranges[index + 1:]:
        if not allowed.issuperset(speakers) or right - last >= CONTEXT_FRAMES:
            break
        right = min(end, last + CONTEXT_FRAMES)
    return samples[left:right], (first - left, last - left)


def _decode_overlap(samples, active, anchors, models, *, core=None):
    if len(active) > 2:
        return None, _decision_summary("unresolved", "more-than-two-overlapping-speakers")
    first, last = core if core is not None else (0, len(samples))
    if last - first < OVERLAP_MIN_FRAMES:
        return None, _decision_summary("unresolved", "overlap-below-minimum-duration")
    if len(samples) < RATE * ATTRIBUTION_MIN_SECONDS or any(anchors[s] is None for s in active):
        return None, _decision_summary("unresolved", "insufficient-clear-speech-for-attribution")
    # Keep shared context around adjacent chunks and emit samples only for the
    # diarized overlap. The context can improve attribution without editing
    # neighboring original single-voice samples.
    maximum_core = CHUNK_MAX_FRAMES - 2 * SEPARATOR_PADDING
    length = last - first
    count = (length + maximum_core - 1) // maximum_core
    boundaries = np.linspace(first, last, count + 1, dtype=int).tolist()
    aligned = np.zeros((2, length), dtype=np.float32)
    weights = np.zeros(length, dtype=np.float32)
    windows = []
    anchor_matrix = np.stack([anchors[s] for s in active])
    try:
        for index, (begin, end) in enumerate(zip(boundaries, boundaries[1:])):
            output_start = max(first, begin - SEPARATOR_PADDING)
            output_end = min(last, end + SEPARATOR_PADDING)
            allowance = (CHUNK_MAX_FRAMES - (output_end - output_start)) // 2
            a = max(0, output_start - allowance)
            b = min(len(samples), output_end + allowance)
            chunk = samples[a:b]
            peak = float(np.max(np.abs(chunk)))
            gain = min(MAX_SEPARATOR_GAIN, SEPARATOR_PEAK / peak) if peak else 1.0
            separated = models.separate(chunk * gain)
            if separated is None:
                return None, _decision_summary("unresolved", "verified-separator-unavailable")
            vectors = [models.embed(candidate, minimum_seconds=ATTRIBUTION_MIN_SECONDS) for candidate in separated]
            if any(vector is None for vector in vectors):
                return None, _decision_summary("unresolved", "unattributed-separated-voice")
            matrix = anchor_matrix @ np.stack(vectors).T
            direct, swapped = float(matrix.trace()), float(np.fliplr(matrix).trace())
            order = [0, 1] if direct >= swapped else [1, 0]
            margin = abs(direct - swapped)
            scores = matrix[[0, 1], order]
            windows.append({"relative_start_frame": a - first, "relative_end_frame": b - first,
                            "input_gain": round(gain, 6), "assignment_margin": round(margin, 4),
                            "assignment_cosines": [round(float(score), 4) for score in scores]})
            if margin < ASSIGN_MARGIN or np.min(scores) < ASSIGN_MIN:
                return None, _decision_summary("unresolved", "ambiguous-speaker-attribution", windows=windows)
            # The separator can return independently normalized stems.
            # Estimate positive levels against the source in the overlap itself.
            candidates = separated[order, output_start - a:output_end - a].T.astype(np.float64)
            target = samples[output_start:output_end].astype(np.float64)
            coefficients, _, rank, _ = np.linalg.lstsq(candidates, target, rcond=1e-3)
            residual = np.linalg.norm(target - candidates @ coefficients) / max(np.linalg.norm(target), 1e-12)
            windows[-1].update(stem_gains=[round(float(g), 6) for g in coefficients],
                               relative_mix_residual=round(float(residual), 4))
            if rank != 2 or np.any(coefficients <= 0) or residual > MAX_RELATIVE_MIX_RESIDUAL:
                return None, _decision_summary("unresolved", "inconsistent-separated-levels", windows=windows)
            ramp = np.ones(output_end - output_start, dtype=np.float32)
            if index:
                width = begin + SEPARATOR_PADDING - output_start
                ramp[:width] = np.linspace(0, 1, width)
            if index < count - 1:
                width = output_end - (end - SEPARATOR_PADDING)
                ramp[-width:] = np.linspace(1, 0, width)
            rel = slice(output_start - first, output_end - first)
            aligned[:, rel] += (candidates * coefficients).T * ramp
            weights[rel] += ramp
    except (RuntimeError, ValueError, np.linalg.LinAlgError):
        return None, _decision_summary("unresolved", "local-separation-failed", windows=windows)
    return aligned / weights, _decision_summary(
        "estimated-separation", assignment_margins=[window["assignment_margin"] for window in windows], windows=windows)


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


def _source_graph(source_id, source_digest, analysis_id, intervals, voices):
    source = f"source:{source_id}"
    analysis = f"analysis:{analysis_id}"
    entities = [{"id": source, "kind": "media-source", "sha256": source_digest},
                {"id": analysis, "kind": "speaker-analysis"}]
    relations = [{"from": analysis, "to": source, "relation": "analyzes"}]
    for voice in voices:
        active = [r for r in intervals if voice["speaker"] in r["speakers"]]
        fingerprint = sha256(identity.canonical([
            "audioenhancermax.voice-observation/v1", source_digest, voice["speaker"],
            [[r["start_frame"], r["end_frame"]] for r in active],
        ])).hexdigest()
        voice["evidence_fingerprint"] = fingerprint
        entity = f"voice:{fingerprint}"
        entities.append({"id": entity, "kind": "pseudonymous-voice", "solo_sha256": voice["audio_sha256"]})
        relations.append({"from": analysis, "to": entity, "relation": "observes"})
    by_speaker = {v["speaker"]: "voice:" + v["evidence_fingerprint"] for v in voices}
    for r in intervals:
        if not r["speakers"]:
            continue
        entity = f"{analysis}:frames:{r['start_frame']}-{r['end_frame']}"
        entities.append({"id": entity, "kind": "speech-interval", "start_frame": r["start_frame"],
                         "end_frame": r["end_frame"], "status": r["separation"]["status"]})
        relations.append({"from": entity, "to": source, "relation": "occurs-in"})
        for speaker in r["speakers"]:
            relations.append({"from": by_speaker[speaker], "to": entity, "relation": "active-in"})
    return {"schema": "audioenhancermax.media-voice-graph/v1", "entities": entities, "relations": relations}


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
    attribution = None
    if body.speaker_count is None:
        ranges, attribution = studio_speaker_labels.reconcile(samples, ranges, models)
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
    for index, (a, b, active) in enumerate(ranges):
        if len(active) == 1:
            tracks[active[0]][a:b] = samples[a:b]
            separation = _decision_summary("source-single-speaker")
        elif active:
            context, core = _overlap_context(samples, ranges, index) if len(active) == 2 else (samples[a:b], None)
            split, separation = _decode_overlap(context, active, anchors, models, core=core)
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
        graph = _source_graph(body.asset_id, source_digest, analysis_id, intervals, voices)
        document = {key: project[key] for key in studio.StudioDocument.model_fields}
        claim = {
            "id": analysis_id, "created_at": studio.now(), "project_id": project["id"],
            "revision": body.revision, "revision_sha256": sha256(identity.canonical(document)).hexdigest(),
            "app_version": APP_VERSION, "app_build": APP_BUILD,
            "source": {"id": body.asset_id, "original_sha256": source_digest,
                       "studio_pcm_sha256": asset.get("pcm_sha256"), "preview_sha256": sha256_file(stage / "source.wav")},
            "interval": {"start_frame": first, "end_frame": last, "sample_rate_hz": RATE, "end_exclusive": True},
            "source_peaks": _peaks(samples), "voices": voices, "regions": intervals, "graph": graph,
            "models": models.evidence, "language": body.language, "language_basis": "operator-declared",
            "speaker_count_hint": body.speaker_count, "label_attribution": attribution,
            "methods": {"mono": "mean-of-Studio-PCM-channels", "resampler": "scipy.signal.resample_poly",
                        "scipy": scipy_version, "decoder": "libsndfile " + sf.__libsndfile_version__,
                        "embedding_minimum_seconds": 2, "chunk_max_seconds": CHUNK_MAX_FRAMES / RATE,
                        "overlap_separation": "contextual-two-speaker-v2",
                        "overlap_minimum_seconds": OVERLAP_MIN_FRAMES / RATE,
                        "attribution_minimum_seconds": ATTRIBUTION_MIN_SECONDS,
                        "context_max_seconds_per_side": CONTEXT_FRAMES / RATE,
                        "context_allows_only_diarized_pair": True,
                        "separator_target_peak": SEPARATOR_PEAK, "separator_max_gain": MAX_SEPARATOR_GAIN,
                        "stem_level_method": "positive-gain-fit-to-source",
                        "relative_mix_residual_ceiling": MAX_RELATIVE_MIX_RESIDUAL,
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


def label_source_captions(project_id: str, analysis_id: str, revision: int) -> dict:
    from app.services.studio_dialogue import current_project, document_for

    project = current_project(project_id, revision)
    claim = report_for(project_id, analysis_id)["claim"]
    if (claim["project_id"], claim["revision"]) != (project_id, revision):
        raise studio.StaleStudioProject("Run speaker analysis on the current caption revision before proposing labels.")
    asset = studio.read_asset(project_id, claim["source"]["id"])
    if asset["sha256"] != claim["source"]["original_sha256"]:
        raise ValueError("The source differs from the signed speaker analysis.")
    studio.checked_pcm(project_id, asset)
    document = document_for(project)
    assigned = 0
    for cue in document.captions:
        if cue.asset_id != asset["id"] or cue.speaker:
            continue
        start, end = round(cue.start * RATE), round(cue.end * RATE)
        candidates = set()
        covered = 0
        for interval in claim["regions"]:
            overlap = min(interval["end_frame"], end) - max(interval["start_frame"], start)
            if overlap <= 0 or not interval["speakers"]:
                continue
            candidates.update(interval["speakers"])
            covered += overlap
        if len(candidates) != 1 or covered < (end - start) * 0.8:
            continue
        candidate = next(iter(candidates))
        number = next(index for index, value in enumerate(claim["voices"], 1) if value["speaker"] == candidate)
        cue.speaker = f"Voice {number} · {analysis_id[:8]}"
        cue.reviewed = False
        cue.reviewed_at = None
        assigned += 1
    if not assigned:
        raise ValueError("No unlabelled caption matches one speaker for enough of its duration.")
    updated = studio.save_project(project_id, revision, document, f"Proposed {assigned} speaker caption labels")
    return {"project": updated, "assigned": assigned, "analysis_id": analysis_id}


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


def _transcript_utterances(segments, intervals, origin, voice_entity):
    utterances = []
    for segment in segments:
        words = []
        for word in segment.get("words", ()):
            start = origin + round(word["start"] * RATE)
            end = origin + round(word["end"] * RATE)
            if start >= end or not word["word"]:
                continue
            covered = [r for r in intervals if r["start_frame"] < end and start < r["end_frame"]]
            samples = sum(min(end, r["end_frame"]) - max(start, r["start_frame"]) for r in covered)
            if samples * 2 < end - start:
                continue
            words.append({"text": word["word"], "start_frame": max(start, covered[0]["start_frame"]),
                          "end_frame": min(end, covered[-1]["end_frame"]),
                          "probability": word["probability"],
                          "source_intervals": [[r["start_frame"], r["end_frame"]] for r in covered]})
        if words:
            utterances.append({"id": f"{voice_entity}:utterance:{len(utterances) + 1}", "voice": voice_entity,
                               "text": " ".join(w["text"] for w in words),
                               "start_frame": words[0]["start_frame"], "end_frame": words[-1]["end_frame"],
                               "words": words})
    return utterances


def transcribe_voice(project_id, analysis_id, token, revision):
    _require_revision(project_id, revision)
    report = report_for(project_id, analysis_id)
    claim = report["claim"]
    if claim["revision"] != revision:
        raise studio.StaleStudioProject("Open the matching analysis revision before transcribing a voice.")
    voice = _voice(claim, token)
    fingerprint = voice.get("evidence_fingerprint")
    if fingerprint is None:
        raise ValueError("Run speaker analysis again to create a voice evidence fingerprint.")
    destination = _root(project_id) / analysis_id / f"{token}.transcript.json"
    path = preview_path(project_id, analysis_id, token)
    if destination.exists():
        return _load_signed(destination, TRANSCRIPT)
    regions = [r for r in claim["regions"] if voice["speaker"] in r["speakers"]
               and r["separation"]["status"] in {"source-single-speaker", "estimated-separation"}]
    entity = f"voice:{fingerprint}"
    result = {"language": None, "model": None, "runtime": None}
    utterances = []
    if regions:
        audio, rate = sf.read(path, dtype="float32")
        if rate != RATE or audio.ndim != 1:
            raise ValueError("The saved Solo is invalid.")
        peak = float(np.max(np.abs(audio)))
        if peak > 0:
            audio *= min(64.0, 0.9 / peak)
            language = claim["language"]
            try:
                result = transcription.transcribe_solo_audio(audio, language if language != "other" else None)
            except RuntimeError as error:
                raise ValueError("Local transcription failed. Verify the offline Whisper model is installed.") from error
            utterances = _transcript_utterances(result["segments"], regions, claim["interval"]["start_frame"], entity)
    evidence = _signed(TRANSCRIPT, {
        "analysis_id": analysis_id, "analysis_signature": report["signature"]["value"], "revision": revision,
        "source_sha256": claim["source"]["original_sha256"], "solo_sha256": voice["audio_sha256"],
        "voice": entity, "language": result["language"], "model": result["model"], "runtime": result["runtime"],
        "sample_rate_hz": RATE, "review_status": "unreviewed-machine-transcript", "created_at": studio.now(),
        "utterances": utterances,
    })
    _require_revision(project_id, revision)
    atomic_json(destination, evidence)
    return evidence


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
