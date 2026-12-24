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
from urllib.parse import urlsplit

from ..images import MAX_BYTES
from ..paths import DATA_ROOT
from ..pipelines.runner import DEFINITIONS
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


class VisualizerServer(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    allow_reuse_port = False

    def __init__(self, port, weights, *, number_templates=None, workspace=None,
                 definitions_root=DEFINITIONS, datasets_root=None):
        self.weights = weights
        self.number_templates = number_templates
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
        self.send_json(HTTPStatus.NOT_FOUND, {"error": "Page unavailable."})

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

    def get_weights(self, weight_id):
        weights = self.server.weights.get(weight_id)
        if weight_id and (weights is None or self.server.detector_missing):
            raise ValueError("The local detector requires an available checkpoint and vision runtime.")
        return weights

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


