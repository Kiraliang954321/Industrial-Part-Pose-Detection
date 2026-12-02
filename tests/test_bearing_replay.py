"""Real local YOLO + actual disk video decoding; no predicted-face test doubles."""

from copy import deepcopy
from dataclasses import replace
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest

from yolo_conveyor.bearing_replay import demo
from yolo_conveyor.bearing_replay.contracts import FlipCommand, SourceStamp
from yolo_conveyor.bearing_replay.demo import main, simulation_record
from yolo_conveyor.bearing_replay.fixtures import SCENARIOS, decode_clip, generate_fixtures, grade_record
from yolo_conveyor.bearing_replay.render import draw_bearing
from yolo_conveyor.bearing_replay.simulator import DiskReplaySource, MockArm
from yolo_conveyor.bearing_replay.station import BearingStation
from yolo_conveyor.bearing_replay.vision import FrozenBearingReader, WEIGHT_SHA256


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def reader():
    return FrozenBearingReader(device="cpu")


@pytest.fixture(scope="session")
def videos(tmp_path_factory):
    root = tmp_path_factory.mktemp("bearing-videos")
    return {f.case: f for f in generate_fixtures(root, tuple(SCENARIOS))}


def runtime(fixture, *, timeout=None, receipt_fault=""):
    source = DiskReplaySource(fixture.before, fixture.placed)
    arm = MockArm(source, timeout=(fixture.scenario.fault == "motion_timeout" if timeout is None else timeout),
                  receipt_fault=receipt_fault)
    return source, arm


@pytest.mark.parametrize("case,decision,actions,reason", [
    ("front", "PASS", 0, "front_verified"),
    ("flip", "PASS", 1, "fresh_front_after_flip"),
    ("stuck", "HOLD", 1, "back_after_flip"),
    ("stale", "HOLD", 1, "stale_source_frame"),
    ("timeout", "HOLD", 1, "motion_timeout"),
])
def test_five_video_branches(reader, videos, case, decision, actions, reason):
    fixture = videos[case]
    source, arm = runtime(fixture)
    station = BearingStation(reader)
    result = station.run("job-001", source, arm)
    record = result.record()
    assert (result.decision, len(result.commands), result.reason) == (decision, actions, reason)
    assert arm.execution_count == actions  # Legacy adapter counter counts submissions, not completion.
    grade = grade_record(fixture, record, simulation_record(result, arm))
    assert grade["matches_expected"], grade["failures"]
    assert result.latched
    assert record["event_id"] == "job-001-event"
    assert len(result.windows[0].readings) == 3
    initial_face = "front" if case == "front" else "back"
    assert all(r["face"] == initial_face and r["reason"] == "ok" for r in result.windows[0].readings)
    for window in result.windows:
        for packet in window.packets:
            clip = next(c for c in (fixture.before, fixture.placed) if c.relative_file == packet.video_file)
            assert clip.path.is_file() and clip.sha256 == packet.video_sha256
            assert hashlib.sha256(packet.bgr.tobytes()).hexdigest() == clip.pixel_hashes[packet.decoded_frame_index]
            assert packet.media_time_s == pytest.approx(packet.decoded_frame_index / 10)
    if actions:
        command = result.commands[0]
        assert command.job_id == "job-001" and command.command_id == "job-001-flip-01"
        assert len(arm.acknowledgements) == 1 and arm.acknowledgements[0].status == "ACK"
    if case in ("flip", "stuck", "stale"):
        assert result.receipts[0].status == "COMPLETED" and result.receipts[0].parked
        mark = result.receipts[0].retreat
        recheck = result.windows[1]
        assert len(recheck.packets) == 3
        assert all(r["face"] == ("back" if case == "stuck" else "front") and r["reason"] == "ok"
                   for r in recheck.readings)
        if case != "stale":
            assert all(p.stamp.frame_number > mark.frame_number and
                       p.stamp.captured_at_s > mark.captured_at_s for p in recheck.packets)
            assert record["final_view"]["phase"] == "recheck"
            assert record["final_view"]["face"] == ("back" if case == "stuck" else "front")
        else:
            # FRONT pixels with duplicate/old acquisition IDs cannot be an after proof.
            assert [p.stamp.frame_number for p in recheck.packets] == [1, 2, 2]
            assert not recheck.fresh and record["final_view"] is None
    elif case == "timeout":
        assert result.motion_locked and not result.receipts
        assert source.acquire_calls == 1 and len(result.windows) == 1
        assert record["final_view"] is None
    else:
        assert source.acquire_calls == 1 and record["final_view"]["phase"] == "inspect"
    # Job replay uses the exact same terminal result and never touches either port.
    calls = source.acquire_calls
    assert station.run("job-001", source, arm) is result
    assert arm.execution_count == actions and source.acquire_calls == calls


@pytest.mark.parametrize("fault,reason", [
    ("wrong_job", "receipt_identity_mismatch"),
    ("wrong_command", "receipt_identity_mismatch"),
    ("ack_only", "receipt_not_completed_parked"),
    ("not_parked", "receipt_not_completed_parked"),
    ("no_watermark", "receipt_missing_retreat"),
    ("wrong_source", "receipt_source_mismatch"),
    ("old_watermark", "receipt_invalid_retreat"),
])
def test_wrong_or_incomplete_receipt_cannot_pass_front_pixels(reader, videos, fault, reason):
    source, arm = runtime(videos["flip"], receipt_fault=fault)
    station = BearingStation(reader)
    result = station.run("receipt-job", source, arm)
    assert (result.decision, result.reason, result.motion_locked) == ("HOLD", reason, True)
    assert len(result.commands) == arm.execution_count == 1
    assert len(result.windows) == 1 and source.acquire_calls == 1
    assert result.record()["final_view"] is None
    # The simulated flip DID make correct-faced new decoded input available, but
    # the station did NOT read it through a wrong/stale/ACK reply.
    available = source.acquire(3, timeout_s=1)
    assert len(available) == 3
    assert all(r["face"] == "front" and r["reason"] == "ok"
               for r in reader.observe([p.bgr for p in available]))
    arm.receipt_fault = ""  # A late correction cannot reopen a latched event.
    assert station.run("receipt-job", source, arm) is result
    assert result.decision == "HOLD" and arm.execution_count == 1


class AlteredPackets:
    """Transport fault injection only. BGR still comes from actual decoded videos."""

    def __init__(self, source, alter, at_call=2):
        self.source, self.alter, self.at_call = source, alter, at_call
        self.calls = 0

    def acquire(self, count, *, timeout_s):
        self.calls += 1
        packets = self.source.acquire(count, timeout_s=timeout_s)
        return self.alter(packets) if self.calls == self.at_call else packets


def altered(kind, packets):
    if kind == "missing":
        return packets[:2]
    if kind == "none":
        return ()
    packets = list(packets)
    index = 1 if kind in ("duplicate", "regressed_time") else 0
    stamp = packets[index].stamp
    if kind == "duplicate":
        stamp = packets[0].stamp
    elif kind == "equal_watermark_id":
        stamp = replace(stamp, frame_number=5)
    elif kind == "equal_watermark_time":
        stamp = replace(stamp, captured_at_s=.5)
    elif kind == "regressed_time":
        stamp = replace(stamp, captured_at_s=.6)
    elif kind == "source_changed":
        stamp = replace(stamp, source_id="new-camera-session")
    packets[index] = replace(packets[index], stamp=stamp)
    return tuple(packets)


@pytest.mark.parametrize("kind,reason", [
    ("duplicate", "stale_source_frame"),
    ("equal_watermark_id", "stale_source_frame"),
    ("equal_watermark_time", "stale_capture_time"),
    ("regressed_time", "stale_capture_time"),
    ("source_changed", "source_identity_changed"),
    ("missing", "insufficient_source_frames"),
    ("none", "insufficient_source_frames"),
])
def test_three_fresh_source_packets_are_mandatory(reader, videos, kind, reason):
    source, arm = runtime(videos["flip"])
    transport = AlteredPackets(source, lambda p: altered(kind, p))
    result = BearingStation(reader).run("freshness-job", transport, arm)
    assert (result.decision, result.reason) == ("HOLD", reason)
    assert len(result.commands) == arm.execution_count == 1
    assert result.record()["final_view"] is None
    assert all(r["face"] == "front" for r in result.windows[-1].readings)


def test_initial_duplicate_ids_prevent_motion(reader, videos):
    source, arm = runtime(videos["flip"])
    transport = AlteredPackets(source, lambda p: altered("duplicate", p), at_call=1)
    result = BearingStation(reader).run("initial-duplicates", transport, arm)
    assert result.reason == "stale_source_frame" and result.decision == "HOLD"
    assert not result.commands and arm.execution_count == 0


def test_inconsistent_faces_prevent_motion(reader, videos):
    source, arm = runtime(videos["flip"])
    front = decode_clip(videos["front"].before)[0]
    transport = AlteredPackets(source, lambda p: (replace(front, stamp=p[0].stamp), *p[1:]), at_call=1)
    result = BearingStation(reader).run("inconsistent-job", transport, arm)
    assert result.reason == "inconsistent_face" and result.decision == "HOLD"
    assert not result.commands and arm.execution_count == 0


def test_mock_command_idempotency_and_conflicting_ids(reader, videos):
    source, arm = runtime(videos["flip"])
    result = BearingStation(reader).run("idempotent-job", source, arm)
    command, receipt = result.commands[0], result.receipts[0]
    assert arm.execute(command) is receipt
    with pytest.raises(ValueError, match="ID conflict"):
        arm.execute(replace(command, job_id="different-job"))
    with pytest.raises(ValueError, match="job already consumed"):
        arm.execute(replace(command, command_id="different-command"))
    assert arm.execution_count == 1


def test_timeout_is_latched_no_resend_even_when_fault_clears(reader, videos):
    source, arm = runtime(videos["timeout"])
    station = BearingStation(reader)
    result = station.run("timeout-job", source, arm)
    arm.timeout = False
    assert station.run("timeout-job", source, arm) is result
    with pytest.raises(TimeoutError, match="no resend"):
        arm.execute(result.commands[0])
    assert source.acquire(3, timeout_s=1) == ()  # no proven retreat, no placed segment
    assert arm.execution_count == 1 and result.motion_locked


def test_configured_deadline_not_only_scenario_status(reader, videos):
    source, arm = runtime(videos["flip"])
    result = BearingStation(reader, motion_timeout_s=.1).run("short-deadline", source, arm)
    assert result.reason == "motion_timeout" and result.motion_locked
    assert source.acquire_calls == 1 and arm.execution_count == 1


def test_scenario_labels_and_mock_success_do_not_override_pixels(reader, videos):
    # Deliberately contradictory fixture expectations/status never reach the policy.
    fixture = replace(videos["front"], case="timeout", scenario=SCENARIOS["timeout"])
    source, arm = runtime(fixture)
    result = BearingStation(reader).run("misleading-metadata", source, arm)
    assert result.decision == "PASS" and not result.commands and arm.execution_count == 0
    assert reader.audit["weight_sha256"] == WEIGHT_SHA256
    assert len(reader.audit["references"]) == 6
    assert not reader.net.model.training
    assert all(not p.requires_grad for p in reader.net.model.parameters())


@pytest.mark.parametrize("fault,reason", [
    ("empty", "instance_count"), ("two", "instance_count"),
    ("offset", "outside_pick_zone"), ("solid", "ring_geometry"),
])
def test_geometry_is_independent_and_fail_closed(reader, fault, reason):
    image = draw_bearing("front", 0, 12345)
    if fault == "empty":
        image[:] = 224
    elif fault == "two":
        cv2.circle(image, (39, 45), 15, (90, 90, 90), -1)
    elif fault == "offset":
        image = cv2.warpAffine(image, np.float32([[1, 0, 20], [0, 1, 0]]), (256, 256),
                               borderValue=(224, 224, 224))
    elif fault == "solid":
        cv2.circle(image, (128, 128), 15, (90, 90, 90), -1)
    assert reader.observe([image])[0]["reason"] == reason


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 61])
def test_finite_bounded_interface_timeouts(reader, timeout):
    with pytest.raises(ValueError):
        BearingStation(reader, motion_timeout_s=timeout)
    with pytest.raises(ValueError):
        FlipCommand("job", "command", SourceStamp("camera", 0, 0), timeout)


def test_generated_video_pixels_are_reproducible(videos, tmp_path):
    duplicate = generate_fixtures(tmp_path, ("flip",))[0]
    original = videos["flip"]
    for a, b in ((original.before, duplicate.before), (original.placed, duplicate.placed)):
        assert a.pixel_hashes == b.pixel_hashes
        assert a.packet_stamps == b.packet_stamps
        assert all(np.array_equal(p.bgr, q.bgr) for p, q in zip(decode_clip(a), decode_clip(b)))


def test_existing_output_is_untouched(tmp_path):
    sentinel = tmp_path / "user-note.txt"
    sentinel.write_text("do not overwrite", encoding="utf-8")
    assert main(["--out", str(tmp_path), "--case", "flip"]) == 2
    assert sentinel.read_text(encoding="utf-8") == "do not overwrite"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["user-note.txt"]


@pytest.fixture(scope="session")
def exported_replay(tmp_path_factory):
    output = tmp_path_factory.mktemp("bearing-cli") / "new-demo"
    completed = subprocess.run([sys.executable, "scripts/run_bearing_replay.py", "--out", str(output)],
                               cwd=ROOT, text=True, encoding="utf-8", capture_output=True, timeout=120)
    assert completed.returncode == 0, completed.stderr
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    html = (output / "index.html").read_text(encoding="utf-8")
    return output, report, html, completed.stdout


def test_all_cases_real_cli_and_visible_report(exported_replay):
    output, report, html, stdout = exported_replay
    assert report["schema_version"] == 2
    assert report["all_expected"] and len(report["rows"]) == 5
    assert report["inferred_decoded_images"] == 24
    assert "退让后新鲜复检" in html and "COMPLETED" in html
    assert 'id="case-select"' in html and 'id="replay-controller"' in html
    assert "completion=UNKNOWN" in stdout and "simulated_submissions=1" in stdout
    assert "execution_count" not in json.dumps(report)
    for row in report["rows"]:
        assert row["matches_expected"] and not row["expectation_failures"]
        assert all(row["expectation_checks"].values())
        assert row["result"]["reason"] == SCENARIOS[row["case"]].expected_reason
        for observation in row["result"]["observations"]:
            for frame in observation["frames"]:
                image_path = output / frame["image_file"]
                assert hashlib.sha256(image_path.read_bytes()).hexdigest() == frame["image_sha256"]
                decoded = cv2.imdecode(np.frombuffer(image_path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
                assert hashlib.sha256(decoded.tobytes()).hexdigest() == frame["decoded_pixel_sha256"]
                assert (output / frame["video_file"]).is_file()


@pytest.fixture(scope="session")
def recorded_cases(reader, videos):
    rows = {}
    for case, fixture in videos.items():
        source, arm = runtime(fixture)
        result = BearingStation(reader).run(f"oracle-{case}", source, arm)
        rows[case] = (fixture, result.record(), simulation_record(result, arm))
    return rows


@pytest.mark.parametrize("case,path,value,failure", [
    ("stuck", ("result", "reason"), "motion_timeout", "reason"),
    ("timeout", ("result", "reason"), "back_after_flip", "reason"),
    ("flip", ("result", "reason"), "front_verified", "reason"),
    ("flip", ("result", "final_view", "face"), "back", "final_view"),
    ("front", ("result", "final_view", "phase"), "recheck", "final_view"),
    ("stale", ("result", "final_view"), {"phase": "recheck", "face": "front"}, "final_view"),
    ("timeout", ("result", "final_view"), {"phase": "inspect", "face": "back"}, "final_view"),
    ("flip", ("result", "observations", 1, "fresh"), False, "recheck_evidence"),
    ("stale", ("result", "observations", 1, "fresh"), True, "recheck_evidence"),
    ("flip", ("result", "observations", 1, "frames", 0, "source", "frame_number"), 2, "recheck_freshness"),
    ("flip", ("result", "observations", 1, "frames", 0, "source", "captured_at_s"), .5, "recheck_freshness"),
    ("flip", ("result", "observations", 1, "frames", 1, "reading", "face"), "back", "recheck_evidence"),
    ("stuck", ("result", "observations", 1, "face"), "front", "recheck_evidence"),
    ("flip", ("result", "observations", 1, "frames", 0, "decoded_pixel_sha256"), "0" * 64, "recheck_evidence"),
    ("flip", ("result", "receipts", 0, "parked"), False, "receipt_evidence"),
    ("flip", ("result", "receipts", 0, "status"), "ACK", "receipt_evidence"),
    ("flip", ("result", "receipts", 0, "command_id"), "wrong-command", "receipt_evidence"),
    ("flip", ("result", "receipts", 0, "retreat"), None, "receipt_evidence"),
    ("timeout", ("simulation", "completion_status"), "COMPLETED_PARKED", "completion_status"),
    ("timeout", ("simulation", "completed_parked_count"), 1, "completed_parked_count"),
    ("timeout", ("simulation", "unknown_count"), 0, "unknown_count"),
    ("flip", ("simulation", "submission_count"), 2, "simulated_submissions"),
    ("front", ("simulation", "submission_count"), 1, "simulated_submissions"),
    ("flip", ("result", "action_count"), 0, "requests"),
    ("timeout", ("result", "motion_locked"), False, "motion_locked"),
    ("timeout", ("simulation", "acknowledgements", 0, "status"), "COMPLETED", "acknowledgements"),
])
def test_oracle_rejects_wrong_branch_and_evidence(recorded_cases, case, path, value, failure):
    fixture, record, simulation = recorded_cases[case]
    data = deepcopy(dict(result=record, simulation=simulation))
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    # Status and request count still agree for most mutations; that is not enough.
    grade = grade_record(fixture, data["result"], data["simulation"])
    assert not grade["matches_expected"] and failure in grade["failures"]


@pytest.mark.parametrize("case,wrong_reason", [
    ("stuck", "motion_timeout"), ("timeout", "back_after_flip"), ("flip", None),
])
def test_cli_oracle_fails_wrong_reason_or_evidence(tmp_path, monkeypatch, case, wrong_reason):
    original = demo.BearingStation.run

    def corrupted(station, *args, **kwargs):
        result = original(station, *args, **kwargs)
        if wrong_reason:
            return replace(result, reason=wrong_reason)
        return replace(result, windows=[result.windows[0], replace(result.windows[1], fresh=False)])

    monkeypatch.setattr(demo.BearingStation, "run", corrupted)
    output = tmp_path / "wrong-evidence"
    assert main(["--out", str(output), "--case", case]) == 3
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    row = report["rows"][0]
    assert row["result"]["decision"] == SCENARIOS[case].expected_decision
    assert row["result"]["action_count"] == SCENARIOS[case].expected_actions
    assert not report["all_expected"] and not row["matches_expected"]
    assert ("reason" if wrong_reason else "recheck_evidence") in row["expectation_failures"]


def player_payload(html):
    data = re.search(r'<script id="replay-data" type="application/json">(.*?)</script>', html, re.S)
    script = re.search(r'<script id="replay-controller">(.*?)</script>', html, re.S)
    assert data and script
    return json.loads(data.group(1)), script.group(1)


class OfflineResources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.resources = []
        self.options = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.options += tag == "option"
        for attribute in ("src", "href"):
            if attribute in attributes:
                self.resources.append(attributes[attribute])
        if tag == "script":
            assert "src" not in attributes
        if tag == "details":
            assert "open" not in attributes  # First screen is the player, not an expanded log.


def test_offline_player_uses_all_recorded_frames_and_events(exported_replay):
    output, report, html, _ = exported_replay
    cases, script = player_payload(html)
    resources = OfflineResources()
    resources.feed(html)
    assert resources.options == len(cases) == 5
    assert "connect-src 'none'" in html
    assert not any(token in script for token in ("fetch(", "XMLHttpRequest", "WebSocket", "http://", "https://"))
    assert all(":" not in resource and (output / resource).exists() for resource in resources.resources)
    for row, case in zip(report["rows"], cases):
        result, stages = row["result"], case["stages"]
        assert case["case"] == row["case"]
        frames = [f for w in result["observations"] for f in w["frames"]]
        frame_stages = [s for s in stages if s["kind"] == "frame"]
        assert [s["image_file"] for s in frame_stages] == [f["image_file"] for f in frames]
        assert all(not s["image_file"] for s in stages if s["kind"] != "frame")
        assert [s["at_s"] for s in stages] == list(range(len(stages)))
        for stage, frame in zip(frame_stages, frames):
            assert f'{frame["source"]["captured_at_s"]:.3f} 秒' in stage["text"]
            assert f'解码 #{frame["decoded_frame_index"]}' in stage["text"]
        assert stages[-1]["kind"] == "final"
        assert result["decision"] in stages[-1]["title"] and result["reason"] in stages[-1]["text"]
        assert case["decision"] == result["decision"] and case["reason"] == result["reason"]
        assert sum(s["kind"] == "request" for s in stages) == result["action_count"]
    stale = next(c for c in cases if c["case"] == "stale")
    rejected = [s for s in stale["stages"] if s["kind"] == "frame" and s["rejected"]]
    assert len(rejected) == 3
    assert all("被拒绝" in s["title"] and "不是有效动作后视图" in s["text"] for s in rejected)
    timeout = next(c for c in cases if c["case"] == "timeout")
    assert [s["kind"] for s in timeout["stages"]] == ["frame"] * 3 + ["inspection", "request", "ack", "timeout", "final"]
    assert "虚拟截止 1.200 秒" in timeout["stages"][-2]["text"]
    assert "完成未知" in timeout["stages"][-1]["text"]
    assert "请求 1 次 · 模拟提交 1 次" in timeout["stages"][-1]["text"]
    assert "mock 执行" not in html and "确认执行" not in html


def test_offline_player_controls_in_plain_javascript(exported_replay):
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional JS control regression needs an existing Node executable; no install is attempted")
    _, _, html, _ = exported_replay
    cases, script = player_payload(html)
    # Run the exact exported controller with a minimal DOM/timer harness, no JS frameworks.
    harness = r'''
const assert = require("node:assert/strict"), vm = require("node:vm");
const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
class Element {
  constructor() { this.textContent = ""; this.hidden = true; this.disabled = false; this.handlers = {}; }
  addEventListener(event, handler) { this.handlers[event] = handler; }
  removeAttribute(key) { delete this[key]; }
  fire(event) { assert.ok(!this.disabled); this.handlers[event](); }
}
const ids = ["replay-data", "case-select", "start", "step", "replay", "stage-image", "stage-title", "stage-text", "player", "clock", "progress", "final-result", "timeline"];
const elements = Object.fromEntries(ids.map(id => [id, new Element()]));
elements["replay-data"].textContent = JSON.stringify(input.cases);
let sequence = 0;
const timers = new Map();
vm.runInNewContext(input.script, {
  document: {getElementById: id => { assert.ok(elements[id], id); return elements[id]; }},
  setTimeout: (callback, delay) => { assert.equal(delay, 1000); timers.set(++sequence, callback); return sequence; },
  clearTimeout: id => timers.delete(id)
});
const click = id => elements[id].fire("click");
const choose = index => { elements["case-select"].value = String(index); elements["case-select"].fire("change"); assert.equal(timers.size, 0); assert.ok(elements["stage-image"].hidden); };
function verify(stage, item, index) {
  assert.equal(elements["stage-title"].textContent, stage.title);
  assert.equal(elements["stage-text"].textContent, stage.text);
  assert.equal(elements["clock"].textContent, `播放 ${stage.at_s.toFixed(1)} 秒 · 阶段 ${index + 1}/${item.stages.length}`);
  assert.equal(elements["stage-image"].hidden, !stage.image_file);
  if (stage.image_file) assert.equal(elements["stage-image"].src, stage.image_file);
  else assert.equal(elements["stage-image"].src, undefined); // No stale frame behind motion/final events.
  assert.equal(elements["player"].className, stage.rejected ? "rejected" : "");
  if (stage.kind === "final") assert.equal(elements["final-result"].textContent, `${item.decision} · ${item.reason}`);
  else assert.ok(elements["final-result"].textContent.startsWith("最终结果：待播放"));
}
input.cases.forEach((item, index) => {
  choose(index);
  item.stages.forEach((stage, position) => { click("step"); verify(stage, item, position); assert.equal(timers.size, 0); });
  assert.ok(elements.step.disabled);
  click("start"); // Start after finishing replays from the beginning.
  verify(item.stages[0], item, 0);
  click("start"); // Pause preserves the current frame and removes its timer.
  assert.equal(timers.size, 0);
  verify(item.stages[0], item, 0);
  click("start"); // Resume, then replay while playing.
  verify(item.stages[1], item, 1);
  click("replay");
  verify(item.stages[0], item, 0);
  let count = 1;
  while (timers.size) {
    assert.ok(count < item.stages.length);
    const [id, callback] = timers.entries().next().value;
    timers.delete(id); callback();
    verify(item.stages[count], item, count); count += 1;
  }
  assert.equal(count, item.stages.length);
  click("replay"); // Case selection cancels an already-running playback.
});
choose(0);
console.log("5 cases: selection, start/pause/resume, step, replay and timed playback passed");
'''
    completed = subprocess.run([node, "-e", harness], input=json.dumps(dict(cases=cases, script=script)),
                               text=True, encoding="utf-8", capture_output=True, timeout=20)
    assert completed.returncode == 0, completed.stderr


def test_desktop_arm_replay_entrypoint_help():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "desktop_arm/run_replay.py"), "--help"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr
    assert "--out" in completed.stdout
    assert "--case" in completed.stdout
