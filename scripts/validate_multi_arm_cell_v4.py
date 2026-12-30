"""Run paired MAC-V4 supply observation perturbations."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.v4.sensitivity import main

if __name__ == "__main__":
    main()
