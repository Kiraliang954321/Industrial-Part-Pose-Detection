"""Development-host conversion; writes only new output files, never uploads a model."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from yolo_conveyor.arm_station.motion import save_json
from yolo_conveyor.arm_station.portable import MODELS, PortableGallery, digest
from yolo_conveyor.bearing_replay.render import draw_bearing
from yolo_conveyor.bearing_replay.vision import WEIGHT_SHA256, FrozenBearingReader


def export(folder, kind):
    import numpy as np

    name = "bearing." + kind
    meta_name = "bearing-" + kind + ".json"
    if any((folder / n).exists() for n in (name, meta_name)):
        raise FileExistsError("use an empty output path for this backend")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp)
        out = tmp / name
        meta = {
            "backend": kind,
            "source_sha256": WEIGHT_SHA256,
            "input_size": 256,
            "physical_gate": "CLOSED",
            "gallery": "six_rendered_appearance_references",
        }
        if kind == "onnx":
            import onnx
            import torch

            torch.set_num_threads(2)
            raw = FrozenBearingReader(device="cpu")

            class Embedding(torch.nn.Module):
                def __init__(self, model):
                    super().__init__()
                    self.model = model

                def forward(self, rgb):
                    layer = len(self.model.model) - 2
                    return self.model.predict(rgb, embed=[layer])[0].unsqueeze(0)

            module = Embedding(raw.net.model.eval()).eval()
            torch.onnx.export(
                module,
                torch.zeros(1, 3, 256, 256),
                str(out),
                opset_version=12,
                input_names=["rgb"],
                output_names=["embedding"],
                dynamo=False,
            )
            onnx.checker.check_model(str(out))
        else:
            from rknn.api import RKNN

            source = folder / "bearing.onnx"
            prior = json.loads((folder / "bearing-onnx.json").read_text("utf-8"))
            if prior["source_sha256"] != WEIGHT_SHA256 or prior[
                "model_sha256"
            ] != digest(source):
                raise ValueError("ONNX input identity mismatch")
            r = RKNN(verbose=False)
            try:
                for func, opts in [
                    (
                        r.config,
                        {
                            "target_platform": "rk3566",
                            "mean_values": [[0, 0, 0]],
                            "std_values": [[255, 255, 255]],
                        },
                    ),
                    (r.load_onnx, {"model": str(source)}),
                    (r.build, {"do_quantization": False}),
                    (r.export_rknn, {"export_path": str(out)}),
                ]:
                    if func(**opts) != 0:
                        raise RuntimeError(f"RKNN conversion failed at {func.__name__}")
            finally:
                r.release()
            meta.update(
                onnx_sha256=digest(source), target="rk3566", board_parity="PENDING"
            )
        meta["model_sha256"] = digest(out)
        save_json(tmp / meta_name, meta)
        if kind == "onnx":
            portable = PortableGallery("onnx", tmp)
            samples = [
                draw_bearing(face, 0, s)
                for face in ("front", "back")
                for s in (17001, 17003, 17005)
            ]
            error = float(
                np.max(np.abs(raw._embeddings(samples) - portable._embeddings(samples)))
            )
            left = [(r.get("face"), r["reason"]) for r in raw.observe(samples)]
            right = [(r.get("face"), r["reason"]) for r in portable.observe(samples)]
            if (
                error > 1e-4
                or left != right
                or any(reason != "ok" for _, reason in left)
            ):
                raise ValueError(f"CPU parity failed: {error}, {left}, {right}")
            meta.update(
                samples=len(samples), max_embedding_abs_error=error, decisions=right
            )
            save_json(tmp / meta_name, meta)
        out.rename(folder / name)
        (tmp / meta_name).rename(folder / meta_name)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("kind", choices=["onnx", "rknn"])
    p.add_argument("--out", type=Path, default=MODELS)
    args = p.parse_args()
    export(args.out, args.kind)
