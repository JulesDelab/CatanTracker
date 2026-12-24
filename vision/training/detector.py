"""Run existing local-only detector code in a separate process."""

import contextlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from ..pipelines.zones import detect


def run_worker(image, zones, weights, *, device="cpu", size=640, confidence=0.25):
    job = json.dumps(dict(zones=zones, weights=str(weights), device=device, size=size, confidence=confidence))
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-m", "vision.training.detector", job],
            cwd=Path(__file__).resolve().parents[2], input=image, capture_output=True, timeout=120,
        )
        result = json.loads(process.stdout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("The detector exceeded two minutes on this frame.") from exc
    except ValueError as exc:
        raise RuntimeError("The detector process did not return a result. Check the local runtime and checkpoint.") from exc
    if process.returncode:
        raise RuntimeError(result.get("error", "The local detector failed."))
    return result


def detect_in_worker(args, image, zones, report):
    report.update(run_worker(image, zones, args.weights, device=args.device,
                             size=args.size, confidence=args.confidence))


def main():
    job = json.loads(sys.argv[1])
    zones = job["zones"]
    args = SimpleNamespace(weights=Path(job["weights"]), device=job.get("device", "cpu"),
                           size=job.get("size", 640), confidence=job.get("confidence", .25))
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
