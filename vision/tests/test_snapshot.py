import io
import unittest

from vision.board.geometry import board_grid
from vision.pipelines.regions import locate_board, locate_regions, locate_tray
from vision.pipelines.runner import run_frame

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Pillow is required for automatic board location")
class BoardLocationTests(unittest.TestCase):
    def test_uniform_background_has_no_board(self):
        encoded = io.BytesIO()
        Image.new("RGB", (500, 300), "steelblue").save(encoded, format="PNG")
        self.assertEqual(locate_board(encoded.getvalue()), ([500, 300], None))


@unittest.skipIf(Image is None, "Pillow is required for automatic region location")
class RegionLocationTests(unittest.TestCase):
    def encode(self, image):
        encoded = io.BytesIO()
        image.save(encoded, format="JPEG", quality=92)
        return encoded.getvalue()

    def assert_box(self, actual, expected):
        self.assertIsNotNone(actual)
        for found, edge in zip(actual, expected):
            self.assertAlmostEqual(found, edge, delta=5)

    def test_finds_blue_border_and_red_rim_on_a_neutral_table(self):
        frame = Image.new("RGB", (960, 540), (98, 99, 101))
        draw = ImageDraw.Draw(frame)
        draw.polygon([(120, 105), (360, 105), (430, 250), (360, 415), (120, 415), (50, 250)],
                     fill=(35, 115, 212))
        draw.polygon([(136, 130), (344, 130), (400, 250), (342, 390), (138, 390), (80, 250)],
                     fill=(165, 144, 68))
        draw.ellipse((205, 225, 275, 295), fill=(181, 31, 45))
        draw.rounded_rectangle((600, 143, 841, 361), radius=34, fill=(154, 24, 38))
        draw.rounded_rectangle((615, 158, 826, 346), radius=20, fill=(30, 31, 35))

        size, empty = locate_regions(self.encode(frame))
        self.assertEqual(size, [960, 540])
        self.assert_box(empty["board"], [50, 105, 431, 416])
        self.assert_box(empty["tray"], [600, 143, 842, 362])

        run = run_frame("standalone-photo@2", self.encode(frame),
                        options={"preset": "find", "region": "auto", "find_tray": True})
        self.assertEqual(run.result["zones"], empty)

        draw.rectangle((687, 206, 717, 236), fill="ivory")
        draw.rectangle((738, 266, 768, 296), fill="ivory")
        self.assertEqual(locate_regions(self.encode(frame))[1], empty)

    def test_red_region_inside_the_board_is_excluded(self):
        frame = Image.new("RGB", (960, 540), (90, 93, 99))
        ImageDraw.Draw(frame).ellipse((150, 130, 300, 240), fill=(175, 26, 42))
        data = self.encode(frame)
        size, regions = locate_regions(data)
        self.assertEqual(size, [960, 540])
        self.assertIsNone(regions["board"])
        self.assert_box(regions["tray"], [150, 130, 301, 241])
        self.assertEqual(locate_tray(data, board_bounds=[50, 50, 450, 400]), (size, None))

    def test_finds_a_red_tray_turned_diagonally(self):
        frame = Image.new("RGB", (960, 540), (80, 80, 80))
        draw = ImageDraw.Draw(frame)
        draw.polygon([(610, 125), (735, 250), (610, 375), (485, 250)], fill=(181, 31, 45))
        draw.polygon([(610, 150), (710, 250), (610, 350), (510, 250)], fill=(45, 46, 48))
        self.assert_box(locate_tray(self.encode(frame))[1], [485, 125, 736, 376])

    def test_rejects_blue_without_tiles_and_small_red_marks(self):
        frame = Image.new("RGB", (960, 540), (80, 80, 80))
        draw = ImageDraw.Draw(frame)
        draw.ellipse((80, 95, 400, 415), outline=(25, 117, 218), width=24)
        draw.rectangle((600, 143, 625, 170), fill=(181, 31, 45))
        self.assertEqual(locate_regions(self.encode(frame)), ([960, 540], {"board": None, "tray": None}))


class GeometryTests(unittest.TestCase):
    def test_grid_has_stable_base_game_locations_and_endpoints(self):
        from vision.board.geometry import image_geometry
        import numpy as np

        tiles, vertices, edges = board_grid()
        self.assertEqual([key for key, _ in tiles], [
            f"T{row}{column}" for row, count in enumerate((3, 4, 5, 4, 3), 1) for column in range(1, count + 1)])
        intersections, lines = image_geometry(np.asarray, vertices, edges)
        self.assertEqual(list(intersections), [f"V{i:02}" for i in range(1, 55)])
        self.assertEqual(list(lines), [f"E{i:02}" for i in range(1, 73)])
        for line in lines.values():
            self.assertEqual(line["frame_endpoints"], [intersections[key] for key in line["vertex_ids"]])
