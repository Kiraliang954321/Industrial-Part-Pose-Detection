"""Persist operator drafts separately from the calibration actually applied this connection."""

import hashlib
import json
from copy import deepcopy

from .calibration import (
    HARD,
    CalibratedChain,
    axis_row,
    estimate,
    geometry,
    import_draft,
    new_calibration,
)
from .motion import save_json
from .sdk import integer, pulse_window


def debug_windows(rows):
    if not isinstance(rows, list) or len(rows) != len(HARD):
        raise ValueError("调试行程需要全部六轴的下限、上限和参考脉宽")
    windows = []
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError(f"轴 {i + 1} 需要三个整数脉宽")
        try:
            windows.append(list(pulse_window(i, *row)))
        except ValueError as exc:
            raise ValueError(f"轴 {i + 1} 行程无效 · {exc}") from exc
    return windows


class Settings:
    def __init__(self, root, domain, device):
        self.domain, self.device = domain, device
        self.path = (
            root / domain.lower() / hashlib.sha256(device.encode()).hexdigest()[:24]
        )
        self.path.mkdir(parents=True, exist_ok=True)
        self.cal = new_calibration(domain, device)
        if (self.path / "calibration.json").exists():
            self.cal = import_draft(
                json.loads((self.path / "calibration.json").read_text("utf-8")),
                domain,
                device,
            )
        self.library = {"poses": {}, "sequences": {}}
        if (self.path / "library.json").exists():
            self.library = json.loads((self.path / "library.json").read_text("utf-8"))
        self.applied = set()
        path = self.path / "verified-windows.json"
        self.verified = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.records_path = self.path / "records.jsonl"
        self.debug_file = self.path / "debug-ranges.json"
        self.debug = {"draft": None, "confirmed": None}
        if self.debug_file.exists():
            data = json.loads(self.debug_file.read_text("utf-8"))
            self.debug = {
                key: debug_windows(data[key]) if data[key] is not None else None
                for key in self.debug
            }

    def save_debug(self, rows, *, confirmed=False):
        profile = {**self.debug, "draft": rows}
        if confirmed:
            profile["confirmed"] = rows
        save_json(self.debug_file, profile)
        self.debug = profile

    def record(self, entry):
        with self.records_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")

    def save(self, cal):
        save_json(self.path / "calibration.json", cal)
        self.cal = cal

    def remember_window(self, i=None):
        windows = (
            {}
            if i is None
            else {
                **self.verified,
                str(i): [self.cal["axes"][i][k] for k in ("lo_us", "hi_us", "ref_us")],
            }
        )
        save_json(self.path / "verified-windows.json", windows)
        self.verified = windows

    def gates(self, s):
        issues = []
        for i, r in enumerate(self.cal["axes"]):
            bounds = (r["lo_us"], r["hi_us"], r["ref_us"])
            if (
                i not in self.applied
                or s is None
                or bounds != (s.low[i], s.high[i], s.ref[i])
            ):
                issues.append(f"轴 {i + 1} 待逐轴确认并应用窗口")
            try:
                estimate(r, r["lo_us"])
                estimate(r, r["hi_us"])
            except ValueError:
                issues.append(
                    f"轴 {i + 1} 待补齐覆盖窗口的测点"
                    + ("及机械零位" if i < 5 else "（mm）")
                )
        if self.cal["geometry"] is None:
            issues.append("待录入实测轴系、连杆、TCP 与安全平面")
        return issues

    def current(self, s):
        values = []
        for i, r in enumerate(self.cal["axes"]):
            try:
                value = (
                    estimate(r, s.sent_us[i])
                    if s and s.mask & (1 << i) and i in self.applied
                    else None
                )
            except ValueError:
                value = None
            values.append(value)
        preview = None
        if s and s.mask == 63 and not self.gates(s):
            preview = CalibratedChain(self.cal).forward(s.sent_us)
        return values, preview

    def edit(self, b):
        cal = deepcopy(self.cal)
        i = integer(b.get("axis"), 0, 5)
        cal["axes"][i] = axis_row(i, b["row"])
        self.save(cal)
        self.applied.discard(i)

    def set_geometry(self, value):
        self.save({**self.cal, "geometry": geometry(value)})

    def import_file(self, obj):
        if not isinstance(obj, dict):
            raise TypeError("需要标定 JSON 对象")
        if obj.get("schema") == "v3_bench_export_1":
            obj = obj["calibration"]
        self.save(import_draft(obj, self.domain, self.device))
        self.applied.clear()

    def pose(self, values):
        if not isinstance(values, (list, tuple)) or len(values) != 6:
            raise ValueError("整臂姿态需要六个整数脉宽")
        return [integer(v, *HARD[i]) for i, v in enumerate(values)]

    def store_pose_or_sequence(self, name, poses, sequence):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise ValueError("名称长度应为 1–40")
        if not isinstance(poses, list) or not 1 <= len(poses) <= 64:
            raise ValueError("动作序列需要 1–64 个姿态")
        key = "sequences" if sequence else "poses"
        values = [self.pose(p) for p in poses]
        library = {
            **self.library,
            key: {**self.library[key], name: values if sequence else values[0]},
        }
        save_json(self.path / "library.json", library)
        self.library = library

    def export(self, include_records=True):
        records = []
        if include_records and self.records_path.exists():
            with self.records_path.open(encoding="utf-8") as f:
                records = [json.loads(line) for line in f if line.strip()]
        return {
            "schema": "v3_bench_export_1",
            "calibration": self.cal,
            "verified_windows": self.verified,
            "library": self.library,
            "records": records,
        }
