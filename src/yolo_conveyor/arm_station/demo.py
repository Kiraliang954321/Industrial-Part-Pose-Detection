"""Run the real pixel reader and V3 executable on a simulated workpiece."""

import argparse
import json
import uuid

from .journal import Journal
from .motion import Model, Motion
from .scene import CASES, Scene
from .sdk import Controller
from .transport import ROOT
from .vision import BearingVision, Plane
from .workflow import SimArm, Workcell


class LostReplyArm(SimArm):
    """Inject this scenario's fault only after the job has reserved the simulator."""

    def _execute(self, request, action, poses):
        wire = self.motion.sdk.transport
        exchange = wire.exchange

        def lose_reply(command, timeout):
            reply = exchange(command, timeout)
            if command == "GO":
                raise TimeoutError("simulated GO acknowledgement lost")
            return reply

        wire.exchange = lose_reply
        try:
            return super()._execute(request, action, poses)
        finally:
            wire.exchange = exchange


def simulate(
    job,
    case,
    model,
    sdk,
    reader,
    journal,
    on_change=lambda r: None,
    cancelled=lambda: False,
    *,
    motion=None,
):
    scene = Scene(case, "sim-camera")
    arm_type = LostReplyArm if case == "timeout" else SimArm
    adapter = arm_type(motion or Motion(sdk, model), scene, cancel=cancelled)
    return Workcell(reader, journal, on_change).run_cycle(
        job, case, scene, adapter, model, clock=lambda: scene.now, cancelled=cancelled
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=CASES, default="normal")
    parser.add_argument("--job", default=None)
    parser.add_argument("--journal", default=ROOT / "runs/arm-station/demo.sqlite3")
    parser.add_argument("--model", choices=("cpu", "onnx", "rknn"), default="cpu")
    args = parser.parse_args()
    model = Model()
    backend = None
    if args.model != "cpu":
        from .portable import PortableGallery

        backend = PortableGallery(args.model)
    with Controller() as arm:
        reader = BearingVision(Plane(model.config["camera"]), backend)
        try:
            result = simulate(
                args.job or "demo-" + uuid.uuid4().hex[:12],
                args.case,
                model,
                arm,
                reader,
                Journal(args.journal),
            )
        finally:
            reader.close()
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
