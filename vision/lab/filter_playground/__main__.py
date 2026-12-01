"""Run the filter playground on localhost."""

import argparse
from base64 import b64encode
from collections import OrderedDict
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
from threading import Lock, Semaphore
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

try:
    import cv2
except ImportError as exc:
    raise SystemExit("Start the playground with the lab Python that has OpenCV installed.") from exc

from ...visualizer.pipeline import MAX_BYTES
from .processing import crop, decode_photo, encode_png, run


STATIC = Path(__file__).with_name("static")
NATIONAL_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "us-national-champ-2026"
SAMPLE_NAMES = {
    "00h30m29s": "30:29 · Empty board",
    "00h48m02s": "48:02 · Opening",
    "01h21m28s": "1:21:28 · Gameplay",
    "02h06m42s": "2:06:42 · Late gameplay",
}
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


@lru_cache(maxsize=len(SAMPLE_NAMES))
def read_sample(photo_id):
    return decode_photo((NATIONAL_FIXTURES / f"full-{photo_id}.png").read_bytes())


class PlaygroundServer(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    daemon_threads = True

    def __init__(self, port):
        self.uploads = OrderedDict()
        self.upload_lock = Lock()
        self.processing = Semaphore(2)
        super().__init__(("127.0.0.1", port), Handler)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def add_upload(self, photo):
        with self.upload_lock:
            photo_id = uuid4().hex
            self.uploads[photo_id] = photo
            if len(self.uploads) > 6:
                self.uploads.popitem(last=False)
            return photo_id

    def photo(self, photo_id):
        if not isinstance(photo_id, str):
            raise ValueError("Choose a source image.")
        if photo_id in SAMPLE_NAMES:
            return read_sample(photo_id)
        with self.upload_lock:
            if photo_id in self.uploads:
                self.uploads.move_to_end(photo_id)
                return self.uploads[photo_id]
        raise ValueError("This image is unavailable. Upload it again or choose a sample.")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(30)
        super().setup()

    def log_message(self, *_):
        pass

    def send_data(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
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
            self.close_connection = True

    def json(self, status, data):
        self.send_data(status, "application/json; charset=utf-8", json.dumps(data).encode("utf-8"))

    def local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if host in (f"127.0.0.1:{port}", f"localhost:{port}") and origin in (None, f"http://{host}"):
            return True
        self.json(403, {"error": "Open the playground on localhost."})
        return False

    def do_GET(self):
        if not self.local_request():
            return
        url = urlsplit(self.path)
        try:
            if url.path in STATIC_FILES:
                path, kind = STATIC_FILES[url.path]
                self.send_data(200, kind, (STATIC / path).read_bytes())
            elif url.path == "/api/options":
                available = [{"id": key, "name": name} for key, name in SAMPLE_NAMES.items()
                             if (NATIONAL_FIXTURES / f"full-{key}.png").is_file()]
                self.json(200, {"samples": available, "maxBytes": MAX_BYTES, "opencv": cv2.__version__})
            elif url.path == "/api/photo":
                query = parse_qs(url.query, max_num_fields=2)
                view = query.get("view", [""])[0]
                if view not in ("board", "full"):
                    raise ValueError("Choose a supported view.")
                photo = self.server.photo(query.get("source", [""])[0])
                self.send_data(200, "image/png", encode_png(crop(photo, view)))
            else:
                self.json(404, {"error": "Page unavailable."})
        except (OSError, ValueError, cv2.error) as exc:
            self.json(400, {"error": str(exc)})

    def body(self, max_bytes, kind):
        if self.headers.get_content_type() != kind:
            raise ValueError(f"Expected {kind} data.")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= max_bytes:
            self.close_connection = True
            raise ValueError("The request is empty or exceeds the upload limit.")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("The request body is incomplete.")
        return data

    def do_POST(self):
        if not self.local_request():
            self.close_connection = True
            return
        path = urlsplit(self.path).path
        try:
            if path == "/api/upload":
                photo = decode_photo(self.body(MAX_BYTES, "application/octet-stream"))
                self.json(201, {"id": self.server.add_upload(photo)})
            elif path == "/api/process":
                settings = json.loads(self.body(4096, "application/json"))
                if not isinstance(settings, dict):
                    raise ValueError("Expected a settings object.")
                source = self.server.photo(settings.get("source"))
                ref_id = settings.get("reference")
                reference = self.server.photo(ref_id) if ref_id and settings.get("mode") != "color" else None
                with self.server.processing:
                    filtered, mask, coverage, elapsed = run(source, reference, settings)
                    outputs = {name: b64encode(encode_png(pixels)).decode("ascii")
                               for name, pixels in (("filtered", filtered), ("mask", mask))}
                self.json(200, {**outputs, "coverage": coverage, "elapsed": elapsed})
            else:
                self.close_connection = True
                self.json(404, {"error": "Page unavailable."})
        except (OSError, ValueError, cv2.error) as exc:
            self.json(400, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766, help="Port to listen on (default 8766)")
    args = parser.parse_args()
    cv2.setNumThreads(2)
    try:
        with PlaygroundServer(args.port) as server:
            print(f"Filter Playground · http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.exit(1, f"Could not start the playground: {exc}\n")


if __name__ == "__main__":
    main()
