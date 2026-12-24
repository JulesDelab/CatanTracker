"""Exercise portable reviews through the same HTTP routes used in the visualizer."""

import csv
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from zipfile import ZipFile

from vision.labeling import dictionary
from vision.tests.board_sample import BoardSample, encode
from vision.tests.test_visualizer import running_server

API = "/api/dataset/"
BUILDINGS = ["settlement", "city"]


def create(request, name, **selection):
    result = request(API + "folder", dict(name=name, create=True, selection=selection))
    [model] = result["contents"]["models"]
    return dict(catalog=result["id"], model=model["id"], pipeline="photo-game@2", players=4)


def upload(request, body, image, **game):
    return request(API + "upload?" + urlencode(dict(catalog=body["catalog"], **game)), encode(image))["frame"]


def calibrate(request, body, sample):
    for image, phase in ((sample.image, "setup"), (sample.opening(), "start")):
        frame = upload(request, body, image, **({"game": "one"} if phase == "setup" else {"source": "one"}))
        data = dict(body, frame=frame, phase=phase)
        preview = request(API + "marker", data)["preview"]
        request(API + "accept-marker", dict(data, id=preview["summary"]["id"]))
    return dict(body, frame=frame)


def review(request, body):
    return request(API + "review?" + urlencode({k: body[k] for k in ("catalog", "frame", "model")}))


class PortableTests(unittest.TestCase):
    def test_dictionary(self):
        spec = dictionary.dictionary()
        self.assertEqual(set(spec["targets"]), {t for group in spec["groups"].values() for t in group})
        self.assertEqual(len(spec["attributes"]["settlement"]["location"]), 54)
        tokens = dictionary.freeze(dict(task="number", targets=["number_token"], attributes={"number": ["9", "6"]}))
        self.assertEqual(tokens["labels"], {"6": 0, "9": 1})
        self.assertEqual(tokens["suggest"], ["location"])
        for selection in [dict(task="intersection", targets=["road"]), dict(task="boxes", targets=["die"], suggest=["type"]),
                          dict(task="number", targets=["number_token"], attributes={"number": ["7"]})]:
            with self.assertRaises(ValueError):
                dictionary.freeze(selection)

    def test_move_boxes_and_export(self):
        sample = BoardSample()
        with TemporaryDirectory() as destination:
            copied = Path(destination) / "datasets" / "copy"
            with TemporaryDirectory() as original, running_server(
                    workspace=Path(original) / "runs", datasets_root=Path(original) / "datasets") as (_, request):
                path = Path(original) / "datasets" / "pieces"
                body = create(request, path.name, targets=BUILDINGS, task="boxes", attributes={"color": ["red", "blue"]},
                              suggest=["location", "type", "color"])
                body = calibrate(request, body, sample)
                batch = request(API + "propose", body)["proposal"]
                boxes = batch["boxes"]
                self.assertTrue(boxes)
                for box in boxes:
                    self.assertEqual(box["class"], "settlement")
                    self.assertEqual(box["yolo"][0], 0)
                    self.assertTrue(box["id"].startswith("V"))
                    self.assertIn(box["attributes"].get("color"), ("red", "blue", None))
                request(API + "suitability", dict(body, decision="approved"))
                line = " ".join(map(str, boxes[0]["yolo"]))
                submission = dict(body, reviewer="A", text=line, attributes=[{"color": "red"}],
                                  proposal_review=dict(id=batch["id"], links=[boxes[0]["id"]],
                                                       rejected=[box["id"] for box in boxes[1:]]))
                for change in [dict(text="2 .5 .5 .1 .1"), dict(attributes=[{"color": "white"}])]:
                    with self.assertRaises(HTTPError):
                        request(API + "labels", {**submission, **change})
                request(API + "labels", submission)
                request(API + "labels", dict(submission, attributes=[{"color": "blue"}]))
                source = dict(catalog=body["catalog"], id="two", group="second", title="Two",
                              locator="photo", provenance="generated", reuse_notes="tests")
                with self.assertRaises(HTTPError):
                    request(API + "source", dict(source, split="val"))
                request(API + "source", source)
                play = sample.opening()
                sample.robber(play, "T11")
                other = dict(body, frame=upload(request, body, play, source="two"))
                request(API + "suitability", dict(other, decision="approved"))
                request(API + "labels", dict(other, reviewer="B", text="1 .5 .5 .1 .1"))
                before = review(request, body)
                self.assertEqual(len(before["history"]), 2)
                copytree(path, copied)
            extended = dictionary.dictionary()
            extended["targets"] = ["new_target", *reversed(extended["targets"])]
            with patch.object(dictionary, "dictionary", return_value=extended), running_server(
                    workspace=Path(destination) / "fresh", datasets_root=copied.parent) as (_, request):
                self.assertIn("new_target", request(API + "dictionary")["targets"])
                self.assertEqual(request(API + "folders")["names"], [copied.name])
                result = request(API + "folder", {"name": copied.name})
                body["catalog"] = result["id"]
                self.assertEqual(result["contents"]["dataset"]["labels"], {"settlement": 0, "city": 1})
                self.assertEqual(review(request, body), before)
                self.assertEqual(request(API + "image?" + urlencode(body), raw=True), encode(sample.opening()))
                run = request("/api/studio/result?id=" + batch["id"])
                self.assertEqual(request(run["display"]["registration_setup"], raw=True), encode(sample.image))
                self.assertTrue(request(API + "propose", body)["proposal"]["boxes"])
                exported = request(API + "export", dict(catalog=body["catalog"], model=body["model"], version="moved"))
                self.assertTrue(Path(exported["archive"]).is_file())
                with ZipFile(exported["archive"]) as bundle:
                    manifest = json.loads(bundle.read("manifest.json"))
                self.assertEqual(manifest["classes"], BUILDINGS)
                self.assertEqual(len({f["group_id"] for f in manifest["samples"]}), 2)
                self.assertTrue(all("split" not in f for f in manifest["samples"]))
                with (copied / "labels.csv").open(encoding="utf-8-sig") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual([(r["class_id"], r["color"]) for r in rows if r["class"]],
                                 [("0", "blue"), ("1", "")])
                self.assertNotIn("split", rows[0])

    def test_intersections(self):
        sample = BoardSample()
        with TemporaryDirectory() as tmp, running_server(
                workspace=Path(tmp) / "runs", datasets_root=Path(tmp) / "datasets") as (_, request):
            body = create(request, "grid", targets=BUILDINGS, task="intersection", suggest=["type", "location"])
            body = calibrate(request, body, sample)
            data = review(request, body)
            self.assertEqual(len(data["sites"]), 54)
            self.assertEqual({site["head"] for site in data["sites"].values()}, {"intersection"})
            run = request(API + "propose", body)["proposal"]
            result = review(request, body)
            self.assertTrue(result["suggestions"])
            self.assertTrue(all(hint == {"class": "settlement"} for hint in result["suggestions"].values()))
            self.assertEqual(result["history"], [])
            request(API + "suitability", dict(body, decision="approved"))
            body.update(reviewer="Test", setup=data["setup"], suggestion_id=run["id"])
            for label in [{"class": "road"}, {"class": "settlement", "color": "red"}]:
                with self.assertRaises(HTTPError):
                    request(API + "labels", dict(body, labels={"V01": label}))
            labels = {f"V{i:02}": {"class": name} for i, name in enumerate(
                ["settlement", "empty", "unknown", "occluded", "out_of_scope"], 1)}
            request(API + "labels", dict(body, labels=labels))
            [revision] = review(request, body)["history"]
            self.assertEqual(revision["suggestion_id"], run["id"])
            self.assertEqual(revision["labels"], labels)

            second = sample.image.copy()
            second.putpixel((0, 0), (0, 0, 0))
            other = dict(body, frame=upload(request, body, second, game="two"), phase="setup")
            setup = request(API + "marker", other)["preview"]["summary"]["id"]
            request(API + "accept-marker", dict(other, id=setup))
            request(API + "suitability", dict(other, decision="approved"))
            review(request, other)
            request(API + "labels", dict(other, setup=setup, suggestion_id=None, labels={"V01": {"class": "city"}}))
            exported = request(API + "export", dict(catalog=body["catalog"], model=body["model"], version="v1"))
            with ZipFile(exported["archive"]) as bundle:
                manifest = json.loads(bundle.read("manifest.json"))
            self.assertEqual(manifest["heads"], {"intersection": ["empty", *BUILDINGS]})
            self.assertCountEqual([(row["class"], row["class_id"]) for row in manifest["samples"]],
                                  [("empty", 0), ("settlement", 1), ("city", 2)])
            self.assertTrue(all("split" not in row for row in manifest["samples"]))

    def test_location_only_boxes(self):
        sample = BoardSample()
        with TemporaryDirectory() as tmp, running_server(
                workspace=Path(tmp) / "runs", datasets_root=Path(tmp) / "datasets") as (_, request):
            body = create(request, "boxes", targets=BUILDINGS, task="boxes", suggest=["location"])
            body = calibrate(request, body, sample)
            batch = request(API + "propose", body)["proposal"]
            boxes = batch["boxes"]
            self.assertTrue(boxes)
            for box in boxes:
                self.assertTrue(box["id"].startswith("V"))
                self.assertIsNone(box["class"])
                self.assertIsNone(box["yolo"][0])
                self.assertFalse(box["attributes"])
            request(API + "suitability", dict(body, decision="approved"))
            first = boxes[0]
            line = "0 " + " ".join(map(str, first["yolo"][1:]))
            decisions = dict(id=batch["id"], links=[first["id"]], rejected=[box["id"] for box in boxes[1:]])
            request(API + "labels", dict(body, reviewer="Test", text=line, proposal_review=decisions))
            [revision] = review(request, body)["history"]
            self.assertEqual(revision["proposal_review"]["proposals"][first["id"]], "corrected")

    def test_token_subset(self):
        with TemporaryDirectory() as tmp, running_server(
                workspace=Path(tmp) / "runs", datasets_root=Path(tmp) / "datasets") as (_, request):
            folder = Path(tmp) / "datasets" / "tokens"
            body = create(request, folder.name, targets=["number_token"], task="number", attributes={"number": ["6", "9"]})
            body.update(frame=upload(request, body, BoardSample().image, setup="one"), phase="setup")
            setup = request(API + "marker", body)["preview"]["summary"]["id"]
            request(API + "accept-marker", dict(body, id=setup))
            data = review(request, body)
            self.assertEqual(len(data["sites"]), 19)
            self.assertNotIn("suggestions", data)
            with self.assertRaises(HTTPError):
                request(API + "propose", body)
            request(API + "suitability", dict(body, decision="approved"))
            body.update(setup=setup, reviewer="Test")
            with self.assertRaises(HTTPError):
                request(API + "labels", dict(body, labels={"T11": {"class": "8"}}))
            request(API + "labels", dict(body, labels={"T11": {"class": "9"}, "T12": {"class": "out_of_scope"}}))
            with (folder / "labels.csv").open(encoding="utf-8-sig") as stream:
                first, second = csv.DictReader(stream)
            self.assertEqual((first["class_id"], first["number"]), ("1", "9"))
            self.assertEqual((second["class_id"], second["number"]), ("", ""))
