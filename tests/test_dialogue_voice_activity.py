import numpy as np

from app.services import dialogue_voice_activity as vad


def test_voice_activity_requires_sustained_speech_and_quiet(monkeypatch):
    class Encoder:
        def run(self, _outputs, inputs):
            return [np.broadcast_to(inputs["input"][:, -1:], (1, 128))]

    class Decoder:
        def run(self, _outputs, inputs):
            return [inputs["input"][:, :1] * 8, inputs["state"]]

    model = type("Model", (), {"encoder_session": Encoder(), "decoder_session": Decoder()})()
    monkeypatch.setattr(vad, "resources", lambda: (model, {}))
    monkeypatch.setattr(vad, "resample_poly", lambda audio, *_: audio[:512])
    detector = vad.VoiceActivity()
    frame = 0

    def send(amplitude, *, echo=0):
        nonlocal frame
        packet = vad.HEADER.pack(frame, echo) + np.full(vad.BLOCK, amplitude, dtype="<i2").tobytes()
        frame += vad.BLOCK
        return detector.detect(packet)

    assert all(send(7000, echo=1) is None for _ in range(8))
    assert detector.echo_blocks == 8
    assert send(7000) is None
    assert send(0) is None
    assert send(7000) is None
    onset = send(7000)
    assert onset["edge"] == "speech_start"
    assert onset["detected_graph_frame"] - onset["candidate_graph_frame"] == vad.START_BLOCKS * vad.BLOCK
    assert all(send(0) is None for _ in range(vad.END_BLOCKS - 1))
    release = send(0)
    assert release["edge"] == "speech_end"
    assert release["detected_graph_frame"] - release["candidate_graph_frame"] == vad.END_BLOCKS * vad.BLOCK
