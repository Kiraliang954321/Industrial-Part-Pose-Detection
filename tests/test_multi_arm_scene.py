from pathlib import Path

import numpy as np
import pytest

ASSETS = Path('data/robot-assets/panda-a662de6')


@pytest.fixture(scope='module')
def cell():
    from yolo_conveyor.multi_arm_cell.scene import Cell

    if not (ASSETS / 'asset-manifest.json').is_file():
        pytest.skip('prepare pinned Panda assets before running physical tests')
    with Cell(ASSETS, faces=()) as scene:
        yield scene


def test_three_pandas_share_one_clock_without_welds(cell):
    assert tuple(cell.arms) == ('R1', 'R2', 'R3')
    assert all(arm.model is cell.model and arm.data is cell.data for arm in cell.arms.values())
    assert len({j for arm in cell.arms.values() for j in arm.arm_dofs}) == 21
    assert len({i for arm in cell.arms.values() for i in arm.arm_actuators}) == 21
    assert list(cell.model.eq_type) == [cell.mj.mjtEq.mjEQ_JOINT] * 3
    assert cell.data.time == 0
    assert cell.collision() is None


@pytest.mark.parametrize(('name', 'zones'), [('R1', 'AI'), ('R2', 'ICB'), ('R3', 'BD')])
def test_each_panda_reaches_its_stations_and_returns_to_park(cell, name, zones):
    from yolo_conveyor.multi_arm_cell.config import STATIONS
    from yolo_conveyor.multi_arm_cell.motion import Motion

    cell.reset()
    arm = cell.arms[name]
    motion = Motion(arm)
    others = [other for other in cell.arms.values() if other is not arm]
    starts = [other.joints.copy() for other in others]
    for zone in zones:
        station = STATIONS[zone]
        high = np.array([*station.xy, station.z + 0.14])
        low = np.array([*station.xy, station.z + 0.004])
        motion.move(high, stage=f'{zone}_approach')
        motion.move(low, stage=f'{zone}_descend', linear=True)
        assert np.linalg.norm(arm.tcp - low) < 0.0015
        motion.move(high, stage=f'{zone}_withdraw', linear=True)
        motion.park()
        assert cell.collision() is None
    for other, start in zip(others, starts):
        np.testing.assert_allclose(other.joints, start, atol=0.002)


def test_unreachable_waypoint_does_not_start_live_motion(cell):
    from yolo_conveyor.multi_arm_cell.motion import Motion, MotionFault

    cell.reset()
    with pytest.raises(MotionFault, match='IK'):
        Motion(cell.arms['R1']).move([0, 0, 4], stage='unreachable')
    assert cell.data.time == 0


def test_fixed_camera_rgb_and_intrinsics(cell):
    image = cell.capture('I')
    assert image.shape == (cell.size, cell.size, 3)
    assert image.dtype == np.uint8 and image.std() > 3
    calibration = cell.calibration('I')
    assert calibration['K'][0, 0] > 0
    assert calibration['T_world_camera_cv'].shape == (4, 4)
