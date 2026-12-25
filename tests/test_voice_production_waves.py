from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from threading import Lock
from zipfile import ZipFile

import numpy as np
import pytest
import soundfile as sf

from app.services import manuscript_import, studio_video_delivery, studio_voice_conversion
from desktop import voice_production_mcp
from desktop.companion import gateway


def _epub(unsafe=False):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OEBPS/book.opf"/></rootfiles></container>')
        href = "../../outside.xhtml" if unsafe else "first.xhtml"
        archive.writestr("OEBPS/book.opf", f'''<package><metadata><title>Two Chapters</title></metadata>
          <manifest><item id="one" href="{href}" media-type="application/xhtml+xml"/>
            <item id="two" href="second.xhtml" media-type="application/xhtml+xml"/></manifest>
          <spine><itemref idref="one"/><itemref idref="two"/></spine></package>''')
        archive.writestr("OEBPS/second.xhtml", "<h1>Second title</h1><p>Second paragraph</p>")
        archive.writestr("OEBPS/first.xhtml", "<h1>First title</h1><p>First paragraph</p><script>hidden</script><nav>ignore</nav>")
    return data.getvalue()


def test_epub_reading_order_and_outside_links():
    preview = manuscript_import.preview("test.epub", _epub())
    assert preview["title"] == "Two Chapters"
    assert preview["script"].startswith("# First title")
    assert preview["script"].index("First paragraph") < preview["script"].index("Second paragraph")
    assert "hidden" not in preview["script"] and "ignore" not in preview["script"]
    with pytest.raises(ValueError, match="outside the archive"):
        manuscript_import.preview("test.epub", _epub(unsafe=True))


def pdf_fixture():
    text = b"BT /F1 14 Tf 50 720 Td (First PDF page) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text)]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n%s\nendobj\n" % (number, content))
    index = len(data)
    data.extend(b"xref\n0 7\n0000000000 65535 f \n")
    for offset in offsets:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % index)
    return bytes(data)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS PDFKit backend")
def test_pdf_worker_reports_blank_pages():
    pytest.importorskip("Quartz.PDFKit")
    preview = manuscript_import.preview("test.pdf", pdf_fixture())
    assert preview["script"] == "# Page 1\nFirst PDF page"
    assert preview["empty_sections"] == [2]


def test_mcp_write_scopes_require_explicit_saved_job(monkeypatch):
    seen = []

    def fake_get(port, path, *, write=False):
        seen.append((port, path, write))
        return {"job_id": "665566ac-ba0", "status": "pending", "results": {"private": "ignored"}}

    monkeypatch.setattr(voice_production_mcp, "_get", fake_get)
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert len(voice_production_mcp.response(message, 8000)["result"]["tools"]) == 4
    settings = {"resume_batch": {"665566ac-ba0"}}
    assert len(voice_production_mcp.response(message, 8000, settings)["result"]["tools"]) == 5
    with pytest.raises(ValueError, match="not authorized"):
        voice_production_mcp.call(8000, "resume_batch", {"job_id": "665566ac-ba0"})
    with pytest.raises(ValueError, match="not authorized"):
        voice_production_mcp.call(8000, "resume_batch", {"job_id": "other"}, settings)
    assert not seen
    reply = voice_production_mcp.call(8000, "resume_batch", {"job_id": "665566ac-ba0"}, settings)
    assert reply == {"job_id": "665566ac-ba0", "status": "pending"}
    assert seen == [(8000, "/api/batch/665566ac-ba0/resume", True)]


def test_video_review_rejects_source_clock_change(tmp_path):
    asset = {"id": "video", "sha256": "input-hash"}
    clip = {"asset_id": "video", "start": 0, "in_point": 0, "out_point": 1.0}
    project = {"id": "project", "clips": [clip], "revision": 4}
    wav = tmp_path / "render.wav"
    wav.write_bytes(b"reviewed wav bytes")
    digest = sha256(wav.read_bytes()).hexdigest()
    report = tmp_path / "render.json"
    report.write_text(json.dumps({"document": {"clips": [clip]}, "project_id": "project", "revision": 3,
                                  "source_sha256": {"video": "input-hash"}, "output_sha256": digest}))
    job = {"id": "render", "revision": 3, "result": {"sha256": digest, "report_sha256": sha256(report.read_bytes()).hexdigest()}}
    assert studio_video_delivery.verified_render(project, job, asset, tmp_path)[1]["revision"] == 3
    project["clips"] = [{**clip, "start": 0.1}]
    with pytest.raises(ValueError, match="anchored at the start"):
        studio_video_delivery.verified_render(project, job, asset, tmp_path)


def test_rvc_rejects_unconfirmed_target_and_empty_output(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Confirm permission"):
        studio_voice_conversion.Conversion(model="licensed", permission=False)
    output = tmp_path / "output.wav"
    sf.write(output, np.zeros(4800), 48000)
    calls = []
    monkeypatch.setattr(studio_voice_conversion.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    with pytest.raises(ValueError, match="silent"):
        studio_voice_conversion._run(Path("/local/rvc"), tmp_path / "licensed.pth", tmp_path / "source.wav", output, 48000, 4800)
    args, kwargs = calls[0]
    assert "(version 1) (allow default) (deny network*)" in args[0]
    assert kwargs["env"]["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] == "1"


def test_companion_studio_intent_is_retained_and_unrecognized_intents_fail():
    from types import SimpleNamespace

    data = BytesIO()
    sf.write(data, np.zeros(4800), 48000, format="WAV", subtype="PCM_16")
    audio = data.getvalue()
    bridge = SimpleNamespace(closed=False, lock=Lock(), uploading=None, files={}, jobs={}, total_bytes=0,
                             upstream=lambda *args: json.dumps({"file_id": "studio-id", "filename": "mobile.wav",
                                                               "size_bytes": len(audio)}).encode())
    headers = {"X-Device-ID": "abc123", "X-Audio-Extension": "wav", "X-AEMAX-Intent": "studio"}
    with pytest.raises(gateway.APIError):
        gateway.Gateway.route(bridge, "POST", "/v1/files", audio, {**headers, "X-AEMAX-Intent": "other"})
    imported = gateway.Gateway.route(bridge, "POST", "/v1/files", audio, headers)
    assert imported["sha256"] == sha256(audio).hexdigest() and imported["intent"] == "studio"
    assert gateway.Gateway.transfers(bridge)[0]["intent"] == "studio"
