"""Regression checks for shared image storage and model-specific supervision."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vision.labeling.annotations import import_external, import_revision, label_path, revisions, save_review
from vision.labeling.assets import image_path, select_image, selected_image
from vision.labeling.catalog import (
    LEGACY_SET, SCHEMA, MIGRATION, FRAME_ORIGINS, PROPOSALS, GRID_REVIEWS, CROP_WORKFLOWS,
    add_frame, add_source, connect, frame_origins, sha256, status,
)
from vision.labeling.export import export_model
from vision.labeling.predictions import save_predictions
from vision.reporting.artifacts import atomic_write
from vision.tests.test_catalog_runtime import png
from vision.training.runtime import checked_dataset


class ModelWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="catan-model-tests-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.db = connect(self.folder / "catalog.sqlite3")
        self.addCleanup(self.db.close)
        for source in ("a", "b"):
            add_source(self.db, source, f"game-{source}", "local", f"local:{source}",
                       f"Game {source}", "Generated fixture", "Local verification")

    def frame(self, source, color):
        path = png(self.folder / f"{source}-{color[0]}.png", color)
        frame_id = add_frame(self.db, source, path, 22.5)
        with self.db:
            self.db.execute("UPDATE frames SET review='approved' WHERE id=?", (frame_id,))
        return frame_id, path

    def test_two_models_and_two_games_export_only_own_reviewed_revisions(self):
        train, sample = self.frame("a", (30, 20, 10))
        val, _ = self.frame("b", (50, 20, 10))
        suggestion, _ = self.frame("a", (60, 20, 10))
        source_hash = sha256(sample)
        early = save_review(self.db, train, "1 .5 .5 .1 .1", "A", model="yolo26n")
        independent = save_review(self.db, train, "3 .5 .5 .3 .1", "B", model="yolo11n")
        corrected = save_review(self.db, train, "2 .5 .5 .2 .2", "A", model="yolo26n")
        self.assertEqual(len(list((self.folder / "models" / "images").glob("*.png"))), 1)
        self.assertNotEqual(sample, image_path(self.db, selected_image(self.db, train)))
        sample.unlink()
        self.assertEqual(select_image(self.db, train)["sha256"], source_hash)
        empty = save_review(self.db, val, "", "A", allow_empty=True, model="yolo26n")
        single = export_model(self.db, "yolo11n", "single-game")
        self.assertEqual(single["frames"], 1)
        imported = import_revision(self.db, val, "yolo11n", empty, "B")
        image = select_image(self.db, suggestion)
        for model in ("yolo26n", "yolo11n"):
            save_predictions(self.db, suggestion, model, dict(
                image_sha256=image["sha256"], weights_sha256="b" * 64,
                detections_xyxy_conf_class=[[1, 1, 3, 3, 0.87, 0]], class_names={0: "die"}))

        for model, latest, label_class in (("yolo26n", corrected, "2"), ("yolo11n", independent, "3")):
            report = export_model(self.db, model, "version-1")
            dataset = Path(report["dataset"])
            self.assertEqual(checked_dataset(dataset), dataset)
            manifest_path = dataset
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            first, second = manifest["frames"]
            self.assertEqual((first["id"], first["annotation_revision"], first["annotation_set"]), (train, latest, model))
            self.assertEqual((first["path"], first["sha256"]), (str(sample), source_hash))
            self.assertEqual((second["id"], second["reviewed_empty"]), (val, True))
            self.assertEqual(second["source_revision"], empty if model == "yolo11n" else None)
            label = dataset.parent / "labels" / "all" / f"{first['image_id']}.txt"
            exported = label.read_text().split()
            self.assertEqual(exported[0], label_class)
            self.assertEqual(exported, label_path(self.db, train, model).read_text().split())
            label.write_text("0 .5 .5 .1 .1\n")
            with self.assertRaisesRegex(ValueError, "label changed"):
                checked_dataset(dataset)
            label.write_bytes(label_path(self.db, train, model).read_bytes())
            manifest["frames"].append(first)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate image"):
                checked_dataset(dataset)
        self.assertEqual([row["id"] for row in revisions(self.db, train, "yolo26n")], [corrected, early])
        self.assertEqual([row["id"] for row in revisions(self.db, val, "yolo11n")], [imported])

    def test_interrupted_copy_and_review_retry_are_idempotent(self):
        frame_id, path = self.frame("a", (22, 33, 44))

        def interrupted_copy(target, data):
            atomic_write(target, data)
            raise OSError("interrupted after writing the image")

        with patch("vision.labeling.assets.atomic_write", side_effect=interrupted_copy):
            with self.assertRaisesRegex(OSError, "interrupted"):
                select_image(self.db, frame_id)
        self.assertIsNone(selected_image(self.db, frame_id))
        path.unlink()
        select_image(self.db, frame_id)
        with patch("vision.labeling.annotations.atomic_write", side_effect=OSError("interrupted label write")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                save_review(self.db, frame_id, "0 .5 .5 .2 .2", "reviewer", model="yolo26n")
        self.assertFalse(label_path(self.db, frame_id, "yolo26n").exists())
        revision = save_review(self.db, frame_id, "0 .5 .5 .2 .2", "reviewer", model="yolo26n")
        self.assertEqual([row["id"] for row in revisions(self.db, frame_id, "yolo26n")], [revision])
        self.assertTrue(label_path(self.db, frame_id, "yolo26n").is_file())

    def test_external_override_requires_explicit_import(self):
        frame_id, _ = self.frame("a", (20, 30, 40))
        original = save_review(self.db, frame_id, "0 .5 .5 .2 .2", "reviewer", model="yolo26n")
        label = label_path(self.db, frame_id, "yolo26n")
        label.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "external edits"):
            save_review(self.db, frame_id, "0 .5 .5 .3 .3", "reviewer", model="yolo26n")
        with self.assertRaisesRegex(ValueError, "allow-empty"):
            import_external(self.db, frame_id, "yolo26n", "reviewer")
        revised = import_external(self.db, frame_id, "yolo26n", "reviewer", allow_empty=True)
        history = revisions(self.db, frame_id, "yolo26n")
        self.assertEqual([(row["id"], row["reviewed_empty"]) for row in history], [(revised, 1), (original, 0)])

    def test_identical_images_share_one_copy_and_keep_each_origin(self):
        frame_id, image = self.frame("a", (10, 20, 30))
        second = image.with_name("later-crop.png")
        second.write_bytes(image.read_bytes())
        self.assertEqual(add_frame(self.db, "a", second, 77, crop_xyxy=[10, 20, 18, 28]), frame_id)
        origins = frame_origins(self.db, frame_id)
        self.assertEqual([(row["source_seconds"], row["crop_xyxy"]) for row in origins],
                         [(22.5, None), (77, "[10, 20, 18, 28]")])
        image.unlink()
        self.assertTrue(image_path(self.db, select_image(self.db, frame_id)).is_file())

    def test_migrates_populated_and_empty_version_one_catalogs(self):
        for populate in (False, True):
            path = self.folder / f"legacy-{populate}.sqlite3"
            with closing(sqlite3.connect(path)) as legacy:
                legacy.executescript(SCHEMA)
                if populate:
                    source = png(self.folder / "legacy.png", (100, 100, 100))
                    with legacy:
                        legacy.execute("INSERT INTO game_groups VALUES ('game','train')")
                        legacy.execute("INSERT INTO sources VALUES ('legacy','game','local','local:legacy','title','p','r','then')")
                        legacy.execute("INSERT INTO frames(id,source_id,path,sha256,time_basis,review,label_status,created_at) "
                                       "VALUES (42,'legacy',?,?, 'provided','approved','reviewed','then')",
                                       (str(source), sha256(source)))
                        legacy.executemany("INSERT INTO annotation_revisions VALUES (?,42,?,?,?,'then')",
                                           [(11, "0 .5 .5 .2 .2\n", "Lu", "old"), (17, "", "Iz", "cleared")])
            with closing(connect(path)) as migrated:
                self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], 7)
                self.assertEqual([row["name"] for row in migrated.execute("PRAGMA table_info(game_groups)")], ["id"])
                self.assertEqual(status(migrated)["images"], int(populate))
                self.assertEqual(len(revisions(migrated, 42, "yolo11n")), 0)
                history = revisions(migrated, 42, LEGACY_SET)
                if populate:
                    self.assertEqual(migrated.execute("SELECT group_id FROM sources WHERE id='legacy'").fetchone()[0], "game")
                    self.assertEqual([(row["id"], row["reviewer"], row["reviewed_empty"]) for row in history],
                                     [(17, "Iz", 1), (11, "Lu", 0)])
                    self.assertEqual(frame_origins(migrated, 42)[0]["path"], str(source))
                    self.assertEqual(select_image(migrated, 42)["sha256"], sha256(source))
                else:
                    self.assertFalse(history)

    def test_version_six_migration_preserves_game_and_setup_review(self):
        path = self.folder / "version-six.sqlite3"
        source = png(self.folder / "setup.png", (10, 20, 30))
        with closing(sqlite3.connect(path)) as old:
            old.executescript("".join((SCHEMA, MIGRATION, FRAME_ORIGINS, PROPOSALS, GRID_REVIEWS, CROP_WORKFLOWS)))
            with old:
                old.execute("INSERT INTO game_groups VALUES ('game','val')")
                old.execute("INSERT INTO sources VALUES ('source','game','local','local:source','title','p','r','then')")
                old.execute("INSERT INTO frames(id,source_id,path,sha256,time_basis,created_at) "
                            "VALUES (1,'source',?,?,'provided','then')", (str(source), sha256(source)))
                old.execute("INSERT INTO dataset_game_references VALUES ('source','setup-id',NULL)")
                old.execute("INSERT INTO grid_projections VALUES (1,'setup-id','{}')")
                old.execute("INSERT INTO grid_revisions(frame_id,setup_run,labels,reviewer,notes,created_at,workflow) "
                            "VALUES (1,'setup-id','{}','reviewer','','then','number-tokens')")
        with closing(connect(path)) as migrated:
            self.assertEqual(migrated.execute("SELECT group_id FROM sources WHERE id='source'").fetchone()[0], "game")
            self.assertEqual(migrated.execute("SELECT setup_run FROM dataset_game_references").fetchone()[0], "setup-id")
            self.assertEqual(migrated.execute("SELECT setup_run FROM grid_revisions").fetchone()[0], "setup-id")
            self.assertEqual([row["name"] for row in migrated.execute("PRAGMA table_info(game_groups)")], ["id"])
            self.assertFalse(migrated.execute("PRAGMA foreign_key_check").fetchall())
