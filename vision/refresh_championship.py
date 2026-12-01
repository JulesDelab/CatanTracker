"""Rebuild and validate the managed championship replay reports."""

import json
from pathlib import Path
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vision.reporting.artifacts import (
    REPORT_VERSION,
    ROOT,
    pipeline_version,
    publish_run_set,
    scratch_directory,
    write_json,
)


def replay(staging):
    fixtures = ROOT / "fixtures" / "championship-2025"
    cases = (("early", "00h50m35s", "T23"), ("mid", "01h16m23s", "T35"), ("late", "01h41m36s", "T21"),
             ("mid-reviewed", "01h16m23s", "T35"))
    names = set()
    reports = {}
    for name, stamp, robber in cases:
        output = staging / f"game-{name}.json"
        args = [sys.executable, "-B", str(ROOT / "snapshot.py"), "--image", str(fixtures / f"full-{stamp}.jpg"),
                "--locate-board", "--calibration", str(fixtures / "board-calibration.json"),
                "--legacy-piece-colors", "--output", str(output)]
        if name == "mid-reviewed":
            args.extend(["--review", str(fixtures / "mid-review.json")])
        subprocess.run(args, check=True, capture_output=True, text=True)
        document = json.loads(output.read_text(encoding="utf-8"))
        state = document["board_snapshot"]
        overlay = output.with_suffix(".html")
        if (document["pipeline_version"] != pipeline_version() or len(state["tiles"]) != 19
                or state["robber"]["tile_id"] != robber or not overlay.is_file()):
            raise ValueError(f"Championship replay failed verification for {name}")
        reports[name] = document
        names.update((output.name, overlay.name))

    actual = {(road["edge_id"], road["color"]) for road in reports["mid"]["board_snapshot"]["roads"]}
    expected = {(road["edge_id"], road["color"]) for road in reports["mid-reviewed"]["board_snapshot"]["roads"]}
    metrics = {"pipeline_version": pipeline_version(), "report_version": REPORT_VERSION,
               "inputs": reports["mid-reviewed"]["inputs"], "previous_matches": 7, "reviewed_roads": len(expected),
               "matches": len(actual & expected), "missed": sorted(expected - actual),
               "unconfirmed": sorted(actual - expected)}
    write_json(staging / "road-check.json", metrics)
    return names | {"road-check.json"}, metrics


def main():
    root = ROOT / "runs"
    if root.is_symlink() or root.resolve() != root:
        raise ValueError("The managed runs directory must be inside vision")
    root.mkdir(exist_ok=True)
    old_names = {f"{name}.{suffix}" for name in (
        "early", "mid", "late", "full-early", "full-mid", "full-late", "located-early", "located-mid", "located-late"
    ) for suffix in ("json", "html")}
    with scratch_directory(root, ".championship-") as staging:
        files, metrics = replay(staging)
        publish_run_set(staging, root / "championship-2025", root, files, old_names)
    print(f"Verified {len(files)} files. Midgame roads {metrics['matches']}/{metrics['reviewed_roads']}"
          f" with {len(metrics['unconfirmed'])} unconfirmed.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.stderr or str(exc))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"Refresh failed: {exc}")
