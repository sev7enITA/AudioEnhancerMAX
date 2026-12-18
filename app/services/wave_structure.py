"""Bounded RIFF, RF64 and BW64 WAVE inspection without decoding or metadata text."""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from hashlib import file_digest
import os
from pathlib import Path
import stat
import struct
from typing import BinaryIO

SCHEMA = "audioenhancermax.wave-structure/v1"
MAX_CHUNKS = 256
HEADER = struct.Struct("<4sI4s")
CHUNK = struct.Struct("<4sI")
WAVE_FORMAT = struct.Struct("<HHIIHH")
DS64 = struct.Struct("<QQQI")
DS64_ENTRY = struct.Struct("<4sQ")
RF64_SENTINEL = 0xFFFFFFFF
BEXT_FIXED_SIZE = 602
BEXT_VERSION_OFFSET = 346


def _identifier(value: bytes) -> str:
    if all(32 <= byte <= 126 for byte in value):
        return value.decode("ascii")
    return "hex:" + value.hex()


def _ds64_fields(stream: BinaryIO, size: int, kind: str, report: dict):
    offset = HEADER.size
    header = stream.read(CHUNK.size)
    if len(header) != CHUNK.size:
        return None, f"missing-{kind}-ds64"
    marker, payload = CHUNK.unpack(header)
    if marker != b"ds64":
        return None, f"missing-{kind}-ds64"
    if payload < DS64.size or payload > DS64.size + MAX_CHUNKS * DS64_ENTRY.size:
        return None, f"invalid-{kind}-ds64-size"
    if offset + CHUNK.size + payload > size:
        return None, f"truncated-{kind}-ds64"
    raw = stream.read(payload)
    if len(raw) != payload:
        return None, f"truncated-{kind}-ds64"
    riff, audio, samples, count = DS64.unpack_from(raw)
    if payload != DS64.size + DS64_ENTRY.size * count:
        return None, f"invalid-{kind}-ds64-table"
    sizes = defaultdict(deque)
    for identifier, length in DS64_ENTRY.iter_unpack(raw[DS64.size:]):
        sizes[identifier].append(length)
    # Exact decimal values survive readers with 53-bit JSON integer precision.
    report[kind] = {"riff_size_bytes": str(riff), "data_size_bytes": str(audio), "table_entries": count}
    if kind == "rf64":
        report[kind]["sample_count"] = str(samples)
    return (riff, audio, sizes), None


def _json_length(value: int) -> int | str:
    return value if value < 2**53 else str(value)


def inspect(stream: BinaryIO, size: int) -> dict:
    """Map RIFF chunks in a size-verified snapshot and restore its read position."""
    previous = stream.tell()
    try:
        return _inspect(stream, size)
    finally:
        stream.seek(previous)


def _inspect(stream: BinaryIO, size: int) -> dict:
    stream.seek(0)
    header = stream.read(HEADER.size)
    report = {
        "schema": SCHEMA, "scope": "riff-wave-top-level-v1",
        "container": None, "status": "not-covered",
        "declared_end_exclusive": None, "outside_riff_bytes": 0,
        "wave_format": None, "broadcast_extension_version": None,
        "chunks": [], "findings": [],
    }
    findings = report["findings"]
    if len(header) != HEADER.size:
        findings.append({"code": "short-header", "offset": 0})
        return report
    marker, declared, form = HEADER.unpack(header)
    report["container"] = _identifier(marker)
    if form != b"WAVE" or marker not in {b"RIFF", b"RF64", b"BW64"}:
        findings.append({"code": "unsupported-container", "offset": 0})
        return report

    extended = report["container"].lower() if marker != b"RIFF" else None
    if extended:
        report["scope"] = f"{extended}-wave-top-level-v1"
        if extended == "bw64" and declared != RF64_SENTINEL:
            findings.append({"code": "invalid-bw64-riff-placeholder", "offset": 4})
            report["status"] = "incomplete"
            return report
        fields, problem = _ds64_fields(stream, size, extended, report)
        if problem:
            findings.append({"code": problem, "offset": HEADER.size})
            report["status"] = "incomplete"
            return report
        declared_riff, declared_audio, overrides = fields
        if declared == RF64_SENTINEL:
            declared = declared_riff
    end = declared + 8
    first_audio = True
    report["declared_end_exclusive"] = _json_length(end)
    report["outside_riff_bytes"] = max(0, size - end)
    if end < HEADER.size:
        findings.append({"code": "invalid-riff-size", "offset": 4})
        report["status"] = "incomplete"
        return report
    if end > size:
        findings.append({"code": "truncated-riff", "offset": size})
    if end < size:
        findings.append({"code": "outside-riff", "offset": end})
    limit = min(end, size)
    offset = HEADER.size
    chunks = report["chunks"]
    size_by_chunk = []
    incomplete = end > size
    fmt = None
    while offset < limit and len(chunks) < MAX_CHUNKS:
        if limit - offset < CHUNK.size:
            findings.append({"code": "short-chunk-header", "offset": offset})
            incomplete = True
            break
        stream.seek(offset)
        chunk_data = stream.read(CHUNK.size)
        if len(chunk_data) != CHUNK.size:
            findings.append({"code": "short-chunk-header", "offset": offset})
            incomplete = True
            break
        chunk_id, length = CHUNK.unpack(chunk_data)
        if extended:
            if chunk_id == b"ds64" and offset != HEADER.size:
                findings.append({"code": f"duplicate-{extended}-ds64", "offset": offset})
                incomplete = True
                break
            if length == RF64_SENTINEL:
                if chunk_id == b"data" and first_audio:
                    length = declared_audio
                elif overrides[chunk_id]:
                    length = overrides[chunk_id].popleft()
                else:
                    findings.append({"code": f"missing-{extended}-size-override", "offset": offset})
                    incomplete = True
                    break
            if chunk_id == b"data":
                first_audio = False
        data_offset = offset + CHUNK.size
        data_end = data_offset + length
        padded_end = data_end + (length & 1)
        chunks.append({
            "id": _identifier(chunk_id), "header_offset": offset, "data_offset": data_offset,
            "declared_bytes": _json_length(length), "padded_end_exclusive": _json_length(padded_end),
        })
        size_by_chunk.append((chunk_id, data_offset, length))
        if data_end > limit or padded_end > limit:
            code = "chunk-past-boundary" if data_end > limit else "missing-padding"
            findings.append({"code": code, "offset": offset})
            incomplete = True
            break
        if chunk_id == b"fmt ":
            if length < WAVE_FORMAT.size:
                findings.append({"code": "short-format", "offset": data_offset})
            elif fmt is None:
                received = stream.read(WAVE_FORMAT.size)
                if len(received) != WAVE_FORMAT.size:
                    findings.append({"code": "short-format", "offset": data_offset})
                    incomplete = True
                    break
                fmt = WAVE_FORMAT.unpack(received)
                report["wave_format"] = dict(zip(
                    ("tag", "channels", "sample_rate_hz", "byte_rate", "block_align", "bits_per_sample"), fmt))
        if chunk_id == b"bext":
            if length < BEXT_FIXED_SIZE:
                findings.append({"code": "short-broadcast-extension", "offset": data_offset})
            elif report["broadcast_extension_version"] is None:
                stream.seek(data_offset + BEXT_VERSION_OFFSET)
                version = stream.read(2)
                if len(version) != 2:
                    findings.append({"code": "short-broadcast-extension", "offset": data_offset})
                    incomplete = True
                    break
                report["broadcast_extension_version"] = int.from_bytes(version, "little")
        offset = padded_end

    if offset < limit and len(chunks) == MAX_CHUNKS:
        findings.append({"code": "chunk-limit-reached", "offset": offset})
        incomplete = True
    counts = Counter(item[0] for item in size_by_chunk)
    if not incomplete:
        if extended and any(overrides.values()):
            findings.append({"code": f"unused-{extended}-size-override", "offset": HEADER.size})
        for chunk_id, label in ((b"fmt ", "format"), (b"data", "audio-data")):
            if not counts[chunk_id]:
                findings.append({"code": f"missing-{label}", "offset": None})
            elif counts[chunk_id] > 1:
                findings.append({"code": f"multiple-{label}", "offset": None})
    if fmt is not None:
        tag, channels, hz, rate, align, bits = fmt
        if tag in {1, 3}:
            expected_align = channels * ((bits + 7) // 8)
            if not channels or not hz or not bits or not align or align != expected_align or rate != hz * align:
                findings.append({"code": "inconsistent-pcm-format", "offset": None})
            else:
                findings.extend({"code": "partial-pcm-frame", "offset": data_offset}
                                for chunk_id, data_offset, length in size_by_chunk
                                if chunk_id == b"data" and length % align)
    report["status"] = "incomplete" if incomplete else "findings" if findings else "mapped"
    return report


def _identity(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect_path(path: Path) -> dict:
    """Bind the layout to a complete, verified-read file digest."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        details = os.fstat(stream.fileno())
        if not stat.S_ISREG(details.st_mode):
            raise OSError("Choose a regular WAVE file.")
        structure = inspect(stream, details.st_size)
        fingerprint = file_digest(stream, "sha256").hexdigest()
        if (_identity(os.fstat(stream.fileno())) != _identity(details)
                or _identity(path.stat(follow_symlinks=False)) != _identity(details)):
            raise OSError("The selected file changed while it was inspected.")
    return {"schema": "audioenhancermax.wave-layout-evidence/v1",
            "asset": {"sha256": fingerprint, "size_bytes": _json_length(details.st_size)},
            "structure": structure}


def main(arguments: list[str] | None = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Map a local RIFF, RF64 or BW64 WAVE file and compute its SHA-256.")
    parser.add_argument("audio", type=Path)
    options = parser.parse_args(arguments)
    try:
        report = inspect_path(options.audio)
    except OSError:
        parser.exit(1, "The selected file could not be verified as one stable, regular local file.\n")
    print(json.dumps(report, indent=2))
    return int(report["structure"]["status"] not in {"mapped", "findings"})
