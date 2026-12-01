"""Run existing local-only detector code in a separate process."""

import contextlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from ..frame.zones import detect


def main():
    job = json.loads(sys.argv[1])
    zones = job["zones"]
    args = SimpleNamespace(weights=Path(job["weights"]), device="cpu", size=640, confidence=0.25)
    report = {"zones": {name: {"frame_xyxy": bounds} for name, bounds in zones.items()}}
    try:
        with contextlib.redirect_stdout(sys.stderr):
            detect(args, sys.stdin.buffer.read(), zones, report)
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
