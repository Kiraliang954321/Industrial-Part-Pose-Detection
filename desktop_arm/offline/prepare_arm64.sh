#!/bin/sh
# Run locally on the board after transfer. No SSH, system service, sudo, or device probing.
set -eu
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
[ "$(uname -m)" = aarch64 ] || { echo "ARM64 Linux required" >&2; exit 2; }
: "${WHEELHOUSE:?Set WHEELHOUSE to the offline CPython/ARM64 wheel directory}"
cd "$repo"
command -v g++ >/dev/null || { echo "Install a local C++17 compiler first" >&2; exit 2; }
python3 -m venv runs/arm-station/arm64-venv
py=runs/arm-station/arm64-venv/bin/python
"$py" -m pip install --no-index --find-links "$WHEELHOUSE" -r desktop_arm/offline/requirements-arm64.txt
export PYTHONPATH="$repo/src"
"$py" desktop_arm/offline/check_env.py --portable
"$py" -m yolo_conveyor.arm_station.web --data runs/arm-station/arm64-console --default-model bearing_gallery_onnx
