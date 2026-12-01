"""Check the visualizer's region and recognition routing."""

from io import BytesIO
from http.server import ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from vision.visualizer.__main__ import VisualizerServer
from vision.visualizer.game import Game
from vision.visualizer.pipeline import inspect


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CHAMPIONSHIP_FIXTURES = FIXTURES / "championship-2025"
NATIONAL_FIXTURES = FIXTURES / "us-national-champ-2026"


class VisualizerHttpTests(unittest.TestCase):
    def test_second_listener_cannot_take_over_the_inspector_port(self):
        with VisualizerServer(0, {}, {}) as server:
            with self.assertRaises(OSError):
                VisualizerServer(server.server_port, {}, {}).server_close()
            with self.assertRaises(OSError):
                ThreadingHTTPServer(server.server_address, server.RequestHandlerClass).server_close()

    def test_rejected_large_uploads_return_json(self):
        with VisualizerServer(0, {}, {}) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api/run"
                data = bytes(3 * 1024 * 1024)
                headers = {"Content-Type": "application/octet-stream"}
                client = build_opener(ProxyHandler({}))
                with self.assertRaises(HTTPError) as invalid:
                    client.open(Request(base + "?preset=invalid", data, headers), timeout=5)
                with invalid.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertIn("preset", json.load(response)["error"])

                with server.running:
                    with self.assertRaises(HTTPError) as busy:
                        client.open(Request(base, data, headers), timeout=5)
                    with busy.exception as response:
                        self.assertEqual(response.code, 409)
                        self.assertIn("already running", json.load(response)["error"])
            finally:
                server.shutdown()
                thread.join()


@unittest.skipIf(find_spec("PIL") is None, "Pillow is required")
class VisualizerTests(unittest.TestCase):
    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_reframed_national_opening_and_gameplay_photos(self):
        from math import dist

        empty, opening, *later = [(NATIONAL_FIXTURES / f"full-{time}.png").read_bytes()
                                  for time in ("00h30m29s", "00h48m02s", "01h21m28s", "02h06m42s")]
        game, _, issue = Game("national", 4).inspect(empty)
        self.assertIsNone(issue)
        self.assertEqual(game.stage, "opening")
        game, result, issue = game.inspect(opening)
        self.assertIsNone(issue)
        self.assertEqual(game.stage, "gameplay")
        self.assertEqual(set(game.status()["colors"]), {"blue", "orange", "purple", "red"})
        opening_board = result["board"]
        self.assertEqual(opening_board["opening_evidence"], {"buildings": 8, "roads": 8, "expected": 8})
        self.assertEqual({piece["type"] for piece in opening_board["buildings"]}, {"settlement"})
        self.assertEqual(set(game.settlement_sizes), set(game.status()["colors"]))
        self.assertEqual(opening_board["robber"]["tile_id"], "T51")
        self.assertLess(dist(opening_board["robber"]["frame_xy"], (1224, 757)), 12)

        def colors_at(pieces, location):
            return {piece[location]: piece["color"] for piece in pieces}

        # Reviewed on the 48:02 overhead panel.
        buildings = {"V09": "purple", "V10": "orange", "V20": "red", "V23": "red",
                     "V35": "blue", "V37": "blue", "V41": "orange", "V47": "purple"}
        roads = {"E08": "purple", "E09": "orange", "E22": "red", "E25": "red",
                 "E43": "blue", "E47": "blue", "E59": "orange", "E62": "purple"}
        self.assertEqual(colors_at(opening_board["buildings"], "vertex_id"), buildings)
        self.assertEqual(colors_at(opening_board["roads"], "edge_id"), roads)

        visible_robbers = (("T12", (1267, 236)), ("T23", (1440, 341)))
        visible_cities = ({"V10", "V20", "V35"}, {"V10", "V20", "V23", "V35"})
        for image, minimum_x, (tile, point), cities in zip(later, (700, 900), visible_robbers, visible_cities):
            updated, result, issue = game.inspect(image)
            self.assertIsNone(issue)
            self.assertIs(updated, game)
            self.assertGreater(result["zones"]["board"][0], minimum_x)
            board = result["board"]
            self.assertEqual(board["robber"]["tile_id"], tile)
            self.assertLess(dist(board["robber"]["frame_xy"], point), 12)
            self.assertTrue(buildings.items() <= colors_at(board["buildings"], "vertex_id").items())
            self.assertTrue(roads.items() < colors_at(board["roads"], "edge_id").items())
            self.assertEqual({piece["vertex_id"]: piece["type"] for piece in board["buildings"]},
                             {piece["vertex_id"]: "city" if piece["vertex_id"] in cities else "settlement"
                              for piece in board["buildings"]})

        duplicate, _, _ = Game("duplicate", 4).inspect(opening)
        updated, result, issue = duplicate.inspect(opening)
        self.assertIs(updated, duplicate)
        self.assertIn("same photo as your setup reference", issue)
        self.assertEqual(result["board"]["robber"]["status"], "unknown")

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_single_request_reads_pieces_on_the_automatic_grid(self):
        image = (CHAMPIONSHIP_FIXTURES / "full-01h16m23s.jpg").read_bytes()
        result = inspect(image, preset="read", region="auto", review_path=CHAMPIONSHIP_FIXTURES / "mid-review.json",
                         legacy_piece_colors=True)
        layout, board = result["hex_layout"], result["board"]
        self.assertEqual(layout["status"], "aligned")
        self.assertEqual(board["status"], "automatic_snapshot")
        self.assertEqual(result["alignment"], {"edges": layout["edges"], "vertices": layout["intersections"]})
        self.assertEqual(result["review_comparison"], {
            "roads": {"matches": 8, "reviewed": 12, "extra": 1},
            "buildings": {"matches": 11, "reviewed": 11, "extra": 0},
            "robber_tile": "T35",
        })
        self.assertEqual(board["robber"]["tile_id"], "T35")
        self.assertTrue(all(tile["number"] is None for tile in board["tiles"]))
        self.assertTrue(all(piece["type"] is None for piece in board["buildings"]))

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_single_photo_candidates_include_dark_blue_pieces(self):
        image = (CHAMPIONSHIP_FIXTURES / "full-01h16m23s.jpg").read_bytes()
        result = inspect(image, preset="read", region="auto", review_path=CHAMPIONSHIP_FIXTURES / "mid-review.json")

        self.assertEqual(result["board"]["player_color_status"], "single_photo")
        self.assertIn(("E03", "blue"), {(road["edge_id"], road["color"]) for road in result["board"]["roads"]})
        self.assertEqual(result["review_comparison"]["roads"], {"matches": 8, "reviewed": 12, "extra": 0})
        self.assertEqual(result["review_comparison"]["buildings"], {"matches": 11, "reviewed": 11, "extra": 0})

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_photo_reports_number_match_evidence_and_unresolved_values(self):
        from vision.board.layout.tokens import NUMBERS

        image = (NATIONAL_FIXTURES / "full-00h30m29s.png").read_bytes()
        clear = tuple({2: 950, 3: 700}.get(number, 0) for number in NUMBERS)
        close = tuple({2: 950, 3: 945}.get(number, 0) for number in NUMBERS)
        weak = tuple({2: 747, 3: 540}.get(number, 0) for number in NUMBERS)
        with patch("vision.board.layout.tokens.score_token", side_effect=[clear, close, weak] + [None] * 15) as scores:
            result = inspect(image, preset="layout", region="auto", number_templates={})

        tiles = result["hex_layout"]["tiles"]
        self.assertEqual(tiles[0]["number"], 2)
        self.assertEqual(tiles[0]["number_match"], {"candidate": 2, "score": 950, "margin": 250})
        self.assertIsNone(tiles[1].get("number"))
        self.assertEqual(tiles[1]["number_status"], "ambiguous")
        self.assertEqual(tiles[1]["number_match"]["margin"], 5)
        self.assertEqual(tiles[2]["number_status"], "ambiguous")
        self.assertEqual(tiles[3]["number_status"], "unreadable")
        self.assertEqual(tiles[16]["number_status"], "not_applicable")
        self.assertEqual(scores.call_count, 18)

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_unaligned_image_has_no_piece_readings(self):
        from PIL import Image

        image = BytesIO()
        Image.new("RGB", (300, 300), "#426895").save(image, format="PNG")
        result = inspect(image.getvalue(), preset="read", region="auto")
        self.assertEqual(result["hex_layout"]["status"], "alignment_failed")
        self.assertEqual(result["board"], {"status": "alignment_failed", "layout_source": "automatic"})
        self.assertNotIn("masks", result)

    def test_tray_is_a_crop_even_with_a_checkpoint(self):
        from PIL import Image

        image = BytesIO()
        Image.new("RGB", (300, 200)).save(image, format="PNG")
        board, tray = [10, 10, 190, 190], [200, 50, 290, 140]
        weights = Path("checkpoint.pt")
        detection = {"zones": {"board": {"detections": []}}}

        with patch("vision.visualizer.pipeline.run_detector", return_value=detection) as detector:
            result = inspect(image.getvalue(), preset="detect", region="manual",
                             manual_board=board, tray=tray, weights=weights)

        detector.assert_called_once_with(image.getvalue(), {"board": board}, weights)
        self.assertEqual(result["zones"], {"board": board, "tray": tray})
        self.assertEqual(result["tray_region"], "manual")

    def test_pre_cropped_tray_uses_the_image_without_running_readers(self):
        image = (CHAMPIONSHIP_FIXTURES / "full-01h16m23s.jpg").read_bytes()
        with (
            patch("vision.visualizer.pipeline.locate_regions") as locate,
            patch("vision.visualizer.pipeline.run_detector") as detector,
        ):
            result = inspect(image, preset="detect", region="auto", find_tray=True,
                             full_tray=True, weights=Path("checkpoint.pt"))

        locate.assert_not_called()
        detector.assert_not_called()
        self.assertEqual(result["zones"], {"tray": [0, 0, 1265, 712]})
        self.assertEqual(result["region"], "skip")
        self.assertEqual(result["tray_region"], "full")

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for calibrated board reading")
    def test_midgame_comparison_preserves_automatic_candidates(self):
        result = inspect((CHAMPIONSHIP_FIXTURES / "full-01h16m23s.jpg").read_bytes(), preset="layout", region="auto",
                         calibration=CHAMPIONSHIP_FIXTURES / "board-calibration.json",
                         review_path=CHAMPIONSHIP_FIXTURES / "mid-review.json", legacy_piece_colors=True)

        self.assertEqual(set(result["zones"]), {"board"})
        self.assertEqual(result["hex_layout"]["status"], "aligned")
        self.assertEqual(len(result["hex_layout"]["tiles"]), 19)
        self.assertNotIn("tray_locator_mask", result)
        self.assertEqual(len(result["board"]["tiles"]), 19)
        self.assertEqual(len(result["board"]["buildings"]), 12)
        self.assertTrue(all(piece["type"] is None for piece in result["board"]["buildings"]))
        self.assertEqual(result["review_comparison"], {
            "roads": {"matches": 9, "reviewed": 12, "extra": 0},
            "buildings": {"matches": 11, "reviewed": 11, "extra": 1},
            "robber_tile": "T35",
        })
