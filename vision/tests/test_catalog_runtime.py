"""Catalog and runner tests use tiny generated fixtures, never downloaded footage or weights."""
import argparse
import copy
import json
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from vision.dataset import catalog as lab
from vision.dataset.annotations import annotate, parse_yolo
from vision.dataset.export import export_dataset
from vision.training import runtime


def png(path, color):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = b"".join(b"\0" + bytes(color) * 8 for _ in range(8))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="catan-lab-tests-")
        self.root = Path(self.temp.name).resolve()
        self.temp_root = Path(tempfile.gettempdir()).resolve()
        self.assertTrue(self.root.is_relative_to(self.temp_root))
        self.db = lab.connect(self.root / "catalog.sqlite3")
        for sid, split in (("a", "train"), ("b", "val"), ("c", "test")):
            lab.add_source(self.db, sid, f"game-{sid}", split, "local", f"local:{sid}",
                           f"Game {sid}", "Generated test fixture", "Local synthetic test only")

    def tearDown(self):
        self.db.close()
        # Check the resolved deletion target before TemporaryDirectory recursively cleans up on Windows.
        self.assertTrue(self.root.is_relative_to(self.temp_root))
        self.assertTrue(self.root.name.startswith("catan-lab-tests-"))
        self.temp.cleanup()

    def frame(self, sid="a", color=(255, 0, 0), approved=True):
        path = png(self.root / f"{sid}_{color[0]}_{color[1]}_{color[2]}.png", color)
        fid = lab.add_frame(self.db, sid, path)
        if approved:
            with self.db:
                self.db.execute("UPDATE frames SET review='approved' WHERE id=?", (fid,))
        return fid, path

    def labels(self, fid, text="1 .5 .5 .2 .2\n", **kwargs):
        path = self.root / f"label-{fid}.txt"
        path.write_text(text, encoding="utf-8")
        annotate(self.db, fid, path, "test-reviewer", **kwargs)

    def dataset(self):
        train, _ = self.frame("a", (255, 0, 0))
        val, _ = self.frame("b", (0, 255, 0))
        self.labels(train)
        self.labels(val)
        output = self.root / "dataset-v1"
        export_dataset(self.db, output)
        return output

    def test_seed_is_idempotent_and_never_acquires_media(self):
        lab.seed(self.db)
        lab.seed(self.db)
        state = lab.status(self.db)
        self.assertEqual(len(state["sources"]), 5)
        self.assertEqual(state["media"], 0)
        self.assertEqual(state["images"], 0)
        self.assertEqual(state["experiments"], 0)

    def test_same_game_cannot_cross_splits(self):
        with self.assertRaisesRegex(ValueError, "split leakage"):
            lab.add_source(self.db, "alternate", "game-a", "val", "local", "other", "Other", "p", "r")
        self.assertFalse(self.db.execute("SELECT 1 FROM sources WHERE id='alternate'").fetchone())

    def test_youtube_timestamp_variants_cannot_cross_splits(self):
        lab.add_source(self.db, "yt1", "youtube-game", "train", "youtube",
                       "https://youtube.com/watch?v=rBDWzpjFyjs&t=123", "Test", "p", "r")
        with self.assertRaises(sqlite3.IntegrityError):
            lab.add_source(self.db, "yt2", "another-group", "val", "youtube",
                           "https://www.youtube.com/watch?v=rBDWzpjFyjs", "Test", "p", "r")
        self.assertFalse(self.db.execute("SELECT 1 FROM game_groups WHERE id='another-group'").fetchone())

    def test_media_retries_and_origin_conflicts(self):
        video = self.root / "clip.mp4"
        video.write_bytes(b"test-only-not-a-real-video")
        mid = lab.add_media(self.db, "a", video, 100)
        self.assertEqual(lab.add_media(self.db, "a", video, 100), mid)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            lab.add_media(self.db, "a", video, 101)

    def test_frame_dedup_and_cross_group_leakage(self):
        fid, path = self.frame()
        self.assertEqual(lab.add_frame(self.db, "a", path), fid)
        copy_path = self.root / "duplicate.png"
        copy_path.write_bytes(path.read_bytes())
        with self.assertRaisesRegex(ValueError, "leakage"):
            lab.add_frame(self.db, "b", copy_path)

    def test_frame_media_provenance_must_match(self):
        video = self.root / "clip.mp4"
        video.write_bytes(b"test-only")
        mid = lab.add_media(self.db, "a", video)
        image = png(self.root / "image.png", (0, 0, 10))
        with self.assertRaisesRegex(ValueError, "same source"):
            lab.add_frame(self.db, "b", image, media_id=mid)

    def test_label_validation_rejects_bad_boxes(self):
        for text in ("7 .5 .5 .1 .1", "0 nan .5 .1 .1", "0 .01 .5 .2 .2", "0 .5 .5 0 .2",
                     "0 .5 .5 .2 .2 .9", "x .5 .5 .2 .2", "0 inf .5 .1 .1"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_yolo(text)
        self.assertEqual(len(parse_yolo("0 .5 .5 1 1")), 1)

    def test_image_must_be_approved_before_labels(self):
        fid, _ = self.frame(approved=False)
        with self.assertRaisesRegex(ValueError, "Approve"):
            self.labels(fid)

    def test_negative_images_require_explicit_review(self):
        fid, _ = self.frame()
        with self.assertRaisesRegex(ValueError, "allow-empty"):
            self.labels(fid, "")
        self.labels(fid, "", allow_empty=True)
        self.assertEqual(self.db.execute("SELECT label_status FROM frames WHERE id=?", (fid,)).fetchone()[0], "reviewed")

    def test_export_uses_latest_revision_and_excludes_unlabelled_images(self):
        train, _ = self.frame("a", (1, 0, 0))
        val, _ = self.frame("b", (0, 1, 0))
        self.frame("a", (0, 0, 1))
        self.labels(train)
        self.labels(train, "2 .5 .5 .4 .4")
        self.labels(val, "", allow_empty=True)
        output = self.root / "dataset"
        result = export_dataset(self.db, output)
        self.assertEqual(result["frames"], 2)
        self.assertTrue((output / "labels" / "train" / f"frame_{train:08d}.txt").read_text().startswith("2 "))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM annotation_revisions WHERE frame_id=?", (train,)).fetchone()[0], 2)
        self.assertEqual(runtime.checked_dataset(output / "data.yaml"), output / "data.yaml")
        with self.assertRaisesRegex(ValueError, "already exists"):
            export_dataset(self.db, output)

    def test_export_requires_independent_reviewed_validation_data(self):
        train, _ = self.frame()
        self.labels(train)
        with self.assertRaisesRegex(ValueError, "val images"):
            export_dataset(self.db, self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())

    def test_modified_input_is_rejected(self):
        fid, path = self.frame()
        png(path, (0, 0, 50))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.labels(fid)

    def test_export_detects_label_tampering(self):
        output = self.dataset()
        label = next((output / "labels" / "train").glob("*.txt"))
        label.write_text("0 .5 .5 .1 .1", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "label changed"):
            runtime.checked_dataset(output / "data.yaml")

    def test_export_rejects_unmanifested_files(self):
        output = self.dataset()
        png(output / "images" / "train" / "unreviewed.png", (50, 50, 50))
        with self.assertRaisesRegex(ValueError, "unmanifested"):
            runtime.checked_dataset(output / "data.yaml")

    def test_export_allows_only_known_generated_label_caches(self):
        output = self.dataset()
        (output / "labels" / "train.cache").write_bytes(b"simulated-generated-cache")
        self.assertEqual(runtime.checked_dataset(output / "data.yaml"), output / "data.yaml")
        (output / "labels" / "unknown.cache").write_bytes(b"not-a-known-cache")
        with self.assertRaisesRegex(ValueError, "unmanifested"):
            runtime.checked_dataset(output / "data.yaml")

    def test_job_manifest_uses_only_approved_requested_split(self):
        self.frame("a", (1, 0, 0))
        val, _ = self.frame("b", (0, 1, 0))
        self.frame("b", (0, 0, 1), approved=False)
        weights = self.root / "fake-local-weights.pt"
        weights.write_bytes(b"test-only-never-loaded")
        config = json.loads((runtime.MODEL_ROOT / "experiment.json").read_text())
        config["models"] = [str(weights), str(self.root / "missing.pt")]
        jobs, missing, images = runtime.make_jobs(self.db, config, "val", 30)
        self.assertEqual([x["frame_id"] for x in images], [val])
        self.assertEqual(len(jobs), 6)
        self.assertEqual(len(missing), 1)

    def test_dry_run_does_not_invent_measurements(self):
        config = json.loads((runtime.MODEL_ROOT / "experiment.json").read_text())
        config["models"] = [str(self.root / "absent.pt")]
        config_path = self.root / "experiment.json"
        config_path.write_text(json.dumps(config))
        args = argparse.Namespace(config=config_path, split="val", image_limit=30, output=self.root / "readiness.json", dry_run=True)
        result = runtime.benchmark(self.db, args)
        self.assertEqual(result["status"], "waiting_for_local_inputs")
        self.assertEqual(result["results"], [])
        self.assertEqual(lab.status(self.db)["experiments"], 0)


class RuntimeTests(unittest.TestCase):
    def test_absent_weights_fail_before_importing_runtime(self):
        with patch.object(runtime, "require_modules") as imports:
            with self.assertRaises(FileNotFoundError):
                runtime.load_model(lab.ROOT / "models" / "no-model.pt", "cpu", 4)
            imports.assert_not_called()

    def test_invalid_config_is_rejected(self):
        baseline = json.loads((runtime.MODEL_ROOT / "experiment.json").read_text())
        runtime.validate_config(baseline)
        for key, value in (("batch", 4), ("precision", "float16"), ("image_sizes", [321]),
                           ("warmup", 0), ("iterations", 1.5), ("devices", ["cuda:0"]),
                           ("confidence", float("nan")), ("models", [])):
            cfg = copy.deepcopy(baseline)
            cfg[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                runtime.validate_config(cfg)

    def test_timing_summary(self):
        result = runtime.summary([1, 2, 3, 4, 5])
        self.assertEqual(result["mean"], 3)
        self.assertEqual(result["p50"], 3)
        self.assertAlmostEqual(result["p95"], 4.8)

    def test_sampling_bad_interval_fails_without_opencv(self):
        args = argparse.Namespace(every_seconds=0)
        with self.assertRaisesRegex(ValueError, "positive"):
            runtime.sample_video(None, args, None)

    def test_offline_runtime_rejects_python_ip_connections(self):
        code = ("import socket; from vision.training.runtime import offline; offline(); "
                "s=socket.socket(); "
                "\ntry:\n s.connect(('127.0.0.1', 9))\nexcept RuntimeError as e:\n print(e)\nelse:\n raise AssertionError('network guard failed')")
        process = subprocess.run([sys.executable, "-c", code], cwd=lab.ROOT.parent,
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Network disabled", process.stdout)


if __name__ == "__main__":
    unittest.main()
