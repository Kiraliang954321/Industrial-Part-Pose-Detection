import pytest

from yolo_conveyor.arm_station.demo import simulate
from yolo_conveyor.arm_station.journal import Journal
from yolo_conveyor.arm_station.motion import Model
from yolo_conveyor.arm_station.sdk import Controller
from yolo_conveyor.arm_station.vision import BearingVision, Plane


@pytest.fixture(scope="module")
def setup():
    m = Model()
    return m, BearingVision(Plane(m.config["camera"]))


@pytest.mark.parametrize(
    "case,status,reason,actions",
    [
        ("normal", "PASS", "fresh_front_after_place", 4),
        ("front", "PASS", "fresh_front_after_place", 3),
        ("wrong_part", "HOLD", "ring_geometry", 0),
        ("occluded", "HOLD", "outside_pick_zone", 0),
        ("uncertain", "HOLD", "inconsistent_face", 0),
        ("outside", "HOLD", "outside_pick_zone", 0),
        ("expired", "HOLD", "expired_acquisition", 0),
        ("stale", "HOLD", "stale_source_frame", 4),
        ("timeout", "UNKNOWN", "simulated GO acknowledgement lost", 1),
        ("action_failure", "HOLD", "simulated_grasp_failed", 1),
        ("stuck", "HOLD", "wrong_face_after_place", 4),
    ],
)
def test_offline_cycle(setup, tmp_path, case, status, reason, actions):
    m, vision = setup
    path = tmp_path / "jobs.sqlite"
    with Controller() as arm:
        result = simulate("job", case, m, arm, vision, Journal(path))
    assert (result["status"], result["reason"]) == (status, reason)
    assert len(result["actions"]) == actions
    if status == "PASS":
        by_phase = {a["phase"]: a for a in result["actions"]}
        z = m.config["camera"]["plane_z_mm"]
        assert by_phase["inspect_pose"]["tcp_mm"][-1][2] >= z + m.lift
        assert by_phase["place"]["tcp_mm"][-1][2] >= z + m.lift - 2
        if case == "normal":
            assert by_phase["correct"]["tcp_mm"][-1][2] >= z + m.lift
    assert result["physical_completed"] is False and result["physical_gate"] == "CLOSED"
    with Controller() as arm:
        repeated = simulate("job", case, m, arm, vision, Journal(path))
        assert repeated == result and arm.status().mask == 0
        if status == "UNKNOWN":
            assert repeated["actions"][-1]["status"] == "UNKNOWN"
            with pytest.raises(ValueError, match="locked"):
                simulate("fresh", "normal", m, arm, vision, Journal(path))
            Journal(path).retire_simulation()
            retired = Journal(path).begin("job", case)
            assert retired["status"] == "UNKNOWN" and retired["reason"] == reason
            assert retired["simulation_session_retired"] and not Journal(path).locked()
        with pytest.raises(ValueError, match="conflict"):
            simulate(
                "job",
                "front" if case != "front" else "normal",
                m,
                arm,
                vision,
                Journal(path),
            )


def test_stop_during_final_inference_and_abandoned_action(setup, tmp_path):
    m, real = setup

    class Interrupt:
        calls = 0

        def observe(self, images):
            self.calls += 1
            return real.observe(images)

    reader = Interrupt()
    journal = Journal(tmp_path / "jobs.sqlite3")
    with Controller() as arm:
        result = simulate(
            "cancel",
            "front",
            m,
            arm,
            reader,
            journal,
            cancelled=lambda: reader.calls == 3,
        )
        assert result["status"] == "HOLD" and result["reason"] == "operator_stopped"
    journal.begin("lost", "normal")
    journal.action("lost", "grasp", "ACCEPTED")
    journal.recover_abandoned()
    assert journal.latest()["actions"][0]["status"] == "UNKNOWN"
    with pytest.raises(ValueError, match="locked"):
        journal.begin("next", "normal")
    journal.retire_simulation()
    retired = journal.begin("lost", "normal")
    assert retired["status"] == "UNKNOWN" and retired["simulation_session_retired"]
    assert retired["actions"][0]["status"] == "UNKNOWN"
