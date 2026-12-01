from importlib.util import find_spec
import json
from pathlib import Path
import unittest

from vision.board.pieces.reader import legacy_piece_masks
from vision.board.pieces.roads import connected_colors, recheck_edge, reliable_history
from vision.board.snapshot import read_board
from vision.frame.locator import locate_board


class RoadConnectionTests(unittest.TestCase):
    def test_opposing_building_blocks_the_road_connection(self):
        edge = {"vertex_ids": ["V08", "V09"]}
        roads = [{"vertex_ids": ["V07", "V08"], "color": "blue"}]
        self.assertEqual(connected_colors(edge, [], roads), {"blue"})
        self.assertEqual(connected_colors(edge, [{"vertex_id": "V08", "color": "red"}], roads), {"red"})

    def test_disconnected_starting_pairs_each_offer_a_local_attachment(self):
        buildings = [{"vertex_id": "V04", "color": "blue"}, {"vertex_id": "V50", "color": "blue"}]
        self.assertEqual(connected_colors({"vertex_ids": ["V03", "V04"]}, buildings, []), {"blue"})
        self.assertEqual(connected_colors({"vertex_ids": ["V50", "V51"]}, buildings, []), {"blue"})
        self.assertEqual(connected_colors({"vertex_ids": ["V30", "V31"]}, buildings, []), set())

    def test_history_corroborates_current_evidence_only(self):
        roads = [{"edge_id": "E02", "color": "red"}, {"edge_id": "E01", "color": "blue"}]
        prior = {("E03", "red"), ("E02", "blue"), ("E01", "blue")}
        self.assertEqual([(road["edge_id"], road["corroborated"]) for road in reliable_history(roads, prior)],
                         [("E01", True), ("E02", False)])


@unittest.skipUnless(find_spec("numpy") and find_spec("PIL"), "Pillow and NumPy are required")
class RoadImageTests(unittest.TestCase):
    def test_empty_edge_comparison_requires_a_road_shaped_change(self):
        import numpy as np

        edge = {"frame_endpoints": [[20, 60], [100, 60]]}
        reference = np.full((120, 120, 3), [207, 176, 121], dtype=np.int16)
        baseline = (reference, edge, 80)
        road = reference.copy()
        road[57:63, 36:85] = [30, 42, 77]
        self.assertEqual(recheck_edge(road, legacy_piece_masks(road), edge, 80, {"blue"}, baseline), "blue")
        self.assertIsNone(recheck_edge(road, legacy_piece_masks(road), edge, 80, {"red"}, baseline))
        self.assertIsNone(recheck_edge(road, legacy_piece_masks(road), edge, 80, {"blue"}, (road, edge, 80)))
        occluded = road.copy()
        occluded[48:73, 60:100] = [207, 176, 121]
        self.assertIsNone(recheck_edge(occluded, legacy_piece_masks(occluded), edge, 80, {"blue"}, baseline))
        brighter = reference + 20
        self.assertIsNone(recheck_edge(brighter, legacy_piece_masks(brighter), edge, 80, {"blue"}, baseline))

    def test_replay_raises_recall_with_no_extra_candidates_in_reviewed_frame(self):
        root = Path(__file__).resolve().parents[1] / "fixtures" / "championship-2025"
        frame = (root / "full-01h16m23s.jpg").read_bytes()
        result = read_board(frame, locate_board(frame)[1], root / "board-calibration.json", legacy_piece_colors=True)
        expected = set(json.loads((root / "mid-review.json").read_text())["roads"].items())
        roads = {(road["edge_id"], road["color"]) for road in result["roads"]}
        self.assertGreater(len(roads & expected), 7)
        self.assertEqual(roads - expected, set())
