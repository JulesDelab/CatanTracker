"""Exercise direct board uploads, CSV refresh and per-run game splits without downloads."""

import csv
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from zipfile import ZipFile

from vision.tests.board_sample import BoardSample, encode
from vision.tests.test_visualizer import running_server
from vision.training.split import assign_games, detector_lists


class BoardImportTests(unittest.TestCase):
    def test_direct_files_and_reviews(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with running_server(catalog=root / "catalog.sqlite3", workspace=root / "runs") as (_, request):
                opened = request("/api/dataset/open", {"create": True})
                catalog = opened["id"]
                folder = Path(opened["contents"]["board_folder"])

                def upload(blob, **options):
                    return request("/api/dataset/upload?" + urlencode(dict(catalog=catalog, **options)), blob)

                def labels():
                    with (folder / "labels.csv").open(encoding="utf-8-sig", newline="") as stream:
                        return list(csv.DictReader(stream))

                board = BoardSample()
                with self.assertRaises(HTTPError):
                    upload(b"bad data", game="bad")
                first = upload(encode(board.image), game="Friday, 1")
                self.assertEqual(first["filename"], "000001.png")
                self.assertEqual((folder / first["filename"]).read_bytes(), encode(board.image))
                self.assertTrue(upload(encode(board.image), source=first["source"])["duplicate"])
                with self.assertRaises(HTTPError):
                    upload(encode(board.image), game="another")
                jpeg = BytesIO()
                board.opening().save(jpeg, format="JPEG")
                self.assertEqual(upload(jpeg.getvalue(), source=first["source"])["filename"], "000002.jpg")
                self.assertEqual([row["game"] for row in labels()], ["Friday, 1"] * 2)
                self.assertFalse(labels()[0]["class"])
                for index in range(4):
                    frame = board.image.copy()
                    frame.putpixel((0, 0), (index, 4, 3))
                    upload(encode(frame), game=f"game {index}")
                frames = request("/api/dataset?catalog=" + catalog)["frames"]
                self.assertEqual(len(frames), 6)
                self.assertEqual(frames[1]["board_file"], "000002.jpg")
                for frame in frames:
                    body = dict(catalog=catalog, frame=frame["id"], reviewer="QA")
                    request("/api/dataset/suitability", dict(body, decision="approved"))
                    request("/api/dataset/labels", dict(body, model="yolo26n", text="1 .5 .4 .2 .3"))
                    if frame["id"] == 2:
                        continue
                    setup = request("/api/dataset/marker", dict(body, phase="setup", players=4,
                                    pipeline="photo-game@2"))["preview"]["summary"]["id"]
                    request("/api/dataset/accept-marker", dict(body, id=setup))
                    for model, key, cls in [("grid-cnn", "V01", "empty"), ("number-tokens", "T11", "6")]:
                        args = dict(catalog=catalog, frame=frame["id"], model=model)
                        request("/api/dataset/review?" + urlencode(args))
                        item = dict(body, model=model, setup=setup, labels={key: {"class": "unknown"}})
                        old = request("/api/dataset/labels", item)
                        request("/api/dataset/labels", dict(item, base=old["revision"], labels={key: {"class": cls}}))
                rows = [r for r in labels() if r["filename"] == "000001.png"]
                self.assertEqual({r["class"] for r in rows}, {"empty", "6", "settlement"})
                self.assertEqual(len(rows), 3)
                self.assertEqual(rows[-1]["cx_norm"], "0.5")
                for model in ("grid-cnn", "number-tokens", "yolo26n"):
                    export = request("/api/dataset/export", dict(catalog=catalog, model=model, version="test1",
                                     train_percent=60, split_seed=6, colab=True))
                    with ZipFile(export["archive"]) as bundle:
                        meta = json.loads(bundle.read("manifest.json"))
                        samples = meta["samples"]
                        self.assertEqual(len({r["group_id"] for r in samples if r["split"] == "train"}), 3)
                    cells = json.loads(Path(export["notebook"]).read_text(encoding="utf-8"))["cells"]
                    self.assertIn("TRAIN_PERCENT = 60", "".join(cells[1]["source"]))
                    scratch = root / model
                    scratch.mkdir()
                    ns = dict(manifest=meta, root=scratch, TRAIN_PERCENT=80, SPLIT_SEED=6, json=json)
                    exec("".join(cells[2]["source"]), ns)
                    self.assertEqual(list(ns["assignments"].values()).count("train"), 4)
                    if model == "yolo26n":
                        paths = detector_lists(scratch, scratch, samples)
                        for name, path in paths.items():
                            self.assertEqual(Path(path).read_text().splitlines(),
                                             [str(scratch / r["path"]) for r in samples if r["split"] == name])
                self.assertTrue(all(f["split"] == "train" for f in request("/api/dataset?catalog=" + catalog)["frames"]))

    def test_split_validation_and_holdout(self):
        rows = [dict(group_id=i, split="train") for i in [3, 3, 5, 7, 8]]
        rows.append(dict(group_id=10, split="test"))
        for value in (0, 100, True, 0.8):
            with self.assertRaises(ValueError):
                assign_games(rows, value)
        with self.assertRaises(ValueError):
            assign_games(rows[:2], 80)
        assigned = assign_games(rows, 50, 18)
        self.assertEqual(assigned, assign_games(rows[::-1], 50, 18))
        self.assertEqual(assigned[10], "test")
        self.assertEqual(rows[0]["split"], rows[1]["split"])
        self.assertEqual(list(assigned.values()).count("val"), 2)
