from importlib.util import find_spec
import json
from pathlib import Path
import unittest

from vision.board.pieces.buildings import (
    detector_types, learn_settlement_sizes, load_templates, match_silhouette, silhouette,
    type_buildings, type_by_building_size,
)
from vision.board.pieces.reader import legacy_piece_masks
from vision.board.pixels import image_pixels
from vision.reporting.artifacts import scratch_directory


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
class SilhouetteTests(unittest.TestCase):
    def make_piece(self, kind):
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (96, 96), "#d7c28c")
        shape = [(44, 51), (44, 46), (48, 43), (52, 46), (52, 51)]
        if kind == "city":
            shape = [(41, 55), (41, 42), (49, 42), (49, 46), (55, 46), (55, 55)]
        ImageDraw.Draw(image).polygon(shape, fill="#1f2b4f")
        return image

    def test_classifies_rotated_pieces_at_the_same_board_scale(self):
        import numpy as np
        from PIL import Image

        here = Path(__file__).resolve().parents[1]
        with scratch_directory(here, ".test-") as folder:
            samples = []
            for kind in ("settlement", "city"):
                image = folder / f"{kind}.png"
                self.make_piece(kind).save(image)
                samples.append({"type": kind, "color": "blue", "image": image.name,
                                "frame_xy": [48, 48], "tile_width": 64})
            manifest = folder / "building-templates.json"
            manifest.write_text(json.dumps({"schema_version": 1, "samples": samples}))
            templates = load_templates(manifest, image_pixels, legacy_piece_masks)
            for kind in ("settlement", "city"):
                with self.subTest(kind=kind):
                    pixels = np.asarray(self.make_piece(kind).transpose(Image.Transpose.ROTATE_90), dtype=np.int16)
                    piece = {"type": None, "color": "blue", "vertex_id": "V01", "frame_xy": [48, 48]}
                    type_buildings([piece], {"V01": [48, 48]}, 64,
                                   masks=legacy_piece_masks(pixels), templates=templates)
                    self.assertEqual(piece["type"], kind)
                    self.assertEqual(piece["type_evidence"], ["silhouette"])
                    conflicting_type = "settlement" if kind == "city" else "city"
                    piece.update(type=None)
                    box = {"class": conflicting_type, "confidence": .9, "frame_xyxy": [42, 42, 54, 54]}
                    type_buildings([piece], {"V01": [48, 48], "V02": [74, 48]}, 64, [box],
                                   legacy_piece_masks(pixels), templates)
                    self.assertIsNone(piece["type"])

    def test_overlapping_appearance_and_clipped_masks_stay_unknown(self):
        import numpy as np

        pixels = np.asarray(self.make_piece("settlement"), dtype=np.int16)
        mask = legacy_piece_masks(pixels)["blue"]
        piece = silhouette(mask, (48, 48), 64)
        self.assertIsNotNone(piece)
        template = np.asarray(piece) > 0
        self.assertIsNone(match_silhouette(piece, {"settlement": [template], "city": [template]}))
        mask[48, 50:63] = True
        self.assertIsNone(silhouette(mask, (48, 48), 64))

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
