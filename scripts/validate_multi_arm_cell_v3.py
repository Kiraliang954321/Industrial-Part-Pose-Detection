"""Freeze, execute and audit the MAC-V3 development suite."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.v3.suite import main

if __name__ == "__main__":
    raise SystemExit(main())
