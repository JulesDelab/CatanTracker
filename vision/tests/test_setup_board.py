import io
import json
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
import unittest

from vision.board.geometry import board_grid
from vision.board.snapshot import read_board
from vision.reporting.artifacts import scratch_directory
from vision.board.layout.setup import best_layouts, confirm_numbers, resolve_scores
from vision.board.layout.tokens import INVENTORY, NUMBERS


VALUES = tuple(number for number, count in zip(NUMBERS, INVENTORY) for _ in range(count))
HERE = Path(__file__).resolve().parents[1]


def scores_for(number):
    return tuple(1000 if value == number else 0 for value in NUMBERS)


class AssignmentTests(unittest.TestCase):
    def test_inventory_can_overturn_an_earlier_first_choice(self):
        inventory = (1, 1) + (0,) * 8
        rows = [(580, 420) + (0,) * 8, (990, 10) + (0,) * 8]
        self.assertEqual(best_layouts(rows, inventory), ((1410, (3, 2)), (590, (2, 3))))

    def test_a_single_unreadable_value_is_forced(self):
        clear = [scores_for(number) for number in VALUES]
        clear[0] = None
        layout, _, evidence, inspect, locked = resolve_scores([clear] * 3)
        self.assertEqual(layout, VALUES)
        self.assertEqual(evidence[0], "inventory")
        self.assertEqual(inspect, [])
        self.assertTrue(locked)

    def test_ambiguous_assignments_return_a_complete_proposal(self):
        clear = [scores_for(number) for number in VALUES]
        clear[0] = clear[-1] = None
        layout, _, _, inspect, locked = resolve_scores([clear] * 3)
        self.assertEqual(sorted(layout), list(VALUES))
        self.assertEqual(inspect, [0, 17])
        self.assertFalse(locked)

    def test_review_requires_a_matching_frame_set_and_valid_inventory(self):
        tiles = [f"T{index}" for index in range(18)]
        with scratch_directory(HERE, ".test-") as directory:
            path = directory / "confirm.json"
            path.write_text(json.dumps({"setup_id": "capture-a", "numbers": dict.fromkeys(tiles, 2)}))
            with self.assertRaisesRegex(ValueError, "different setup"):
                confirm_numbers(path, "capture-b", tiles)
            with self.assertRaisesRegex(ValueError, "inventory"):
                confirm_numbers(path, "capture-a", tiles)


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class SetupCliTests(unittest.TestCase):
    script = HERE / "setup_board.py"

    def make_frames(self, folder):
        from PIL import Image, ImageDraw, ImageFont

        # Generic numbers and dots on a synthetic tile layout. The fixture makes
        # no claims about performance on physical pieces or Logitech images.
        coordinates = [tuple([240 + x * 40, 92 + y * 23]) for _, (x, y) in board_grid()[0]]
        terrains = ["fields"] * 4 + ["forest"] * 4 + ["desert"] + ["pasture"] * 4 + ["hills"] * 3 + ["mountains"] * 3
        terrain_colors = {"fields": "#c49a43", "forest": "#49704b", "desert": "#cbb48f", "pasture": "#83a04e",
                          "hills": "#a95939", "mountains": "#6e737a"}
        frames, labels, values = [], {}, iter(VALUES)
        for ((tile_id, _), terrain) in zip(board_grid()[0], terrains):
            if terrain != "desert":
                labels[tile_id] = {"number": next(values)}
        for index in range(3):
            image = Image.new("RGB", (480, 480), "#426895")
            draw = ImageDraw.Draw(image)
            for (x, y), terrain, (tile_id, _) in zip(coordinates, terrains, board_grid()[0]):
                vertices = [(x, y-45), (x+39, y-23), (x+39, y+23), (x, y+45), (x-39, y+23), (x-39, y-23)]
                draw.polygon(vertices, fill=terrain_colors[terrain], outline="#302821", width=2)
                if terrain == "desert":
                    continue
                number = labels[tile_id]["number"]
                token = Image.new("RGB", (39, 39), "#d9c69c")
                detail = ImageDraw.Draw(token)
                detail.text((19, 17), str(number), anchor="mm", fill="#282019", font=ImageFont.load_default(size=12))
                pips = 6 - abs(7 - number)
                for pip in range(pips):
                    px = 19 - (pips-1) * 1.6 + pip * 3.2
                    detail.ellipse((px-0.7, 24, px+0.7, 25.4), fill="#403021")
                token = token.rotate(index * 10, fillcolor="#d9c69c")
                mask = Image.new("L", token.size)
                ImageDraw.Draw(mask).ellipse((1, 1, 37, 37), fill=255)
                image.paste(token, (x-19, y-19), mask)
            path = folder / f"setup-{index}.png"
            image.save(path)
            frames.append(path)
        geometry = folder / "geometry.json"
        geometry.write_text(json.dumps({"board_id": "synthetic-setup", "reference_image": frames[0].name,
                                        "reference_centers": coordinates, "reference_bounds": [39, 43, 441, 417],
                                        "tiles": [[terrain, None] for terrain in terrains]}))
        annotations = folder / "labels.json"
        annotations.write_text(json.dumps(labels))
        return geometry, annotations, frames, coordinates, labels

    def test_burst_builds_a_locked_calibration_and_play_preserves_numbers(self):
        from PIL import Image, ImageDraw

        with scratch_directory(HERE, ".test-") as folder:
            geometry, labels, frames, coordinates, expected = self.make_frames(folder)
            templates, output = folder / "templates.json", folder / "calibration.json"
            base = [sys.executable, "-B", str(self.script)]
            subprocess.run([*base, "templates", "--geometry", str(geometry), "--labels", str(labels),
                            "--frame", str(frames[0]), "--output", str(templates)], check=True, capture_output=True)
            command = [*base, "resolve", "--geometry", str(geometry), "--templates", str(templates),
                       "--output", str(output)]
            for frame in frames:
                command.extend(["--frame", str(frame)])
            result = subprocess.run(command, capture_output=True, text=True)
            proposal = json.loads(output.with_suffix(".proposal.json").read_text())
            self.assertEqual(result.returncode, 0, (result.stderr, proposal["review_tiles"], proposal["numbers"]))
            self.assertEqual(proposal["numbers"], {key: label["number"] for key, label in expected.items()})
            locked = json.loads(output.read_text())
            self.assertTrue(locked["setup_locked"])
            self.assertTrue((folder / locked["reference_image"]).is_file())
            self.assertEqual(len(locked["token_sources"]), 18)

            with Image.open(frames[0]) as source:
                image = source.copy()
            x, y = coordinates[0]
            ImageDraw.Draw(image).ellipse((x-17, y-17, x+17, y+17), fill="#333334")
            occupied = io.BytesIO()
            image.save(occupied, format="PNG")
            report = read_board(occupied.getvalue(), locked["reference_bounds"], output)
            self.assertEqual(report["layout_source"], "locked_setup")
            self.assertEqual(report["tiles"][0]["number"], expected["T11"]["number"])

            _, _, edges = board_grid()
            edge_index, (start, finish) = next((index, edge) for index, edge in enumerate(edges, 1)
                                                if edge[0][0] == edge[1][0])
            points = [(240 + x * 40, 92 + y * 23) for x, y in (start, finish)]
            with Image.open(frames[0]) as source:
                image = source.copy()
            (x1, y1), (x2, y2) = points
            ImageDraw.Draw(image).line((x1, y1+5, x2, y2-5), width=7, fill="#1e2b4d")
            current = io.BytesIO()
            image.save(current, format="PNG")
            image.putpixel((0, 0), (50, 60, 70))
            history = io.BytesIO()
            image.save(history, format="PNG")
            with_road = read_board(current.getvalue(), locked["reference_bounds"], output,
                                   history=[(history.getvalue(), locked["reference_bounds"])],
                                   legacy_piece_colors=True)
            by_id = {road["edge_id"]: road for road in with_road["roads"]}
            self.assertTrue(by_id[f"E{edge_index:02d}"]["corroborated"])

            # Identical copies do not count as three setup observations, and the
            # tentative retry must preserve the approved calibration bytes.
            approved = output.read_bytes()
            repeated = command[:-6] + ["--frame", str(frames[0])] * 3
            result = subprocess.run(repeated, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(output.read_bytes(), approved)
            pending_path = output.with_suffix(".proposal.json")
            pending = json.loads(pending_path.read_text())
            self.assertEqual(pending["accepted_frames"], 1)
            self.assertEqual(pending["status"], "needs_review")
            result = subprocess.run([*repeated, "--confirm", str(pending_path)], capture_output=True, text=True)
            # Reviews are separate files so the original evidence can be retained.
            self.assertEqual(result.returncode, 1)
            reviewed = folder / "reviewed.json"
            reviewed.write_text(json.dumps(pending))
            subprocess.run([*repeated, "--confirm", str(reviewed)], check=True, capture_output=True)
            self.assertEqual(set(json.loads(output.read_text())["token_sources"].values()), {"setup_confirmed"})

    def test_flat_glare_and_low_contrast_blur_are_not_readings(self):
        from PIL import Image, ImageDraw, ImageFilter
        from vision.board.layout.tokens import ink_mask

        glossy = Image.new("L", (48, 48), 255)
        self.assertIsNone(ink_mask(glossy))
        patch = Image.new("L", (48, 48), 213)
        ImageDraw.Draw(patch).rectangle((20, 16, 25, 26), fill=30)
        self.assertIsNotNone(ink_mask(patch))
        self.assertIsNone(ink_mask(patch.filter(ImageFilter.GaussianBlur(8))))
