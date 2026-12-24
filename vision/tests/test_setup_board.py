"""Token recognition leaves unreadable values out of direct observations."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vision.board.layout.tokens import INVENTORY, NUMBERS, SIDE, read_tile_number
from vision.pipelines.game import inventory_check


class SetupNumbersTests(unittest.TestCase):
    def test_scoring_keeps_glare_and_ambiguous_numbers_unknown(self):
        tile = {"id": "T11", "terrain": "fields", "frame_xy": [40, 50]}
        clear = tuple({2: 950, 3: 700}.get(number, 0) for number in NUMBERS)
        close = tuple({2: 950, 3: 945}.get(number, 0) for number in NUMBERS)
        with (patch("vision.board.layout.tokens.token_patch"),
              patch("vision.board.layout.tokens.score_token", side_effect=[clear, close, None])):
            direct, ambiguous, unreadable = [read_tile_number(None, tile, 80, {}) for _ in range(3)]
        self.assertEqual(direct["number"], 2)
        self.assertEqual(direct["number_match"], {"candidate": 2, "score": 950, "margin": 250})
        self.assertEqual(ambiguous["number_status"], "ambiguous")
        self.assertNotIn("number", ambiguous)
        self.assertEqual(unreadable, {"number_status": "unreadable"})
        self.assertEqual(read_tile_number(None, tile, None, None), {"number_status": "templates_required"})
        self.assertEqual(read_tile_number(None, {**tile, "terrain": "desert"}, None, {}),
                         {"number_status": "not_applicable"})

    def test_inventory_inference_is_reported_separately(self):
        numbers = [number for number, count in zip(NUMBERS, INVENTORY) for _ in range(count)]
        tiles = [{"id": str(index), "terrain": "fields", "number": number} for index, number in enumerate(numbers)]
        tiles.append({"id": "T33", "terrain": "desert", "number": None})
        missing = tiles[-2]
        missing["number"] = None
        self.assertEqual(inventory_check(tiles)["inferred_numbers"], {missing["id"]: 12})
        self.assertIsNone(missing["number"])
        tiles[0]["number"] = 3
        self.assertEqual(inventory_check(tiles)["inferred_numbers"], {})
        self.assertEqual(inventory_check(tiles)["excess_numbers"], [3])


    def test_number_bank_file_is_a_serializable_recognition_input(self):
        from vision.pipelines.runner import run_frame
        from vision.tests.board_sample import BoardSample, encode

        with TemporaryDirectory(prefix="catan-number-bank-") as directory:
            bank = Path(directory) / "digits.json"
            bank.write_text(json.dumps({"schema_version": 1,
                                        "templates": {str(number): ["0" * (SIDE * SIDE)] for number in NUMBERS}}))
            run = run_frame("photo-game@2", encode(BoardSample().image), options={"number_templates": bank})
            self.assertIsNone(run.issue)
            self.assertEqual(run.provenance["options"]["number_templates"], str(bank.resolve()))
            self.assertEqual(run.provenance["files"][0]["path"], str(bank.resolve()))
            json.dumps(run.result)
