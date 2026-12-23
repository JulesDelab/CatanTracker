"""HTTP adapters for the local development workflows."""

import json
import re
import sqlite3
from urllib.parse import parse_qsl

from ..pipelines.runner import load_definition, require_executable, save_definition
from .dataset_routes import dataset_get, dataset_post
from .filter_routes import filter_options, filter_preview, process_filter, save_filter, upload_filter
from .studio import image_mime


REQUEST_ERRORS = (KeyError, TypeError, OSError, ValueError, RuntimeError, ImportError, sqlite3.Error)


class StudioHTTP:
    def studio_get(self, url):
        studio = self.server.studio
        path = url.path
        try:
            query = dict(parse_qsl(url.query, max_num_fields=8))
            if path == "/api/studio":
                response = studio.state(images_only=query.get("workflow") == "image")
            elif path == "/api/studio/batch":
                response = studio.batch_status()
            elif path == "/api/studio/pipelines":
                response = {"items": studio.pipelines()}
            elif path == "/api/studio/result":
                saved = studio.result(query["id"])
                response = {**saved, "availability": studio.result_status(saved["summary"], saved["request"])}
            elif path == "/api/studio/image":
                source = studio.root_for(query["id"])
                if mask := query.get("mask"):
                    if not mask.isascii() or not mask.replace("_", "").isalpha():
                        raise ValueError("Unknown mask.")
                    image = (source / f"{mask}.png").read_bytes()
                else:
                    image = studio.source(query["id"])
                return self.send_data(200, image_mime(image), image)
            elif path == "/api/studio/setup-image":
                digest = query["sha256"]
                if not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError("Unknown Board Setup image.")
                image = (studio.folder / "references" / digest).read_bytes()
                return self.send_data(200, image_mime(image), image)
            elif path == "/api/studio/video/frame":
                with studio.recording(query["recording"]) as recording:
                    frame = recording.frame(int(query["index"]))
                if query.get("format") == "info":
                    response = frame.metadata()
                else:
                    return self.send_data(200, "image/png", frame.image)
            elif path == "/api/studio/video/replay":
                response = studio.replay_status(query["recording"], query.get("after"))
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
        require_executable(pipeline)
        opts = {}
        uses_weights = pipeline["reader"] != "game.Game.inspect" or request.get("phase") not in {"setup", "start"}
        if uses_weights and "weights" in request:
            opts["weights"] = self.get_weights(request["weights"])
        elif uses_weights and (checkpoint := (pipeline.get("model_binding") or {}).get("checkpoint")):
            if not any(str(path) == checkpoint for path in self.server.weights.values()):
                raise ValueError("Launch the local server with the saved checkpoint or select Off for this run.")
        if pipeline["reader"] in {"photo.inspect", "game.Game.inspect"}:
            opts["number_templates"] = self.server.number_templates
        if pipeline["reader"] == "game.Game.inspect" and "orientation" in request:
            opts["orientation"] = int(request["orientation"])
        return opts

    def inspect_studio_image(self, studio, image, data):
        return studio.inspect_image(image, data, self.studio_frame_options(data))

    def studio_post(self, url):
        studio = self.server.studio
        path = url.path
        try:
            if path in {"/api/studio/image", "/api/filters/upload", "/api/dataset/upload"}:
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
        if path == "/api/studio/compare":
            return studio.compare(data)
        if path == "/api/studio/batch":
            if data["action"] == "reset":
                studio.reset(data["players"])
                return studio.state(images_only=True)
            if data["action"] == "accept":
                return studio.accept(data["id"])
            if data["action"] == "orient":
                saved = studio.result(data["id"])
                summary, layout = saved["summary"], saved["result"].get("hex_layout") or {}
                if (summary["phase"] != "setup" or summary["batch"] != studio.batch_id
                        or not layout.get("alternate_orientation_available")):
                    raise ValueError("Choose a current Board Setup with an alternate orientation.")
                request = {**saved["request"], "orientation": 1 - layout["orientation"]}
                return self.inspect_studio_image(studio, studio.source(data["id"]), request)
            if data["action"] == "rerun-play":
                request = {"pipeline": data["pipeline"], "phase": "gameplay"}
                if "weights" in data:
                    request["weights"] = data["weights"]
                return studio.rerun_play(request, self.studio_frame_options(request))
            if data["action"] == "replay":
                saved = studio.result(data["id"])
                if not studio.result_status(saved["summary"], saved["request"])["replayable"]:
                    raise ValueError("This historical result cannot be replayed. Choose a source and a current pipeline.")
                request = saved["request"]
                if saved["summary"]["workflow"] != "image" or request is None:
                    raise ValueError("Select an image processing attempt to replay.")
                if "pipeline" in data:
                    request = {**request, "pipeline": data["pipeline"]}
                if request["phase"] == "setup" and "players" in data:
                    request = {**request, "players": data["players"]}
                if request["phase"] == "gameplay":
                    return studio.rerun_play(request, self.studio_frame_options(request))
                return self.inspect_studio_image(studio, studio.source(data["id"]), request)
            raise ValueError("Unknown batch action.")
        if path == "/api/studio/pipeline":
            selected = data.get("weights")
            options = {} if selected is None else {"checkpoint": self.get_weights(selected)}
            return save_definition(studio.definitions_root, data["source"], data["id"],
                                   data["name"], data["options"], **options)
        if path == "/api/studio/video/open":
            return studio.open_recording(data["path"], data["offset"])
        if path == "/api/studio/video/replay":
            return studio.replay_video(data, self.studio_frame_options(data))
        if path == "/api/studio/video/stop":
            return studio.stop_replay(data["recording"])
        if path == "/api/studio/video/mark":
            return studio.mark_video(data, self.studio_frame_options(data))
        if path == "/api/studio/video/accept":
            return studio.accept_video(data)
        if path == "/api/studio/video/run":
            opts = self.studio_frame_options(data)
            return studio.inspect_video(data, opts)
        if path.startswith("/api/dataset"):
            return dataset_post(self.server, path.removeprefix("/api/dataset"), data, image=image)
        if path == "/api/filters/upload":
            return upload_filter(studio, image, data.get("name", "Uploaded photo"))
        if path == "/api/filters/process":
            return process_filter(studio, data)
        if path == "/api/filters/settings":
            return save_filter(studio, data["name"], data["settings"])
        return None
