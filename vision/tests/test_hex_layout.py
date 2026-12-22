import io
from importlib.util import find_spec
from math import cos, radians, sin, sqrt
import unittest

from vision.board.geometry import CORNER_OFFSETS, board_grid


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class HexLayoutTests(unittest.TestCase):
    def test_rotated_setup_projects_hexes_and_leaves_a_glared_tile_unknown(self):
        from PIL import Image, ImageDraw
        from vision.board.layout.terrain import read_hex_layout

        angle = radians(22)

        def transform(x, y):
            x, y = x * sqrt(3) / 2, (y - 6) / 2
            u, v = x * cos(angle) - y * sin(angle), x * sin(angle) + y * cos(angle)
            depth = 1 + .015 * u - .021 * v
            return 221 + (36 * u + 3 * v) / depth, 189 + 34 * v / depth

        crop = Image.new("RGB", (440, 400), "#30343a")
        draw = ImageDraw.Draw(crop)
        palette = {
            "fields": "#d4af43", "forest": "#3d6a3d", "pasture": "#83ad4a",
            "hills": "#b85b3e", "mountains": "#74716d", "desert": "#dec6a0",
        }
        terrains = ["fields", "mountains", "pasture", "hills", "forest", "desert", "fields", "forest",
                    "pasture", "hills", "mountains", "fields", "forest", "pasture", "fields", "mountains",
                    "hills", "forest", "pasture"]
        grid = board_grid()[0]
        for (tile_id, (x, y)), terrain in zip(grid, terrains):
            polygon = [transform(x + dx, y + dy) for dx, dy in CORNER_OFFSETS]
            draw.polygon(polygon, fill=palette[terrain], outline="#454132", width=2)
            xx, yy = transform(x, y)
            if terrain != "desert":
                radius, fill = (26, "#fcf8f3") if tile_id == "T33" else (10, "#e6d3a9")
                draw.ellipse((xx - radius, yy - radius, xx + radius, yy + radius), fill=fill)

        image = Image.new("RGB", (500, 460), "#ededed")
        image.paste(crop, (23, 38))
        report = read_hex_layout(png(image), (23, 38, 463, 438))
        self.assertEqual(report["status"], "aligned")
        for tile, (tile_id, (x, y)), terrain in zip(report["tiles"], grid, terrains):
            self.assertEqual(tile["id"], tile_id)
            self.assertEqual(len(tile["frame_polygon"]), 6)
            xx, yy = transform(x, y)
            cx, cy = tile["frame_xy"]
            self.assertLess((cx - xx - 23) ** 2 + (cy - yy - 38) ** 2, 4 ** 2)
            if tile_id == "T33":
                self.assertEqual(tile["terrain_status"], "unknown")
                self.assertIsNone(tile["terrain"])
                self.assertLess(tile["supporting_sectors"], 4)
            else:
                self.assertEqual(tile["terrain_status"], "recognized")
                self.assertEqual(tile["terrain"], terrain)

        cropped_edge = crop.crop((0, 105, crop.width, crop.height))
        self.assertEqual(read_hex_layout(png(cropped_edge))["status"], "alignment_failed")

    def test_plain_and_rectangular_crops_do_not_invent_a_grid(self):
        from PIL import Image, ImageDraw
        from vision.board.layout.terrain import read_hex_layout

        image = Image.new("RGB", (400, 380), "#426895")
        self.assertEqual(read_hex_layout(png(image))["tiles"], [])
        ImageDraw.Draw(image).rectangle((30, 40, 370, 340), fill="#b38439")
        self.assertEqual(read_hex_layout(png(image))["status"], "alignment_failed")


    def test_near_tied_orientation_relabels_one_physical_grid(self):
        import cv2
        import numpy as np
        from PIL import Image

        from vision.board.layout.terrain import read_hex_layout
        from vision.tests.board_sample import BoardSample

        image = BoardSample().image
        rotation = cv2.getRotationMatrix2D((310, 310), 29, .92)
        pixels = cv2.warpAffine(np.asarray(image), rotation, image.size, borderValue=(76, 77, 79))
        data = png(Image.fromarray(pixels))
        default = read_hex_layout(data)
        self.assertTrue(default["alternate_orientation_available"])
        alternate = read_hex_layout(data, orientation=1)
        a, b = (np.array(list(layout["intersections"].values())) for layout in (default, alternate))
        distances = np.linalg.norm(a[:, None] - b, axis=2)
        self.assertLess(float(distances.min(axis=1).max()), 1e-6)
        self.assertGreater(float(np.linalg.norm(a[0] - b[0])), 30)
