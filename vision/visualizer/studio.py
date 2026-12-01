"""Development runs for the local image and recording workflows."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from uuid import uuid4

from ..frame.images import image_size
from ..frame.video import Recording, TIME_BASIS, VIDEO_SUFFIXES
from ..pipelines.game import Game, SetupReference
from ..pipelines.runner import definitions, load_definition, run_frame
from ..pipelines.photo import board_map_geometry
from ..reporting.artifacts import atomic_write, write_json


VISION = Path(__file__).resolve().parents[1]
NATIONAL = VISION / "fixtures" / "us-national-champ-2026"
CHAMPIONSHIP = VISION / "fixtures" / "championship-2025"
FIXTURES = {
    "00h30m29s": (NATIONAL / "full-00h30m29s.png", "2026 national · Setup"),
    "00h48m02s": (NATIONAL / "full-00h48m02s.png", "2026 national · Start"),
    "01h21m28s": (NATIONAL / "full-01h21m28s.png", "2026 national · Gameplay 1"),
    "02h06m42s": (NATIONAL / "full-02h06m42s.png", "2026 national · Gameplay 2"),
    "championship-midgame": (CHAMPIONSHIP / "full-01h16m23s.jpg", "2025 championship · Midgame"),
}
PHASES = {"setup", "start", "gameplay", "standalone"}


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Unknown run, image or recording.")
    return value


def image_mime(data):
    return "image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"


def snapshot_display(result, size, alignment):
    board = result.get("board_snapshot")
    layout = result.get("board_layout")
    if layout is None and alignment and board and board.get("tiles"):
        layout = {"status": "aligned", "source": "file_calibration", "tiles": board["tiles"],
                  "edges": alignment["edges"], "intersections": alignment["vertices"]}
    return {"preset": "read", "size": result["frame_size"] or size, "region": "auto",
            "zones": {key: value["frame_xyxy"] for key, value in result["zones"].items()},
            "hex_layout": layout, "board": board, "map": board_map_geometry(),
            "alignment": alignment, "detector": result if "weights" in result else None,
            "tray_region": result.get("tray_location_status", "skip")}


class Studio:
    def __init__(self, folder, definitions_root):
        self.folder = Path(folder)
        self.definitions_root = definitions_root
        self.recordings = {}
        self.reset(4)

    def reset(self, players):
        if type(players) is not int or players not in (3, 4):
            raise ValueError("Choose three or four players.")
        self.players = players
        self.batch_id = uuid4().hex
        self.setup = self.opening = None

    def root_for(self, run_id):
        root = self.folder / "results" / valid_id(run_id)
        if not (root / "result.json").is_file():
            raise ValueError("This result is unavailable.")
        return root

    def result(self, run_id):
        return json.loads((self.root_for(run_id) / "result.json").read_text(encoding="utf-8"))

    def source(self, run_id):
        return (self.root_for(run_id) / "input").read_bytes()

    def state(self):
        attempts = [json.loads(path.read_text(encoding="utf-8"))
                    for path in (self.folder / "results").glob("*/summary.json")
                    if (path.parent / "result.json").is_file()]
        for item in attempts:
            if item.get("batch") == self.batch_id:
                item["stale"] = ((item["phase"] in {"start", "gameplay"} and item["setup"] != self.setup)
                                 or (item["phase"] == "gameplay" and item["opening"] != self.opening))
        return {"batch": self.batch_id, "players": self.players, "setup": self.setup, "opening": self.opening,
                "attempts": sorted(attempts, key=lambda item: item["created_ns"]),
                "pipelines": definitions(self.definitions_root),
                "fixtures": [{"id": key, "name": title} for key, (path, title) in FIXTURES.items() if path.is_file()]}

    def game_context(self, phase):
        game = Game(self.batch_id, self.players)
        if phase == "setup":
            return game
        if self.setup is None:
            raise ValueError("Accept a Setup attempt first.")
        setup_photo = self.source(self.setup)
        setup_result = self.result(self.setup)["result"]
        game = replace(game, reference=SetupReference(
            setup_photo, setup_result["size"], setup_result["hex_layout"],
            sha256(game.id.encode() + setup_photo).hexdigest()))
        if phase == "start":
            return game
        if self.opening is None:
            raise ValueError("Accept a Start attempt first.")
        opening = self.result(self.opening)
        board = opening["result"]["board"]
        return replace(game, palette=board["player_palette"], settlement_sizes=board["settlement_sizes"],
                       opening_digest=opening["provenance"]["image_sha256"])

    def accept(self, run_id):
        item = self.result(run_id)
        summary = item["summary"]
        if summary["batch"] != self.batch_id or item["issue"] or summary["phase"] not in {"setup", "start"}:
            raise ValueError("Choose a successful Setup or Start attempt from the current batch.")
        if summary["phase"] == "setup":
            if self.setup != run_id:
                self.setup = run_id
                self.opening = None
        else:
            if self.setup != summary["setup"]:
                raise ValueError("Replay this Start attempt against the accepted Setup reference first.")
            self.opening = run_id
        return self.state()

    def save_run(self, run, image, name, workflow, phase, *, frame=None, issue=None, request=None):
        from time import time_ns

        run_id = uuid4().hex
        root = self.folder / "results" / run_id
        issue = issue or run.issue
        batch = self.batch_id if workflow == "image" and phase != "standalone" else None
        summary = dict(id=run_id, name=name, workflow=workflow, phase=phase, issue=issue,
                       batch=batch, setup=self.setup if batch and phase != "setup" else None,
                       opening=self.opening if batch and phase == "gameplay" else None,
                       pipeline=run.provenance["pipeline"], created_ns=time_ns(), frame=frame)
        atomic_write(root / "input", image)
        result = run.result
        display = (snapshot_display(result, image_size(image), run.evidence.get("alignment"))
                   if "frame_size" in result else dict(result))

        def save_mask(mask, key):
            if not re.fullmatch(r"[a-z_]+", key):
                raise ValueError("Invalid mask identity.")
            buffer = BytesIO()
            mask.save(buffer, format="PNG")
            atomic_write(root / f"{key}.png", buffer.getvalue())
            return f"/api/studio/image?id={run_id}&mask={key}"

        for key, value in run.evidence.items():
            if key == "masks":
                display[key] = {color: save_mask(mask, f"mask_{color}") for color, mask in value.items()}
            elif key != "alignment":
                display[key] = save_mask(value, key)
        payload = {"summary": summary, "result": result, "display": display, "provenance": run.provenance,
                   "issue": issue, "request": request, "image_url": f"/api/studio/image?id={run_id}"}
        write_json(root / "summary.json", summary)
        write_json(root / "result.json", payload)
        return payload

    def inspect_image(self, image, request, options, context=None):
        phase = request["phase"]
        if phase not in PHASES:
            raise ValueError("Choose a supported image phase.")
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        is_game = pipeline["reader"] == "game.Game.inspect"
        if is_game != (phase != "standalone"):
            raise ValueError("Choose a photo game pipeline for Setup, Start or Gameplay.")
        if is_game:
            context = self.game_context(phase)
            options["players"] = self.players
        run = run_frame(pipeline, image, context=context, options=options)
        issue = None
        if phase == "start" and self.opening and sha256(image).hexdigest() == self.result(self.opening)["provenance"]["image_sha256"]:
            issue = "This is the same photo as the accepted Start. The current opening remains active."
        return self.save_run(run, image, request["name"], "image", phase, issue=issue,
                             request={**request, "pipeline": f"{pipeline['id']}@{pipeline['version']}"})

    def open_recording(self, path, offset):
        path = Path(path).expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in VIDEO_SUFFIXES:
            raise ValueError("Choose the local path to a supported recording.")
        recording = Recording(path, offset)
        run_id = uuid4().hex
        with recording:
            fingerprint = path.stat()
            self.recordings[run_id] = (recording, fingerprint.st_size, fingerprint.st_mtime_ns)
            return {"id": run_id, "name": path.name, "count": recording.count, "fps": recording.fps,
                    "offset": recording.offset, "sha256": recording.digest, "time_basis": TIME_BASIS}

    def recording(self, recording_id):
        if recording_id not in self.recordings:
            raise ValueError("Open the recording again.")
        recording, size, timestamp = self.recordings[recording_id]
        current = recording.path.stat()
        if (current.st_size, current.st_mtime_ns) != (size, timestamp):
            raise ValueError("Recording changed. Open it again to verify the new file.")
        # Each request gets its own decoder, including preview requests during a range read.
        return Recording(recording.path, recording.offset, recording.digest)

    def inspect_video(self, request, options, context=None):
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        start, end, step = (request[key] for key in ("start", "end", "step"))
        if any(type(value) is not int for value in (start, end, step)) or not (0 <= start <= end and step > 0):
            raise ValueError("Choose a valid frame range and positive step.")
        indices = range(start, end + 1, step)
        with self.recording(request["recording"]) as recording:
            if end >= recording.count:
                raise ValueError("The range extends past the recording.")
            setup, opening = request.get("setup"), request.get("opening")
            is_game = pipeline["reader"] == "game.Game.inspect"
            if is_game:
                if type(setup) is not int or type(opening) is not int or not 0 <= setup < opening < recording.count:
                    raise ValueError("Mark Setup and Start in order for a photo game pipeline.")
                reference = run_frame(pipeline, recording.frame(setup).image, options=options)
                if reference.issue:
                    raise ValueError(f"Setup frame {setup}. {reference.issue}")
                start_run = run_frame(pipeline, recording.frame(opening).image, context=reference.context, options=options)
                if start_run.issue:
                    raise ValueError(f"Start frame {opening}. {start_run.issue}")
            results = []
            for index in indices:
                frame = recording.frame(index)
                phase, issue = "standalone", None
                if not is_game:
                    run = run_frame(pipeline, frame.image, options=options, context=context)
                    context = run.context
                elif index == setup or index == opening:
                    phase, run = ("setup", reference) if index == setup else ("start", start_run)
                elif index > opening:
                    phase = "gameplay"
                    run = run_frame(pipeline, frame.image, context=start_run.context, options=options)
                else:
                    phase = "pre-setup" if index < setup else "before-start"
                    issue = "Previewed with the standalone reader outside the marked photo-game frames."
                    run = run_frame("standalone-photo@1", frame.image)
                item = self.save_run(run, frame.image, f"{recording.path.name} · frame {index}",
                                     "video", phase, frame=frame.metadata(), issue=issue,
                                     request={**request, "path": str(recording.path), "offset": recording.offset,
                                              "pipeline": f"{pipeline['id']}@{pipeline['version']}"})
                results.append(item["summary"])
        return {"results": results}
