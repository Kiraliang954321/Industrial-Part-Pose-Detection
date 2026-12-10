"""Fixed-input gallery embedding. Preserve the bearing_replay pixel decision path."""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from ..bearing_replay.render import REFERENCE_SPECS, draw_bearing
from ..bearing_replay.vision import WEIGHT_SHA256, FrozenBearingReader
from .transport import ROOT

MODELS = ROOT / "runs/arm-station/models"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PortableGallery(FrozenBearingReader):
    def __init__(self, backend="onnx", folder=MODELS):
        folder = Path(folder)
        if backend not in ("onnx", "rknn"):
            raise ValueError("unexpected inference backend")
        meta = json.loads((folder / f"bearing-{backend}.json").read_text("utf-8"))
        model = folder / ("bearing." + backend)
        if (
            meta["source_sha256"] != WEIGHT_SHA256
            or digest(model) != meta["model_sha256"]
            or meta["input_size"] != 256
            or meta["backend"] != backend
        ):
            raise ValueError("bearing embedding identity mismatch")
        self.backend = backend
        if backend == "onnx":
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            self.engine = ort.InferenceSession(
                str(model), options, providers=["CPUExecutionProvider"]
            )
        else:
            from rknnlite.api import RKNNLite

            self.engine = RKNNLite(verbose=False)
            if (
                self.engine.load_rknn(str(model)) != 0
                or self.engine.init_runtime() != 0
            ):
                self.engine.release()
                raise RuntimeError("RKNNLite load/init failed")
        try:
            self.gallery = self._embeddings([draw_bearing(*s) for s in REFERENCE_SPECS])
        except Exception:
            self.close()
            raise
        self.inferred_images = 0
        self.audit = meta

    def _embeddings(self, images):
        vectors = []
        for frame in images:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            if self.backend == "onnx":
                tensor = (
                    np.ascontiguousarray(rgb.transpose(2, 0, 1)[None], dtype=np.float32)
                    / 255.0
                )
                values = self.engine.run(["embedding"], {"rgb": tensor})
            else:
                values = self.engine.inference(inputs=[rgb[None]], data_format=["nhwc"])
            if values is None or len(values) != 1:
                raise OSError("embedding not returned")
            v = np.asarray(values[0], dtype=np.float32).ravel()
            norm = np.linalg.norm(v)
            if v.size != 256 or not np.isfinite(norm) or norm <= 0:
                raise ValueError(f"invalid embedding shape or values: {v.shape}")
            vectors.append(v / norm)
        return np.stack(vectors)

    def close(self):
        if self.backend == "rknn":
            self.engine.release()
