"""V3 output-path monitoring for asynchronous real servos and same-sketch rehearsal."""

import threading
import time
from dataclasses import dataclass, field, replace


def check_progress(expected, actual):
    """A live Nano can ramp between replies. Only monotone progress on its commanded axis is legal."""
    if (
        actual.mask,
        actual.cap,
        actual.speed,
        actual.armed,
        actual.goal_us,
        actual.low,
        actual.high,
        actual.ref,
    ) != (
        expected.mask,
        expected.cap,
        expected.speed,
        0,
        expected.goal_us,
        expected.low,
        expected.high,
        expected.ref,
    ):
        raise OSError("固件配置、持有轴或 GOAL 与已确认命令不一致")
    for a, b, v in zip(expected.sent_us, expected.goal_us, actual.sent_us):
        if not min(a, b) <= v <= max(a, b):
            raise OSError("实际发送脉宽偏离已确认轨迹")


def settle_after_halt(sdk, previous):
    sdk.halt()
    s = sdk.stable_status()
    check_progress(previous, replace(s, goal_us=previous.goal_us))
    if s.goal_us != s.sent_us:
        raise OSError("HALT 后仍有未完成渐变")
    return s


def issue(bench, axis, target):
    s = bench.last
    bench.guard_motion()
    bench.sdk.move(axis, target, expected=s, before_go=bench.guard_motion)
    pos, goals = list(s.sent_us), list(s.goal_us)
    pos[axis] = pos[axis] or target
    goals[axis] = target
    expected = replace(
        s, mask=s.mask | (1 << axis), sent_us=tuple(pos), goal_us=tuple(goals)
    )
    observed = bench.sdk.status()
    check_progress(expected, observed)
    bench.last = observed
    bench.ramp_deadline = (
        time.monotonic() + 2 + abs(target - pos[axis]) * 0.04 / s.speed
    )


@dataclass
class Operation:
    kind: str
    phase: str = "PLANNING"
    steps: list = field(default_factory=list)
    paths: list = field(default_factory=list)
    index: int = 0
    segment: int = 0
    jog_id: str = ""
    axis: int = 0
    delta: int = 0
    expires: float = 0.0
    chain: object = None


def start_path(bench, kind, targets):
    chain = bench.chain()
    op = Operation(kind, steps=targets, chain=chain)
    initial = bench.sdk.claim_motion(op)
    if initial != bench.last:
        bench.sdk.release_motion(op)
        raise OSError("取得控制权时固件起点改变")
    bench.operation = op
    bench.result = "PLANNING"

    def plan():
        try:
            pose = initial.sent_us
            if chain.forward(pose)["tcp_mm"][2] < chain.floor_mm:
                raise ValueError("起点低于实测工位安全平面")
            paths = []
            for target in targets:
                if bench.operation is not op:
                    return
                paths.append(chain.above_plane_path(pose, [target]))
                pose = target
            with bench.lock:
                if bench.operation is not op:
                    return
                bench._sync()
                if bench.last != initial:
                    raise OSError("规划快照与实际执行起点不一致")
                op.paths, op.phase = paths, "RUNNING"
                bench.result = "RUNNING"
        except (ValueError, TypeError) as exc:
            with bench.lock:
                if bench.operation is op:
                    bench._finish("REJECTED", str(exc))
        except Exception as exc:  # noqa: BLE001 - a failed planner must latch the current operation
            with bench.lock:
                if bench.operation is op:
                    bench._fault(exc)

    threading.Thread(target=plan, daemon=True).start()


def tick_operation(bench, now):
    op = bench.operation
    if not op:
        return
    if (
        op.chain
        and op.chain.forward(bench.last.sent_us)["tcp_mm"][2] < op.chain.floor_mm
    ):
        raise OSError("运行中模型 TCP 低于实测安全平面")
    if op.kind == "jog" and now >= op.expires:
        bench._stop(False)
        return
    if op.phase != "RUNNING" or bench.last.moving >= 0:
        return
    if op.kind == "jog":
        i = op.axis
        target = max(
            bench.last.low[i], min(bench.last.high[i], bench.last.sent_us[i] + op.delta)
        )
        if target == bench.last.sent_us[i]:
            bench._finish("WINDOW_LIMIT")
        else:
            issue(bench, i, target)
        return
    path = op.paths[op.index]
    target = path[op.segment]
    for i, (a, b) in enumerate(zip(bench.last.sent_us, target)):
        if a != b:
            issue(bench, i, b)
            return
    op.segment += 1
    if op.segment == len(path):
        op.index += 1
        op.segment = 0
        bench.progress = op.index
        if op.index == len(op.steps):
            bench._finish("OUTPUT_SETTLED")
