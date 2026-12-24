"""Serve the vision inspector on localhost."""

import argparse
import errno
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
import socket
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from ..board.pieces.palette import PLAYER_COUNTS
from ..images import MAX_BYTES
from ..paths import DATA_ROOT
from ..pipelines.game import Game
from ..pipelines.runner import DEFINITIONS, run_frame
from ..reporting.http import preview_result
from .routes import StudioHTTP
from .studio import Studio


WEB_ROOT = Path(__file__).with_name("web")
PAGES = {"/": "images", "/image": "images", "/video": "video", "/algorithms": "pipelines", "/dataset": "datasets"}
FILES = {route: (WEB_ROOT / page / "index.html", "text/html; charset=utf-8") for route, page in PAGES.items()}
FILES["/styles.css"] = (WEB_ROOT / "shared" / "styles.css", "text/css; charset=utf-8")
for folder, modules in {
    "shared": ("app", "canvas", "client", "viewer"),
    "pipelines": ("compare", "filters", "trace"),
    "datasets": ("dataset", "grid", "picker"),
}.items():
    for name in modules:
        FILES[f"/{name}.js"] = (WEB_ROOT / folder / f"{name}.js", "text/javascript; charset=utf-8")


def local_files(paths, suffix):
    unique = dict.fromkeys(path.resolve(strict=True) for path in paths)
    for path in unique:
        if not path.is_file() or path.suffix.lower() != suffix:
            raise ValueError(f"Expected a local {suffix} file: {path}")
    return {str(index): path for index, path in enumerate(unique)}


def bounds(value):
    try:
        coordinates = [int(part) for part in value.replace(",", " ").split()]
    except ValueError as exc:
        raise ValueError("Enter crop coordinates as four pixel integers.") from exc
    if len(coordinates) != 4:
        raise ValueError("Enter four coordinates in left, top, right, bottom order.")
    return coordinates


class VisualizerServer(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    allow_reuse_port = False

    def __init__(self, port, weights, *, number_templates=None, workspace=None,
                 definitions_root=DEFINITIONS, datasets_root=None):
        self.weights = weights
        self.number_templates = number_templates
        self.game = None
        self.open_datasets = {}
        self.datasets_root = Path(datasets_root or DATA_ROOT / "datasets").resolve()
        if workspace is None:
            self.studio = Studio(DATA_ROOT / "runs" / "visualizer", definitions_root,
                                 filter_inputs=DATA_ROOT / "images" / "filter-inputs",
                                 filter_settings=DATA_ROOT / "settings" / "filters",
                                 scratch=DATA_ROOT / "tmp")
        else:
            self.studio = Studio(workspace, definitions_root)
        self.detector_missing = [name for name in ("ultralytics", "torch", "cv2", "numpy") if find_spec(name) is None]
        self.running = Lock()
        self.filter_work = Lock()
        super().__init__(("127.0.0.1", port), VisualizerHandler)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Windows SO_REUSEADDR can let two inspectors listen on the same port.
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def server_close(self):
        super().server_close()
        self.studio.clear_images()

    def options(self):
        return {
            "weights": [{"id": key, "name": path.name, "path": str(path)} for key, path in self.weights.items()],
            "detector_missing": self.detector_missing,
            "max_bytes": MAX_BYTES,
        }


class VisualizerHandler(StudioHTTP, BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(30)
        super().setup()

    def log_message(self, *_):
        pass

    def send_data(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' blob: data:; object-src 'none'; "
                         "base-uri 'none'; frame-ancestors 'none'")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            # The browser may close the tab or cancel an upload mid-response.
            self.close_connection = True

    def send_json(self, status, payload):
        self.send_data(status, "application/json; charset=utf-8", json.dumps(payload, allow_nan=False).encode())

    def local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and origin in {None, f"http://{host}"}

    def do_GET(self):
        if not self.local_request():
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "Open the visualizer on localhost."})
            return
        url = urlsplit(self.path)
        if url.path.startswith(("/api/studio", "/api/dataset", "/api/filters")):
            return self.studio_get(url)
        if url.path == "/api/options":
            self.send_json(HTTPStatus.OK, self.server.options())
        elif url.path == "/api/game":
            game = self.server.game
            self.send_json(HTTPStatus.OK, {"game": game.status() if game is not None else None})
        elif url.path == "/api/game/reference":
            game = self.server.game
            if game is None or game.reference is None or url.query != f"game={game.id}":
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "This setup photo is unavailable."})
                return
            image = game.reference.image
            mime = "image/png" if image.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
            self.send_data(HTTPStatus.OK, mime, image)
        elif url.path in FILES:
            source, mime = FILES[url.path]
            self.send_data(HTTPStatus.OK, mime, source.read_bytes())
        else:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Page unavailable."})

    def do_POST(self):
        if not self.local_request():
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "Open the visualizer on localhost."})
            return
        url = urlsplit(self.path)
        if url.path.startswith(("/api/studio", "/api/dataset", "/api/filters")):
            return self.studio_post(url)
        if url.path not in {"/api/run", "/api/game", "/api/game/frame"}:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Page unavailable."})
            return
        try:
            image = None if url.path == "/api/game" else self.read_upload()
        except ConnectionError:
            return
        except TimeoutError:
            self.send_json(HTTPStatus.REQUEST_TIMEOUT, {"error": "The image upload timed out. Try uploading again."})
            return
        except ValueError as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if not self.server.running.acquire(blocking=False):
            self.send_json(HTTPStatus.CONFLICT, {"error": "An inspection is already running. Try again shortly."})
            return
        try:
            query = parse_qs(url.query, max_num_fields=8)
            if url.path == "/api/run":
                status, payload = HTTPStatus.OK, self.run_pipeline(image, query)
            else:
                status, payload = self.run_game(image, query)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            status, payload = HTTPStatus.BAD_REQUEST, {"error": str(exc)}
        finally:
            self.server.running.release()
        self.send_json(status, payload)

    def run_game(self, image, query):
        game = self.server.game
        current_id = game.id if game is not None else ""
        if image is None and query.get("previous", [""])[0] == current_id:
            players = query.get("players", [""])[0]
            if players not in {str(count) for count in PLAYER_COUNTS}:
                raise ValueError("Choose three or four players.")
            self.server.game = Game(uuid4().hex, int(players))
            return HTTPStatus.CREATED, {"game": self.server.game.status()}
        if (image is not None and game is not None and query.get("game", [""])[0] == current_id
                and query.get("stage", [""])[0] == game.stage):
            weights = self.get_weights(query.get("weights", [""])[0]) if game.stage == "gameplay" else None
            run = run_frame("photo-game@2", image, context=game,
                            options=dict(weights=weights, number_templates=self.server.number_templates,
                                         players=game.players))
            next_game, result, issue = run.context, preview_result(run), run.issue
            self.server.game = next_game
            return HTTPStatus.OK, {"game": next_game.status(), "result": result, "issue": issue}
        return HTTPStatus.CONFLICT, {"game": game.status() if game is not None else None,
                                     "error": "The game changed. Use the current stage to upload a photo."}

    def read_upload(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= MAX_BYTES:
            raise ValueError("Choose an image no larger than 20 MiB.")
        # Read valid-size bodies before rejecting pipeline options or a busy run.
        # Closing a socket with unread upload data can reset the browser's request.
        image = self.rfile.read(length)
        if len(image) != length:
            raise ValueError("The image upload was incomplete.")
        if self.headers.get_content_type() != "application/octet-stream":
            raise ValueError("Send a PNG or JPEG image.")
        return image

    def get_weights(self, weight_id, required=False):
        weights = self.server.weights.get(weight_id)
        if (required or weight_id) and (weights is None or self.server.detector_missing):
            raise ValueError("The local detector requires an available checkpoint and vision runtime.")
        return weights

    def run_pipeline(self, image, query):
        def option(name, default=""):
            return query.get(name, [default])[0]

        preset = option("preset", "read")
        region = option("region", "auto")
        if preset not in {"find", "layout", "read", "detect"} or region not in {"auto", "full", "manual"}:
            raise ValueError("Select a supported preset and board region.")
        weights = self.get_weights(option("weights"), required=preset == "detect")
        manual_board = bounds(option("board")) if region == "manual" else None
        tray_input = option("tray", "auto" if preset == "find" and region == "auto" else "skip")
        tray = bounds(tray_input) if tray_input not in {"auto", "full", "skip", ""} else None
        run = run_frame("standalone-photo@2", image, options=dict(
            preset=preset, region=region, manual_board=manual_board, tray=tray, find_tray=tray_input == "auto",
            full_tray=tray_input == "full", weights=weights, number_templates=self.server.number_templates))
        return preview_result(run)


def main(default_port=8765, initial_path=""):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--workspace", type=Path, help="Directory for development results and filter settings")
    parser.add_argument("--definitions", type=Path, default=DEFINITIONS, help="Directory containing versioned pipelines")
    parser.add_argument("--weights", type=Path, action="append", default=[],
                        help="Add a trusted local Catan-trained .pt checkpoint. Repeat as needed.")
    parser.add_argument("--number-templates", type=Path, help="Read printed numbers using a local token template file.")
    args = parser.parse_args()
    try:
        weights = local_files([*sorted((DATA_ROOT / "models").glob("*/weights/*.pt")), *args.weights], ".pt")
        number_templates = args.number_templates.resolve(strict=True) if args.number_templates else None
        with VisualizerServer(args.port, weights, number_templates=number_templates,
                              workspace=args.workspace, definitions_root=args.definitions) as server:
            print(f"Catan Vision is running at http://127.0.0.1:{server.server_port}{initial_path}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in {10013, 10048}:
            parser.exit(1, f"Could not listen on port {args.port}. Stop any inspector using it or choose --port. ({exc})\n")
        parser.exit(1, f"Error: {exc}\n")
    except (KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


