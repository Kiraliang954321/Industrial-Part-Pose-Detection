"""Bounded LF request/response channels; discard a channel after loss of framing."""

from __future__ import annotations

import hashlib
import math
import os
import platform
import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Protocol

ROOT = Path(__file__).resolve().parents[3]
SKETCH = ROOT / "desktop_arm/firmware/nano_arm_control_v3"
READY = b"READY NANO_ARM_CONTROL V3 IDLE"


def deadline(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0 < value <= 60
    ):
        raise ValueError("timeout must be in (0, 60] seconds")
    return float(value)


def simulator_binary():
    files = [
        SKETCH / "nano_arm_control_v3.ino",
        *(
            SKETCH / "tests" / name
            for name in ("sim_controller.cpp", "Arduino.h", "Servo.h")
        ),
    ]
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()[:16]
    folder = (
        ROOT
        / "runs/arm-station/build"
        / f"{platform.system()}-{platform.machine()}-{digest}"
    )
    folder.mkdir(parents=True, exist_ok=True)
    binary = folder / ("v3.exe" if os.name == "nt" else "v3")
    if not binary.is_file():
        compiler = shutil.which("g++") or shutil.which("clang++")
        if not compiler:
            raise RuntimeError("Install g++ or clang++ to build the V3 host simulator")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            target = Path(tmp) / binary.name
            subprocess.run(
                [
                    compiler,
                    "-std=c++17",
                    "-O2",
                    "-I",
                    str(SKETCH / "tests"),
                    str(files[1]),
                    "-o",
                    str(target),
                ],
                check=True,
                timeout=60,
            )
            os.replace(target, binary)
    return binary


class Transport(Protocol):
    def exchange(self, command: str, timeout: float) -> str: ...
    def close(self) -> None: ...


def decode(line: bytes):
    if len(line) > 512 or not line.endswith(b"\n"):
        raise OSError("missing or incomplete V3 reply")
    return line.rstrip(b"\r\n").decode("ascii", errors="strict")


class Simulator:
    """One outstanding request. Worker bounds the entire pipe write/flush/read."""

    def __init__(self, executable=None, timeout=2.0):
        deadline(timeout)
        self.process = subprocess.Popen(
            [str(executable or simulator_binary())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        self.requests = queue.Queue()
        self.responses = queue.Queue()
        self.worker = threading.Thread(target=self._io, daemon=True)
        self.worker.start()
        try:
            if self._read(timeout) != READY.decode():
                raise OSError("invalid simulator greeting")
        except BaseException:
            self.close()
            raise

    def _io(self):
        try:
            self.responses.put(decode(self.process.stdout.readline(513)))
            while (command := self.requests.get()) is not None:
                self.process.stdin.write((command + "\n").encode("ascii"))
                self.responses.put(decode(self.process.stdout.readline(513)))
        except (OSError, ValueError) as exc:
            self.responses.put(exc)

    def _read(self, timeout):
        try:
            result = self.responses.get(timeout=deadline(timeout))
        except queue.Empty as exc:
            raise TimeoutError("simulator I/O deadline") from exc
        if isinstance(result, Exception):
            raise result
        return result

    def exchange(self, command, timeout):
        self.requests.put(command)
        return self._read(timeout)

    def close(self):
        self.requests.put(None)
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=2)
        self.worker.join(timeout=1)
        self.process.stdin.close()
        self.process.stdout.close()


class SerialTransport:
    """Explicit supervised connection. Opening a Nano can reset it."""

    def __init__(self, port, *, supported_and_unpowered=False, timeout=3):
        if supported_and_unpowered is not True or not port:
            raise ValueError(
                "explicit port and supported, unpowered bench confirmation required"
            )
        import serial

        timeout = deadline(timeout)
        self.port = serial.Serial(
            port=port,
            baudrate=115200,
            timeout=timeout,
            write_timeout=timeout,
            exclusive=True,
        )
        try:
            line = self.port.read_until(b"\n", 513)
            if not line:
                raise TimeoutError("等待 Nano V3 READY 超时；检查端口、复位和固件版本")
            if decode(line) != READY.decode():
                raise OSError("V3 reset greeting required")
        except BaseException:
            self.close()
            raise

    def exchange(self, command, timeout):
        import time

        end = time.monotonic() + deadline(timeout)
        self.port.write_timeout = timeout
        data = (command + "\n").encode("ascii")
        if self.port.write(data) != len(data):
            raise OSError("partial serial write")
        self.port.timeout = max(0, end - time.monotonic())
        reply = self.port.read_until(b"\n", 513)
        if not reply:
            raise TimeoutError(f"{command.split()[0]} 回执超时；结果未知")
        return decode(reply)

    def close(self):
        self.port.close()
