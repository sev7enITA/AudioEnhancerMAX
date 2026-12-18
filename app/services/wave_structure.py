"""Bounded top-level RIFF/WAVE inspection without decoding or metadata text."""
from __future__ import annotations

from collections import Counter
import struct
from typing import BinaryIO

SCHEMA = "audioenhancermax.wave-structure/v1"
MAX_CHUNKS = 256
HEADER = struct.Struct("<4sI4s")
CHUNK = struct.Struct("<4sI")
WAVE_FORMAT = struct.Struct("<HHIIHH")
BEXT_FIXED_SIZE = 602
BEXT_VERSION_OFFSET = 346


def _identifier(value: bytes) -> str:
    if all(32 <= byte <= 126 for byte in value):
        return value.decode("ascii")
    return "hex:" + value.hex()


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
    if form != b"WAVE" or marker != b"RIFF":
        findings.append({"code": "unsupported-container", "offset": 0})
        return report

    end = declared + 8
    report["declared_end_exclusive"] = end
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
        data_offset = offset + CHUNK.size
        data_end = data_offset + length
        padded_end = data_end + (length & 1)
        chunks.append({
            "id": _identifier(chunk_id), "header_offset": offset, "data_offset": data_offset,
            "declared_bytes": length, "padded_end_exclusive": padded_end,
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
                fmt = WAVE_FORMAT.unpack(stream.read(WAVE_FORMAT.size))
                report["wave_format"] = dict(zip(
                    ("tag", "channels", "sample_rate_hz", "byte_rate", "block_align", "bits_per_sample"), fmt))
        if chunk_id == b"bext":
            if length < BEXT_FIXED_SIZE:
                findings.append({"code": "short-broadcast-extension", "offset": data_offset})
            elif report["broadcast_extension_version"] is None:
                stream.seek(data_offset + BEXT_VERSION_OFFSET)
                report["broadcast_extension_version"] = int.from_bytes(stream.read(2), "little")
        offset = padded_end

    if offset < limit and len(chunks) == MAX_CHUNKS:
        findings.append({"code": "chunk-limit-reached", "offset": offset})
        incomplete = True
    counts = Counter(item[0] for item in size_by_chunk)
    if not incomplete:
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
