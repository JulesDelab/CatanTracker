"""Opening reads use the accepted Setup and require complete colored pairs."""

from dataclasses import replace
import unittest

from vision.board.pieces.palette import validate_palette
from vision.pipelines.game import Game
from vision.pipelines.runner import run_frame
from vision.tests.board_sample import BoardSample, COLORS, PLACEMENTS, encode


class OpeningPaletteTests(unittest.TestCase):
    def test_waits_for_complete_matching_opening_pairs(self):
        sample = BoardSample()
        setup = run_frame("photo-game@2", encode(sample.image), context=Game("opening", 4))
        self.assertIsNone(setup.issue)
        photos = encode(sample.opening(("blue", "red", "orange")))
        incomplete = run_frame("photo-game@2", photos, context=setup.context)
        self.assertIn("8 settlements", incomplete.issue)
        self.assertEqual(incomplete.result["board"]["player_color_status"], "awaiting_opening")
        ready = run_frame("photo-game@2", photos, context=replace(setup.context, players=3))
        self.assertIsNone(ready.issue)
        self.assertEqual(set(ready.context.palette["colors"]), {"blue", "red", "orange"})

        complete = run_frame("photo-game@2", encode(sample.opening()), context=setup.context)
        self.assertIsNone(complete.issue)
        board = complete.result["board"]
        self.assertEqual({piece["vertex_id"]: piece["color"] for piece in board["buildings"]},
                         {vertex: color for color, pairs in PLACEMENTS.items() for vertex, _ in pairs})
        expected_roads = {edge: color for color, pairs in PLACEMENTS.items() for _, edge in pairs}
        roads = {piece["edge_id"]: piece["color"] for piece in board["roads"]}
        self.assertTrue(roads.items() <= expected_roads.items())
        self.assertEqual(roads["E33"], "blue")
        validate_palette(complete.context.palette, setup.context.reference.digest)
        with self.assertRaisesRegex(ValueError, "different Setup reference"):
            validate_palette(complete.context.palette, "another-reference")

        mismatched = sample.opening()
        sample.road(mismatched, "E42", COLORS["blue"])
        rejected = run_frame("photo-game@2", encode(mismatched), context=setup.context)
        self.assertEqual(rejected.result["board"]["player_color_status"], "awaiting_opening")
