"""One offline entry point and portable, human-viewable evidence export."""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform
import sys

import cv2

from .fixtures import SCENARIOS, generate_fixtures, grade_record
from .simulator import DiskReplaySource, MockArm
from .station import BearingStation, receipt_problem
from .viewer import COMPLETION_LABELS, write_viewer
from .vision import FrozenBearingReader


TITLES = {"front": "正面直接通过", "flip": "反面翻转后通过", "stuck": "翻面未生效，留件",
          "stale": "复检旧逻辑帧，留件", "timeout": "动作超时，锁定留件"}


def _write_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def _image(path, image):
    ok, buffer = cv2.imencode(".png", image)
    if not ok:
        raise OSError("PNG evidence encoding failed")
    with path.open("xb") as stream:
        stream.write(buffer.tobytes())
    return hashlib.sha256(buffer.tobytes()).hexdigest()


def simulation_record(result, arm):
    # MockArm's legacy execution_count increments at dispatch, BEFORE timeout.
    # It counts simulated submissions, never confirmed physical motion.
    completed = sum(any(receipt_problem(receipt, command) is None for receipt in result.receipts)
                    for command in result.commands)
    unknown = len(result.commands) - completed
    return dict(submission_count=arm.execution_count, completed_parked_count=completed,
                unknown_count=unknown,
                completion_status=("UNKNOWN" if unknown else
                                   "COMPLETED_PARKED" if completed else "NOT_REQUESTED"),
                acknowledgements=[asdict(a) for a in arm.acknowledgements])


def export_report(root: Path, fixtures, results, arms, reader):
    evidence = root / "evidence"
    evidence.mkdir(exist_ok=False)
    rows = []
    for fixture, result, arm in zip(fixtures, results, arms):
        record = result.record()
        for wi, (window, observed) in enumerate(zip(result.windows, record["observations"])):
            for fi, (packet, frame) in enumerate(zip(window.packets, observed["frames"])):
                path = evidence / f"{result.job_id}-{wi}-{fi}.png"
                frame["image_file"] = path.relative_to(root).as_posix()
                frame["image_sha256"] = _image(path, packet.bgr)
        # Independent fixture checks are added only AFTER the station finishes.
        simulation = simulation_record(result, arm)
        grade = grade_record(fixture, record, simulation)
        rows.append(dict(case=fixture.case, title=TITLES[fixture.case], result=record,
                         simulation=simulation, expected=fixture.scenario.expectation(),
                         matches_expected=grade["matches_expected"],
                         expectation_checks=grade["checks"], expectation_failures=grade["failures"]))
    report = dict(schema_version=2, scope="SYNTHETIC_VIDEO_REPLAY_ONLY_NO_HARDWARE",
                  python=platform.python_version(), classifier=reader.audit,
                  inferred_decoded_images=reader.inferred_images, rows=rows,
                  all_expected=all(row["matches_expected"] for row in rows))
    _write_json(root / "fixtures.json", dict(scope="GENERATION_AND_FAULT_INJECTION_ONLY",
                                             fixtures=[f.record() for f in fixtures]))
    _write_json(root / "report.json", report)
    write_viewer(root / "index.html", report)
    return report


def run_demo(output: Path, *, cases=tuple(SCENARIOS), device="cpu"):
    # Exclusive creation is the first side effect; even an existing EMPTY folder is refused.
    output.mkdir(parents=True, exist_ok=False)
    fixtures = generate_fixtures(output, cases)
    reader = FrozenBearingReader(device=device)
    station = BearingStation(reader)
    results, arms = [], []
    for fixture in fixtures:
        source = DiskReplaySource(fixture.before, fixture.placed)
        arm = MockArm(source, timeout=fixture.scenario.fault == "motion_timeout")
        job_id = f"bearing-job-{tuple(SCENARIOS).index(fixture.case) + 1:03d}"
        results.append(station.run(job_id, source, arm))
        arms.append(arm)
    return export_report(output, fixtures, results, arms, reader)


def main(argv=None):
    parser = argparse.ArgumentParser(description="纯软件轴承视频回放：生成视频、实际解码、YOLO 判面、mock 翻面与新帧复检。")
    parser.add_argument("--out", type=Path, required=True, help="必须是尚不存在的新输出目录（拒绝覆盖）")
    parser.add_argument("--case", choices=("all", *SCENARIOS), default="all", help="默认五例；也可只跑一例")
    parser.add_argument("--device", default="cpu", choices=("cpu", "0"), help="本地推理设备；默认 CPU，可选 CUDA 0")
    args = parser.parse_args(argv)
    try:
        report = run_demo(args.out.resolve(), cases=tuple(SCENARIOS) if args.case == "all" else (args.case,),
                          device=args.device)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"未完成（不覆盖、不重发）：{exc}", file=sys.stderr)
        return 2
    for row in report["rows"]:
        r = row["result"]
        simulation = row["simulation"]
        print(f'{row["case"]}: {r["decision"]} / {r["reason"]} / requests={r["action_count"]} / '
              f'simulated_submissions={simulation["submission_count"]} / '
              f'completion={simulation["completion_status"]}（{COMPLETION_LABELS[simulation["completion_status"]]}）')
        if row["expectation_failures"]:
            print("  预期不符：" + ", ".join(row["expectation_failures"]))
    print(f"离线查看：{args.out / 'index.html'}")
    return 0 if report["all_expected"] else 3
