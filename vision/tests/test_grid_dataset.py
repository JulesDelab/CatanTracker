"""Exercise grid reviews through the Dataset page's HTTP boundary."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode

from PIL import Image

from vision.dataset.catalog import add_frame, add_source, connect, sha256
from vision.dataset.grid import crop_site, projected_sites
from vision.tests.board_sample import BoardSample, encode
from vision.tests.test_visualizer import running_server


def populate(root):
    sample = BoardSample()
    with closing(connect(root / "catalog.sqlite3")) as db:
        for split in ("train", "val"):
            add_source(db, split, split, split, "local", split, "Generated", "synthetic", "tests")
            for name, photo in [("setup", sample.image.copy()), ("play", sample.opening())]:
                if split == "val":
                    photo.putpixel((0, 0), (1, 2, 3))
                path = root / f"{split}-{name}.png"
                path.write_bytes(encode(photo))
                add_frame(db, split, path, width=photo.width, height=photo.height)
        blank = root / "blank.png"
        blank.write_bytes(encode(Image.new("RGB", sample.image.size)))
        add_frame(db, "train", blank)


class GridTests(unittest.TestCase):
    def test_clipping_offsets_and_road_orientation(self):
        board = BoardSample()
        geometry = board.tiles, board.vertices, board.edges
        full = projected_sites(geometry, (0, 0, 620, 620))
        partial = projected_sites(geometry, (105, 80, 520, 500))
        self.assertNotIn("V01", partial)
        self.assertAlmostEqual(partial["T33"]["x"], full["T33"]["x"] - 105)
        self.assertAlmostEqual(partial["T33"]["y"], full["T33"]["y"] - 80)
        for key in ("E01", "E02", "E07"):
            image = board.image.copy()
            board.road(image, key, (255, 0, 0))
            crop = crop_site(image, full[key])
            self.assertTrue(all(crop.getpixel((x, 32))[0] > 235 for x in range(12, 52)))

    def test_review_replay_export_and_replacement(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate(root)
            with running_server(catalog=root / "catalog.sqlite3", workspace=root / "runs") as (_, request):
                catalog = request("/api/dataset/open", {})["id"]
                args = dict(catalog=catalog, model="grid-cnn")
                export = dict(args, version="v1")

                def review(frame, model="grid-cnn"):
                    return request("/api/dataset/review?" + urlencode(dict(args, frame=frame, model=model)))

                def setup(frame):
                    body = dict(args, frame=frame, phase="setup", pipeline="photo-game@2", players=4)
                    preview = request("/api/dataset/marker", body)["preview"]
                    request("/api/dataset/accept-marker", dict(body, id=preview["summary"]["id"]))

                self.assertFalse(review(2)["sites"])
                for frame in (2, 4):
                    setup(frame - 1)
                    self.assertEqual(len(review(frame - 1)["sites"]), 145)
                    data = review(frame)
                    self.assertEqual(len(data["sites"]), 145)
                    labels = {"V01": {"class": "settlement", "color": "blue"}, "E02": {"class": "road"},
                              "T11": {"class": "absent"}, "V02": {"class": "empty"},
                              "V03": {"class": "unknown"}, "E05": {"class": "occluded"}}
                    submission = dict(args, frame=frame, labels=labels, setup=data["setup"], reviewer="QA")
                    with self.assertRaises(HTTPError):
                        request("/api/dataset/labels", submission)
                    request("/api/dataset/suitability", dict(args, frame=frame, decision="approved"))
                    for invalid in ({"V01": {"class": "road"}}, {"T00": {"class": "absent"}},
                                    {"T11": {"class": "robber"}, "T12": {"class": "robber"}}):
                        with self.assertRaises(HTTPError):
                            request("/api/dataset/labels", dict(submission, labels=invalid))
                    saved = request("/api/dataset/labels", submission)
                    self.assertEqual(request("/api/dataset/labels", submission), saved)
                    self.assertEqual(review(frame)["history"][0]["labels"], labels)
                    self.assertFalse(review(frame, "yolo26n")["history"])
                    if frame == 2:
                        with self.assertRaises(HTTPError):
                            request("/api/dataset/export", export)
                self.assertFalse(review(5)["sites"])
                result = request("/api/dataset/export", export)
                self.assertEqual(result["by_split"], dict(train=4, val=4, test=0))
                path = Path(result["dataset"])
                samples = json.loads(path.read_text())["samples"]
                self.assertEqual({x["location"] for x in samples}, {"V01", "V02", "E02", "T11"})
                for row in samples:
                    png = path.parent / row["path"]
                    self.assertEqual(row["sha256"], sha256(png))
                    with Image.open(png) as crop:
                        self.assertEqual(crop.size, (64, 64))
                with self.assertRaises(HTTPError):
                    request("/api/dataset/export", export)
                edited = dict(submission, labels={"V01": {"class": "city"}})
                with self.assertRaises(HTTPError):
                    request("/api/dataset/labels", edited)
                request("/api/dataset/labels", dict(edited, base=saved["revision"]))
                self.assertEqual(len(review(4)["history"]), 2)
                setup(3)
                self.assertNotEqual(review(4)["setup"], submission["setup"])
                with self.assertRaises(HTTPError):
                    request("/api/dataset/labels", submission)
                with self.assertRaises(HTTPError):
                    request("/api/dataset/export", dict(export, version="v2"))
