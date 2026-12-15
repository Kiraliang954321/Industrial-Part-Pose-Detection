"""Freeze, run or score the MAC-V2 development validation cases."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.v2.suite import main

if __name__ == "__main__":
    main()
