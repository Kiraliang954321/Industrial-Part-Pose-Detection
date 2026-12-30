"""Run the MAC-V4 paired single-part study."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.v4.study import main

if __name__ == "__main__":
    main()
