"""Append a verified Studio WAV as an alternate track without encoding video."""

from fractions import Fraction
from hashlib import sha256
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


class VideoDelivery(studio.StudioModel):
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    title: str = Field(default="Studio mix", min_length=1, max_length=80, pattern=r"^[^\r\n\x00]+$")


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
    binary = ffmpeg_binary()
    if not binary:
        raise ValueError("Alternate MP4 delivery requires a local FFmpeg installation.")
    try:
        with av.open(str(source), mode="r") as original, sf.SoundFile(audio_path) as audio:
            streams = list(original.streams)
            if any(stream.type not in {"video", "audio", "subtitle"} for stream in streams):
                raise ValueError("This MP4 export cannot preserve one of the source's extra tracks. Choose a video with audio, video and subtitle tracks only.")
            pictures = [item for item in original.streams.video if not item.disposition & av.stream.Disposition.attached_pic]
            if len(pictures) != 1 or not original.streams.audio:
                raise ValueError("Select a video with one picture track and at least one original audio track.")
            picture = pictures[0]
            anchor = _start(original.streams.audio[0])
            if audio.samplerate != studio.RATE or audio.channels not in (1, 2) or not len(audio):
                raise ValueError("Use a completed 48 kHz mono or stereo Studio WAV.")
            if anchor + Fraction(len(audio), studio.RATE) > _end(picture) + Fraction(1, 1000):
                raise ValueError("The alternate WAV extends past the picture. Trim the Studio mix to the source duration.")
            index = len(original.streams.audio)
            language = ISO_LANGUAGE.get(params.language, params.language)
            expected = [(item.type, item.codec_context.name) for item in streams] + [("audio", "aac")]
            packets = _packet_digests(original, len(streams))
            progress(0.25)
            # The bundled PyAV 14 stream-template writer can emit corrupted H.264
            # packets. Use FFmpeg stream copy and check every original track.
            subprocess.run([binary, "-nostdin", "-v", "error", "-copyts", "-i", str(source), "-itsoffset",
                            f"{float(anchor):.8f}", "-i", str(audio_path), "-map", "0", "-map", "1:a:0",
                            "-map_metadata", "0", "-map_chapters", "0", "-c", "copy", f"-c:a:{index}", "aac",
                            f"-b:a:{index}", "192k", f"-metadata:s:a:{index}", f"language={language}",
                            f"-metadata:s:a:{index}", f"handler_name={params.title}", f"-disposition:a:{index}", "0",
                            "-avoid_negative_ts", "disabled", "-movflags", "+faststart", "-n", str(target)],
                           check=True, capture_output=True, timeout=600)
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
                return {"picture_duration_seconds": float(video_duration), "alternate_start_seconds": float(anchor),
                        "original_streams": len(streams), "verbatim_stream_packet_sha256": packets,
                        "audio_tracks": len(output.streams.audio), "alternate_language": language}
    except (av.error.FFmpegError, sf.LibsndfileError, subprocess.SubprocessError) as error:
        raise ValueError("Could not append audio to this MP4 without changing its original tracks.") from error


def deliver(project: dict, job: dict, asset_id: str, params: VideoDelivery, root: Path, identity: str, progress) -> dict:
    asset = studio.read_asset(project["id"], asset_id)
    source = studio.media_paths(project["id"], asset)[0]
    if not asset.get("video") or asset["suffix"] not in {".mp4", ".mov"}:
        raise ValueError("Select an imported MP4 or MOV source for alternate audio delivery.")
    wav = root / f"{job['id']}.wav"
    result = job["result"]
    if sha256_file(source) != asset["sha256"] or sha256_file(wav) != result["sha256"]:
        raise ValueError("The video or reviewed WAV no longer matches its saved revision.")
    if sha256_file(root / f"{job['id']}.json") != result["report_sha256"]:
        raise ValueError("The render report no longer matches the reviewed WAV.")
    with TemporaryDirectory(prefix=".video-delivery-", dir=root) as temporary:
        staged = Path(temporary) / "delivery.mp4"
        outcome = mux(source, wav, staged, params, progress)
        evidence = {"schema": "aemax.studio.video-delivery.v1", "project_id": project["id"],
                    "revision": project["revision"], "source_sha256": asset["sha256"],
                    "alternate_wav_sha256": result["sha256"], "render_report_sha256": result["report_sha256"],
                    "output_sha256": sha256_file(staged), **outcome}
        atomic_json(root / f"{identity}.json", evidence)
        staged.replace(root / f"{identity}.mp4")
    return {"extension": "mp4", **evidence}
