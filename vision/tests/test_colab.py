"""Run the Dataset routes and generated notebooks against small, local fixtures."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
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
from vision.training.colab import prepare_colab


class ColabTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = self.root / "catalog.sqlite3"
        populate(self.root)

    def check_bundle(self, result):
        book = json.loads(Path(result["notebook"]).read_text(encoding="utf-8"))
        cells = ["".join(cell["source"]) for cell in book["cells"] if cell["cell_type"] == "code"]
        for cell in cells:
            compile(cell, "training.ipynb", "exec")
        self.assertIn(sha256(result["archive"]), cells[0])
        with ZipFile(result["archive"]) as archive:
            self.assertFalse(any("test/" in path for path in archive.namelist()))
            meta = json.loads(archive.read("manifest.json"))
            self.assertNotIn("reviewer", str(meta))
            self.assertEqual({r["split"] for r in meta["samples"]}, {"train", "val"})
            for item in meta["samples"]:
                self.assertIn(item["path"], archive.namelist())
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
            tokens = request("/api/dataset/export", dict(args, version="v1", colab=True))
            self.assertEqual(tokens["by_split"], dict(train=10, val=10, test=0))
            self.assertIn("number ready", tokens["readiness"][0])
            manifest = self.check_bundle(tokens)
            self.assertTrue(all("number_status" in r["template"] for r in manifest["samples"]))
            pieces = request("/api/dataset/export", dict(grid, version="v1", colab=True))
            self.assertEqual(len(self.check_bundle(pieces)["samples"]), 2)
            self.assertIn("tile skipped", pieces["readiness"][-1])

    def test_yolo_bundle_omits_test_images_and_local_paths(self):
        with closing(connect(self.catalog)) as db:
            from vision.labeling.catalog import add_source, add_frame
            add_source(db, "holdout", "holdout", "test", "local", "holdout", "Example", "fixture", "test")
            path = self.root / "held-out.png"
            Image.new("RGB", (50, 50), "red").save(path)
            holdout = add_frame(db, "holdout", path)
            for frame in (1, 3, holdout):
                review_image(db, frame, "approved", "")
                save_review(db, frame, "1 .4 .4 .2 .2", "QA", model="yolo26n")
            export = export_model(db, "yolo26n", "v1")
            result = prepare_colab(Path(export["dataset"]).parent)
        manifest = self.check_bundle(result)
        self.assertEqual(len(manifest["samples"]), 2)
        self.assertNotIn("origins", str(manifest))
        with ZipFile(result["archive"]) as bundle:
            self.assertEqual(sum(name.startswith("labels/") for name in bundle.namelist()), 2)

    def test_one_cpu_epoch_per_crop_workflow_without_downloads(self):
        try:
            from vision.training import crops
        except ImportError:
            self.skipTest("Optional PyTorch and torchvision runtime unavailable")
        torch = crops.torch
        self.addCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)
        for model, workflow in WORKFLOWS.items():
            rows = []
            for head, classes in workflow["heads"].items():
                for split in ("train", "val"):
                    for index, cls in enumerate(classes):
                        path = f"{head}-{split}-{cls}.png"
                        Image.new("RGB", (64, 64), (index * 20, 30, 40)).save(self.root / path)
                        rows.append({"path": path, "class": cls, "head": head, "group_id": split,
                                     "location": "T12", "split": split, "template": {}})
            manifest = dict(samples=rows, model=model, heads=workflow["heads"], size=64)
            (self.root / "manifest.json").write_text(json.dumps(manifest))
            output = self.root / model
            with patch.object(torch.cuda, "is_available", return_value=False):
                result = crops.train_crops(self.root, output, epochs=1)
            checkpoint = torch.load(output / "best.pt", map_location="cpu", weights_only=True)
            crops.build_model(checkpoint["heads"]).load_state_dict(checkpoint["state_dict"])
            self.assertEqual(result["heads"], workflow["heads"])
            if model == TOKENS:
                self.assertEqual(result["validation"]["number"]["template"]["unknown"], 10)
                with patch.object(crops.subprocess, "run") as run:
                    run.return_value.stdout = b"level\ttext\tconf\n5\t12\t94\n"
                    self.assertEqual(crops.ocr_number(self.root / path, classes, .5), ("12", .94))
                    run.return_value.stdout = b"level\ttext\tconf\n5\t7\t99\n"
                    self.assertIsNone(crops.ocr_number(self.root / path, classes, .5)[0])
