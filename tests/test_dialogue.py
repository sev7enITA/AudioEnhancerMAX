import hashlib
import json

import numpy as np
import pytest
import soundfile as sf

from app.models.schemas import DialogueRequest, DialogueTurn
from app.services import dialogue


def test_regenerating_turn_keeps_previous_pcm_and_binds_report_to_new_mix(tmp_path, monkeypatch):
    calls = []

    def synthesize(text, **settings):
        calls.append((text, settings))
        signal = (len(calls) / 10) * np.sin(np.arange(1200, dtype=np.float32) / 12)
        return signal, 22050, {"engine": "macos", "execution": "local-cpu"}

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    monkeypatch.setattr(dialogue, "get_output_path", lambda name, suffix, ext=".wav": tmp_path / (name + suffix + ext))
    script = DialogueRequest(
        turns=[
            DialogueTurn(text="[calm] OAuth works. [pause] OAuth2 remains.", voice_id="first"),
            DialogueTurn(text="Second voice.", voice_id="second"),
        ],
        pronunciation="OAuth = oh auth\nworks = functions\nfunctions = runs",
    )
    first = dialogue.render_dialogue(script, version="test", build="test")
    assert [text for text, _ in calls] == ["oh auth functions.", "OAuth2 remains.", "Second voice."]
    assert calls[0][1]["apply_style_tempo"] is False
    assert calls[1][1]["style"] == "calm"

    second = dialogue.render_dialogue(
        script.model_copy(update={"previous_render_id": first["render_id"], "regenerate_turn": 1}),
        version="test", build="test",
    )
    assert [text for text, _ in calls[3:]] == ["Second voice."]
    assert second["reused_turns"] == 1

    def read(output, key):
        return tmp_path / output[key].rsplit("/", 1)[-1]

    before = json.loads(read(first, "report_url").read_text())
    after = json.loads(read(second, "report_url").read_text())
    assert before["turns"][0]["pcm_sha256"] == after["turns"][0]["pcm_sha256"]
    assert before["turns"][1]["pcm_sha256"] != after["turns"][1]["pcm_sha256"]
    assert after["audio_sha256"] == hashlib.sha256(read(second, "audio_url").read_bytes()).hexdigest()
    frames, rate = sf.read(read(second, "audio_url"), dtype="int16")
    assert rate == 24000
    assert after["turns"][1]["start_frame"] - after["turns"][0]["end_frame"] == round(0.18 * rate)
    assert np.count_nonzero(frames[after["turns"][0]["end_frame"]:after["turns"][1]["start_frame"]]) == 0
    assert "OAuth" not in read(second, "report_url").read_text()

    with read(second, "audio_url").open("ab") as wav:
        wav.write(b"changed")
    with pytest.raises(ValueError, match="previous mix is unavailable or has changed"):
        dialogue.render_dialogue(
            script.model_copy(update={"previous_render_id": second["render_id"]}),
            version="test", build="test",
        )
    assert len(calls) == 4


def test_invalid_direction_rejects_complete_script_before_synthesis(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("The invalid script reached synthesis.")

    monkeypatch.setattr(dialogue, "_synthesize_passage", unexpected)
    script = DialogueRequest(turns=[
        DialogueTurn(text="First turn.", voice_id="first"),
        DialogueTurn(text="[laughs] Second turn.", voice_id="second"),
    ])
    with pytest.raises(ValueError, match=r"Turn 2\. Use \[pause\]"):
        dialogue.render_dialogue(script, version="test", build="test")
