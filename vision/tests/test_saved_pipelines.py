"""Saved approach replay with and without diagnostics."""

import json
from importlib.util import find_spec
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from vision.dataset.catalog import CLASSES
from vision.frame.video import Recording
from vision.frame.zones import detect
from vision.pipelines.runner import DEFINITIONS, load_definition, run_frame, save_definition
from vision.reporting.http import preview_result
from vision.training.runtime import infer
from vision.visualizer.studio import CHAMPIONSHIP, Studio


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class SavedPipelineTests(unittest.TestCase):
    def test_diagnostics_do_not_change_recognition(self):
        path = CHAMPIONSHIP / "full-01h16m23s.jpg"
        image = path.read_bytes()
        for approach, options in (
            ("standalone-photo", {"review_path": CHAMPIONSHIP / "mid-review.json"}),
            ("calibrated-snapshot", {"calibration": CHAMPIONSHIP / "board-calibration.json",
                                     "legacy_piece_colors": True}),
            ("automatic-snapshot", {}),
            ("photo-game", {}),
        ):
            with self.subTest(approach=approach):
                plain = run_frame(f"{approach}@1", image, diagnostics=False, options=options)
                detailed = run_frame(f"{approach}@1", image, options=options)
                self.assertFalse(plain.evidence)
                self.assertTrue(detailed.evidence)
                self.assertEqual(plain.result, detailed.result)
                self.assertEqual(plain.context, detailed.context)
                self.assertEqual(plain.provenance, detailed.provenance)

    def test_saved_versions_and_checkpoint_identity(self):
        with TemporaryDirectory(prefix="catan-definitions-") as directory:
            folder = Path(directory)
            root = folder / "definitions"
            copytree(DEFINITIONS, root)
            weights = folder / "test-only.pt"
            weights.write_bytes(b"locally mocked")
            first = save_definition(root, "standalone-photo@1", "comparison", "Comparison", {"preset": "layout"},
                                    checkpoint=weights)
            latest = save_definition(root, "comparison@1", "comparison", "Find", {"preset": "find"})
            self.assertEqual(load_definition("comparison@1", root), first)
            self.assertEqual(load_definition("comparison", root), latest)
            self.assertEqual(latest["model_binding"], first["model_binding"])
            self.assertEqual(load_definition("standalone-photo@1", root)["options"]["preset"], "read")
            image = (CHAMPIONSHIP / "full-01h16m23s.jpg").read_bytes()
            with patch("vision.pipelines.photo.run_detector", return_value={"zones": {"board": {"detections": []}}}):
                run = run_frame("comparison@1", image, definitions_root=root)
            self.assertEqual(run.provenance["checkpoint_sha256"], first["model_binding"]["checkpoint_sha256"])
            self.assertIn("locator_mask", preview_result(run))
            weights.write_bytes(b"changed bytes")
            with self.assertRaisesRegex(ValueError, "checkpoint changed"):
                run_frame("comparison@1", image, definitions_root=root)


@unittest.skipUnless(find_spec("cv2") and find_spec("numpy") and find_spec("PIL"), "OpenCV and Pillow are required")
class VideoPipelineTests(unittest.TestCase):
    def test_seek_and_studio_use_the_same_decoded_frame(self):
        import cv2
        import numpy as np

        with TemporaryDirectory(prefix="catan-video-") as directory:
            folder = Path(directory)
            path = folder / "sequence.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"FFV1"), 2, (80, 64))
            if not writer.isOpened():
                self.skipTest("The installed OpenCV has no FFV1 writer")
            try:
                for index in range(5):
                    writer.write(np.full((64, 80, 3), (index * 40, 60, 120), dtype=np.uint8))
            finally:
                writer.release()
            studio = Studio(folder / "runs", DEFINITIONS)
            opened = studio.open_recording(path, 83.5)
            with Recording(path, 83.5) as recording:
                first, middle, last, backward = [recording.frame(index) for index in (0, 2, 4, 2)]
                self.assertEqual((first.index, middle.index, last.index), (0, 2, 4))
                self.assertEqual(middle, backward)
                self.assertEqual(last.metadata()["source_seconds"], 85.5)
                self.assertIn("estimated", last.metadata()["time_basis"])
            request = dict(pipeline="standalone-photo@1", recording=opened["id"], start=0, end=4, step=2)
            item = studio.inspect_video(request, {})["results"][1]
            from_python = run_frame("standalone-photo@1", middle.image)
            from_page = studio.result(item["id"])
            self.assertEqual(from_page["summary"]["frame"], json.loads(json.dumps(middle.metadata())))
            self.assertEqual(from_page["result"], json.loads(json.dumps(from_python.result)))
            self.assertEqual(from_page["provenance"], json.loads(json.dumps(from_python.provenance)))

    def test_snapshot_zone_and_offline_full_image_detector_routing(self):
        import cv2
        import numpy as np

        with TemporaryDirectory(prefix="catan-detector-") as directory:
            folder = Path(directory)
            weights = folder / "mock.pt"
            weights.write_bytes(b"mocked weights")
            image = folder / "frame.png"
            cv2.imwrite(str(image), np.zeros((70, 120, 3), dtype=np.uint8))
            board, tray = [10, 10, 70, 60], [80, 15, 110, 50]
            zones = {"board": board, "tray": tray}
            report = {"zones": {name: {"frame_xyxy": box} for name, box in zones.items()}}

            def box_tensor(value):
                return Mock(cpu=Mock(return_value=Mock(tolist=Mock(return_value=value))))

            def detection(labels):
                boxes = SimpleNamespace(xyxy=box_tensor([[1, 2, 3, 4]]), cls=box_tensor(labels),
                                        conf=box_tensor([.85]))
                return [SimpleNamespace(boxes=boxes)]

            model = Mock(names=dict(enumerate(CLASSES)))
            model.predict.side_effect = [detection([1]), detection([0])]
            framework = SimpleNamespace(__version__="mock")
            args = SimpleNamespace(weights=weights, confidence=.25, size=640, device="cpu")
            with patch("vision.training.runtime.load_model", return_value=(model, None, framework)):
                detect(args, image.read_bytes(), zones, report)
            board_call, tray_call = model.predict.call_args_list
            self.assertEqual((board_call.args[0].shape[:2], board_call.kwargs["classes"]),
                             ((50, 60), [1, 2, 3, 4, 5, 6]))
            self.assertEqual((tray_call.args[0].shape[:2], tray_call.kwargs["classes"]), ((35, 30), [0]))
            self.assertEqual(report["zones"]["board"]["detections"][0]["frame_xyxy"], [11, 12, 13, 14])
            self.assertEqual(report["zones"]["tray"]["detections"][0]["frame_xyxy"], [81, 17, 83, 19])

            model = Mock(names={0: "checkpoint-class"})
            model.predict.return_value = [SimpleNamespace(
                boxes=SimpleNamespace(data=box_tensor([[1, 2, 3, 4, .85, 0]])))]
            with patch("vision.training.runtime.load_model", return_value=(model, None, framework)):
                full = infer(SimpleNamespace(weights=weights, image=image, output=folder / "infer.json",
                                             size=640, device="cpu", confidence=.25, cpu_threads=4))
            self.assertEqual(model.predict.call_args.args[0].shape, (70, 120, 3))
            self.assertNotIn("classes", model.predict.call_args.kwargs)
            self.assertEqual(full["class_names"], {0: "checkpoint-class"})
