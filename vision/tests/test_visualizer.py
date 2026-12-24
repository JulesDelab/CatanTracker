"""Check the visualizer's region and recognition routing."""

from io import BytesIO
from http.server import ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from vision.visualizer.server import VisualizerServer
from vision.pipelines.photo import inspect
from vision.labeling.annotations import parse_yolo
from vision.pipelines.runner import run_frame
from vision.tests.board_sample import BoardSample, encode


@contextmanager
def running_server(**options):
    with VisualizerServer(0, {}, **options) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = build_opener(ProxyHandler({}))
        base = f"http://127.0.0.1:{server.server_port}"

        def request(path, data=None, raw=False):
            headers = {"Content-Type": "application/json"} if data is not None else {}
            if isinstance(data, bytes):
                headers = {"Content-Type": "application/octet-stream"}
                body = data
            else:
                body = json.dumps(data).encode() if data is not None else None
            with client.open(Request(base + path, body, headers), timeout=15) as response:
                return response.read() if raw else json.load(response)

        try:
            yield server, request
        finally:
            server.shutdown()
            thread.join()


class VisualizerHttpTests(unittest.TestCase):
    def test_image_sequence_reruns_and_dataset_references_survive_reset(self):
        sample = BoardSample()
        photos = [sample.opening(), sample.opening()]
        for image, tile in zip(photos, ("T11", "T33")):
            sample.robber(image, tile)
        pipeline = "photo-game-relative@1"
        with TemporaryDirectory(prefix="catan-images-test-") as directory:
            root = Path(directory)
            config = dict(workspace=root / "runs", datasets_root=root / "datasets")
            folder = {"name": "pieces"}
            with running_server(**config) as (_, request):
                def inspect_photo(phase, photo, name):
                    query = urlencode(dict(phase=phase, pipeline=pipeline, name=name))
                    item = request("/api/studio/image?" + query, encode(photo))
                    self.assertIsNone(item["issue"])
                    return item

                def batch(action, **kwargs):
                    return request("/api/studio/batch", dict(action=action, **kwargs))

                setup = inspect_photo("setup", sample.image, "setup.png")
                self.assertIn("top_down", setup["display"])
                setup_id = setup["summary"]["id"]
                batch("accept", id=setup_id)
                opening = inspect_photo("start", sample.opening(), "opening.png")
                opening_id = opening["summary"]["id"]
                batch("accept", id=opening_id)
                plays = [inspect_photo("gameplay", photo, f"{i}.png") for i, photo in enumerate(photos)]
                self.assertEqual([item["result"]["observation"]["sequence"] for item in plays], [2, 3])
                self.assertFalse((root / "runs" / "results").exists())
                for item in plays:
                    self.assertIn("unknown_capture_time", item["result"]["observation"]["time_basis"])
                    self.assertEqual(request(item["display"]["registration_setup"], raw=True), encode(sample.image))

                replacement = batch("replay", id=setup_id)
                state = batch("accept", id=replacement["summary"]["id"])
                self.assertIsNone(state["opening"])
                self.assertEqual([item["phase"] for item in state["attempts"] if item["stale"]],
                                 ["start", "gameplay", "gameplay"])
                batch("accept", id=setup_id)
                with self.assertRaises(HTTPError):
                    batch("accept", id=opening_id)
                new_opening = batch("replay", id=opening_id)["summary"]["id"]
                batch("accept", id=new_opening)
                batch("rerun-play", pipeline=pipeline)
                alternate = batch("replay", id=new_opening)["summary"]["id"]
                state = batch("accept", id=alternate)
                self.assertTrue(all(item["stale"] for item in state["attempts"] if item["phase"] == "gameplay"))
                last = batch("rerun-play", pipeline=pipeline)
                reruns = [item for item in request("/api/studio?workflow=image")["attempts"]
                          if item["phase"] == "gameplay"]
                self.assertEqual([item["name"] for item in reruns], ["0.png", "1.png"])
                self.assertTrue(all(not item["stale"] and item["opening"] == alternate for item in reruns))
                self.assertEqual(last["summary"]["id"], reruns[-1]["id"])

                catalog = request("/api/dataset/folder", {**folder, "create": True,
                                  "selection": {"task": "boxes", "targets": ["settlement"]}})["id"]
                imported = request("/api/dataset/from-image", {"id": last["summary"]["id"],
                                                               "game": "test", "catalog": catalog})
                self.assertEqual(batch("reset", players=4)["attempts"], [])
                with self.assertRaises(HTTPError):
                    request(last["image_url"], raw=True)

            with running_server(**config) as (server, request):
                opened = request("/api/dataset/folder", folder)
                refs = opened["contents"]["calibrations"]["test"]
                self.assertEqual(refs, {"setup_run": setup_id, "start_run": alternate})
                self.assertIsNotNone(server.studio.saved_game(setup_id, alternate).palette)
                params = urlencode(dict(catalog=opened["id"], frame=imported["frame"]))
                self.assertEqual(request("/api/dataset/image?" + params, raw=True), encode(photos[-1]))
                self.assertEqual(request("/api/studio?workflow=image")["attempts"], [])

    def test_dataset_proposal_review_and_foreground_comparison(self):
        from PIL import Image
        from vision.tests.board_sample import PLACEMENTS

        sample = BoardSample()
        opening = sample.opening()
        gameplay = sample.opening()
        sample.robber(gameplay, "T11")
        with TemporaryDirectory(prefix="catan-proposals-") as directory:
            root = Path(directory)
            with running_server(workspace=root / "runs", datasets_root=root / "datasets") as (_, request):
                catalog = request("/api/dataset/folder", {"name": "pieces", "create": True,
                                  "selection": {"task": "boxes", "targets": ["die", "settlement", "city", "road"],
                                                "suggest": ["location", "type"]}})["id"]
                frames = []
                for i, photo in enumerate([sample.image, opening, gameplay, Image.new("RGB", sample.image.size)]):
                    query = urlencode({"catalog": catalog, **({"game": "sample"} if i == 0 else {"source": "sample"})})
                    frames.append(request("/api/dataset/upload?" + query, encode(photo))["frame"])
                protocol = {"catalog": catalog, "model": "yolo26n", "pipeline": "photo-game@2", "players": 4}
                markers = []
                for frame, phase in zip(frames, ("setup", "start")):
                    body = {**protocol, "frame": frame, "phase": phase}
                    marker = request("/api/dataset/marker", body)["preview"]
                    self.assertIsNone(marker["issue"])
                    markers.append(marker["summary"]["id"])
                    request("/api/dataset/accept-marker", {**body, "id": markers[-1]})
                body = {**protocol, "frame": frames[2]}
                batch = request("/api/dataset/propose", body)["proposal"]
                self.assertIn("road", {box["class"] for box in batch["boxes"]})
                self.assertIn("settlement", {box["class"] for box in batch["boxes"]})
                actual = request("/api/studio/result?id=" + batch["id"])
                evidence = actual["display"]
                self.assertEqual(evidence["annotation_target"]["boxes"], batch["boxes"])
                self.assertTrue(evidence["registration_trace"]["matches"])
                self.assertIn("inlier", {record[-1] for record in evidence["registration_trace"]["matches"]})
                self.assertEqual(request(evidence["registration_setup"], raw=True), encode(sample.image))
                for key in ("registration_warp", "registration_current", "foreground", "occlusion"):
                    self.assertTrue(request(evidence[key], raw=True).startswith(b"\x89PNG"))
                first, second, *rejected_boxes = batch["boxes"]
                corrected = [*second["yolo"]]
                corrected[1] += .001
                corrected[0] = 2
                lines = "".join(" ".join(map(str, row)) + "\n" for row in (first["yolo"], corrected, [3, .25, .25, .03, .03]))
                request("/api/dataset/suitability", {**body, "decision": "approved"})
                submission = {**body, "text": lines, "reviewer": "Reviewer",
                              "proposal_review": {"id": batch["id"], "links": [first["id"], second["id"], None],
                                                  "rejected": [box["id"] for box in rejected_boxes]}}
                saved = request("/api/dataset/labels", submission)
                self.assertEqual(request("/api/dataset/labels", submission), saved)
                query = urlencode({key: body[key] for key in ("catalog", "frame", "model")})
                reopened = request("/api/dataset/review?" + query)
                [revision] = reopened["history"]
                self.assertEqual(parse_yolo(revision["yolo_text"])[1][0], 2)
                self.assertEqual(reopened["proposal"], batch)
                self.assertEqual(revision["proposal_review"]["proposals"],
                                 {first["id"]: "accepted", second["id"]: "corrected",
                                  **{box["id"]: "rejected" for box in rejected_boxes}})
                self.assertEqual(revision["proposal_review"]["manual_boxes"], 1)
                rejected = request("/api/dataset/propose", {**body, "frame": frames[3]})
                failed = request("/api/studio/result?id=" + rejected["result"])["display"]
                self.assertIn("registration_trace", failed)
                self.assertNotIn("registration_warp", failed)
                labels = "\n".join(f"{vertex} settlement\n{edge} road" for pair in PLACEMENTS.values() for vertex, edge in pair)
                comparison = request("/api/studio/compare", {"setup": markers[0], "start": markers[1],
                                     "frame": batch["id"], "pipeline": "photo-game@2",
                                     "baseline": 28, "candidate": 255, "reviewed": labels})
                before, after = comparison["results"]
                self.assertEqual(before["item"]["provenance"]["image_sha256"], after["item"]["provenance"]["image_sha256"])
                self.assertGreater(len(before["metrics"]["review"]["correct"]), len(after["metrics"]["review"]["correct"]))
                self.assertEqual(after["metrics"]["alignment"], "reference_snapshot")

    def test_second_listener_cannot_take_over_the_inspector_port(self):
        with VisualizerServer(0, {}) as server:
            with self.assertRaises(OSError):
                VisualizerServer(server.server_port, {}).server_close()
            with self.assertRaises(OSError):
                ThreadingHTTPServer(server.server_address, server.RequestHandlerClass).server_close()

    def test_rejected_large_uploads_return_json(self):
        with VisualizerServer(0, {}) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api/studio/image"
                data = bytes(3 * 1024 * 1024)
                headers = {"Content-Type": "application/octet-stream"}
                client = build_opener(ProxyHandler({}))
                with self.assertRaises(HTTPError) as invalid:
                    client.open(Request(base + "?phase=setup&pipeline=invalid", data, headers), timeout=5)
                with invalid.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertIn("pipeline", json.load(response)["error"].lower())

                with server.running:
                    with self.assertRaises(HTTPError) as busy:
                        client.open(Request(base, data, headers), timeout=5)
                    with busy.exception as response:
                        self.assertEqual(response.code, 409)
                        self.assertIn("already running", json.load(response)["error"])
            finally:
                server.shutdown()
                thread.join()

    def test_removed_api_routes_return_not_found(self):
        with running_server() as (_, request):
            for path in ("/api/run", "/api/game", "/api/game/frame", "/api/game/reference"):
                for data in (None, b"x"):
                    with self.subTest(path=path, method="GET" if data is None else "POST"):
                        with self.assertRaises(HTTPError) as missing:
                            request(path, data)
                        self.assertEqual(missing.exception.code, 404)

    def test_images_reject_standalone_phase(self):
        with TemporaryDirectory(prefix="catan-images-") as directory:
            with running_server(workspace=Path(directory)) as (server, request):
                query = urlencode({"phase": "standalone", "pipeline": "standalone-photo@2", "name": "photo.png"})
                with self.assertRaises(HTTPError) as rejected:
                    request("/api/studio/image?" + query, encode(BoardSample().image))
                self.assertEqual(rejected.exception.code, 400)
                self.assertIn("image phase", json.load(rejected.exception)["error"])
                self.assertEqual(server.studio.state()["attempts"], [])


    def test_pages_and_pipeline_metadata_do_not_open_storage(self):
        with TemporaryDirectory(prefix="catan-http-") as directory:
            root = Path(directory)
            datasets = root / "datasets"
            folder = {"name": "Table 2"}
            with running_server(workspace=root / "results", datasets_root=datasets) as (server, request):
                with patch.object(server.studio, "state", side_effect=AssertionError("attempts scanned")):
                    for page in ("image", "video", "algorithms", "dataset"):
                        self.assertIn(f'data-page="{page}"'.encode(), request("/" + page, raw=True))
                    self.assertIn("items", request("/api/studio/pipelines"))
                    self.assertEqual(request("/api/studio/batch"), {"batch": server.studio.batch_id, "players": 4,
                                                                    "setup": None, "opening": None})
                self.assertEqual(list(root.iterdir()), [])
                self.assertEqual(request("/api/dataset/folders"), {"root": str(datasets.resolve()), "names": []})
                with self.assertRaises(HTTPError) as failure:
                    request("/api/dataset")
                self.assertEqual(failure.exception.code, 400)
                with self.assertRaises(HTTPError) as failure:
                    request("/api/dataset/open", {"path": str(root / "old.sqlite3"), "create": True})
                self.assertEqual(failure.exception.code, 404)
                with self.assertRaises(HTTPError) as failure:
                    request("/api/dataset/folder", folder)
                self.assertEqual(failure.exception.code, 400)
                self.assertEqual(list(root.iterdir()), [])
                setup = {"create": True, "selection": {"task": "boxes", "targets": ["settlement"]}}
                for invalid in ({"name": "../outside"}, {"name": "sub/folder"}, {"name": "CON"},
                                {"name": str(root / "outside")}, {"path": str(root / "outside")}):
                    with self.assertRaises(HTTPError) as failure:
                        request("/api/dataset/folder", {**invalid, **setup})
                    self.assertEqual(failure.exception.code, 400)
                self.assertEqual(list(root.iterdir()), [])
                created = request("/api/dataset/folder", {**folder, **setup})
                self.assertEqual(created["contents"]["frames"], [])
                self.assertEqual(created["path"], str(datasets.resolve() / folder["name"]))
                with self.assertRaises(HTTPError) as failure:
                    request("/api/dataset/folder", {**folder, **setup})
                self.assertEqual(failure.exception.code, 400)
                request("/api/dataset/folder", {"name": "Alpha", **setup})
                (datasets / "Other files").mkdir()
                self.assertEqual(request("/api/dataset/folders")["names"], ["Alpha", "Table 2"])
                opened = request("/api/dataset/folder", folder)
                self.assertEqual(request("/api/dataset?catalog=" + opened["id"]), created["contents"])

    def test_historical_result_keeps_saved_schema_and_evidence(self):
        with TemporaryDirectory(prefix="catan-history-") as directory:
            with running_server(workspace=Path(directory)) as (server, request):
                image = encode(BoardSample().image)
                run = run_frame("photo-game@2", image)
                # Store representative v1 keys and values without running the retired reader.
                run.provenance["pipeline"]["version"] = 1
                run.result.pop("schema_version")
                run.result["hex_layout"].pop("grid_to_frame")
                result = server.studio.save_run(run, image, "Old Setup", "image", "setup",
                                                request={"pipeline": "photo-game@1", "phase": "setup"})
                result_id = result["summary"]["id"]
                [summary] = request("/api/studio")["attempts"]
                self.assertTrue(summary["historical"])
                self.assertFalse(summary["replayable"])
                read = request("/api/studio/result?id=" + result_id)
                self.assertEqual(read.pop("availability"), {"historical": True, "replayable": False})
                self.assertEqual(read, json.loads(json.dumps(result)))
                self.assertEqual(request(result["image_url"], raw=True), image)
                mask = request(result["display"]["locator_mask"], raw=True)
                self.assertTrue(mask.startswith(bytes.fromhex("89504e470d0a1a0a")))
                with self.assertRaises(HTTPError):
                    request("/api/studio/batch", {"action": "replay", "id": result_id})
                with self.assertRaises(HTTPError) as retired:
                    request("/api/studio/fixture?id=retired")
                self.assertEqual(retired.exception.code, 404)


class VisualizerTests(unittest.TestCase):
    def test_single_request_reads_pieces_on_the_automatic_grid(self):
        sample = BoardSample()
        result = inspect(encode(sample.opening()), preset="read", region="auto")
        layout, board = result["hex_layout"], result["board"]
        self.assertEqual(layout["status"], "aligned")
        self.assertEqual(board["status"], "automatic_snapshot")
        self.assertEqual(result["alignment"], {"edges": layout["edges"], "vertices": layout["intersections"]})
        self.assertTrue(all(tile["number"] is None for tile in board["tiles"]))

    @unittest.skipIf(find_spec("numpy") is None, "NumPy is required for board reading")
    def test_unaligned_image_has_no_piece_readings(self):
        from PIL import Image

        image = BytesIO()
        Image.new("RGB", (300, 300), "#426895").save(image, format="PNG")
        result = inspect(image.getvalue(), preset="read", region="auto")
        self.assertEqual(result["hex_layout"]["status"], "alignment_failed")
        self.assertEqual(result["board"], {"status": "alignment_failed", "layout_source": "automatic"})
        self.assertNotIn("masks", result)

    def test_removed_photo_options_are_rejected(self):
        image = encode(BoardSample().image)
        for options in ({"manual_board": [0, 0, 10, 10]}, {"tray": [0, 0, 10, 10]}, {"full_tray": True}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "Unsupported pipeline options"):
                run_frame("standalone-photo@2", image, options=options)
        with self.assertRaisesRegex(ValueError, "supported preset"):
            run_frame("standalone-photo@2", image, options={"preset": "detect"})
