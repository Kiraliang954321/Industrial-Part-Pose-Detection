"""On-demand, shared device telemetry from Linux procfs and thermal sysfs."""
import threading
import time
from pathlib import Path


def _cpu_times(stat):
    try:
        with stat.open(encoding="ascii") as source:
            fields = source.readline().split()
        if len(fields) < 5 or fields[0] != "cpu":
            return None
        # guest and guest_nice are already accounted for in user and nice.
        ticks = [int(v) for v in fields[1:9]]
        return sum(ticks), sum(ticks[3:5])  # idle + iowait
    except (OSError, ValueError):
        return None


def _memory_mib(meminfo):
    try:
        values = {}
        for line in meminfo.read_text(encoding="ascii").splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[0] in ("MemTotal:", "MemAvailable:") and fields[2] == "kB":
                values[fields[0]] = int(fields[1]) / 1024
        total, available = values["MemTotal:"], values["MemAvailable:"]
        if total > 0 and 0 <= available <= total:
            return round(total - available, 1), round(total, 1)
    except (OSError, ValueError, KeyError):
        pass
    return None, None


def _temperature_c(thermal_root):
    # RK3566 typically exposes soc-thermal. A GPU, battery or PMIC sensor
    # should not silently become the displayed CPU/SoC temperature.
    candidates = []
    for zone in sorted(thermal_root.glob("thermal_zone*")):
        try:
            kind = (zone / "type").read_text(encoding="ascii").strip().lower()
        except (OSError, ValueError):
            continue
        if "soc" in kind:
            candidates.append((0, zone))
        elif "cpu" in kind or kind == "x86_pkg_temp":
            candidates.append((1, zone))
    for _, zone in sorted(candidates):
        try:
            return round(int((zone / "temp").read_text(encoding="ascii")) / 1000, 1)
        except (OSError, ValueError):
            continue
    return None


class DeviceStats:
    """One sample per second across callers. Unavailable readings are None."""

    def __init__(self, proc_root="/proc", thermal_root="/sys/class/thermal", clock=time.monotonic):
        self._proc_root = Path(proc_root)
        self._thermal_root = Path(thermal_root)
        self._clock = clock
        self._lock = threading.Lock()
        self._last_sample = float("-inf")
        self._previous_cpu = None
        self._sample = {}

    def snapshot(self):
        with self._lock:
            now = self._clock()
            if now - self._last_sample >= 1.0:
                current = _cpu_times(self._proc_root / "stat")
                cpu = None
                if current is not None and self._previous_cpu is not None:
                    elapsed = current[0] - self._previous_cpu[0]
                    idle = current[1] - self._previous_cpu[1]
                    if elapsed > 0 and 0 <= idle <= elapsed:
                        cpu = round(100 * (elapsed - idle) / elapsed, 1)
                self._previous_cpu = current
                used, total = _memory_mib(self._proc_root / "meminfo")
                self._sample = {
                    "cpu_percent": cpu,
                    "memory_used_mib": used,
                    "memory_total_mib": total,
                    "temperature_c": _temperature_c(self._thermal_root),
                }
                self._last_sample = now
            return self._sample.copy()
