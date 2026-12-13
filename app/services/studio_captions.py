"""Revisioned Studio captions and local subtitle file interchange."""

from html import escape, unescape
import re
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_CAPTIONS = 5000
MAX_CAPTION_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 7200
SubtitleFormat = Literal["srt", "vtt"]
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
TIME = Annotated[float, Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)]
STAMP = r"(?:\d+:)?[0-5]\d:[0-5]\d"
TIMING = {
    "srt": re.compile(rf"^({STAMP}[,.]\d{{3}})\s+-->\s+({STAMP}[,.]\d{{3}})(?:\s+.*)?$"),
    "vtt": re.compile(rf"^({STAMP}\.\d{{3}})\s+-->\s+({STAMP}\.\d{{3}})(?:\s+.*)?$"),
}
INLINE_STAMP = re.compile(rf"<({STAMP}\.\d{{3}})>")
VTT_MARKUP = re.compile(r"</?(?:c|i|b|u|ruby|rt|v|lang)(?:[.\s][^>]*)?>")
VTT_VOICE = re.compile(r"^<v\s+([^>\n]{1,160})>")
CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


def word_text(words: list[dict], language: str | None) -> str:
    labels = [word["text"] for word in words]
    if not labels or (language or "").split("-")[0] not in {"ja", "zh"}:
        return " ".join(labels)
    return labels[0] + "".join(("" if CJK.fullmatch(left[-1]) and CJK.fullmatch(right[0]) else " ") + right
                               for left, right in zip(labels, labels[1:]))


class CaptionWord(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=160, pattern=r"^[^\r\n]+$")
    start: TIME
    end: TIME


class CaptionCue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: ID
    asset_id: ID | None = None
    start: TIME
    end: TIME
    text: str = Field(min_length=1, max_length=2000)
    words: list[CaptionWord] = Field(default_factory=list, max_length=256)
    origin: Literal["whisper", "srt", "vtt", "manual"] = "manual"
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    engine: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=16)
    speaker: str | None = Field(default=None, max_length=160, pattern=r"^[^\r\n<>]+$")
    edited: bool = False
    reviewed: bool = False
    reviewed_at: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def check_timing(self):
        if self.end <= self.start:
            raise ValueError("A subtitle must end after it starts.")
        previous = self.start
        for word in self.words:
            if word.start < previous or not self.start <= word.start < word.end <= self.end:
                raise ValueError("Subtitle words must be ordered within the cue.")
            previous = word.start
        labels = [{"text": word.text} for word in self.words]
        if self.words and self.text not in {" ".join(word.text for word in self.words), word_text(labels, self.language)}:
            raise ValueError("The timed words must match the subtitle text.")
        return self


def from_transcript(asset: dict, transcript: dict) -> list[dict]:
    cues = []
    for index, segment in enumerate(transcript["segments"]):
        start = max(0, segment["start"])
        end = min(asset["duration"], segment["end"])
        text = segment["text"].strip()
        if start >= end or not text:
            continue
        words = []
        for word in segment.get("words", []):
            first = max(start, word["start"])
            last = min(end, word["end"])
            label = word["word"].strip()
            if label and first < last:
                words.append({"start": first, "end": last, "text": label})
        words.sort(key=lambda word: word["start"])
        language = segment.get("language", transcript.get("language"))
        if words:
            text = word_text(words, language)
        identity = uuid5(NAMESPACE_URL, f"audioenhancermax:caption:{asset['id']}:{index}").hex
        cues.append(CaptionCue(id=identity, asset_id=asset["id"], start=start, end=end,
                               text=text, words=words, origin="whisper", source_sha256=asset["sha256"],
                               engine=transcript.get("engine"), language=language).model_dump())
        if len(cues) > MAX_CAPTIONS:
            raise ValueError("This transcript exceeds the Studio subtitle limit.")
    return cues


def project_captions(project: dict) -> list[dict]:
    """Project source times for every audible clip, using half-open intervals."""
    by_asset = {}
    result = []
    preceding_untimed = {}
    for cue in project["captions"]:
        if cue["asset_id"] is None:
            result.append({**cue, "clip_id": None})
        else:
            by_asset.setdefault(cue["asset_id"], []).append(cue)
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    for clip in sorted(project["clips"], key=lambda clip: clip["start"]):
        if clip["track_id"] in muted:
            continue
        first, last = clip["in_point"], clip["out_point"]
        offset = clip["start"] - first
        for cue in by_asset.get(clip["asset_id"], ()):
            start, end = max(first, cue["start"]), min(last, cue["end"])
            if start >= end:
                continue
            words = [
                {**word, "start": max(start, word["start"]) + offset,
                 "end": min(end, word["end"]) + offset}
                # Attribute a word crossing a cut to the half that contains its
                # midpoint, so a contiguous split never captions it twice.
                for word in cue["words"] if start <= (word["start"] + word["end"]) / 2 < end
            ]
            if cue["words"] and not words:
                continue
            if len(result) >= MAX_CAPTIONS * 2:
                raise ValueError("Too many subtitles on the timeline. Reduce repeated clips or cues.")
            projected_start, projected_end = start + offset, end + offset
            group = (clip["track_id"], cue["id"])
            previous = preceding_untimed.get(group)
            if (not cue["words"] and previous and abs(previous["source_end"] - start) <= 1 / 48000
                    and abs(previous["end"] - projected_start) <= 1 / 48000):
                previous["end"] = projected_end
                previous["source_end"] = end
                previous["clip_ids"].append(clip["id"])
                continue
            entry = {**cue, "clip_id": clip["id"], "clip_ids": [clip["id"]], "start": projected_start,
                     "end": projected_end, "source_start": start, "source_end": end,
                     "text": word_text(words, cue.get("language")) if words else cue["text"], "words": words}
            result.append(entry)
            if not cue["words"]:
                preceding_untimed[group] = entry
    return sorted(result, key=lambda cue: (cue["start"], cue["end"]))


def _seconds(stamp: str) -> float:
    parts = stamp.replace(",", ".").split(":")
    hours = int(parts[0]) if len(parts) == 3 else 0
    return hours * 3600 + int(parts[-2]) * 60 + float(parts[-1])


def _plain_vtt(text: str) -> str:
    return unescape(VTT_MARKUP.sub("", text))


def _cue_words(text: str, start: float, end: float) -> tuple[str, list[dict]]:
    chunks = INLINE_STAMP.split(text)
    if len(chunks) == 1:
        return _plain_vtt(text).strip(), []
    stamps = [start, *map(_seconds, chunks[1::2]), end]
    if any(first > last for first, last in zip(stamps, stamps[1:])):
        raise ValueError("WebVTT inline timestamps must be ordered within their cue.")
    words = []
    for chunk, first, last in zip(chunks[::2], stamps, stamps[1:]):
        label = " ".join(_plain_vtt(chunk).split())
        if label:
            words.append({"text": label, "start": first, "end": last})
    # Inline markers may delimit phrases. Preserve each supplied interval;
    # neither format supplies a time for each word inside an unmarked phrase.
    return " ".join(word["text"] for word in words), words


def parse_subtitles(data: bytes, fmt: SubtitleFormat, digest: str) -> list[dict]:
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    except UnicodeDecodeError as error:
        raise ValueError("Save the subtitle file as UTF-8 before importing.") from error
    blocks = re.split(r"\n[ \t]*\n+", text)
    if fmt == "vtt":
        header = blocks.pop(0).split("\n", 1)[0].split()
        if not header or header[0] != "WEBVTT":
            raise ValueError("The WebVTT header is missing.")
    cues = []
    for block in blocks:
        lines = block.split("\n")
        if not block or (fmt == "vtt" and lines[0].split()[:1] in (["NOTE"], ["STYLE"], ["REGION"])):
            continue
        index = 0 if "-->" in lines[0] else 1
        match = TIMING[fmt].fullmatch(lines[index].strip()) if len(lines) > index else None
        if not match:
            raise ValueError(f"Invalid timing on subtitle {len(cues) + 1}.")
        start, end = map(_seconds, match.groups())
        body = "\n".join(lines[index + 1:]).strip()
        if not body:
            continue
        try:
            voice = VTT_VOICE.match(body) if fmt == "vtt" else None
            speaker = unescape(voice[1]).strip() if voice else None
            label, words = _cue_words(body, start, end) if fmt == "vtt" else (unescape(body), [])
            cues.append(CaptionCue(id=uuid4().hex, start=start, end=end, text=label, words=words,
                                   origin=fmt, source_sha256=digest, speaker=speaker).model_dump())
        except ValueError as error:
            raise ValueError(f"Invalid text or times on subtitle {len(cues) + 1}.") from error
        if len(cues) > MAX_CAPTIONS:
            raise ValueError("The file exceeds the Studio subtitle limit.")
    if not cues:
        raise ValueError("The file contains no subtitles.")
    return cues


def _clock(milliseconds: int, separator: str) -> str:
    seconds, remainder = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{remainder:03}"


def vtt_word_timing(cue: dict) -> str:
    """Keep ambiguous word timing in the project and declare the format loss."""
    if not cue["words"]:
        return "cue_only"
    previous = round(cue["start"] * 1000)
    for word in cue["words"]:
        first, last = (round(word["start"] * 1000), round(word["end"] * 1000))
        if first < previous or last <= first:
            return "cue_only_unrepresentable_words"
        previous = last
    return "inline_ms"


def export_interval(cue: dict) -> tuple[int, int]:
    start = round(cue["start"] * 1000)
    return start, max(start + 1, round(cue["end"] * 1000))


def export_preflight(project: dict, fmt: SubtitleFormat, modes: list[str], media_end: float | None) -> dict:
    """Assess the projected cues using the same time grid as the sidecar."""
    cues = project["caption_timeline"]
    media_end_ms = round(media_end * 1000) if media_end is not None else None
    max_chars_per_second = 20
    intervals = [export_interval(cue) for cue in cues]
    overlaps = set()
    latest = 0
    for index, (start, end) in enumerate(intervals):
        if index and start < intervals[latest][1]:
            overlaps.update((latest, index))
        if end > intervals[latest][1]:
            latest = index

    findings = []
    counts = dict.fromkeys(("outside_media", "cue_overlap", "fast_reading", "cue_rounded",
                            "vtt_word_timing_lost", "needs_review"), 0)
    for index, (cue, mode, (start, end)) in enumerate(zip(cues, modes, intervals)):
        chars = sum(not char.isspace() for char in cue["text"])
        speed = chars * 1000 / (end - start)
        codes = [
            code for code, flagged in (
                ("outside_media", media_end_ms is not None and end > media_end_ms),
                ("cue_overlap", index in overlaps),
                ("fast_reading", speed > max_chars_per_second),
                ("cue_rounded", round(cue["end"] * 1000) <= start),
                ("vtt_word_timing_lost", mode == "cue_only_unrepresentable_words"),
                ("needs_review", not cue["reviewed"]),
            ) if flagged
        ]
        if codes:
            for code in codes:
                counts[code] += 1
            findings.append({
                "cue_id": cue["id"], "clip_id": cue["clip_id"], "start_ms": start, "end_ms": end,
                "text": cue["text"], "codes": codes, "characters_per_second": round(speed, 1),
            })
    return {
        "rules_version": 1, "project_id": project["id"], "project_revision": project["revision"],
        "format": fmt, "status": ("empty" if not cues else "attention" if findings else "clear"),
        "cue_count": len(cues), "media_end_ms": media_end_ms, "max_characters_per_second": max_chars_per_second,
        "counts": counts, "findings": findings,
    }


def _vtt_payload(cue: dict, start: int, end: int) -> str:
    label = escape(cue["text"], quote=False)
    if cue.get("speaker"):
        label = f"<v {escape(cue['speaker'], quote=False)}>{label}</v>"
    if vtt_word_timing(cue) != "inline_ms":
        return label
    rendered = []
    last_boundary = start
    for word in cue["words"]:
        first = round(word["start"] * 1000)
        if first > last_boundary and first < end:
            rendered.append(f"<{_clock(first, '.')}>")
            last_boundary = first
        rendered.append(escape(word["text"], quote=False) + " ")
        last = round(word["end"] * 1000)
        if last_boundary < last < end:
            rendered.append(f"<{_clock(last, '.')}>")
            last_boundary = last
    payload = "".join(rendered).rstrip()
    return f"<v {escape(cue['speaker'], quote=False)}>{payload}</v>" if cue.get("speaker") else payload


def format_subtitles(cues: list[dict], fmt: SubtitleFormat) -> str:
    blocks = ["WEBVTT"] if fmt == "vtt" else []
    separator = "." if fmt == "vtt" else ","
    for index, cue in enumerate(cues, 1):
        start, end = export_interval(cue)
        pair = f"{_clock(start, separator)} --> {_clock(end, separator)}"
        if fmt == "srt":
            pair = f"{index}\n{pair}"
        payload = _vtt_payload(cue, start, end) if fmt == "vtt" else escape(cue["text"], quote=False)
        payload = "\n".join(line for line in payload.splitlines() if line.strip())
        blocks.append(f"{pair}\n{payload}")
    return "\n\n".join(blocks) + "\n"
