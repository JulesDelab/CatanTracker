"""Check reusable notebooks and unsplit visualizer dataset archives."""

from contextlib import closing
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
import types
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from zipfile import ZipFile

from PIL import Image

from vision.labeling.annotations import save_review
from vision.labeling.assets import review_image
from vision.labeling.catalog import connect, sha256
from vision.labeling.export import export_model
from vision.labeling.grid import TOKENS, WORKFLOWS
from vision.tests.test_grid_dataset import populate
from vision.tests.test_visualizer import running_server
from vision.training.dataset_zip import prepare_dataset_zip


class ColabTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = self.root / "catalog.sqlite3"
        populate(self.root)

    def notebook(self, model):
        names = {"number-tokens": "01-number-mobilenet.ipynb", "grid-cnn": "02-piece-cnn.ipynb",
                 "yolo26n": "03-piece-yolo26n.ipynb"}
        path = Path(__file__).resolve().parents[1] / "training" / "notebooks" / names[model]
        return json.loads(path.read_text(encoding="utf-8"))

    def start_notebook(self, model, archive):
        book = self.notebook(model)
        google = types.ModuleType("google")
        colab = types.ModuleType("google.colab")
        colab.files = types.SimpleNamespace(upload=lambda: {"dataset.zip": Path(archive).read_bytes()})
        google.colab = colab
        with TemporaryDirectory(dir=self.root) as work, patch.dict(sys.modules, {"google": google, "google.colab": colab}), \
                patch("tempfile.mkdtemp", return_value=work):
            ns = {}
            exec("".join(book["cells"][1]["source"]), ns)
            self.assertEqual(ns["dataset_sha256"], sha256(archive))
            self.assertTrue(all("split" not in row for row in ns["manifest"]["samples"]))
            exec("".join(book["cells"][2]["source"]), ns)
            by_group = {}
            for row in ns["manifest"]["samples"]:
                self.assertEqual(by_group.setdefault(row["group_id"], row["split"]), row["split"])
            self.assertEqual(set(by_group.values()), {"train", "val"})
            return by_group

    def check_bundle(self, result):
        self.assertNotIn("notebook", result)
        self.assertEqual([p.name for p in Path(result["archive"]).parent.iterdir()], [Path(result["archive"]).name])
        with ZipFile(result["archive"]) as archive:
            meta = json.loads(archive.read("manifest.json"))
            self.assertNotIn("reviewer", str(meta))
            for item in meta["samples"]:
                self.assertNotIn("split", item)
                self.assertIn(item["path"], archive.namelist())
        self.assertEqual(result["examples"], len(meta["samples"]))
        self.start_notebook(meta["model"], result["archive"])
        return meta

    def test_token_and_piece_datasets_export_independent_histories(self):
        datasets = self.root / "datasets"
        with running_server(workspace=self.root / "runs", datasets_root=datasets) as (_, request):
            def dataset(name, model, task, target):
                folder = datasets / name
                opened = request("/api/dataset/folder", {"name": name, "create": True,
                                 "selection": {"task": task, "targets": [target]}})
                populate(self.root, dataset=folder)
                return dict(catalog=opened["id"], model=model, pipeline="photo-game@2", players=4)

            def setup(args, frame):
                body = dict(args, frame=frame, phase="setup")
                marker = request("/api/dataset/marker", body)["preview"]["summary"]["id"]
                request("/api/dataset/accept-marker", dict(body, id=marker))
                request("/api/dataset/suitability", dict(body, decision="approved"))
                return dict(body, setup=marker, reviewer="private reviewer")

            args = dataset("numbers", TOKENS, "number", "number_token")
            grid = dataset("robber", "grid-cnn", "tile", "robber")
            for frame in (1, 3):
                submit = setup(args, frame)
                body = dict(args, frame=frame)
                data = request("/api/dataset/review?" + urlencode(body))
                self.assertEqual(len(data["sites"]), 19)
                self.assertEqual({s["head"] for s in data["sites"].values()}, {"number"})
                for invalid in ("7", "city", "13", 5):
                    with self.assertRaises(HTTPError):
                        request("/api/dataset/labels", dict(submit, labels={"T11": {"class": invalid}}))
                classes = WORKFLOWS[TOKENS]["heads"]["number"] + ["unknown", "occluded", "no_token"]
                labels = {key: {"class": cls} for key, cls in zip(data["sites"], classes)}
                request("/api/dataset/labels", dict(submit, labels=labels))
                grid_review = dict(grid, frame=frame)
                grid_submit = setup(grid, frame)
                self.assertFalse(request("/api/dataset/review?" + urlencode(grid_review))["history"])
                request("/api/dataset/labels", dict(grid_submit, labels={"T11": {"class": "absent"}}))
                self.assertEqual(request("/api/dataset/review?" + urlencode(body))["history"][0]["labels"], labels)
            tokens = request("/api/dataset/export", dict(catalog=args["catalog"], model=args["model"], version="v1"))
            self.assertEqual(tokens["examples"], 20)
            self.assertEqual(tokens["games"], 2)
            manifest = self.check_bundle(tokens)
            self.assertTrue(all("number_status" in r["template"] for r in manifest["samples"]))
            pieces = request("/api/dataset/export", dict(catalog=grid["catalog"], model=grid["model"], version="v1"))
            self.assertEqual(len(self.check_bundle(pieces)["samples"]), 2)
            self.assertIn("tile missing reviewed classes", pieces["readiness"][-1])

    def test_yolo_bundle_includes_all_reviewed_images_and_hides_local_paths(self):
        with closing(connect(self.catalog)) as db:
            from vision.labeling.catalog import add_source, add_frame
            add_source(db, "holdout", "holdout", "local", "holdout", "Example", "fixture", "test")
            path = self.root / "held-out.png"
            Image.new("RGB", (50, 50), "red").save(path)
            holdout = add_frame(db, "holdout", path)
            for frame in (1, 3, holdout):
                review_image(db, frame, "approved", "")
                save_review(db, frame, "1 .4 .4 .2 .2", "QA", model="yolo26n")
            export = export_model(db, "yolo26n", "v1")
            result = prepare_dataset_zip(Path(export["dataset"]).parent)
        manifest = self.check_bundle(result)
        self.assertEqual(len(manifest["samples"]), 3)
        self.assertNotIn("origins", str(manifest))
        with ZipFile(result["archive"]) as bundle:
            self.assertEqual(sum(name.startswith("labels/") for name in bundle.namelist()), 3)
        with self.assertRaisesRegex(ValueError, "Expected number-tokens"):
            self.start_notebook("number-tokens", result["archive"])
        altered = self.root / "altered.zip"
        with ZipFile(result["archive"]) as original, ZipFile(altered, "w") as changed:
            for name in original.namelist():
                data = original.read(name)
                changed.writestr(name, b"changed" if name == manifest["samples"][0]["path"] else data)
        with self.assertRaisesRegex(ValueError, "image is missing or has changed"):
            self.start_notebook("yolo26n", altered)

    def test_notebooks_cover_the_three_requested_models(self):
        folder = Path(__file__).resolve().parents[1] / "training" / "notebooks"
        self.assertEqual(len(list(folder.glob("*.ipynb"))), 3)
        for model, marker in (("number-tokens", "mobilenet_v3_small"),
                              ("grid-cnn", "class GridCNN"),
                              ("yolo26n", "detector.train")):
            with self.subTest(model=model):
                book = self.notebook(model)
                code = "\n".join("".join(cell["source"]) for cell in book["cells"]
                                 if cell["cell_type"] == "code")
                for cell in book["cells"]:
                    if cell["cell_type"] == "code":
                        compile("".join(cell["source"]), "training.ipynb", "exec")
                self.assertIn(marker, code)
                self.assertIn("files.download", code)
                self.assertNotIn("EXPECTED_SHA256", code)
                self.assertNotIn("tesseract", code.lower())

    def test_local_runtime_has_no_training_command(self):
        from vision.training.runtime import main

        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            main(["train"])
        self.assertNotEqual(error.exception.code, 0)
