import io
import json
from importlib.util import find_spec
from math import cos, radians, sin, sqrt
from pathlib import Path
import unittest

from vision.board.geometry import CORNER_OFFSETS, board_grid


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CHAMPIONSHIP_FIXTURES = FIXTURES / "championship-2025"
NATIONAL_FIXTURES = FIXTURES / "us-national-champ-2026"
NATIONAL_TERRAIN = (
    "pasture", "forest", "mountains",
    "hills", "mountains", "hills", "fields",
    "forest", "hills", "pasture", "mountains", "fields",
    "forest", "fields", "pasture", "pasture",
    "desert", "forest", "fields",
)


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class HexLayoutTests(unittest.TestCase):
    def test_us_national_frames_read_terrain_without_a_calibration(self):
        from vision.visualizer.pipeline import inspect

        for time in ("00h30m29s", "00h48m02s", "01h21m28s", "02h06m42s"):
            with self.subTest(time=time):
                image = (NATIONAL_FIXTURES / f"full-{time}.png").read_bytes()
                result = inspect(image, preset="layout", region="auto")
                layout = result["hex_layout"]
                self.assertEqual(layout["status"], "aligned")
                self.assertEqual(result["zones"]["board"], layout["frame_xyxy"])
                self.assertGreater(layout["frame_xyxy"][0], 723)
                self.assertEqual(tuple(tile["terrain"] for tile in layout["tiles"]), NATIONAL_TERRAIN)
                self.assertTrue(all("resource" not in tile for tile in layout["tiles"]))
                self.assertTrue(all(tile["terrain_status"] == "recognized" for tile in layout["tiles"]))

    def test_us_national_crop_projects_onto_the_visible_rows(self):
        from PIL import Image
        from vision.board.layout.terrain import read_hex_layout

        left, top = 940, 198
        with Image.open(NATIONAL_FIXTURES / "full-00h30m29s.png") as source:
            report = read_hex_layout(png(source.crop((left, top, 1753, 944))))
        self.assertEqual(report["status"], "aligned")
        self.assertEqual(tuple(tile["terrain"] for tile in report["tiles"]), NATIONAL_TERRAIN)
        # Compare one visible token from each row. Tokens are placed by hand.
        centers = {"T11": (1185, 327), "T24": (1562, 462), "T31": (1047, 581),
                   "T44": (1557, 699), "T53": (1497, 838)}
        for tile in report["tiles"]:
            if tile["id"] in centers:
                expected_x, expected_y = centers[tile["id"]]
                x, y = tile["frame_xy"]
                self.assertLess((x + left - expected_x) ** 2 + (y + top - expected_y) ** 2, 25 ** 2)

    def test_championship_crops_match_reviewed_terrain(self):
        from vision.board.layout.terrain import read_hex_layout
        from vision.frame.locator import locate_board
        from PIL import Image

        calibration = json.loads((CHAMPIONSHIP_FIXTURES / "board-calibration.json").read_text())
        expected = [terrain for terrain, _ in calibration["tiles"]]
        for path in sorted(CHAMPIONSHIP_FIXTURES.glob("*.jpg")):
            with self.subTest(image=path.name):
                bounds = locate_board(path.read_bytes())[1]
                with Image.open(path) as image:
                    report = read_hex_layout(png(image.crop(bounds)))
                self.assertEqual(report["status"], "aligned")
                self.assertEqual([tile["terrain"] for tile in report["tiles"]], expected)
                self.assertEqual(len(report["intersections"]), 54)
                self.assertEqual(len(report["edges"]), 72)
                if path.name == calibration["reference_image"]:
                    for tile, (x, y) in zip(report["tiles"], calibration["reference_centers"]):
                        cx, cy = tile["frame_xy"]
                        self.assertLess((cx + bounds[0] - x) ** 2 + (cy + bounds[1] - y) ** 2, 10 ** 2)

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
