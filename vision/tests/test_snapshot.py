import io
from importlib.util import find_spec
from pathlib import Path
import unittest

from vision.board.geometry import board_grid
from vision.board.snapshot import read_board
from vision.frame.locator import locate_board, locate_regions, locate_tray

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Pillow is required for automatic board location")
class BoardLocationTests(unittest.TestCase):
    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "championship-2025"

    def test_locates_board_across_the_three_broadcast_views(self):
        # These reference rectangles enclose the visible board in each full screenshot.
        references = {
            "00h50m35s": (433, 130, 823, 482),
            "01h16m23s": (668, 147, 1019, 458),
            "01h41m36s": (433, 130, 823, 482),
        }
        for time, reference in references.items():
            with self.subTest(time=time):
                image = (self.fixtures / f"full-{time}.jpg").read_bytes()
                size, bounds = locate_board(image)
                self.assertEqual(size, [1265, 712])
                self.assertIsNotNone(bounds)
                for actual, expected in zip(bounds, reference):
                    self.assertAlmostEqual(actual, expected, delta=15)

    def test_tracks_board_when_the_scene_is_mirrored(self):
        image = (self.fixtures / "full-01h16m23s.jpg").read_bytes()
        _, (left, top, right, bottom) = locate_board(image)
        with Image.open(io.BytesIO(image)) as source:
            mirrored = source.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        encoded = io.BytesIO()
        mirrored.save(encoded, format="PNG")
        _, bounds = locate_board(encoded.getvalue())
        self.assertIsNotNone(bounds)
        for actual, expected in zip(bounds, [mirrored.width - right, top, mirrored.width - left, bottom]):
            self.assertAlmostEqual(actual, expected, delta=3)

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


@unittest.skipIf(Image is None or find_spec("numpy") is None, "Pillow and NumPy are required")
class GameSnapshotTests(unittest.TestCase):
    fixtures = BoardLocationTests.fixtures
    calibration = fixtures / "board-calibration.json"

    def read_view(self, time, review=None):
        frame = (self.fixtures / f"full-{time}.jpg").read_bytes()
        _, bounds = locate_board(frame)
        return read_board(frame, bounds, self.calibration, review, legacy_piece_colors=True)

    def test_grid_has_stable_base_game_locations(self):
        tiles, vertices, edges = board_grid()
        self.assertEqual((len(tiles), len(vertices), len(edges)), (19, 54, 72))

    def test_reads_robber_motion_without_changing_the_calibrated_layout(self):
        views = [self.read_view(time) for time in ("00h50m35s", "01h16m23s", "01h41m36s")]
        self.assertEqual([view["status"] for view in views], ["calibrated_snapshot"] * 3)
        self.assertEqual([view["robber"]["tile_id"] for view in views], ["T23", "T35", "T21"])
        for view in views:
            layout = {tile["id"]: (tile["terrain"], tile["number"]) for tile in view["tiles"]}
            self.assertEqual(layout["T35"], ("pasture", 5))
            self.assertEqual(layout["T23"], ("desert", None))
            self.assertEqual(layout["T12"], ("fields", None))
        self.assertNotEqual(views[0]["roads"], views[1]["roads"])

    def test_review_is_bound_to_the_frame_and_preserves_automatic_observations(self):
        review = self.fixtures / "mid-review.json"
        result = self.read_view("01h16m23s", review)
        self.assertEqual(result["status"], "reviewed_snapshot")
        self.assertEqual((len(result["roads"]), len(result["buildings"])), (12, 11))
        self.assertEqual(result["unlisted_locations"], "unknown")
        self.assertTrue(all(piece["type"] is None for piece in result["buildings"]))
        self.assertEqual(result["automatic_observations"]["robber"]["status"], "candidate")
        with self.assertRaisesRegex(ValueError, "different image or calibration"):
            self.read_view("01h41m36s", review)

    def test_rejects_an_image_that_does_not_match_the_layout(self):
        encoded = io.BytesIO()
        Image.new("RGB", (1265, 712), "black").save(encoded, format="PNG")
        result = read_board(encoded.getvalue(), [438, 129, 812, 479], self.calibration)
        self.assertEqual(result["status"], "unmatched_calibration")
        self.assertNotIn("tiles", result)


if __name__ == "__main__":
    unittest.main()
