import json
from pathlib import Path
import unittest
from unittest.mock import patch

from vision.reporting import artifacts as run_artifacts


class RunRefreshTests(unittest.TestCase):
    here = Path(__file__).resolve().parents[1]

    def test_success_replaces_old_outputs_but_keeps_other_files(self):
        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            staging, destination = root / "staging", root / "current"
            staging.mkdir()
            destination.mkdir()
            for name, text in [("retired.html", "old"), ("game.json", "previous"), ("notes.txt", "mine")]:
                (destination / name).write_text(text)
            (staging / "game.json").write_text("valid")
            run_artifacts.publish_run_set(staging, destination, root, {"game.json"}, {"retired.html"})
            self.assertFalse((destination / "retired.html").exists())
            self.assertEqual((destination / "game.json").read_text(), "valid")
            self.assertEqual((destination / "notes.txt").read_text(), "mine")
            manifest = json.loads((destination / "manifest.json").read_text())
            self.assertEqual(manifest["pipeline_version"], run_artifacts.pipeline_version())

    def test_incomplete_or_failed_refresh_keeps_previous_outputs(self):
        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            staging, destination = root / "staging", root / "current"
            staging.mkdir()
            destination.mkdir()
            (destination / "game.json").write_text("previous")
            (destination / "old.html").write_text("previous preview")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                run_artifacts.publish_run_set(staging, destination, root, {"game.json"}, {"old.html"})
            (staging / "game.json").write_text("new")
            actual_replace = run_artifacts.os.replace

            def fail_publish(source, target):
                if source == staging / "manifest.json" and target == destination / "manifest.json":
                    raise OSError("simulated publish failure")
                actual_replace(source, target)

            with patch.object(run_artifacts.os, "replace", side_effect=fail_publish):
                with self.assertRaisesRegex(OSError, "simulated publish failure"):
                    run_artifacts.publish_run_set(staging, destination, root, {"game.json"}, {"old.html"})
            self.assertEqual((destination / "game.json").read_text(), "previous")
            self.assertEqual((destination / "old.html").read_text(), "previous preview")

    def test_setup_cleanup_removes_only_matching_owned_reference(self):
        from hashlib import sha256

        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            runs = root / "runs"
            runs.mkdir()
            output = runs / "setup.json"
            stale = b"generated empty image"
            digest = sha256(stale).hexdigest()
            old = runs / f"setup.empty-{digest[:16]}.png"
            old.write_bytes(stale)
            active = runs / "setup.empty-current.png"
            active.write_bytes(b"active image")
            fixture = runs / "fixture.png"
            fixture.write_bytes(stale)
            prior = {"setup_locked": True, "reference_image": old.name, "empty_reference_sha256": digest}
            with patch.object(run_artifacts, "ROOT", root):
                run_artifacts.prune_setup_reference(output, {**prior, "reference_image": fixture.name}, active)
                self.assertTrue(fixture.exists())
                run_artifacts.prune_setup_reference(output, prior, active)
            self.assertFalse(old.exists())
            self.assertTrue(active.exists())

    def test_failed_rollback_leaves_recovery_files(self):
        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            staging, destination = root / "staging", root / "current"
            staging.mkdir()
            destination.mkdir()
            (destination / "game.json").write_text("previous")
            (staging / "game.json").write_text("new")
            actual_replace = run_artifacts.os.replace

            def fail_publish_and_restore(source, target):
                if target == destination / "game.json":
                    raise OSError("simulated permission change")
                actual_replace(source, target)

            with patch.object(run_artifacts.os, "replace", side_effect=fail_publish_and_restore):
                with self.assertRaisesRegex(OSError, "Recovery files"):
                    run_artifacts.publish_run_set(staging, destination, root, {"game.json"})
            recovered = next(root.glob(".previous-*/game.json"))
            self.assertEqual(recovered.read_text(), "previous")
