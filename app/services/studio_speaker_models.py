"""Pinned optional CPU models for the local Studio speaker pilot."""
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
import math

import numpy as np

from app.config import DATA_DIR
from app.services.artifact_store import sha256_file

RATE = 16_000
MODEL_ROOT = DATA_DIR / "models" / "studio-speakers"
MODELS = {
    "segmentation": ("pyannote-segment-3-int8.onnx", "d582f4b4c6b48205de7e0643c57df0df5615a3c176189be3fc461e9d18827b5d"),
    "embedding": ("wespeaker_en_voxceleb_resnet34.onnx", "6928c40c3b5c695352998c261cb6f2250c4e52a991e324c0f63c2e10fe7c31f8"),
    "separation": ("mossformer2_ss_16k.onnx", "4eee2e8b4bbff1f2af598755a9743b177f5852743abf3b7c0e807948df59e7ff"),
}


def model_path(kind: str) -> Path | None:
    name, expected = MODELS[kind]
    path = MODEL_ROOT / name
    if path.is_file() and not path.is_symlink() and sha256_file(path) == expected:
        return path
    return None


class SpeakerModels:
    def __init__(self):
        if find_spec("sherpa_onnx") is None:
            raise ValueError("Install the optional local Studio speaker runtime and model pack.")
        import sherpa_onnx

        self.sherpa = sherpa_onnx
        self.segmentation = model_path("segmentation")
        embedding = model_path("embedding")
        if not self.segmentation or not embedding:
            raise ValueError("The verified local Studio diarization and speaker models are required.")
        self.embedding_config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(embedding), num_threads=2, provider="cpu",
        )
        self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(self.embedding_config)
        self.separator = None
        self.separation_checked = False
        self.evidence = {
            "segmentation_sha256": MODELS["segmentation"][1],
            "speaker_embedding_sha256": MODELS["embedding"][1],
            "sherpa_onnx": version("sherpa-onnx"),
        }

    def diarize(self, samples: np.ndarray, speaker_count: int | None):
        sherpa = self.sherpa
        config = sherpa.OfflineSpeakerDiarizationConfig(
            segmentation=sherpa.OfflineSpeakerSegmentationModelConfig(
                pyannote=sherpa.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(self.segmentation)),
                num_threads=2, provider="cpu",
            ),
            embedding=self.embedding_config,
            clustering=sherpa.FastClusteringConfig(num_clusters=speaker_count or -1, threshold=0.5),
            min_duration_on=0.25, min_duration_off=0.25,
        )
        if not config.validate():
            raise ValueError("The local speaker runtime rejected the installed model configuration.")
        return sherpa.OfflineSpeakerDiarization(config).process(samples).sort_by_start_time()

    def embed(self, samples: np.ndarray, *, minimum_seconds: float = 2) -> np.ndarray | None:
        if len(samples) < RATE * minimum_seconds or float(np.max(np.abs(samples))) < 0.003:
            return None
        stream = self.extractor.create_stream()
        stream.accept_waveform(RATE, samples)
        stream.input_finished()
        if not self.extractor.is_ready(stream):
            return None
        vector = np.asarray(self.extractor.compute(stream), dtype=np.float32)
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or length <= 0:
            return None
        return vector / length

    def separate(self, samples: np.ndarray) -> np.ndarray | None:
        if not self.separation_checked:
            self.separation_checked = True
            path = model_path("separation")
            if path:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = 2
                options.inter_op_num_threads = 1
                self.separator = ort.InferenceSession(path.read_bytes(), options, providers=["CPUExecutionProvider"])
                self.evidence.update(separation_sha256=MODELS["separation"][1], onnxruntime=ort.__version__)
        if self.separator is None:
            return None
        size = 2048 * math.ceil((len(samples) - 8) / 2048) + 8
        padded = np.pad(samples, (0, size - len(samples)))
        result = self.separator.run(["sources"], {"mix": padded[None]})[0]
        if result.shape != (1, 2, size) or not np.isfinite(result).all():
            raise ValueError("The speech separator returned invalid samples.")
        return result[0, :, :len(samples)]
