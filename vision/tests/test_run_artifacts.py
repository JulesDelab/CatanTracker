from pathlib import Path
import unittest
from unittest.mock import patch

from vision.reporting import artifacts as run_artifacts


class StudioArtifactTests(unittest.TestCase):
    here = Path(__file__).resolve().parents[1]

    def test_partial_studio_write_is_hidden_and_retry_preserves_prior_result(self):
        from vision.pipelines.runner import DEFINITIONS, FrameRun
        from vision.tests.board_sample import BoardSample, encode
        from vision.visualizer.studio import Studio

        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            studio = Studio(root, DEFINITIONS)
            photo = encode(BoardSample().image)
            run = FrameRun({"size": [620, 620], "zones": {}}, {}, None,
                           {"pipeline": {"id": "standalone-photo", "version": 2}})
            original = studio.save_run(run, photo, "first", "video", "standalone")["summary"]["id"]

            def fail_result(path, value):
                if path.name == "result.json":
                    raise OSError("interrupted result")
                run_artifacts.write_json(path, value)

            with patch("vision.visualizer.studio.write_json", side_effect=fail_result):
                with self.assertRaisesRegex(OSError, "interrupted result"):
                    studio.save_run(run, photo, "partial", "video", "standalone")
            self.assertEqual([item["id"] for item in studio.state()["attempts"]], [original])
            retry = studio.save_run(run, photo, "retry", "video", "standalone")["summary"]["id"]
            self.assertEqual([item["id"] for item in studio.state()["attempts"]], [original, retry])
            self.assertEqual(studio.source(original), photo)

    def test_saved_standalone_image_is_not_replayable(self):
        from vision.pipelines.runner import DEFINITIONS
        from vision.visualizer.studio import Studio

        with run_artifacts.scratch_directory(self.here, ".test-") as root:
            studio = Studio(root, DEFINITIONS)
            summary = {"pipeline": {"id": "standalone-photo", "version": 2}, "workflow": "image",
                       "phase": "standalone", "batch": None}
            self.assertFalse(studio.result_status(summary)["replayable"])
