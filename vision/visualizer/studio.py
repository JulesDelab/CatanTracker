"""Development runs for the local image and recording workflows."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from shutil import copytree
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..frame.images import image_size
from ..frame.video import Recording, TIME_BASIS, VIDEO_SUFFIXES
from ..pipelines.game import STILL_TIME, Game, SetupReference, observe_board
from ..pipelines.runner import definitions, is_executable, load_definition, require_executable, run_frame
from ..pipelines.photo import board_map_geometry
from ..reporting.artifacts import atomic_write, write_json
from .replay import VideoReplay


VISION = Path(__file__).resolve().parents[1]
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


@dataclass
class VideoGame:
    setup: int
    setup_result: str
    reference: Game
    opening: int | None = None
    start_result: str | None = None
    start: Game | None = None
    observations: dict = field(default_factory=dict)

    def context_before(self, index):
        board = self.start.last_board
        for observed in sorted(key for key in self.observations if key < index):
            frame, observation = self.observations[observed]
            board, _ = observe_board(board, frame, observation)
        return replace(self.start, last_board=board)

    def record(self, index, result):
        board = result["board"]
        if board["status"] == "reference_snapshot":
            self.observations[index] = board, result["observation"]


class Studio:
    def __init__(self, folder, definitions_root):
        self.folder = Path(folder)
        self.definitions_root = definitions_root
        self.recordings = {}
        self.video_games = {}
        self.video_replays = {}
        self.image_workspace = None
        self.reset(4)

    def clear_images(self):
        if self.image_workspace is not None:
            self.image_workspace.cleanup()
            self.image_workspace = None

    def reset(self, players):
        if type(players) is not int or players not in (3, 4):
            raise ValueError("Choose three or four players.")
        self.clear_images()
        self.players = players
        self.batch_id = uuid4().hex
        self.setup = self.opening = None
        self.image_game = None
        self.image_sequence = 0
        self.play_ids = []
        self.setup_generation = self.opening_generation = 0

    def root_for(self, run_id):
        valid_id(run_id)
        workspace = self.image_workspace
        folders = [self.folder / "results", self.folder / "dataset-references"]
        if workspace:
            folders.insert(0, Path(workspace.name))
        for folder in folders:
            root = folder / run_id
            if (root / "result.json").is_file():
                return root
        raise ValueError("This result is unavailable.")

    def keep_image_references(self, setup, opening):
        """Retain only the markers explicitly adopted by a catalog, with stable evidence URLs."""
        for marker in (setup, opening):
            if marker:
                target = self.folder / "dataset-references" / valid_id(marker)
                if not (target / "result.json").is_file():
                    copytree(self.root_for(marker), target, dirs_exist_ok=True)

    def result(self, run_id):
        return json.loads((self.root_for(run_id) / "result.json").read_text(encoding="utf-8"))

    def source(self, run_id):
        return (self.root_for(run_id) / "input").read_bytes()

    def saved_game(self, setup_id, start_id=None):
        setup = self.result(setup_id)
        if (setup["summary"]["phase"] != "setup" or setup["issue"]
                or self.result_status(setup["summary"], setup["request"])["historical"]):
            raise ValueError("Choose a successful Board Setup result.")
        result = setup["result"]
        game = Game(setup_id, setup["provenance"]["options"]["players"],
                    reference=SetupReference(self.source(setup_id), result["size"], result["hex_layout"],
                                             result["reference_revision"]))
        if start_id is None:
            return game
        start = self.result(start_id)
        if (start["summary"]["phase"] != "start" or start["issue"]
                or start["provenance"].get("reference_revision") != game.reference.digest
                or self.result_status(start["summary"], start["request"])["historical"]):
            raise ValueError("Choose a successful Opening Complete result from this Board Setup.")
        board = start["result"]["board"]
        return replace(game, palette=board["player_palette"], settlement_sizes=board["settlement_sizes"],
                       opening_digest=start["provenance"]["image_sha256"],
                       last_board=start["result"]["last_accepted_board"])

    def compare(self, data):
        from .comparison import piece_comparison, reviewed_pieces

        game = self.saved_game(data["setup"], data["start"])
        target = self.result(data["frame"])
        if (target["summary"]["phase"] != "gameplay"
                or target["provenance"].get("reference_revision") != game.reference.digest
                or target["provenance"].get("opening_sha256") != game.opening_digest):
            raise ValueError("Choose an In Play result recorded with these Board Setup and Opening Complete markers.")
        expected = reviewed_pieces(data.get("reviewed", ""), game.reference.layout)
        pipeline = load_definition(data["pipeline"], self.definitions_root)
        if pipeline["reader"] != "game.Game.inspect":
            raise ValueError("Choose a photo game pipeline.")
        thresholds = (data["baseline"], data["candidate"])
        if any(type(value) is not int or not 1 <= value <= 255 for value in thresholds):
            raise ValueError("Choose foreground thresholds from 1 to 255.")
        if thresholds[0] == thresholds[1]:
            raise ValueError("Choose two different foreground thresholds.")
        image = self.source(data["frame"])
        results = []
        comparison_id = uuid4().hex
        for threshold in thresholds:
            run = run_frame(pipeline, image, context=game,
                            options={"foreground_threshold": threshold, "weights": None},
                            observation=target["result"].get("observation"))
            metrics = piece_comparison(run.result["board"], expected)
            item = self.save_run(run, image, f"Foreground {threshold} · {target['summary']['name']}",
                                 "comparison", "gameplay", frame=target["summary"]["frame"],
                                 request={**data, "comparison": comparison_id, "threshold": threshold,
                                          "review_comparison": metrics})
            results.append({"item": item, "metrics": metrics})
        return {"results": results}

    def pipelines(self):
        return [definition for definition in definitions(self.definitions_root) if is_executable(definition)]

    def result_status(self, summary, request=None, available=None):
        pipeline = summary["pipeline"]
        key = f"{pipeline['id']}@{pipeline['version']}"
        if available is None:
            available = {f"{item['id']}@{item['version']}" for item in self.pipelines()}
        historical = key not in available
        historical = historical or bool(request and {"calibration", "review", "player_colors"} & request.keys())
        return {"historical": historical,
                "replayable": not historical and summary["workflow"] == "image"
                and (summary["phase"] == "standalone" or summary["batch"] == self.batch_id)}

    def batch_status(self):
        return {"batch": self.batch_id, "players": self.players, "setup": self.setup, "opening": self.opening}

    def stale_image(self, item):
        # Reaccepting an older marker also starts a new sequence of dependent observations.
        if item["phase"] == "start":
            return item["setup"] != self.setup or item["generation"] != self.setup_generation
        if item["phase"] == "gameplay":
            return item["opening"] != self.opening or item["generation"] != self.opening_generation
        return False

    def state(self, *, images_only=False):
        workspace = self.image_workspace
        folders = [Path(workspace.name)] if workspace else []
        if not images_only:
            folders.append(self.folder / "results")
        attempts = [json.loads(path.read_text(encoding="utf-8"))
                    for folder in folders for path in folder.glob("*/summary.json")
                    if (path.parent / "result.json").is_file()]
        current_play = set(self.play_ids)
        attempts = [item for item in attempts if item.get("batch") != self.batch_id
                    or item["phase"] != "gameplay" or item["id"] in current_play]
        available = {f"{item['id']}@{item['version']}" for item in self.pipelines()}
        for item in attempts:
            item.update(self.result_status(item, available=available))
            if item.get("batch") == self.batch_id:
                item["stale"] = self.stale_image(item)
        return {**self.batch_status(), "attempts": sorted(attempts, key=lambda item: item["created_ns"])}

    def game_context(self, phase):
        if phase == "setup":
            return Game(self.batch_id, self.players, revision_nonce=uuid4().hex)
        if self.image_game is None:
            raise ValueError("Accept a Board Setup attempt first.")
        if phase == "start":
            return Game(self.batch_id, self.players, reference=self.image_game.reference)
        if self.opening is None:
            raise ValueError("Accept an Opening Complete attempt first.")
        return self.image_game

    def accept(self, run_id):
        item = self.result(run_id)
        summary, result = item["summary"], item["result"]
        if (summary["batch"] != self.batch_id or item["issue"] or summary["phase"] not in {"setup", "start"}
                or self.result_status(summary, item["request"])["historical"]):
            raise ValueError("Choose a successful Board Setup or Opening Complete attempt from the current batch.")
        if summary["phase"] == "setup":
            if self.setup != run_id:
                reference = SetupReference(self.source(run_id), result["size"], result["hex_layout"],
                                           result["reference_revision"])
                self.players = item["provenance"]["options"]["players"]
                self.image_game = Game(self.batch_id, self.players, reference=reference)
                self.setup, self.opening = run_id, None
                self.setup_generation += 1
        else:
            if self.stale_image(summary):
                raise ValueError("Replay this Opening Complete attempt against the accepted Board Setup first.")
            if self.opening != run_id:
                board = result["board"]
                self.image_game = replace(self.image_game, palette=board["player_palette"],
                                          settlement_sizes=board["settlement_sizes"],
                                          opening_digest=item["provenance"]["image_sha256"],
                                          last_board=result["last_accepted_board"])
                self.opening = run_id
                self.opening_generation += 1
        return self.state(images_only=True)

    def save_run(self, run, image, name, workflow, phase, *, frame=None, issue=None, request=None):
        from time import time_ns

        run_id = uuid4().hex
        issue = issue or run.issue
        batch = self.batch_id if workflow == "image" and phase != "standalone" else None
        if batch:
            if self.image_workspace is None:
                self.image_workspace = TemporaryDirectory(prefix="catan-images-")
            root = Path(self.image_workspace.name) / run_id
        else:
            root = self.folder / "results" / run_id
        summary = dict(id=run_id, name=name, workflow=workflow, phase=phase, issue=issue,
                       batch=batch, setup=self.setup if batch and phase != "setup" else None,
                       opening=self.opening if batch and phase == "gameplay" else None,
                       pipeline=run.provenance["pipeline"], created_ns=time_ns(), frame=frame,
                       processing_ms=run.processing_ms)
        if batch and phase in {"start", "gameplay"}:
            summary["generation"] = self.setup_generation if phase == "start" else self.opening_generation
        atomic_write(root / "input", image)
        result = run.result
        board = result.get("board") or {}
        if board.get("status") in {"alignment_unavailable", "reference_snapshot"}:
            visibility = board.get("visibility", {})
            summary["registration"] = {
                "status": "aligned" if visibility else "unavailable",
                "visible_locations": sum(value == "visible" for value in visibility.values()),
                "total_locations": len(visibility) if visibility else None,
            }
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
            elif key == "registration_trace":
                display[key] = value
            elif key == "registration_setup" and batch:
                display[key] = f"/api/studio/image?id={self.setup}"
            elif key == "registration_setup":
                image_hash = sha256(value).hexdigest()
                reference = self.folder / "references" / image_hash
                if not reference.is_file():
                    atomic_write(reference, value)
                display[key] = f"/api/studio/setup-image?sha256={image_hash}"
            elif key != "alignment":
                display[key] = save_mask(value, key)
        payload = {"summary": summary, "result": result, "display": display, "provenance": run.provenance,
                   "issue": issue, "request": request, "image_url": f"/api/studio/image?id={run_id}"}
        write_json(root / "summary.json", summary)
        write_json(root / "result.json", payload)
        return payload

    def inspect_image(self, image, request, options):
        context = None
        phase = request["phase"]
        if phase not in PHASES:
            raise ValueError("Choose a supported image phase.")
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        is_game = pipeline["reader"] == "game.Game.inspect"
        if is_game != (phase != "standalone"):
            raise ValueError("Choose a photo game pipeline for Board Setup, Opening Complete, or In Play.")
        if is_game:
            context = self.game_context(phase)
            if phase == "setup":
                players = int(request.get("players", self.players))
                context = replace(context, players=players)
            options = {**options, "players": context.players}
        run = run_frame(pipeline, image, context=context, options=options,
                        observation={**STILL_TIME, "sequence": self.image_sequence} if is_game else None)
        if is_game:
            self.image_sequence += 1
        item = self.save_run(run, image, request["name"], "image", phase,
                             request={**request, "pipeline": f"{pipeline['id']}@{pipeline['version']}"})
        if phase == "gameplay":
            self.image_game = run.context
            self.play_ids.append(item["summary"]["id"])
        return item

    def rerun_play(self, request, options):
        """Rebuild in selection order, never carrying later pieces into an earlier frame."""
        if not self.opening or not self.play_ids:
            raise ValueError("Accept Opening Complete and choose play photos first.")
        original = self.play_ids, self.image_game, self.image_sequence
        baseline = self.result(self.opening)["result"]["last_accepted_board"]
        self.image_game = replace(self.image_game, last_board=baseline)
        self.play_ids = []
        try:
            for run_id in original[0]:
                name = self.result(run_id)["summary"]["name"]
                last = self.inspect_image(self.source(run_id), {**request, "name": name}, options)
        except Exception:
            self.play_ids, self.image_game, self.image_sequence = original
            raise
        return last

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

    def replay_video(self, request, options):
        recording_id = request["recording"]
        self.require_replay_idle(recording_id)
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        require_executable(pipeline)
        if pipeline["reader"] != "game.Game.inspect":
            raise ValueError("Choose a photo game pipeline for automatic replay.")
        replay = VideoReplay(self, request, pipeline, options)
        self.video_games.pop(recording_id, None)
        self.video_replays[recording_id] = replay
        replay.thread.start()
        return replay.status()

    def replay_status(self, recording_id, after=None):
        replay = self.video_replays.get(recording_id)
        return replay.status(after) if replay else {"status": "idle"}

    def stop_replay(self, recording_id):
        if replay := self.video_replays.get(recording_id):
            replay.stop.set()
        return self.replay_status(recording_id)

    def require_replay_idle(self, recording_id):
        replay = self.video_replays.get(recording_id)
        if replay and replay.active:
            raise ValueError("Stop automatic replay before manually inspecting this recording.")

    def adopt_video_marker(self, recording_id, index, run_id, phase, context):
        if phase == "setup":
            self.video_games[recording_id] = VideoGame(index, run_id, replace(context, opening_seen=None))
        else:
            game = self.video_games[recording_id]
            game.start = context
            game.opening, game.start_result = index, run_id
            game.observations.clear()

    def mark_video(self, request, options):
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        require_executable(pipeline)
        if pipeline["reader"] != "game.Game.inspect":
            raise ValueError("Choose a photo game pipeline to mark a game frame.")
        recording_id, index, phase = (request[key] for key in ("recording", "index", "phase"))
        self.require_replay_idle(recording_id)
        if type(index) is not int or index < 0 or phase not in {"setup", "start"}:
            raise ValueError("Choose a Board Setup or Opening Complete frame by its frame index.")
        game = self.video_games.get(recording_id)
        if phase == "setup":
            context = Game(recording_id, request.get("players", 4), revision_nonce=uuid4().hex)
            options = {**options, "players": context.players}
        elif phase == "start" and game is not None and index > game.setup:
            context = game.reference
        else:
            raise ValueError("Accept Board Setup, then mark Opening Complete on a later frame.")
        with self.recording(recording_id) as recording:
            frame = recording.frame(index)
            run = run_frame(pipeline, frame.image, context=context, options=options, observation=frame.metadata())
            return self.save_run(run, frame.image, f"{recording.path.name} · frame {index}", "video", phase,
                                 frame=frame.metadata(), request={**request, "reference": context.reference.digest
                                                                 if context.reference is not None else None})

    def accept_video(self, request):
        recording_id, run_id = request["recording"], request["id"]
        self.require_replay_idle(recording_id)
        recording = self.recording(recording_id)
        item = self.result(run_id)
        summary, result, original = item["summary"], item["result"], item["request"]
        if (summary["workflow"] != "video" or item["issue"] or not original
                or original.get("recording") != recording_id or summary["frame"]["recording_sha256"] != recording.digest
                or "index" not in original or self.result_status(summary, original)["historical"]):
            raise ValueError("Choose a successful marker attempt for this recording.")
        index = summary["frame"]["index"]
        game = self.video_games.get(recording_id)
        if summary["phase"] == "setup":
            if game is None or game.setup_result != run_id:
                reference = SetupReference(self.source(run_id), result["size"], result["hex_layout"],
                                           result["reference_revision"])
                context = Game(recording_id, original.get("players", 4), reference=reference)
                game = self.video_games[recording_id] = VideoGame(index, run_id, context)
        elif (summary["phase"] == "start" and game is not None and index > game.setup
              and original["reference"] == game.reference.reference.digest):
            if game.start_result != run_id:
                board = result["board"]
                game.start = replace(game.reference, palette=board["player_palette"],
                                     settlement_sizes=board["settlement_sizes"],
                                     opening_digest=item["provenance"]["image_sha256"],
                                     last_board=result["last_accepted_board"])
                game.opening, game.start_result = index, run_id
                game.observations.clear()
        else:
            raise ValueError("Choose a Board Setup or Opening Complete marker for the current reference.")
        return {"setup": game.setup, "opening": game.opening}

    def inspect_video(self, request, options):
        pipeline = load_definition(request["pipeline"], self.definitions_root)
        require_executable(pipeline)
        start, end, step = (request[key] for key in ("start", "end", "step"))
        if any(type(value) is not int for value in (start, end, step)) or not (0 <= start <= end and step > 0):
            raise ValueError("Choose a valid frame range and positive step.")
        recording_id = request["recording"]
        self.require_replay_idle(recording_id)
        game = self.video_games.get(recording_id)
        is_game = pipeline["reader"] == "game.Game.inspect"
        if is_game and game is None:
            raise ValueError("Mark and accept a Board Setup frame first.")

        with self.recording(recording_id) as recording:
            if end >= recording.count:
                raise ValueError("The range extends past the recording.")
            context = game.context_before(start) if is_game and game.start else None
            last_processed = start - 1
            results = []
            for index in range(start, end + 1, step):
                if is_game and index in (game.setup, game.opening):
                    marker_id = game.setup_result if index == game.setup else game.start_result
                    results.append(self.result(marker_id)["summary"])
                    continue
                frame = recording.frame(index)
                phase, issue = "standalone", None
                if not is_game:
                    run = run_frame(pipeline, frame.image, options=options, observation=frame.metadata())
                elif game.opening is not None and index > game.opening:
                    if any(last_processed < observed < index for observed in game.observations):
                        context = game.context_before(index)
                    phase = "gameplay"
                    run = run_frame(pipeline, frame.image, context=context, options=options,
                                    observation=frame.metadata())
                    context = run.context
                elif index > game.setup:
                    phase = "before-start"
                    run = run_frame(pipeline, frame.image, context=game.reference, options=options,
                                    observation=frame.metadata())
                else:
                    phase = "pre-setup"
                    issue = "Previewed with the standalone reader before the Board Setup frame."
                    run = run_frame("standalone-photo@2", frame.image, observation=frame.metadata())
                item = self.save_run(run, frame.image, f"{recording.path.name} · frame {index}",
                                     "video", phase, frame=frame.metadata(), issue=issue,
                                     request={**request, "path": str(recording.path), "offset": recording.offset,
                                              "pipeline": f"{pipeline['id']}@{pipeline['version']}"})
                if phase == "gameplay":
                    game.record(index, run.result)
                    last_processed = index
                results.append(item["summary"])
        return {"results": results}
