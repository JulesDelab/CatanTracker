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


class BoardImportTests(unittest.TestCase):
    def test_direct_files_and_reviews(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset = root / "datasets" / "pieces"
            with running_server(workspace=root / "runs", datasets_root=dataset.parent) as (_, request):
                opened = request("/api/dataset/folder", {"name": dataset.name, "create": True,
                                 "selection": {"task": "boxes", "targets": ["settlement"]}})
                catalog = opened["id"]
                folder = Path(opened["contents"]["board_folder"])

                def upload(blob, **options):
                    return request("/api/dataset/upload?" + urlencode(dict(catalog=catalog, **options)), blob)

                def labels():
                    with (dataset / "labels.csv").open(encoding="utf-8-sig", newline="") as stream:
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
                    request("/api/dataset/labels", dict(body, model="yolo26n", text="0 .5 .4 .2 .3"))
                csv_file = request("/api/dataset/csv", dict(catalog=catalog))["file"]
                self.assertEqual(Path(csv_file), dataset / "labels.csv")
                [row] = [r for r in labels() if r["filename"] == "000001.png"]
                self.assertEqual((row["class"], row["class_id"], row["cx_norm"]), ("settlement", "0", "0.5"))
                with self.assertRaises(HTTPError) as split_error:
                    request("/api/dataset/export", dict(catalog=catalog, model="yolo26n", version="test1",
                                                        train_percent=60))
                self.assertEqual(split_error.exception.code, 400)
                export = request("/api/dataset/export", dict(catalog=catalog, model="yolo26n", version="test1"))
                self.assertEqual(Path(export["archive"]), dataset / "exports" / "yolo26n" / "test1" / "yolo26n-test1.zip")
                with ZipFile(export["archive"]) as bundle:
                    meta = json.loads(bundle.read("manifest.json"))
                    samples = meta["samples"]
                    self.assertEqual(len(samples), 6)
                    self.assertTrue(all("split" not in r for r in samples))
                    self.assertEqual(len({r["group_id"] for r in samples}), 5)
                notebook = Path(__file__).resolve().parents[1] / "training/notebooks/03-piece-yolo26n.ipynb"
                cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
                scratch = root / "split"
                scratch.mkdir()
                ns = dict(manifest=meta, root=scratch, TRAIN_PERCENT=80, SPLIT_SEED=6, json=json)
                exec("".join(cells[2]["source"]), ns)
                self.assertEqual(list(ns["assignments"].values()).count("train"), 4)
                paths = ns["detector_lists"](scratch, scratch, samples)
                for name, path in paths.items():
                    self.assertEqual(Path(path).read_text().splitlines(),
                                     [str(scratch / r["path"]) for r in samples if r["split"] == name])
                self.assertTrue(all("split" not in f for f in request("/api/dataset?catalog=" + catalog)["frames"]))
