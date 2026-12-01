"""HTTP adapters for the local development workflows."""

import json
import sqlite3
from urllib.parse import parse_qsl

from ..board.pieces.palette import save_palette
from ..frame.images import MAX_BYTES
from ..pipelines.runner import load_definition, save_definition
from .dataset_routes import dataset_get, dataset_post
from .filter_routes import filter_options, filter_preview, process_filter, save_filter, upload_filter
from .studio import CHAMPIONSHIP, FIXTURES, image_mime


REQUEST_ERRORS = (KeyError, TypeError, OSError, ValueError, RuntimeError, ImportError, sqlite3.Error)


class StudioHTTP:
    def studio_get(self, url):
        studio = self.server.studio
        path = url.path
        try:
            query = dict(parse_qsl(url.query, max_num_fields=8))
            if path == "/api/studio":
                response = studio.state()
            elif path == "/api/studio/result":
                response = studio.result(query["id"])
            elif path == "/api/studio/image":
                source = studio.root_for(query["id"])
                if mask := query.get("mask"):
                    if not mask.isascii() or not mask.replace("_", "").isalpha():
                        raise ValueError("Unknown mask.")
                    image = (source / f"{mask}.png").read_bytes()
                else:
                    image = studio.source(query["id"])
                return self.send_data(200, image_mime(image), image)
            elif path == "/api/studio/fixture":
                image = FIXTURES[query["id"]][0].read_bytes()
                return self.send_data(200, image_mime(image), image)
            elif path == "/api/studio/video/frame":
                with studio.recording(query["recording"]) as recording:
                    frame = recording.frame(int(query["index"]))
                if query.get("format") == "info":
                    response = frame.metadata()
                else:
                    return self.send_data(200, "image/png", frame.image)
            elif path.startswith("/api/dataset"):
                response = dataset_get(self.server, path.removeprefix("/api/dataset"), query)
                if isinstance(response, bytes):
                    return self.send_data(200, image_mime(response), response)
            elif path == "/api/filters/options":
                response = filter_options(studio)
            elif path == "/api/filters/photo":
                return self.send_data(200, "image/png", filter_preview(studio, query))
            else:
                response = None
            self.send_json(200 if response is not None else 404, response or {"error": "Page unavailable."})
        except REQUEST_ERRORS as exc:
            self.send_json(400, {"error": str(exc)})

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get_content_type() != "application/json" or not 0 < length <= 256 * 1024:
            self.close_connection = True
            raise ValueError("Send a JSON object up to 256 KiB.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("The request body was incomplete.")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        return data

    def studio_frame_options(self, request):
        pipeline = load_definition(request["pipeline"], self.server.studio.definitions_root)
        opts = {}
        if "weights" in request:
            opts["weights"] = self.get_weights(request["weights"])
        elif checkpoint := (pipeline.get("model_binding") or {}).get("checkpoint"):
            if not any(str(path) == checkpoint for path in self.server.weights.values()):
                raise ValueError("Launch the local server with the saved checkpoint or select Off for this run.")
        calibration_id = request.get("calibration")
        if calibration_id:
            calibration = self.server.calibrations.get(calibration_id)
            if calibration is None:
                raise ValueError("The selected calibration is unavailable.")
            opts["calibration"] = calibration
        if pipeline["reader"] == "photo.inspect":
            opts.update(review_path=CHAMPIONSHIP / "mid-review.json",
                        number_templates=self.server.number_templates)
        elif pipeline["reader"] == "game.Game.inspect":
            opts["number_templates"] = self.server.number_templates
        elif "calibration" in pipeline["required_inputs"] and calibration_id is None:
            raise ValueError("Choose the locked calibration to use.")
        if opts.get("calibration") is not None and opts["calibration"] == self.server.opening_calibration:
            if pipeline["reader"] == "photo.inspect" and pipeline["options"].get("region") != "full":
                opts.update(region="manual", manual_board=self.server.opening_bounds)
            if self.server.player_palette is None and self.server.players is not None:
                key = "opening_players" if pipeline["reader"] == "photo.inspect" else "learn_player_colors"
                opts[key] = self.server.players
        return opts

    def studio_context(self, opts):
        if opts.get("calibration") is not None and opts["calibration"] == self.server.opening_calibration:
            return self.server.player_palette
        return None

    def inspect_studio_image(self, studio, image, data):
        opts = self.studio_frame_options(data)
        payload = studio.inspect_image(image, data, opts, self.studio_context(opts))
        if opts.get("opening_players") or opts.get("learn_player_colors"):
            result = payload["result"]
            board = result.get("board") or result.get("board_snapshot") or {}
            if learned := board.get("player_palette"):
                if self.server.palette_path is not None:
                    save_palette(self.server.palette_path, learned)
                self.server.player_palette = learned
        return payload

    def studio_post(self, url):
        studio = self.server.studio
        path = url.path
        try:
            if path in {"/api/studio/image", "/api/filters/upload"}:
                image = self.read_upload()
                data = dict(parse_qsl(url.query, max_num_fields=8))
            else:
                image = None
                data = self.read_json()
            lock = self.server.filter_work if path.startswith("/api/filters/") else self.server.running
            if not lock.acquire(blocking=False):
                return self.send_json(409, {"error": "An operation is already running. Try again shortly."})
            try:
                response = self.studio_action(studio, path, image, data)
            finally:
                lock.release()
        except ConnectionError:
            return
        except TimeoutError:
            self.send_json(408, {"error": "The request timed out."})
        except REQUEST_ERRORS as exc:
            self.send_json(400, {"error": str(exc)})
        else:
            self.send_json(200 if response is not None else 404, response or {"error": "Page unavailable."})

    def studio_action(self, studio, path, image, data):
        if path == "/api/studio/image":
            return self.inspect_studio_image(studio, image, data)
        if path == "/api/studio/batch":
            if data["action"] == "reset":
                studio.reset(data["players"])
                return studio.state()
            if data["action"] == "accept":
                return studio.accept(data["id"])
            if data["action"] == "replay":
                saved = studio.result(data["id"])
                request = saved["request"]
                if saved["summary"]["workflow"] != "image" or request is None:
                    raise ValueError("Select an image processing attempt to replay.")
                return self.inspect_studio_image(studio, studio.source(data["id"]), request)
            raise ValueError("Unknown batch action.")
        if path == "/api/studio/pipeline":
            selected = data.get("weights")
            options = {} if selected is None else {"checkpoint": self.get_weights(selected)}
            return save_definition(studio.definitions_root, data["source"], data["id"],
                                   data["name"], data["options"], **options)
        if path == "/api/studio/video/open":
            return studio.open_recording(data["path"], data["offset"])
        if path == "/api/studio/video/run":
            opts = self.studio_frame_options(data)
            return studio.inspect_video(data, opts, self.studio_context(opts))
        if path.startswith("/api/dataset"):
            return dataset_post(self.server, path.removeprefix("/api/dataset"), data)
        if path == "/api/filters/upload":
            return upload_filter(studio, image, data.get("name", "Uploaded photo"))
        if path == "/api/filters/process":
            return process_filter(studio, data)
        if path == "/api/filters/settings":
            return save_filter(studio, data["name"], data["settings"])
        return None
