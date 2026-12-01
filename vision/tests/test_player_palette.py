from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from vision.board.geometry import CORNER_OFFSETS, board_grid, image_geometry
from vision.board.layout.tokens import INVENTORY, NUMBERS
from vision.board.snapshot import read_board
from vision.reporting.artifacts import scratch_directory
from vision.visualizer.__main__ import VisualizerServer
from vision.visualizer.pipeline import inspect


ROOT = Path(__file__).resolve().parents[1]
BOUNDS = [28, 32, 453, 432]
COLORS = {"blue": (78, 125, 192), "red": (177, 70, 62), "orange": (229, 129, 61), "white": (230, 230, 222)}
PLACEMENTS = {
    "blue": (("V01", "E02"), ("V21", "E33")),
    "red": (("V12", "E19"), ("V41", "E58")),
    "orange": (("V14", "E21"), ("V43", "E62")),
    "white": (("V29", "E42"), ("V54", "E72")),
}


def encode(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class OpeningPaletteTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from PIL import Image, ImageDraw

        def project(point):
            return 240 + 40 * point[0], 92 + 23 * point[1]

        tiles, vertices, edges = board_grid()
        self.vertices, self.edges = image_geometry(lambda point: np.array(project(point)), vertices, edges)
        self.empty = Image.new("RGB", (480, 480), "#426895")
        terrain = [("fields", "#bea058"), ("forest", "#456546"), ("desert", "#bfad83"),
                   ("hills", "#986755"), ("pasture", "#799951"), ("mountains", "#767982")]
        numbers = iter(number for number, count in zip(NUMBERS, INVENTORY) for _ in range(count))
        values, centers = [], []
        for index, (_, (x, y)) in enumerate(tiles):
            kind, fill = terrain[2 if index == 9 else (0, 1, 3, 4, 5)[index % 5]]
            values.append([kind, None if kind == "desert" else next(numbers)])
            centers.append(project((x, y)))
            ImageDraw.Draw(self.empty).polygon([project((x + dx, y + dy)) for dx, dy in CORNER_OFFSETS],
                                               fill=fill, outline="#544535", width=2)
        self.building(self.empty, "V46", COLORS["white"])  # Static white print near a board intersection.
        self.document = {"board_id": "opening-palette", "reference_image": "empty.png", "reference_bounds": BOUNDS,
                         "reference_centers": centers, "tiles": values, "setup_locked": True,
                         "empty_reference_sha256": sha256(encode(self.empty)).hexdigest()}

    def calibration(self, folder):
        (folder / "empty.png").write_bytes(encode(self.empty))
        path = folder / "calibration.json"
        path.write_text(json.dumps(self.document), encoding="utf-8")
        return path

    def building(self, image, vertex, fill):
        from PIL import ImageDraw

        x, y = self.vertices[vertex]
        ImageDraw.Draw(image).rectangle((x - 7, y - 7, x + 7, y + 7), fill=fill)

    def road(self, image, edge, fill):
        from PIL import ImageDraw

        (x, y), (end_x, end_y) = self.edges[edge]["frame_endpoints"]
        dx, dy = end_x - x, end_y - y
        ImageDraw.Draw(image).line((x + dx * .16, y + dy * .16, end_x - dx * .16, end_y - dy * .16),
                                   width=7, fill=fill)

    def opening(self, names=COLORS):
        image = self.empty.copy()
        for color in names:
            for vertex, edge in PLACEMENTS[color]:
                self.building(image, vertex, COLORS[color])
                self.road(image, edge, COLORS[color])
        return image

    def test_waits_for_complete_matching_opening_pairs(self):
        with scratch_directory(ROOT, ".test-") as folder:
            calibration = self.calibration(folder)
            opening = self.opening(("blue", "red", "orange"))
            incomplete = read_board(encode(opening), BOUNDS, calibration, opening_players=4)
            self.assertEqual(incomplete["player_color_status"], "awaiting_opening")
            self.assertEqual(incomplete["buildings"], [])
            self.assertNotIn("player_palette", incomplete)
            ready = read_board(encode(opening), BOUNDS, calibration, opening_players=3)
            self.assertEqual(set(ready["player_palette"]["colors"]), {"blue", "red", "orange"})

            mismatched = self.opening()
            self.road(mismatched, "E42", COLORS["blue"])
            rejected = read_board(encode(mismatched), BOUNDS, calibration, opening_players=4)
            self.assertEqual(rejected["player_color_status"], "awaiting_opening")
            ambiguous = self.opening()
            self.building(ambiguous, "V12", (195, 92, 71))
            rejected = read_board(encode(ambiguous), BOUNDS, calibration, opening_players=4)
            self.assertEqual(rejected["player_color_status"], "awaiting_opening")

    def test_snapshot_saves_and_reuses_measured_masks(self):
        with scratch_directory(ROOT, ".test-") as folder:
            calibration = self.calibration(folder)
            opening = self.opening()
            opening_path, palette_path = folder / "opening.png", folder / "players.json"
            opening_path.write_bytes(encode(opening))
            base = [sys.executable, "-B", str(ROOT / "snapshot.py"), "--calibration", str(calibration),
                    "--board", *map(str, BOUNDS), "--player-colors", str(palette_path)]
            result_path = folder / "opening-report.json"
            subprocess.run([*base, "--image", str(opening_path), "--learn-player-colors", "4",
                            "--output", str(result_path)], check=True, capture_output=True)
            palette = json.loads(palette_path.read_bytes())
            state = json.loads(result_path.read_bytes())["board_snapshot"]
            self.assertEqual(state["player_palette"], palette)
            self.assertEqual({color: value["rgb"] for color, value in palette["colors"].items()},
                             {color: list(rgb) for color, rgb in COLORS.items()})
            self.assertEqual({piece["vertex_id"]: piece["color"] for piece in state["buildings"]},
                             {vertex: color for color, pairs in PLACEMENTS.items() for vertex, _ in pairs})
            self.assertEqual({piece["edge_id"]: piece["color"] for piece in state["roads"]},
                             {edge: color for color, pairs in PLACEMENTS.items() for _, edge in pairs})

            game = opening.copy().point(lambda value: min(255, value + 6))
            self.building(game, "V31", (84, 131, 198))
            self.building(game, "V23", (205, 102, 64))  # In between measured red and orange.
            x, y = self.vertices["V29"]
            cover = (round(x) - 8, round(y) - 8, round(x) + 9, round(y) + 9)
            game.paste((100, 78, 62), cover)
            game_path = folder / "game.png"
            game_path.write_bytes(encode(game))
            before = palette_path.read_bytes()
            subprocess.run([*base, "--image", str(game_path), "--history-frame", str(opening_path),
                            "--output", str(result_path)], check=True, capture_output=True)
            game_state = json.loads(result_path.read_bytes())["board_snapshot"]
            buildings = {piece["vertex_id"]: piece["color"] for piece in game_state["buildings"]}
            self.assertEqual(buildings["V31"], "blue")
            self.assertEqual(buildings["V54"], "white")
            self.assertEqual({"V23", "V29", "V46"} & buildings.keys(), set())
            self.assertTrue(any(piece["corroborated"] for piece in game_state["roads"]))
            self.assertEqual(palette_path.read_bytes(), before)

            preview = inspect(encode(game), preset="read", region="manual", manual_board=BOUNDS,
                              calibration=calibration, player_palette=palette)
            self.assertEqual(preview["board"]["player_color_status"], "locked")
            self.assertEqual(set(preview["masks"]), set(COLORS))
            self.document["board_id"] = "different-game"
            changed_calibration = self.calibration(folder)
            with self.assertRaisesRegex(ValueError, "different board calibration"):
                read_board(encode(game), BOUNDS, changed_calibration, player_palette=palette)

    def test_inspector_locks_once_and_reuses_colors_on_later_uploads(self):
        with scratch_directory(ROOT, ".test-") as folder:
            calibration = self.calibration(folder)
            path = folder / "players.json"
            with VisualizerServer(0, {}, {}, opening_calibration=calibration, players=4, palette_path=path) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/api/run"
                    client = build_opener(ProxyHandler({}))

                    def upload(image):
                        request = Request(url, encode(image), {"Content-Type": "application/octet-stream"})
                        with client.open(request, timeout=15) as response:
                            return json.load(response)

                    pending = upload(self.opening(("blue", "red", "orange")))
                    self.assertEqual(pending["board"]["player_color_status"], "awaiting_opening")
                    self.assertEqual(pending["masks"], {})
                    self.assertFalse(path.exists())
                    opening = upload(self.opening())
                    self.assertEqual(opening["board"]["player_color_status"], "locked")
                    palette = json.loads(path.read_bytes())
                    self.assertEqual(opening["board"]["player_palette"], palette)
                    later = upload(self.empty)
                    self.assertEqual(later["board"]["player_palette"], palette)
                    self.assertEqual(later["board"]["buildings"], [])
                    self.assertEqual(set(later["masks"]), set(COLORS))
                finally:
                    server.shutdown()
                    thread.join()

    def test_browser_game_uses_setup_photo_without_number_calibration(self):
        from PIL import Image

        with VisualizerServer(0, {}, {}) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                client = build_opener(ProxyHandler({}))

                def request(path, *, query=None, image=None, method="GET"):
                    url = f"{base}{path}?{urlencode(query)}" if query else f"{base}{path}"
                    headers = {"Content-Type": "application/octet-stream"} if image is not None else {}
                    data = encode(image) if image is not None else None
                    return client.open(Request(url, data, headers, method=method), timeout=20)

                def start(players, previous=""):
                    with request("/api/game", query={"players": players, "previous": previous}, method="POST") as response:
                        self.assertEqual(response.status, 201)
                        return json.load(response)["game"]

                def upload(game, image):
                    with request("/api/game/frame", query={"game": game["id"], "stage": game["stage"]},
                                 image=image, method="POST") as response:
                        return json.load(response)

                blank = Image.new("RGB", self.empty.size)
                setup = start(4)
                rejected = upload(setup, blank)
                self.assertEqual(rejected["game"], setup)
                self.assertIn("full board", rejected["issue"])
                opening = upload(setup, self.empty)["game"]
                self.assertEqual(opening["stage"], "opening")
                with request(opening["setup_url"]) as response:
                    self.assertEqual(response.headers.get_content_type(), "image/png")
                    self.assertEqual(response.read(), encode(self.empty))
                with self.assertRaises(HTTPError) as stale:
                    upload(setup, self.empty)
                with stale.exception as response:
                    self.assertEqual(response.code, 409)
                    self.assertEqual(json.load(response)["game"], opening)

                three_players = self.opening(("blue", "red", "orange"))
                incomplete = upload(opening, three_players)
                self.assertEqual(incomplete["game"], opening)
                self.assertIn("8 settlements", incomplete["issue"])
                learned = upload(opening, self.opening())
                gameplay = learned["game"]
                self.assertEqual(gameplay["stage"], "gameplay")
                self.assertEqual(set(gameplay["colors"]), set(COLORS))
                palette = learned["result"]["board"]["player_palette"]
                self.assertTrue(all(tile["number"] is None for tile in learned["result"]["board"]["tiles"]))

                client = build_opener(ProxyHandler({}))  # A fresh browser reloads server-owned state.
                with request("/api/game") as response:
                    resumed = json.load(response)["game"]
                self.assertEqual(resumed, gameplay)
                unmatched = upload(resumed, blank)
                self.assertIn("did not align", unmatched["issue"])
                self.assertEqual(unmatched["game"], gameplay)
                later = self.opening()
                self.building(later, "V31", COLORS["blue"])
                inspected = upload(resumed, later)
                board = inspected["result"]["board"]
                self.assertEqual(board["player_palette"], palette)
                self.assertEqual({piece["vertex_id"]: piece["color"] for piece in board["buildings"]}["V31"], "blue")

                replacement = start(3, previous=resumed["id"])
                self.assertNotEqual(replacement["id"], resumed["id"])
                self.assertEqual(replacement["colors"], [])
                self.assertIsNone(replacement["setup_url"])
                opening = upload(replacement, self.empty)["game"]
                learned = upload(opening, three_players)
                self.assertEqual(learned["game"]["stage"], "gameplay")
                self.assertEqual(set(learned["game"]["colors"]), {"blue", "red", "orange"})
            finally:
                server.shutdown()
                thread.join()
