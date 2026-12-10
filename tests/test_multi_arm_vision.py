from pathlib import Path

import numpy as np
import pytest

ASSETS = Path("data/robot-assets/panda-a662de6")


@pytest.mark.parametrize("face", ["front", "back"])
def test_rgb_profile_distinguishes_the_flange_on_either_face(face):
    from yolo_conveyor.multi_arm_cell.config import HEIGHT, STATIONS
    from yolo_conveyor.multi_arm_cell.perception import Vision
    from yolo_conveyor.multi_arm_cell.scene import Cell

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets before running physical tests")
    with Cell(ASSETS, faces=(face,)) as cell:
        station = STATIONS["I"]
        address = cell.free_joints[0]
        xyz = np.array([station.xy[0] + .002, station.xy[1] - .002, station.z + HEIGHT / 2])
        cell.data.qpos[address:address + 3] = xyz
        cell.mj.mj_forward(cell.model, cell.data)
        detector = Vision(cell.capture, cell.calibration)
        seen = detector.sample(0, "I")
        assert seen.face == face
        assert np.linalg.norm(np.subtract(seen.xyz, xyz)) < .0007
        assert seen.bbox is not None


def test_black_frame_rejects_even_with_expected_location():
    from yolo_conveyor.multi_arm_cell.observation import Uncertain
    from yolo_conveyor.multi_arm_cell.perception import Vision

    vision = Vision(lambda name: np.zeros((480, 480, 3), dtype=np.uint8), lambda name: {})
    with pytest.raises(Uncertain, match="image"):
        vision.sample(0, "A", np.array([-1., .02]))


def test_occluded_bore_cannot_pass_pose_gate():
    from yolo_conveyor.multi_arm_cell.config import HEIGHT, STATIONS
    from yolo_conveyor.multi_arm_cell.observation import Uncertain
    from yolo_conveyor.multi_arm_cell.perception import Vision
    from yolo_conveyor.multi_arm_cell.scene import Cell

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets before running physical tests")
    with Cell(ASSETS) as cell:
        address = cell.free_joints[0]
        station = STATIONS["I"]
        cell.data.qpos[address:address + 3] = [*station.xy, station.z + HEIGHT / 2]
        cell.mj.mj_forward(cell.model, cell.data)

        def occlude(name):
            image = cell.capture(name)
            mid = image.shape[1] // 2
            image[:, mid - 20:mid + 20] = (177, 164, 139)
            return image

        with pytest.raises(Uncertain, match="circular bore"):
            Vision(occlude, cell.calibration).sample(0, "I")
