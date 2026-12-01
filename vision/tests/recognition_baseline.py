"""Capture repeatable recognition evidence from the development fixtures."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from vision.experiments.filters.processing import decode_photo, run
from vision.visualizer.game import Game
from vision.visualizer.pipeline import inspect


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capture():
    championship = FIXTURES / "championship-2025"
    mid = championship / "full-01h16m23s.jpg"
    review = championship / "mid-review.json"
    calibration = championship / "board-calibration.json"
    data = mid.read_bytes()
    result = {}
    for name, options in (
        ("standalone", {}), ("automatic-legacy", {"legacy_piece_colors": True}),
        ("calibrated-legacy", {"calibration": calibration, "legacy_piece_colors": True}),
    ):
        photo = inspect(data, preset="read", region="auto", review_path=review, **options)
        result[name] = {"evidence": digest(photo), "comparison": photo["review_comparison"]}
    game = Game("baseline", 4)
    national = [(FIXTURES / "us-national-champ-2026" / f"full-{stamp}.png").read_bytes()
                for stamp in ("00h30m29s", "00h48m02s", "01h21m28s", "02h06m42s")]
    result["game"] = []
    for image in national:
        game, photo, issue = game.inspect(image)
        result["game"].append({"stage": game.stage, "issue": issue, "evidence": digest(photo),
                               "robber": photo.get("board", {}).get("robber", {}).get("tile_id")})
    result["filters"] = {}
    source, reference = map(decode_photo, (national[1], national[0]))
    for method in ("none", "gaussian", "median", "bilateral"):
        _, mask, coverage, _ = run(source, reference, dict(
            view="board", mode="both", filter=method, tolerance=45, change=20, color="#c83834",
            clean=True, gaussianKernel=25, sigma=3.5, medianKernel=5))
        result["filters"][method] = [sha256(mask.tobytes()).hexdigest(), coverage]
    boxes = {"board": [10, 10, 190, 190], "tray": [200, 50, 290, 140]}
    with patch("vision.visualizer.pipeline.run_detector",
               return_value={"zones": {"board": {"detections": []}}}) as detector:
        photo = inspect(data, preset="detect", region="manual", manual_board=boxes["board"],
                        tray=boxes["tray"], weights=Path("checkpoint.pt"))
        result["detector"] = {"result": digest(photo), "zones_passed": detector.call_args.args[1]}
    with TemporaryDirectory() as temp:
        output = Path(temp) / "snapshot.json"
        for name, flags in (
            ("default", ()), ("calibrated", ("--locate-board", "--calibration", calibration,
             "--legacy-piece-colors", "--review", review)), ("invalid", ("--review", review)),
        ):
            output.unlink(missing_ok=True)
            process = subprocess.run(
                [sys.executable, str(ROOT / "snapshot.py"), "--image", str(mid),
                 "--output", str(output), *map(str, flags)], capture_output=True, text=True)
            item = {"exit": process.returncode,
                    "stdout": process.stdout.replace(str(Path(temp)), "<output>"),
                    "stderr": process.stderr.replace(str(Path(temp)), "<output>")}
            if output.exists():
                report = json.loads(output.read_text(encoding="utf-8"))
                report.pop("pipeline_version")
                report.pop("image")
                for entry in report["inputs"]:
                    entry["path"] = Path(entry["path"]).name
                item["report_sha256"] = digest(report)
                html = output.with_suffix(".html").read_text(encoding="utf-8")
                item["overlay"] = sha256(html.replace(ROOT.as_posix(), "<vision>")
                                         .replace(str(ROOT), "<vision>").encode()).hexdigest()
            result[f"snapshot-{name}"] = item
    return result


if __name__ == "__main__":
    actual = capture()
    if "--check" in sys.argv[1:]:
        expected = json.loads((FIXTURES / "recognition-baseline.json").read_text(encoding="utf-8"))
        differences = [key for key, value in expected.items() if actual.get(key) != value]
        if differences:
            sys.exit(f"Recognition baseline differs in: {', '.join(differences)}")
        print("Recognition results, masks, CLI reports, overlays and exit codes match the captured baseline.")
    else:
        print(json.dumps(actual, indent=2))
