"""Append verified Studio WAVs as alternate tracks without encoding video."""

from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess

import av
import soundfile as sf
from pydantic import Field

from app.services import project_studio as studio
from app.services.artifact_store import atomic_json, sha256_file

ISO_LANGUAGE = {"it": "ita", "en": "eng", "fr": "fra", "es": "spa", "de": "deu", "pt": "por",
                "nl": "nld", "ja": "jpn", "ko": "kor", "zh": "zho", "ar": "ara", "uk": "ukr",
                "ru": "rus", "hi": "hin", "tr": "tur", "pl": "pol", "und": "und"}


class AudioLabel(studio.StudioModel):
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    title: str = Field(default="Studio mix", min_length=1, max_length=80, pattern=r"^[^\r\n\x00]+$")


class AlternateRender(AudioLabel):
    render_job_id: studio.IDENTITY


class VideoDelivery(AudioLabel):
    additional_tracks: list[AlternateRender] = Field(default_factory=list, max_length=7)


def ffmpeg_binary() -> str | None:
    return shutil.which("ffmpeg") or next((str(value) for value in (
        Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg"),
    ) if value.is_file()), None)


def _start(stream) -> Fraction:
    return (stream.start_time or 0) * stream.time_base


def _end(stream) -> Fraction:
    if stream.duration is None or stream.duration <= 0:
        raise ValueError("The source video has no measurable stream duration.")
    return _start(stream) + stream.duration * stream.time_base


def _packet_digests(container, count: int) -> list[str]:
    hashes = [sha256() for _ in range(count)]
    for packet in container.demux():
        if packet.size and packet.stream.index < count:
            digest = hashes[packet.stream.index]
            digest.update(packet.size.to_bytes(8, "big"))
            digest.update(bytes(packet))
    return [digest.hexdigest() for digest in hashes]


def mux(source: Path, audio_path: Path, target: Path, params: VideoDelivery, progress) -> dict:
    return mux_tracks(source, [(audio_path, params)], target, progress)


def mux_tracks(source: Path, tracks: list[tuple[Path, AudioLabel]], target: Path, progress) -> dict:
    languages = [ISO_LANGUAGE.get(label.language, label.language) for _, label in tracks]
    if not 1 <= len(tracks) <= 8 or len(set(languages)) != len(languages):
        raise ValueError("Select one to eight alternate WAVs with distinct language codes.")
    binary = ffmpeg_binary()
    if not binary:
        raise ValueError("Alternate MP4 delivery requires a local FFmpeg installation.")
    try:
        with av.open(str(source), mode="r") as original:
            streams = list(original.streams)
            if any(stream.type not in {"video", "audio", "subtitle"} for stream in streams):
                raise ValueError("This MP4 export cannot preserve one of the source's extra tracks. Choose a video with audio, video and subtitle tracks only.")
            pictures = [item for item in original.streams.video if not item.disposition & av.stream.Disposition.attached_pic]
            if len(pictures) != 1 or not original.streams.audio:
                raise ValueError("Select a video with one picture track and at least one original audio track.")
            picture = pictures[0]
            anchor = _start(original.streams.audio[0])
            for audio_path, _ in tracks:
                with sf.SoundFile(audio_path) as audio:
                    if audio.samplerate != studio.RATE or audio.channels not in (1, 2) or not len(audio):
                        raise ValueError("Use a completed 48 kHz mono or stereo Studio WAV for each language.")
                    if anchor + Fraction(len(audio), studio.RATE) > _end(picture) + Fraction(1, 1000):
                        raise ValueError("An alternate WAV extends past the picture. Trim the Studio mix to the source duration.")
            first_audio_index = len(original.streams.audio)
            expected = [(item.type, item.codec_context.name) for item in streams] + [("audio", "aac")] * len(tracks)
            packets = _packet_digests(original, len(streams))
            progress(0.25)
            command = [binary, "-nostdin", "-v", "error", "-copyts", "-protocol_whitelist", "file", "-i", str(source)]
            for path, _ in tracks:
                command += ["-itsoffset", f"{float(anchor):.8f}", "-protocol_whitelist", "file", "-i", str(path)]
            command += ["-map", "0"]
            for number in range(1, len(tracks) + 1):
                command += ["-map", f"{number}:a:0"]
            command += ["-map_metadata", "0", "-map_chapters", "0", "-c", "copy"]
            for index, (_, label) in enumerate(tracks, first_audio_index):
                language = languages[index - first_audio_index]
                command += [f"-c:a:{index}", "aac", f"-b:a:{index}", "192k", f"-metadata:s:a:{index}",
                            f"language={language}", f"-metadata:s:a:{index}", f"handler_name={label.title}",
                            f"-disposition:a:{index}", "0"]
            command += ["-avoid_negative_ts", "disabled", "-movflags", "+faststart", "-n", str(target)]
            subprocess.run(command, check=True, capture_output=True, timeout=600)
            progress(0.85)
            with av.open(str(target), mode="r") as output:
                observed = [(item.type, item.codec_context.name) for item in output.streams]
                if expected != observed or packets != _packet_digests(output, len(streams)):
                    raise ValueError("The MP4 could not preserve every original encoded stream byte for byte.")
                output_picture = next(item for item in output.streams.video
                                      if not item.disposition & av.stream.Disposition.attached_pic)
                video_duration = _end(picture) - _start(picture)
                if abs((_end(output_picture) - _start(output_picture)) - video_duration) > picture.time_base:
                    raise ValueError("The picture duration changed during MP4 export.")
                original_delta = anchor - _start(picture)
                output_delta = _start(output.streams.audio[0]) - _start(output_picture)
                if abs(output_delta - original_delta) > Fraction(1, 1000):
                    raise ValueError("The original audio/video offset changed during MP4 export.")
                alternates = list(output.streams.audio)[first_audio_index:]
                if any((item.metadata.get("language") or "und") != tag or item.disposition & av.stream.Disposition.default
                       for item, tag in zip(alternates, languages, strict=True)):
                    raise ValueError("The mux did not preserve the requested alternate language labels and dispositions.")
                return {"picture_duration_seconds": float(video_duration), "alternate_start_seconds": float(anchor),
                        "original_streams": len(streams), "verbatim_stream_packet_sha256": packets,
                        "audio_tracks": len(output.streams.audio), "alternate_language": languages[0],
                        "alternate_languages": languages}
    except (av.error.FFmpegError, sf.LibsndfileError, subprocess.SubprocessError) as error:
        raise ValueError("Could not append audio to this MP4 without changing its original tracks.") from error


def _source_anchor(document: dict, asset_id: str) -> tuple:
    clips = [clip for clip in document["clips"] if clip["asset_id"] == asset_id]
    if len(clips) != 1 or clips[0]["start"] != 0 or clips[0]["in_point"] != 0:
        raise ValueError("Use a single source video clip anchored at the start of the Studio timeline.")
    clip = clips[0]
    return (clip["start"], clip["in_point"], clip["out_point"])


def verified_render(project: dict, job: dict, asset: dict, root: Path) -> tuple[Path, dict]:
    result = job["result"]
    wav = root / f"{job['id']}.wav"
    report_path = root / f"{job['id']}.json"
    if sha256_file(wav) != result["sha256"] or sha256_file(report_path) != result["report_sha256"]:
        raise ValueError("A saved WAV or report no longer matches the recorded render.")
    report = json.loads(report_path.read_bytes())
    if (report["project_id"] != project["id"] or report["revision"] != job["revision"]
            or report["output_sha256"] != result["sha256"] or report["source_sha256"].get(asset["id"]) != asset["sha256"]
            or _source_anchor(report["document"], asset["id"]) != _source_anchor(project, asset["id"])):
        raise ValueError("A saved WAV belongs to a different source video or timeline position.")
    return wav, {"render_id": job["id"], "revision": job["revision"], "wav_sha256": result["sha256"],
                 "report_sha256": result["report_sha256"]}


def deliver(project: dict, jobs: list[dict], asset_id: str, params: VideoDelivery, root: Path, identity: str, progress) -> dict:
    asset = studio.read_asset(project["id"], asset_id)
    source = studio.media_paths(project["id"], asset)[0]
    if not asset.get("video") or asset["suffix"] not in {".mp4", ".mov"}:
        raise ValueError("Select an imported MP4 or MOV source for alternate audio delivery.")
    if sha256_file(source) != asset["sha256"]:
        raise ValueError("The video no longer matches the imported source.")
    tracks, receipts = [], []
    for job, label in zip(jobs, [params, *params.additional_tracks], strict=True):
        wav, receipt = verified_render(project, job, asset, root)
        tracks.append((wav, label))
        receipts.append({**receipt, "language": label.language, "title": label.title})
    with TemporaryDirectory(prefix=".video-delivery-", dir=root) as temporary:
        staged = Path(temporary) / "delivery.mp4"
        outcome = mux_tracks(source, tracks, staged, progress)
        evidence = {"schema": "aemax.studio.video-delivery.v2", "project_id": project["id"],
                    "revision": project["revision"], "source_sha256": asset["sha256"], "alternate_tracks": receipts,
                    "alternate_wav_sha256": receipts[0]["wav_sha256"], "render_report_sha256": receipts[0]["report_sha256"],
                    "output_sha256": sha256_file(staged), **outcome}
        atomic_json(root / f"{identity}.json", evidence)
        staged.replace(root / f"{identity}.mp4")
    return {"extension": "mp4", **evidence}
