"""Sample a recording in capture order using the same game reader as a live frame source."""

import logging
import math
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from ..board.layout.tokens import DEFAULT_REPLAY_TEMPLATES
from ..pipelines.game import Game
from ..pipelines.runner import run_frame


log = logging.getLogger(__name__)


class VideoReplay:
    def __init__(self, studio, request, pipeline, options):
        self.studio = studio
        self.request = request
        self.recording_id = request["recording"]
        self.recording = studio.recording(self.recording_id)
        self.pipeline = pipeline
        self.options = {**options, "number_templates": options.get("number_templates") or DEFAULT_REPLAY_TEMPLATES}
        self.start = request["start"]
        self.interval = request["interval"]
        self.paced = request.get("paced", True)
        players = request["players"]
        confirmation = request.get("confirmation_frames", 2)
        if type(players) is not int or players not in (3, 4):
            raise ValueError("Choose three or four players.")
        if type(self.start) is not int or not 0 <= self.start < studio.recordings[self.recording_id][0].count:
            raise ValueError("Choose a start frame inside the recording.")
        if type(self.interval) not in (int, float) or not 0.1 <= self.interval <= 60:
            raise ValueError("Choose a sampling interval from 0.1 to 60 seconds.")
        if type(confirmation) is not int or not 1 <= confirmation <= 10:
            raise ValueError("Choose one to ten observations to confirm a color.")
        if type(self.paced) is not bool:
            raise ValueError("Choose real-time or accelerated replay.")
        self.context = Game(self.recording_id, players, revision_nonce=uuid4().hex, opening_seen={},
                            confirmation_frames=confirmation)
        self.stop = Event()
        self.state = {"status": "running", "phase": "setup", "frame": None, "display": None,
                      "processed": 0, "players": players, "colors": [], "issue": None, "markers": {}}
        self.thread = Thread(target=self.run, name="vision-video-replay", daemon=True)

    @property
    def active(self):
        return self.state["status"] == "running"

    def status(self, after=None):
        state = self.state
        return {key: value for key, value in state.items()
                if key != "display" or (state["frame"] is not None and str(state["frame"]["index"]) != after)}

    def run(self):
        try:
            with self.recording as recording:
                step = math.ceil(self.interval * recording.fps)
                started = monotonic()
                for index in range(self.start, recording.count, step):
                    at = (index - self.start) / recording.fps
                    if self.stop.wait(max(0, started + at - monotonic()) if self.paced else 0):
                        break
                    self.process(recording.frame(index), recording.path.name)
                    if self.paced:
                        self.state = {**self.state, "lag_seconds": round(max(0, monotonic() - started - at), 3)}
        except Exception as exc:
            log.exception("Video replay failed")
            self.state = {**self.state, "status": "failed", "issue": str(exc)}
        else:
            self.state = {**self.state, "status": "stopped" if self.stop.is_set() else "complete"}

    def process(self, frame, name):
        before = self.context
        observation = frame.metadata()
        run = run_frame(self.pipeline, frame.image, context=before, options=self.options,
                        observation=observation, diagnostics=False)
        context = run.context
        markers = self.state["markers"]
        if before.stage != context.stage:
            phase = "setup" if before.stage == "setup" else "start"
            item = self.studio.save_run(run, frame.image, f"{name} · frame {frame.index}", "video", phase,
                                        frame=observation, request=self.request)
            self.studio.adopt_video_marker(self.recording_id, frame.index, item["summary"]["id"], phase, context)
            markers = {**markers, "setup" if phase == "setup" else "opening": frame.index}
        self.context = context
        colors = set(context.palette["colors"]) if context.palette else set(self.state["colors"])
        board = run.result.get("board", {})
        if context.palette is None:
            colors = set(board.get("opening_evidence", {}).get("confirmed_colors", colors))
        tiles = context.reference.layout["tiles"] if context.reference else ()
        self.state = {**self.state, "phase": context.stage, "frame": observation, "display": run.result,
                      "processed": self.state["processed"] + 1, "processing_ms": run.processing_ms,
                      "issue": run.issue, "colors": sorted(colors), "markers": markers,
                      "tile_numbers": {"recognized": sum(tile.get("number") is not None for tile in tiles),
                                       "needed": sum(tile["terrain"] != "desert" for tile in tiles)}}
