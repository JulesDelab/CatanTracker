"""Exercise the board-setup workflow for number-token datasets."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from vision.pipelines.runner import DEFINITIONS
from vision.tests.board_sample import BoardSample, encode
from vision.visualizer.routes.datasets import dataset_get, dataset_post
from vision.visualizer.studio import Studio


class NumberSetupFlowTests(unittest.TestCase):
    def test_import_and_reuse_setup_without_game_or_opening(self):
        image = encode(BoardSample().image)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            studio = Studio(root / "runs", DEFINITIONS)
            self.addCleanup(studio.clear_images)
            server = SimpleNamespace(studio=studio, datasets_root=root / "datasets", open_datasets={})
            setup = studio.inspect_image(image, {"phase": "setup", "pipeline": "photo-game@2", "name": "setup.png"}, {})
            self.assertIsNone(setup["issue"])
            setup_id = setup["summary"]["id"]
            studio.accept(setup_id)
            self.assertIsNone(studio.opening)

            opened = dataset_post(server, "/folder", {"name": "numbers", "create": True,
                                  "selection": {"task": "number", "targets": ["number_token"]}})
            catalog = opened["id"]
            first = dataset_post(server, "/from-image", {"catalog": catalog, "id": setup_id,
                                                         "setup": "Board A"})
            state = dataset_get(server, "", {"catalog": catalog})
            self.assertEqual(state["calibrations"]["Board A"], {"setup_run": setup_id, "start_run": None})
            self.assertEqual(first["source"], "Board A")
            with (root / "datasets" / "numbers" / "labels.csv").open(encoding="utf-8-sig", newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["board_setup"], "Board A")
            self.assertNotIn("game", row)

            altered = BoardSample().image.copy()
            altered.putpixel((0, 0), (4, 5, 6))
            second = dataset_post(server, "/upload", {"catalog": catalog, "setup": "Board B"}, image=encode(altered))
            body = {"catalog": catalog, "model": "number-tokens", "frame": second["frame"]}
            reused = dataset_post(server, "/reuse-markers", body)["calibration"]
            self.assertEqual(reused, {"setup_run": setup_id, "start_run": None})
            review = dataset_get(server, "/review", body)
            self.assertEqual(len(review["sites"]), 19)
            with self.assertRaisesRegex(ValueError, "only uses Board Setup"):
                dataset_post(server, "/marker", {**body, "phase": "start"})


    def test_piece_dataset_uses_game_name(self):
        image = encode(BoardSample().image)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            studio = Studio(root / "runs", DEFINITIONS)
            self.addCleanup(studio.clear_images)
            server = SimpleNamespace(studio=studio, datasets_root=root / "datasets", open_datasets={})
            opened = dataset_post(server, "/folder", {"name": "pieces", "create": True,
                                  "selection": {"task": "boxes", "targets": ["settlement"]}})
            catalog = opened["id"]
            with self.assertRaisesRegex(ValueError, "game name"):
                dataset_post(server, "/upload", {"catalog": catalog, "setup": "Board A"}, image=image)
            result = dataset_post(server, "/upload", {"catalog": catalog, "game": "Game A"}, image=image)
            self.assertEqual(result["source"], "Game A")
            with (root / "datasets" / "pieces" / "labels.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(next(csv.DictReader(stream))["game"], "Game A")
