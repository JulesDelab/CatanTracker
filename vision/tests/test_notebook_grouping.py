"""Check that number setups and piece games stay together during notebook splitting."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from vision.labeling.catalog import sha256
from vision.training.dataset_zip import prepare_dataset_zip


NOTEBOOKS = Path(__file__).resolve().parents[1] / "training" / "notebooks"


def split_with_notebook(name, manifest, root):
    book = json.loads((NOTEBOOKS / name).read_text(encoding="utf-8"))
    scope = {"manifest": manifest, "root": root, "TRAIN_PERCENT": 80, "SPLIT_SEED": 42, "json": json}
    exec(compile("".join(book["cells"][2]["source"]), name, "exec"), scope)
    return scope["assignments"]


class NotebookGroupingTests(unittest.TestCase):
    def test_number_zip_and_notebook_group_by_setup(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            samples = []
            for index, (game, setup) in enumerate((('g1', 'a'), ('g1', 'a'), ('g1', 'b'),
                                                   ('g1', 'c'), ('g2', 'c'))):
                image = root / f"{index}.png"
                image.write_bytes(f"sample-{index}".encode())
                samples.append({"path": image.name, "sha256": sha256(image), "group_id": game,
                                "setup_run": setup, "head": "number", "class": "2", "location": "T11"})
            (root / "manifest.json").write_text(json.dumps({"model": "number-tokens", "heads": {"number": ["2"]},
                                                            "samples": samples}), encoding="utf-8")
            result = prepare_dataset_zip(root)
            with ZipFile(result["archive"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len({row["setup_id"] for row in manifest["samples"]}), 3)
            split_with_notebook("01-number-mobilenet.ipynb", manifest, root)
            splits = {}
            for row in manifest["samples"]:
                splits.setdefault(row["setup_id"], set()).add(row["split"])
            self.assertTrue(all(len(values) == 1 for values in splits.values()))
            self.assertEqual(len({row["split"] for row in manifest["samples"] if row["group_id"] == 0}), 2)

    def test_piece_notebooks_group_by_game(self):
        with TemporaryDirectory() as directory:
            for name in ("02-piece-cnn.ipynb", "03-piece-yolo26n.ipynb"):
                with self.subTest(notebook=name):
                    rows = [{"group_id": 0}, {"group_id": 0}, {"group_id": 1}]
                    split_with_notebook(name, {"samples": rows}, Path(directory))
                    self.assertEqual(rows[0]["split"], rows[1]["split"])
                    self.assertNotEqual(rows[0]["split"], rows[2]["split"])
