import json
import math

import pytest

from yolo_conveyor.arm_station.motion import Model, Motion, save_json
from yolo_conveyor.arm_station.sdk import Controller


def test_fk_ik_pose_and_gripper_independence(tmp_path):
    m = Model()
    target = [650, 1190, 1000, 1120, 1050, 850]
    pose = m.forward(target)
    assert m.inverse(
        pose["tcp_mm"],
        pitch_deg=pose["pitch_deg"],
        roll_deg=pose["roll_deg"],
        gripper_us=850,
    ) == tuple(target)
    assert pose["points_mm"] == m.forward(target[:5] + [900])["points_mm"]
    for xyz in ([500, 0, 0], [-200, 0, 60], [math.nan, 0, 1]):
        with pytest.raises(ValueError):
            m.inverse(xyz)
    save_json(tmp_path / "pose.json", target)
    assert m.pose(json.loads((tmp_path / "pose.json").read_text())) == tuple(target)


def test_sequencer_pause_resume_abort():
    with Controller() as arm:
        m = Model()
        motion = Motion(arm, m)
        target = list(m.ref)
        target[0] += 28
        motion.start([m.ref, target])
        for _ in range(10):
            motion.tick()
        motion.pause()
        held = arm.status().sent_us
        assert motion.tick() == "PAUSED" and held == arm.status().sent_us
        motion.resume()
        for _ in range(40):
            if motion.tick() == "COMPLETED":
                break
        assert motion.state == "COMPLETED" and arm.status().sent_us == tuple(target)
        motion.abort()
        assert arm.status().mask == 0
