"""V3 factory mapping, observed travel and measured joint/gripper calibration."""

import itertools
import math
from bisect import bisect_right
from copy import deepcopy

from .motion import Model, numbers
from .sdk import HARD, integer

NAMES = ("转台", "肩关节", "肘关节", "腕俯仰", "腕滚转", "夹爪")
PINS = (5, 11, 6, 8, 12, 10)
FACTORY = ((510, 1200), *HARD[1:])
INITIAL = (
    (550, 740, 625),
    (1066, 1316, 1191),
    (858, 1108, 983),
    (1004, 1254, 1129),
    (922, 1167, 1045),
    (749, 1044, 896),
)
FACTORY_FLASH = "b29935502fa77061c98eb2b66d56fe09e303709cd521d82b33a630fd87a064f0"


def new_calibration(domain, device):
    return {
        "schema": "v3_bench_1",
        "domain": domain,
        "device": device,
        "geometry": None,
        "axes": [
            {
                "axis": i,
                "lo_us": lo,
                "hi_us": hi,
                "ref_us": ref,
                "reverse_jog": False,
                "zero_us": None,
                "zero_deg": 0,
                "points": [],
                "note": "",
            }
            for i, (lo, hi, ref) in enumerate(INITIAL)
        ],
    }


def axis_row(i, row):
    if not isinstance(row, dict) or integer(row.get("axis"), 0, 5) != i:
        raise ValueError("标定轴编号不匹配")
    a, b = HARD[i]
    lo = integer(row.get("lo_us"), a, b - 1)
    hi = integer(row.get("hi_us"), lo + 1, b)
    ref = integer(row.get("ref_us"), lo, hi)
    rev = row.get("reverse_jog", False)
    if type(rev) is not bool:
        raise ValueError("点动方向无效")
    points = row.get("points", [])
    if not isinstance(points, list) or len(points) > 64:
        raise ValueError("每轴最多 64 组人工测量")
    pairs = []
    for pair in points:
        p, v = numbers(pair, 2)
        integer(p, a, b)
        if not (-720 <= v <= 720 if i < 5 else 0 <= v <= 1000):
            raise ValueError("人工测量值超出单位范围")
        pairs.append([p, v])
    pairs.sort()
    if len({p for p, v in pairs}) != len(pairs):
        raise ValueError("测量脉宽重复")
    diffs = [q[1] - p[1] for p, q in itertools.pairwise(pairs)]
    if diffs and not (all(d > 0 for d in diffs) or all(d < 0 for d in diffs)):
        raise ValueError("脉宽与角度/开度测点必须严格单调")
    zero = row.get("zero_us")
    if zero is not None:
        integer(zero, a, b)
    (zero_deg,) = numbers([row.get("zero_deg", 0)], 1)
    if (
        abs(zero_deg) > 360
        or not isinstance(row.get("note", ""), str)
        or len(row.get("note", "")) > 500
    ):
        raise ValueError("零位角度或观察备注无效")
    return {
        "axis": i,
        "lo_us": lo,
        "hi_us": hi,
        "ref_us": ref,
        "reverse_jog": rev,
        "zero_us": zero,
        "zero_deg": zero_deg,
        "points": pairs,
        "note": row.get("note", ""),
    }


def geometry(value):
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or value.get("chain") != "yaw-pitch-pitch-pitch-roll"
        or value.get("confirmed") is not True
    ):
        raise ValueError("请核对真实轴系、尺寸和安全平面")
    h, floor = numbers([value.get("base_height_mm"), value.get("floor_mm")], 2)
    links = numbers(value.get("links_mm"), 3)
    if (
        not 0 < h <= 1500
        or not -1500 <= floor <= 1500
        or not all(0 < x <= 1500 for x in links)
    ):
        raise ValueError("基座、三段长度或安全平面的单位应为 mm")
    return {
        "chain": value["chain"],
        "base_height_mm": h,
        "links_mm": list(links),
        "floor_mm": floor,
        "confirmed": True,
    }


def import_draft(source, domain, device):
    data = new_calibration(domain, device)
    if not isinstance(source, dict):
        raise TypeError("标定文件需为 JSON 对象")
    if source.get("factory_flash_sha256") == FACTORY_FLASH:
        rows = source.get("rows")
        if not isinstance(rows, list) or len(rows) != 6:
            raise ValueError("需要六轴原厂记录")
        for i, r in enumerate(rows):
            if not isinstance(r, dict):
                raise TypeError("原厂行需要 JSON 对象")
            if (
                r.get("pin"),
                r.get("map_min_us"),
                r.get("map_max_us"),
                r.get("home_command_us"),
            ) != (PINS[i], *FACTORY[i], INITIAL[i][2]):
                raise ValueError("原厂数据与当前 V3 固件映射不符")
            data["axes"][i].update(lo_us=HARD[i][0], hi_us=HARD[i][1])
    elif source.get("schema") == "arm_control_v3":
        if source.get("mode") != ("hardware" if domain == "HARDWARE" else "simulation"):
            raise ValueError("拒绝跨域 PowerShell 标定")
        profiles = source.get("profiles", [])
        if not isinstance(profiles, list) or len(profiles) > 6:
            raise ValueError("旧控制台 profiles 无效")
        seen = set()
        for r in profiles:
            if not isinstance(r, dict):
                raise TypeError("旧控制台轴记录需要 JSON 对象")
            i = integer(r.get("axis"), 0, 5)
            if i in seen or r.get("source") != "operator_confirmed":
                raise ValueError("旧控制台轴重复或缺少来源")
            data["axes"][i] = axis_row(i, r)
            seen.add(i)
    else:
        if (source.get("schema"), source.get("domain"), source.get("device")) != (
            "v3_bench_1",
            domain,
            device,
        ):
            raise ValueError("标定版本、设备或实体/模拟域不匹配")
        rows = source.get("axes")
        if not isinstance(rows, list) or len(rows) != 6:
            raise ValueError("需要六行标定数据")
        data["axes"] = [axis_row(i, r) for i, r in enumerate(rows)]
        data["geometry"] = geometry(source.get("geometry"))
    return data


def interpolate(points, x):
    if len(points) < 2 or not points[0][0] <= x <= points[-1][0]:
        raise ValueError("人工测量未覆盖当前值")
    j = min(len(points) - 1, max(1, bisect_right([p[0] for p in points], x)))
    (x0, y0), (x1, y1) = points[j - 1 : j + 1]
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def estimate(row, p):
    value = interpolate(row["points"], p)
    if row["axis"] == 5:
        return value
    if row["zero_us"] is None:
        raise ValueError("缺少机械零位")
    return value - interpolate(row["points"], row["zero_us"]) + row["zero_deg"]


class CalibratedChain(Model):
    """Uses shared kinematics exclusively with measured calibration and explicit geometry."""

    def __init__(self, data):
        self.rows = deepcopy(data["axes"])
        g = data["geometry"]
        if g is None:
            raise ValueError("缺少已确认的轴系、连杆、TCP 长度和高度下限")
        self.height, self.links, self.floor = (
            g["base_height_mm"],
            g["links_mm"],
            g["floor_mm"],
        )
        self.low, self.high, self.ref = [
            tuple(r[k] for r in self.rows) for k in ("lo_us", "hi_us", "ref_us")
        ]
        for r in self.rows:
            estimate(r, r["lo_us"])
            estimate(r, r["hi_us"])

    @property
    def floor_mm(self):
        return self.floor

    def angles_for(self, p):
        return [estimate(r, v) for r, v in zip(self.rows[:5], p)]

    def pulses_for(self, angles):
        pulses = []
        for r, angle in zip(self.rows, angles):
            pts = sorted((estimate(r, p), p) for p, _ in r["points"])
            pulses.append(round(interpolate(pts, angle)))
        return pulses

    def forward(self, targets):
        row = super().forward(targets)
        row["opening_mm"] = estimate(self.rows[5], targets[5])
        return row

    def matches_ik(self, target, xyz, pitch_deg, roll_deg):
        fk = self.forward(target)
        return (
            math.dist(fk["tcp_mm"], xyz) <= 2
            and abs(fk["pitch_deg"] - pitch_deg) <= 1
            and abs(fk["roll_deg"] - roll_deg) <= 1
        )
