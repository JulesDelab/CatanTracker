"""Known geometry and terrain for the board-relative photo pipelines."""

import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw

from vision.board.geometry import BoardTransform, board_grid
from vision.board.layout.relative import group_colors
from vision.pipelines.runner import run_frame
from vision.tests.board_sample import BoardSample, TERRAINS, encode


def framed_board():
    sample = BoardSample()
    image = Image.new("RGB", (700, 700), (130, 112, 96))
    draw = ImageDraw.Draw(image)
    angles = np.arange(6) * np.pi / 3
    draw.polygon([(350 + 320 * np.cos(a), 350 + 320 * np.sin(a)) for a in angles], fill=(45, 90, 178))
    for tile in sample.tiles.values():
        polygon = [(x + 40, y + 40) for x, y in tile["frame_polygon"]]
        draw.polygon(polygon, fill=(210, 195, 165), outline=(60, 53, 45), width=2)
        center = np.array(tile["frame_xy"]) + 40
        mask = Image.new("L", image.size)
        ImageDraw.Draw(mask).polygon([tuple(center + .86 * (p - center)) for p in polygon], fill=255)
        image.paste(sample.image, (40, 40), mask.crop((40, 40, 660, 660)))
        x, y = center
        draw.ellipse((x - 10, y - 16, x + 20, y + 14), fill="white")
    return np.asarray(image), np.array(list(sample.vertices.values())) + 40


class RelativeLayoutTests(unittest.TestCase):
    def test_projective_grid_and_relative_colors_under_channel_gains(self):
        pixels, vertices = framed_board()
        corners = np.float32([[0, 0], [700, 0], [700, 700], [0, 700]])
        for target, gains in (
            ([[85, 95], [690, 15], [750, 430], [25, 470]], (.83, .91, 1.07)),
            ([[150, 35], [735, 125], [648, 690], [45, 610]], (1.01, .85, .76)),
        ):
            with self.subTest(target=target):
                matrix = cv2.getPerspectiveTransform(corners, np.float32(target))
                shaded = pixels * gains * np.linspace(.85, 1., 700)[None, :, None]
                view = cv2.warpPerspective(shaded.clip(0, 255).astype(np.uint8), matrix, (780, 720))
                run = run_frame("photo-game-relative@1", encode(Image.fromarray(view)))
                self.assertIsNone(run.issue)
                layout = run.result["hex_layout"]
                self.assertIn("supported_seams", layout)
                projected = np.array(list(layout["intersections"].values()))
                self.assertLess(np.linalg.norm(projected - BoardTransform(matrix)(vertices), axis=1).max(), 4)
                top = BoardTransform(np.array(layout["grid_to_top_down"]))
                edges = top(board_grid()[2])
                lengths = np.linalg.norm(edges[:, 1] - edges[:, 0], axis=1)
                np.testing.assert_allclose(lengths, lengths[0])
                self.assertIn("top_down", run.evidence)
                self.assertEqual(len(layout["color_groups"]), 6)
                for i, tile in enumerate(layout["tiles"]):
                    expected = "desert" if tile["id"] == "T33" else TERRAINS[i % 5]
                    self.assertEqual(tile["terrain"], expected, tile["id"])

    def test_fallback_preserves_original_reader_and_excludes_glare(self):
        sample = BoardSample()
        ImageDraw.Draw(sample.image).ellipse((265, 265, 355, 355), fill="white")
        photo = encode(sample.image)
        original = run_frame("standalone-photo@2", photo, options={"preset": "layout"})
        relative = run_frame("standalone-photo-relative@1", photo, options={"preset": "layout"})
        self.assertNotIn("top_down", original.evidence)
        self.assertNotIn("color_groups", original.result["hex_layout"])
        layout = relative.result["hex_layout"]
        self.assertIn("outline_agreement", layout)
        self.assertIn("color_groups", layout)
        self.assertIsNone(layout["tiles"][9]["terrain"])
        self.assertIsNone(layout["tiles"][9]["color_group"])

    def test_indistinguishable_tiles_do_not_receive_inventory_labels(self):
        for level in (0, 120, 255):
            rgb = np.full((19, 6, 3), level, dtype=float)
            readings, _ = group_colors(rgb, np.ones((19, 6), dtype=bool))
            self.assertTrue(all(tile["terrain"] is None for tile in readings))
