"""Run the independent MAC-V1 MuJoCo workcell."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
