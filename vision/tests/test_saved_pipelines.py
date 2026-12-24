"""Saved approach replay with and without diagnostics."""

from contextlib import closing
import json
from importlib.util import find_spec
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw
from unittest.mock import Mock, patch

from vision.board.registration import MATCHES_PER_REGION, fit_matches
from vision.board.snapshot import piece_snapshot
from vision.labeling.catalog import CLASSES, connect
from vision.labeling.piece_proposals import piece_boxes
from vision.recordings import Recording
from vision.pipelines.zones import detect
from vision.pipelines.runner import DEFINITIONS, definitions, load_definition, run_frame, save_definition
from vision.reporting.http import preview_result
from vision.training.runtime import infer
from vision.tests.board_sample import BoardSample, COLORS, PLACEMENTS, encode
from vision.visualizer.studio import Studio
from vision.visualizer.routes.dataset_proposals import input_frame
from vision.visualizer.routes.datasets import dataset_post


@unittest.skipUnless(find_spec("PIL") and find_spec("numpy"), "Pillow and NumPy are required")
class SavedPipelineTests(unittest.TestCase):
    def test_local_pipeline_versions_keep_bundled_definitions_intact(self):
        with TemporaryDirectory() as folder, patch("vision.pipelines.runner.CUSTOM_DEFINITIONS", Path(folder)):
            bundled = load_definition("standalone-photo@2")
            saved = save_definition(DEFINITIONS, "standalone-photo@2", "standalone-photo",
                                    "Saved layout", {"preset": "layout"})
            self.assertEqual(saved["version"], 3)
            self.assertTrue((Path(folder) / "standalone-photo" / "v3.json").is_file())
            self.assertEqual(load_definition("standalone-photo@2"), bundled)
            self.assertEqual(load_definition("standalone-photo"), saved)
            self.assertIn(saved, definitions())

    def test_diagnostics_do_not_change_recognition(self):
        image = encode(BoardSample().image)
        for approach in ("standalone-photo@2", "automatic-snapshot@1", "photo-game@2"):
            with self.subTest(approach=approach):
                plain = run_frame(approach, image, diagnostics=False)
                detailed = run_frame(approach, image)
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
            first = save_definition(root, "standalone-photo@2", "comparison", "Comparison", {"preset": "layout"},
                                    checkpoint=weights)
            latest = save_definition(root, "comparison@1", "comparison", "Find", {"preset": "find"})
            self.assertEqual(load_definition("comparison@1", root), first)
            self.assertEqual(load_definition("comparison", root), latest)
            self.assertEqual(latest["model_binding"], first["model_binding"])
            self.assertEqual(load_definition("standalone-photo@2", root)["options"]["preset"], "read")
            image = encode(BoardSample().image)
            with patch("vision.pipelines.photo.run_detector", return_value={"zones": {"board": {"detections": []}}}):
                run = run_frame("comparison@1", image, definitions_root=root)
            self.assertEqual(run.provenance["checkpoint_sha256"], first["model_binding"]["checkpoint_sha256"])
            self.assertIn("locator_mask", preview_result(run))
            weights.write_bytes(b"changed bytes")
            with self.assertRaisesRegex(ValueError, "checkpoint changed"):
                run_frame("comparison@1", image, definitions_root=root)

    def test_retired_readers_and_renamed_copies_cannot_execute(self):
        image = encode(BoardSample().image)
        for saved in ("calibrated-snapshot@1", "photo-game@1", "standalone-photo@1"):
            definition = load_definition(saved)
            with self.subTest(saved=saved), self.assertRaisesRegex(ValueError, "historical"):
                run_frame({**definition, "id": "copied-version"}, image)
        for change in ({"required_inputs": ["calibration"]}, {"stages": ["align_reference"]},
                       {"options": {"calibration": "old.json"}}):
            with self.assertRaisesRegex(ValueError, "historical"):
                run_frame({**load_definition("automatic-snapshot@1"), **change}, image)
        with self.assertRaisesRegex(ValueError, "Unsupported pipeline options: calibration"):
            run_frame("automatic-snapshot@1", image, options={"calibration": "old.json"})


@unittest.skipUnless(find_spec("cv2") and find_spec("numpy") and find_spec("PIL"), "OpenCV and Pillow are required")
class VideoPipelineTests(unittest.TestCase):
    def test_automatic_replay_learns_colors_across_frames_and_holds_board_through_gap(self):
        sample = BoardSample()
        names = ["blue", "red", "orange"]
        partial = sample.image.copy()
        for name in names:
            vertex, edge = PLACEMENTS[name][0]
            sample.building(partial, vertex, COLORS[name])
            sample.road(partial, edge, COLORS[name])
        blank = Image.new("RGB", sample.image.size)
        frames = [blank, sample.image, partial, partial, sample.opening(names), blank]
        with TemporaryDirectory(prefix="catan-replay-") as directory:
            path = Path(directory) / "sequence.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"FFV1"), 2, sample.image.size)
            if not writer.isOpened():
                self.skipTest("The installed OpenCV has no FFV1 writer")
            try:
                for frame in frames:
                    writer.write(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR))
            finally:
                writer.release()
            studio = Studio(Path(directory) / "runs", DEFINITIONS)
            recording = studio.open_recording(path, 20)["id"]
            request = dict(recording=recording, pipeline="photo-game@2", players=3, start=0,
                           interval=0.5, paced=False, confirmation_frames=2)
            studio.replay_video(request, {})
            studio.video_replays[recording].thread.join(30)
            result = studio.replay_status(recording)
            self.assertEqual(result["status"], "complete")
            self.assertEqual(result["phase"], "gameplay")
            self.assertEqual(result["markers"], {"setup": 1, "opening": 3})
            self.assertEqual(result["colors"], sorted(names))
            self.assertEqual(result["processed"], len(frames))
            self.assertEqual(result["issue"], "Alignment unavailable")
            self.assertEqual(result["display"]["last_accepted_board"]["observed_at"]["source_seconds"], 22)
            self.assertNotIn("display", studio.replay_status(recording, after="5"))
            game = studio.video_games[recording]
            self.assertEqual(set(studio.saved_game(game.setup_result, game.start_result).palette["colors"]), set(names))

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
            request = dict(pipeline="standalone-photo@2", recording=opened["id"], start=0, end=4, step=2)
            item = studio.inspect_video(request, {})["results"][1]
            from_python = run_frame("standalone-photo@2", middle.image)
            from_page = studio.result(item["id"])
            self.assertEqual(from_page["summary"]["frame"], json.loads(json.dumps(middle.metadata())))
            self.assertEqual(from_page["result"], json.loads(json.dumps(from_python.result)))
            self.assertEqual(from_page["provenance"], json.loads(json.dumps(from_python.provenance)))

    def test_local_match_cluster_is_capped_before_ransac(self):
        matches = np.random.default_rng(51).normal(40, 5, (70, 2))
        with patch("vision.board.registration.cv2.findHomography") as fit:
            transform, details = fit_matches(matches, matches + 10, ["T33"] * len(matches), 80)
        fit.assert_not_called()
        self.assertIsNone(transform)
        self.assertEqual(details["match_regions"], {"T33": MATCHES_PER_REGION})

    def test_setup_projection_and_timed_state_agree_across_image_and_video(self):
        sample = BoardSample()
        opening = sample.opening()
        sample.robber(opening, "T11")
        matrix = cv2.getRotationMatrix2D((310, 310), 66, .89)
        matrix[:, 2] += (12, -10)

        def bumped(image):
            pixels = cv2.warpAffine(np.asarray(image), matrix, image.size, borderValue=(76, 77, 79))
            return Image.fromarray(pixels)

        occluded = sample.opening()
        ImageDraw.Draw(occluded).rounded_rectangle((153, 70, 265, 187), radius=18, fill=(222, 154, 136))
        blank = Image.new("RGB", sample.image.size)
        moved = sample.opening()
        sample.robber(moved, "T34")
        frames = [sample.image, opening, bumped(opening), bumped(occluded), blank, bumped(moved)]
        with TemporaryDirectory(prefix="catan-projection-") as directory:
            root = Path(directory)
            path = root / "board.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"FFV1"), 2, sample.image.size)
            if not writer.isOpened():
                self.skipTest("The installed OpenCV has no FFV1 writer")
            try:
                for frame in frames:
                    writer.write(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR))
            finally:
                writer.release()

            studio = Studio(root / "runs", DEFINITIONS)
            self.addCleanup(studio.clear_images)
            studio.reset(4)
            recording = studio.open_recording(path, 20)["id"]
            request = {"pipeline": "photo-game@2", "recording": recording}

            def video_marker(phase, index):
                item = studio.mark_video({**request, "index": index, "phase": phase, "players": 4}, {})
                self.assertIsNone(item["issue"])
                studio.accept_video({"recording": recording, "id": item["summary"]["id"]})
                return item

            def image_run(phase, frame):
                return studio.inspect_image(frame.image, {"pipeline": "photo-game@2", "phase": phase,
                                                          "name": f"frame-{frame.index}.png"}, {})

            with Recording(path, 20) as video:
                decoded = [video.frame(index) for index in range(len(frames))]
            for phase, index in (("setup", 0), ("start", 1)):
                marked = video_marker(phase, index)
                image = image_run(phase, decoded[index])
                self.assertIsNone(image["issue"])
                studio.accept(image["summary"]["id"])
                self.assertEqual(image["result"]["hex_layout"], marked["result"]["hex_layout"])

            server = SimpleNamespace(studio=studio, open_datasets={}, datasets_root=root.resolve() / "datasets")
            folder = server.datasets_root / "pieces"
            opened = dataset_post(server, "/folder", {"name": folder.name, "create": True,
                                  "selection": {"task": "boxes", "targets": ["settlement", "road"]}})
            args = {"catalog": opened["id"]}
            dataset_post(server, "/source", dict(args, id="recording", group="recording", split="train",
                         locator=str(path), title="Test", provenance="generated", reuse_notes="tests"))
            media_id = dataset_post(server, "/recording", dict(args, source="recording", recording=recording))["media"]
            crop = [100, 100, 500, 500]
            frame_id = dataset_post(server, "/frame", dict(args, media=media_id, index=2, crop=crop))["frame"]
            with closing(connect(folder / "history" / "catalog.sqlite3")) as db:
                row = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
                full, bounds, timing = input_frame(db, row)
                self.assertEqual((full, bounds), (decoded[2].image, crop))
                expected_timing = decoded[2].metadata()
                self.assertEqual(timing, {
                    **{key: expected_timing[key] for key in ("index", "recording_sha256", "image_sha256",
                                                            "source_offset", "source_seconds", "time_basis")},
                    "size": list(decoded[2].size),
                })
                run = run_frame("photo-game@2", full, context=studio.image_game)
                whole = {box["id"]: box for box in piece_boxes(run, [0, 0, *decoded[2].size], CLASSES)}
                cropped = piece_boxes(run, bounds, CLASSES)
                self.assertTrue(cropped)
                for box in cropped:
                    self.assertEqual(box["xyxy"], [value - crop[i % 2]
                                                    for i, value in enumerate(whole[box["id"]]["xyxy"])])

            with patch("vision.board.snapshot.piece_snapshot", wraps=piece_snapshot) as pieces:
                summaries = studio.inspect_video({**request, "start": 2, "end": 5, "step": 1}, {})["results"]
            self.assertEqual(pieces.call_count, 3)
            projected, covered, gap, recovered = [studio.result(item["id"])["result"] for item in summaries]
            self.assertIn("E33", {piece["edge_id"] for piece in projected["board"]["roads"]})
            self.assertEqual(projected["board"]["robber"]["tile_id"], "T11")
            self.assertEqual(covered["board"]["visibility"]["E02"], "occluded")
            self.assertEqual(covered["board"]["visibility"]["E33"], "visible")
            self.assertNotIn("E02", {piece["edge_id"] for piece in covered["board"]["roads"]})
            self.assertEqual(covered["last_accepted_board"]["last_seen"]["E02"]["index"], 2)
            self.assertIn("E02", {piece["edge_id"] for piece in covered["last_accepted_board"]["roads"]})
            self.assertEqual(gap["board"]["status"], "alignment_unavailable")
            self.assertNotIn("roads", gap["board"])
            self.assertEqual(len(gap["map"]["edges"]), 72)
            self.assertEqual(gap["last_accepted_board"], covered["last_accepted_board"])
            self.assertEqual(gap["last_accepted_board"]["observed_at"]["source_seconds"], 21.5)
            self.assertEqual(recovered["board"]["robber"]["tile_id"], "T34")
            change = recovered["robber_change"]
            self.assertEqual((change["last_supported_old"]["index"], change["first_supported_new"]["index"]), (2, 5))
            self.assertTrue(all(item["processing_ms"] >= 0 for item in summaries))
            self.assertEqual([item["registration"]["status"] for item in summaries],
                             ["aligned", "aligned", "unavailable", "aligned"])
            self.assertLess(summaries[1]["registration"]["visible_locations"],
                            summaries[1]["registration"]["total_locations"])

            for frame, expected in zip(decoded[2:], (projected, covered, gap, recovered)):
                read = image_run("gameplay", frame)
                self.assertIn("unknown_capture_time", read["result"]["observation"]["time_basis"])
                self.assertEqual(read["provenance"]["image_sha256"], frame.metadata()["image_sha256"])
                self.assertEqual(read["result"].get("hex_layout"), expected.get("hex_layout"))
                self.assertEqual({key: value for key, value in read["result"]["board"].items()
                                  if key not in {"reference_revision", "player_palette"}},
                                 {key: value for key, value in expected["board"].items()
                                  if key not in {"reference_revision", "player_palette"}})
            [backward] = studio.inspect_video({**request, "start": 4, "end": 4, "step": 1}, {})["results"]
            result = studio.result(backward["id"])["result"]
            self.assertEqual(result["last_accepted_board"]["observed_at"]["index"], 3)
            self.assertEqual(result["last_accepted_board"]["robber"]["tile_id"], "T11")

            previous_revision = studio.image_game.reference.digest
            replacement = image_run("setup", decoded[0])
            studio.accept(replacement["summary"]["id"])
            self.assertNotEqual(studio.image_game.reference.digest, previous_revision)
            self.assertIsNone(studio.image_game.palette)

    def test_filter_comparison_fits_only_the_reference_grid(self):
        from vision.experiments.filters import processing

        sample = BoardSample()
        reference = processing.decode_photo(encode(sample.image))
        rotation = cv2.getRotationMatrix2D((310, 310), 40, .92)
        pixels = cv2.warpAffine(np.asarray(sample.image), rotation, sample.image.size, borderValue=(76, 77, 79))
        source = processing.decode_photo(encode(Image.fromarray(pixels)))
        with patch.object(processing, "board_layout", wraps=processing.board_layout) as fit:
            aligned, visible, bounds = processing.align_reference(source, reference, "board")
        fit.assert_called_once_with(reference)
        left, top, right, bottom = bounds
        self.assertEqual(aligned.shape, source.pixels[top:bottom, left:right].shape)
        self.assertGreater(visible.mean(), .9)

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
