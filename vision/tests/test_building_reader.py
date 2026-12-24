from importlib.util import find_spec
import unittest

from vision.board.pieces.buildings import (
    detector_types, learn_settlement_sizes, type_by_building_size,
)


class DetectorTypeTests(unittest.TestCase):
    vertices = {"V01": (20, 20), "V02": (60, 20)}

    def box(self, kind, x, confidence=0.90):
        return {"class": kind, "confidence": confidence, "frame_xyxy": [x-5, 15, x+5, 25]}

    def test_requires_a_clear_box_at_one_vertex(self):
        detections = [
            self.box("city", 20), self.box("settlement", 60), self.box("road", 20),
            self.box("settlement", 20, 0.32), self.box("city", 41),
        ]
        self.assertEqual(detector_types(detections, self.vertices, 64), {"V01": "city", "V02": "settlement"})
        self.assertEqual(detector_types([*detections, self.box("settlement", 20)], self.vertices, 64),
                         {"V02": "settlement"})


    def test_projected_detector_evidence_reaches_piece_snapshot(self):
        import numpy as np

        from vision.board.snapshot import piece_snapshot

        image = np.zeros((96, 96, 3), dtype=np.int16)
        mask = np.zeros(image.shape[:2], dtype=bool)
        mask[14:27, 14:27] = True
        board = piece_snapshot(image, [], [], self.vertices, {}, 64, masks={"blue": mask},
                               building_detections=[self.box("city", 20)], robber={"status": "unknown"})
        self.assertEqual([(piece["vertex_id"], piece["type"], piece["type_evidence"])
                          for piece in board["buildings"]], [("V01", "city", ["object_detector"])])


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class BuildingSizeTests(unittest.TestCase):
    def test_opening_size_distinguishes_city_with_attached_roads_after_zoom(self):
        import numpy as np

        def frame(half_lengths):
            mask = np.zeros((145, 400), dtype=bool)
            buildings = []
            for index, half_length in enumerate(half_lengths):
                x, y = 56 + index * 112, 66
                mask[y-9:y+10, x-half_length:x+half_length+1] = True
                mask[y-4:y+5, x+half_length:x+47] = True
                buildings.append({"color": "blue", "frame_xy": [x, y], "type": None})
            return buildings, mask

        opening, mask = frame((13, 13))
        sizes = learn_settlement_sizes(opening, {"blue": mask}, 160)
        self.assertEqual([piece["type"] for piece in opening], ["settlement", "settlement"])
        self.assertIn("blue", sizes)

        pieces, mask = frame((13, 20, 15))
        enlarged = np.repeat(np.repeat(mask, 2, axis=0), 2, axis=1)
        for piece in pieces:
            piece["frame_xy"] = [2 * coordinate for coordinate in piece["frame_xy"]]
        type_by_building_size(pieces, {"blue": enlarged}, 320, sizes)
        self.assertEqual([piece["type"] for piece in pieces], ["settlement", "city", None])
        self.assertEqual(pieces[1]["type_evidence"], ["building_size"])
