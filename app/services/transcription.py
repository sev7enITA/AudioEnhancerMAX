"""
AudioEnhancerMAX by Fd - Speech-to-Text Transcription Service
Uses faster-whisper for high-quality, local transcription.
"""
import numpy as np
from typing import Optional, List
from pathlib import Path
import tempfile
import logging
import os
import json
import threading
import soundfile as sf

logger = logging.getLogger(__name__)

# Lazy-loaded model
_model = None
_model_label = None
_model_lock = threading.Lock()


def _temporary_wav_path() -> Path:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        return Path(tmp.name)


def _init_model(model_size: str = "medium", *, local_only: bool = False):
    from app.services.runtime_settings import offline_profile_active

    with _model_lock:
        if _model is None:
            _load_model(model_size, local_only or offline_profile_active())


def _load_model(model_size: str, local_only: bool):
    """Lazily initialize the Whisper model."""
    global _model, _model_label
    if _model is None:
        try:
            from faster_whisper import WhisperModel
            from app.config import whisper_model_source

            model_source, bundled = whisper_model_source(model_size)
            # The packaged CTranslate2 runtime uses the validated ARM64 CPU path.
            _model = WhisperModel(
                model_source,
                device="cpu",
                compute_type="int8",
                num_workers=max(1, min(4, (os.cpu_count() or 1) // 4)),
                local_files_only=local_only or bundled,
            )
            _model_label = f"faster-whisper {'medium' if bundled else model_size}"
            logger.info("faster-whisper model '%s' loaded (local_only=%s)", model_source, local_only or bundled)
        except ImportError:
            if local_only:
                logger.error("The local faster-whisper runtime is unavailable.")
                return
            try:
                import whisper
                _model = whisper.load_model(model_size.replace("-v3", "").replace("-v2", ""))
                _model_label = f"whisper {model_size}"
                logger.info(f"OpenAI Whisper model loaded (fallback)")
            except ImportError:
                logger.error("No whisper implementation available! Install: pip install faster-whisper")
        except Exception as e:
            logger.error(f"Model initialization failed: {e}")


def transcribe(
    audio: np.ndarray,
    sr: int,
    language: Optional[str] = None,
    model_size: str = "medium",
    *, initial_prompt: str | None = None,
) -> dict:
    """
    Transcribe audio to text with word-level timestamps.
    Returns: {
        "text": str,
        "language": str,
        "segments": [...],
        "duration": float,
    }
    """
    _init_model(model_size)

    if _model is None:
        raise RuntimeError("The bundled local transcription model could not be loaded")

    # Save temp file for model input
    temp_path = _temporary_wav_path()
    # Ensure mono float32 for whisper
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    sf.write(str(temp_path), audio.astype(np.float32), sr)

    try:
        logger.info(f"Starting transcription ({len(audio)/sr:.1f}s, {sr}Hz)...")
        result = _transcribe_faster_whisper(temp_path, language,
                                           **({"initial_prompt": initial_prompt} if initial_prompt else {}))
        logger.info(f"Transcription complete: {len(result.get('text', ''))} chars, language={result.get('language')}")
    except Exception as e:
        logger.error("Bundled faster-whisper transcription failed: %s", e)
        raise RuntimeError(f"Local transcription failed: {e}") from e
    finally:
        temp_path.unlink(missing_ok=True)

    result["duration"] = len(audio) / sr
    return result


def _timed_segment(segment, offset: float = 0, limit: float | None = None) -> dict:
    def time(value):
        return offset + min(value, limit) if limit is not None else offset + value

    data = {"start": time(segment.start), "end": time(segment.end),
            "text": segment.text.strip(), "confidence": segment.avg_logprob}
    if segment.words:
        data["words"] = [
            {"word": word.word.strip(), "start": time(word.start), "end": time(word.end),
             "probability": word.probability} for word in segment.words
        ]
    return data


def _transcribe_faster_whisper(
    audio_path: Path | np.ndarray,
    language: Optional[str] = None,
    *,
    condition_on_previous_text: bool = True,
    initial_prompt: str | None = None,
) -> dict:
    """Transcribe using faster-whisper."""
    source = str(audio_path) if isinstance(audio_path, Path) else audio_path

    # First attempt: with relaxed VAD filter
    segments_iter, info = _model.transcribe(
        source,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters=dict(
            min_silence_duration_ms=500,
            speech_pad_ms=400,
            onset=0.35,  # Faster-Whisper 1.1 uses separate speech/silence thresholds.
            offset=0.20,
        ),
        beam_size=5,
        condition_on_previous_text=condition_on_previous_text,
        **({"initial_prompt": initial_prompt} if initial_prompt else {}),
    )

    text_parts = []
    segments = []

    for segment in segments_iter:
        data = _timed_segment(segment)
        text_parts.append(data["text"])
        segments.append(data)

    # If VAD filtered everything out, retry without VAD
    if not text_parts:
        logger.warning("VAD filtered all audio - retrying without VAD filter")
        segments_iter2, info = _model.transcribe(
            source,
            language=language,
            word_timestamps=True,
            vad_filter=False,
            beam_size=5,
            condition_on_previous_text=condition_on_previous_text,
            **({"initial_prompt": initial_prompt} if initial_prompt else {}),
        )

        for segment in segments_iter2:
            data = _timed_segment(segment)
            text_parts.append(data["text"])
            segments.append(data)

    return {
        "text": " ".join(text_parts),
        "language": info.language,
        "segments": segments,
    }


def transcribe_solo_audio(audio: np.ndarray, language: str | None) -> dict:
    """Transcribe a local 16 kHz Solo without retrying when VAD finds no speech."""
    from importlib.metadata import version

    _init_model(local_only=True)
    if _model is None or not (_model_label or "").startswith("faster-whisper "):
        raise RuntimeError("The offline faster-whisper model is unavailable.")
    segments, info = _model.transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 250, "speech_pad_ms": 120},
        condition_on_previous_text=False, beam_size=5,
    )
    return {"segments": [_timed_segment(segment) for segment in segments],
            "language": info.language, "model": _model_label, "runtime": version("faster-whisper")}


def transcribe_caption_audio(audio_path: Path, progress) -> dict:
    """Detect language per speech region, keeping times in the original audio."""
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    rate = 16000
    audio = decode_audio(str(audio_path), sampling_rate=rate)
    regions = get_speech_timestamps(audio, VadOptions(onset=0.35, offset=0.20,
                                    min_silence_duration_ms=900, speech_pad_ms=250, max_speech_duration_s=28))
    if not regions:
        return _transcribe_faster_whisper(audio, condition_on_previous_text=False)
    segments = []
    for index, region in enumerate(regions):
        start, end = region["start"], region["end"]
        speech, info = _model.transcribe(audio[start:end], word_timestamps=True, beam_size=5,
                                         condition_on_previous_text=False)
        for segment in speech:
            data = _timed_segment(segment, start / rate, (end - start) / rate)
            segments.append({**data, "language": info.language})
        progress(0.15 + 0.8 * (index + 1) / len(regions))
    languages = {segment["language"] for segment in segments}
    language = "mul" if len(languages) > 1 else next(iter(languages), None)
    return {"segments": segments, "language": language}


def transcribe_streaming(
    audio: np.ndarray,
    sr: int,
    language: Optional[str] = None,
    model_size: str = "medium",
    output_path: Optional[Path] = None,
    vocabulary=None,
):
    """
    Streaming transcription generator - yields segments incrementally.
    Each yield is a dict: {"type": "segment"|"progress"|"done", ...}
    Saves partial results to output_path after each segment for crash resilience.
    """
    _init_model(model_size)

    if _model is None:
        yield {"type": "error", "message": "Transcription model not available"}
        return

    # Save temp file for model input
    temp_path = _temporary_wav_path()
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    sf.write(str(temp_path), audio.astype(np.float32), sr)

    audio_duration = len(audio) / sr

    try:
        logger.info(f"Starting streaming transcription ({audio_duration:.1f}s, {sr}Hz)...")

        segments_iter, info = _model.transcribe(
            str(temp_path),
            language=language,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=500,
                speech_pad_ms=400,
                onset=0.35,
                offset=0.20,
            ),
            beam_size=5,
            **({"initial_prompt": vocabulary.prompt} if vocabulary and vocabulary.prompt else {}),
        )

        all_segments = []
        all_text = []

        for segment in segments_iter:
            seg_data = {
                "start": round(segment.start, 2),
                "end": round(segment.end, 2),
                "text": segment.text.strip(),
                "confidence": round(segment.avg_logprob, 3),
            }
            if segment.words:
                seg_data["words"] = [
                    {"word": w.word.strip(), "start": round(w.start, 2),
                     "end": round(w.end, 2), "probability": round(w.probability, 3)}
                    for w in segment.words
                ]

            if vocabulary:
                seg_data = vocabulary.correct(seg_data)
            all_segments.append(seg_data)
            all_text.append(seg_data["text"])

            # Progress based on audio position
            progress = min(0.99, segment.end / audio_duration) if audio_duration > 0 else 0

            # Save incrementally to disk
            if output_path:
                _save_partial_transcript(output_path, all_segments, all_text, info.language, audio_duration)

            # Yield segment for real-time display
            yield {
                "type": "segment",
                "segment": seg_data,
                "progress": round(progress, 3),
                "segments_count": len(all_segments),
                "text_so_far": " ".join(all_text),
            }

        # If VAD filtered everything, retry without VAD
        if not all_text:
            logger.warning("VAD filtered all audio - retrying without VAD filter")
            segments_iter2, info = _model.transcribe(
                str(temp_path), language=language,
                word_timestamps=True, vad_filter=False, beam_size=5,
                **({"initial_prompt": vocabulary.prompt} if vocabulary and vocabulary.prompt else {}),
            )
            for segment in segments_iter2:
                seg_data = {
                    "start": round(segment.start, 2),
                    "end": round(segment.end, 2),
                    "text": segment.text.strip(),
                    "confidence": round(segment.avg_logprob, 3),
                }
                if vocabulary:
                    seg_data = vocabulary.correct(seg_data)
                all_segments.append(seg_data)
                all_text.append(seg_data["text"])

                if output_path:
                    _save_partial_transcript(output_path, all_segments, all_text, info.language, audio_duration)

                yield {
                    "type": "segment",
                    "segment": seg_data,
                    "progress": round(min(0.99, segment.end / audio_duration), 3),
                    "segments_count": len(all_segments),
                    "text_so_far": " ".join(all_text),
                }

        # Final save
        if output_path:
            _save_partial_transcript(output_path, all_segments, all_text, info.language, audio_duration, complete=True)

        yield {
            "type": "done",
            "text": " ".join(all_text),
            "language": info.language,
            "segments": all_segments,
            "duration": audio_duration,
            "segments_count": len(all_segments),
        }

    except Exception as e:
        logger.error(f"Streaming transcription failed: {e}")
        yield {"type": "error", "message": str(e)}
    finally:
        temp_path.unlink(missing_ok=True)


def _save_partial_transcript(path: Path, segments, text_parts, language, duration, complete=False):
    """Save partial transcript to disk for crash resilience."""
    try:
        data = {
            "text": " ".join(text_parts),
            "language": language,
            "duration": duration,
            "segments": segments,
            "segments_count": len(segments),
            "complete": complete,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"Failed to save partial transcript: {e}")


def _transcribe_openai_whisper(
    audio_path: Path,
    language: Optional[str] = None,
) -> dict:
    """Fallback transcription using OpenAI Whisper."""
    result = _model.transcribe(
        str(audio_path),
        language=language,
        word_timestamps=True,
    )

    segments = []
    for seg in result.get("segments", []):
        seg_data = {
            "start": seg["start"],
            "end": seg["end"],
            "text": seg["text"].strip(),
            "confidence": seg.get("avg_logprob", 0),
        }
        if "words" in seg:
            seg_data["words"] = [
                {
                    "word": w["word"].strip(),
                    "start": w["start"],
                    "end": w["end"],
                    "probability": w.get("probability", 0),
                }
                for w in seg["words"]
            ]
        segments.append(seg_data)

    return {
        "text": result.get("text", ""),
        "language": result.get("language", ""),
        "segments": segments,
    }


# ── Export Formats ──────────────────────────────────

def format_as_srt(segments: List[dict]) -> str:
    """Export transcript as SRT subtitle format."""
    lines = []
    for i, seg in enumerate(segments, 1):
        start = _format_timestamp_srt(seg["start"])
        end = _format_timestamp_srt(seg["end"])
        lines.append(f"{i}")
        lines.append(f"{start} --> {end}")
        lines.append(seg["text"])
        lines.append("")
    return "\n".join(lines)


def format_as_vtt(segments: List[dict]) -> str:
    """Export transcript as WebVTT format."""
    lines = ["WEBVTT", ""]
    for seg in segments:
        start = _format_timestamp_vtt(seg["start"])
        end = _format_timestamp_vtt(seg["end"])
        lines.append(f"{start} --> {end}")
        lines.append(seg["text"])
        lines.append("")
    return "\n".join(lines)


def format_as_json(segments: List[dict], full_text: str, language: str) -> str:
    """Export transcript as detailed JSON."""
    return json.dumps({
        "text": full_text,
        "language": language,
        "segments": segments,
    }, ensure_ascii=False, indent=2)


def _format_timestamp_srt(seconds: float) -> str:
    """Format seconds as SRT timestamp: HH:MM:SS,mmm"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_timestamp_vtt(seconds: float) -> str:
    """Format seconds as VTT timestamp: HH:MM:SS.mmm"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"
