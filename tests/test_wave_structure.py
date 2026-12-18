"""Known RIFF layout cases for the bounded defensive WAVE inspector."""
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
    (wave(chunk(b"fmt ", FMT), container=b"RF64"), "not-covered", "unsupported-container"),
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
