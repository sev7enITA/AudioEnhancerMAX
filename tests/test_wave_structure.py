"""RIFF, RF64 and BW64 cases for the bounded WAVE inspector."""
from hashlib import sha256
import io
import json
import struct

import pytest

from app.services import wave_structure as layout
from tests.test_media_verification import BINARY, CLIENT, ENDPOINT

FMT = struct.pack("<HHIIHH", 1, 1, 48000, 96000, 2, 16)
PRIVATE = b"fixture description stays out of the report"


def chunk(label, data):
    return struct.pack("<4sI", label, len(data)) + data + b"\0" * (len(data) % 2)


def wave(*chunks, container=b"RIFF"):
    body = b"WAVE" + b"".join(chunks)
    return struct.pack("<4sI", container, len(body)) + body


def inspect(data):
    stream = io.BytesIO(data)
    stream.seek(3)
    result = layout.inspect(stream, len(data))
    assert stream.tell() == 3
    return result


def test_broadcast_header_and_unknown_payload_coverage():
    bext = bytearray(layout.BEXT_FIXED_SIZE)
    bext[:len(PRIVATE)] = PRIVATE
    struct.pack_into("<H", bext, layout.BEXT_VERSION_OFFSET, 2)
    data = wave(chunk(b"fmt ", FMT), chunk(b"bext", bext),
                chunk(b"JUNK", b"odd"), chunk(b"data", b"\0" * 24))
    result = inspect(data)
    assert result["status"] == "mapped"
    assert result["broadcast_extension_version"] == 2
    assert result["wave_format"]["sample_rate_hz"] == 48000
    assert [row["id"] for row in result["chunks"]] == ["fmt ", "bext", "JUNK", "data"]
    assert [(row["header_offset"], row["data_offset"], row["padded_end_exclusive"]) for row in result["chunks"]] == [
        (12, 20, 36), (36, 44, 646), (646, 654, 658), (658, 666, 690),
    ]
    assert PRIVATE.decode() not in json.dumps(result)
    response = CLIENT.post(ENDPOINT, content=data, headers=BINARY)
    assert response.status_code == 200
    assert response.json()["structure"] == result


@pytest.mark.parametrize(("data", "status", "code"), [
    (b"RIFF", "not-covered", "short-header"),
    (wave(chunk(b"fmt ", FMT), container=b"RIFX"), "not-covered", "unsupported-container"),
    (wave(chunk(b"fmt ", FMT), container=b"RF64"), "incomplete", "missing-rf64-ds64"),
    (wave(chunk(b"fmt ", FMT), chunk(b"data", b"\0\0")) + b"outside", "findings", "outside-riff"),
    (wave(chunk(b"fmt ", FMT), chunk(b"data", b"\0\0"))[:-1], "incomplete", "truncated-riff"),
    (wave(chunk(b"fmt ", FMT), struct.pack("<4sI", b"data", 14)), "incomplete", "chunk-past-boundary"),
    (wave(chunk(b"fmt ", FMT), struct.pack("<4sI", b"JUNK", 1) + b"x"), "incomplete", "missing-padding"),
    (wave(chunk(b"fmt ", FMT), chunk(b"bext", b"x"), chunk(b"data", b"\0\0")),
     "findings", "short-broadcast-extension"),
    (wave(chunk(b"fmt ", FMT), chunk(b"data", b"\0")), "findings", "partial-pcm-frame"),
    (wave(chunk(b"data", b"\0\0")), "findings", "missing-format"),
    (wave(chunk(b"fmt ", FMT), chunk(b"data", b"\0\0"), chunk(b"data", b"\0\0")), "findings", "multiple-audio-data"),
])
def test_known_layout_findings(data, status, code):
    report = inspect(data)
    assert report["status"] == status
    assert code in {finding["code"] for finding in report["findings"]}


def test_chunk_cap_has_no_false_completeness():
    report = inspect(wave(*(chunk(b"JUNK", b"") for _ in range(layout.MAX_CHUNKS + 1))))
    assert report["status"] == "incomplete"
    assert len(report["chunks"]) == layout.MAX_CHUNKS
    assert report["findings"] == [{"code": "chunk-limit-reached", "offset": 12 + layout.MAX_CHUNKS * 8}]


def rf64_prefix(audio_size, *, extra=(), overrides=(), riff_size=None):
    table = b"".join(struct.pack("<4sQ", key, value) for key, value in overrides)
    format_chunk = chunk(b"fmt ", FMT)
    remainder = format_chunk + b"".join(extra) + struct.pack("<4sI", b"data", layout.RF64_SENTINEL)
    projected_size = 12 + 8 + layout.DS64.size + len(table) + len(remainder) + audio_size + (audio_size & 1)
    ds64 = struct.pack("<QQQI", projected_size - 8 if riff_size is None else riff_size,
                       audio_size, audio_size // 2, len(overrides)) + table
    return layout.HEADER.pack(b"RF64", layout.RF64_SENTINEL, b"WAVE") + chunk(b"ds64", ds64) + remainder


def test_rf64_valid_sizes_and_table_in_verify_and_path(tmp_path):
    details = struct.pack("<4sI", b"JUNK", layout.RF64_SENTINEL) + b"ABC\0"
    wav = rf64_prefix(8, extra=(details,), overrides=((b"JUNK", 3),)) + bytes(8)
    report = inspect(wav)
    assert report["status"] == "mapped"
    assert report["scope"] == "rf64-wave-top-level-v1"
    assert report["rf64"]["data_size_bytes"] == "8"
    assert report["rf64"]["table_entries"] == 1
    assert [row["declared_bytes"] for row in report["chunks"]] == [40, 16, 3, 8]
    response = CLIENT.post(ENDPOINT, content=wav, headers=BINARY)
    assert response.status_code == 200 and response.json()["structure"] == report
    path = tmp_path / "secret source filename.wav"
    path.write_bytes(wav)
    evidence = layout.inspect_path(path)
    assert evidence["asset"] == {"sha256": sha256(wav).hexdigest(), "size_bytes": len(wav)}
    assert evidence["structure"] == report
    assert str(path) not in json.dumps(evidence)


def test_rf64_sparse_file_beyond_32_bit_offset(tmp_path):
    audio_bytes = 2**32 + 8
    header = rf64_prefix(audio_bytes)
    path = tmp_path / "sparse.wav"
    with path.open("wb") as stream:
        stream.write(header)
        stream.truncate(len(header) + audio_bytes)
    with path.open("rb") as stream:
        report = layout.inspect(stream, path.stat().st_size)
    assert report["status"] == "mapped"
    assert report["declared_end_exclusive"] == len(header) + audio_bytes
    assert report["chunks"][-1]["declared_bytes"] == audio_bytes
    assert report["rf64"]["sample_count"] == str(audio_bytes // 2)


def test_rf64_invalid_override_and_exact_large_numbers():
    missing = struct.pack("<4sI", b"JUNK", layout.RF64_SENTINEL)
    report = inspect(rf64_prefix(4, extra=(missing,)) + bytes(4))
    assert report["status"] == "incomplete"
    assert report["findings"][0]["code"] == "missing-rf64-size-override"
    absurd_size = 2**63 - 1
    report = inspect(rf64_prefix(8, riff_size=absurd_size) + bytes(8))
    assert report["status"] == "incomplete"
    assert report["rf64"]["riff_size_bytes"] == str(absurd_size)
    assert report["declared_end_exclusive"] == str(absurd_size + 8)
    inconsistent = bytearray(rf64_prefix(8) + bytes(8))
    struct.pack_into("<I", inconsistent, 44, 1)
    report = inspect(inconsistent)
    assert report["status"] == "incomplete"
    assert report["findings"] == [{"code": "invalid-rf64-ds64-table", "offset": 12}]


def test_bw64_maps_metadata_chunks_and_ignores_the_reserved_ds64_word():
    private = b"<metadata>private production note</metadata>"
    oversized = struct.pack("<4sI", b"axml", layout.RF64_SENTINEL) + private
    oversized += bytes(len(private) & 1)
    wave_bytes = b"BW64" + rf64_prefix(8, extra=(oversized,), overrides=((b"axml", len(private)),))[4:] + bytes(8)
    wav = bytearray(wave_bytes)
    struct.pack_into("<Q", wav, 36, 0xFFFFFFFFFFFFFFEF)
    report = inspect(bytes(wav))
    assert report["status"] == "mapped"
    assert report["scope"] == "bw64-wave-top-level-v1"
    assert report["bw64"] == {"riff_size_bytes": str(len(wav) - 8), "data_size_bytes": "8", "table_entries": 1}
    assert [item["id"] for item in report["chunks"]] == ["ds64", "fmt ", "axml", "data"]
    response = CLIENT.post(ENDPOINT, content=bytes(wav), headers=BINARY)
    assert response.status_code == 200 and response.json()["structure"] == report
    assert response.json()["asset"]["sha256"] == sha256(wav).hexdigest()
    assert "private production note" not in response.text


def test_bw64_requires_size_placeholder_and_matching_table():
    missing_entry = struct.pack("<4sI", b"axml", layout.RF64_SENTINEL)
    wav = b"BW64" + rf64_prefix(4, extra=(missing_entry,))[4:] + bytes(4)
    report = inspect(wav)
    assert report["status"] == "incomplete"
    assert report["findings"][0]["code"] == "missing-bw64-size-override"
    wrong_size = b"BW64" + struct.pack("<I", len(wav) - 8) + wav[8:]
    assert inspect(wrong_size)["findings"] == [{"code": "invalid-bw64-riff-placeholder", "offset": 4}]
