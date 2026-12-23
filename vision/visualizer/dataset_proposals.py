"""Dataset calibration, current-frame proposals and review provenance."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageChops, ImageOps

from ..dataset.annotations import parse_yolo
from ..dataset.assets import image_path, model_config, selected_image
from ..dataset.catalog import frame_origins, sha256 as file_hash, transaction
from ..dataset.piece_proposals import piece_boxes
from ..frame.images import image_size
from ..frame.video import Recording
from ..pipelines.game import Game
from ..pipelines.runner import load_definition, run_frame


def references(db, source):
    row = db.execute("SELECT setup_run,start_run FROM dataset_game_references WHERE source_id=?", (source,)).fetchone()
    return dict(row) if row else {}


def current_proposals(db, frame, model, calibration):
    rows = db.execute("SELECT payload FROM dataset_proposal_runs WHERE frame_id=? AND model=? ORDER BY rowid DESC",
                      (frame, model))
    for row in rows:
        batch = json.loads(row["payload"])
        if batch["calibration"] == calibration:
            return batch
    return None


def verify_image(path, digest):
    data = Path(path).read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("The saved image changed.")
    return data


def input_frame(db, frame):
    selected = selected_image(db, frame["id"])
    data = verify_image(image_path(db, selected) if selected else frame["path"], frame["sha256"])
    size = image_size(data)
    crop = json.loads(frame["crop_xyxy"]) if frame["crop_xyxy"] else None
    if frame["media_id"] is None or frame["decoded_frame"] is None:
        # A standalone crop can serve as its own registered image.
        return data, [0, 0, *size], None
    media = db.execute("SELECT * FROM media WHERE id=?", (frame["media_id"],)).fetchone()
    observation = {"index": frame["decoded_frame"], "source_seconds": frame["source_seconds"],
                   "recording_sha256": media["sha256"], "source_offset": media["source_start_seconds"],
                   "time_basis": frame["time_basis"], "image_sha256": frame["sha256"], "size": size}
    if crop is None:
        return data, [0, 0, *size], observation
    if file_hash(media["path"]) != media["sha256"]:
        raise ValueError("The recording has changed since registration.")
    with Recording(media["path"], media["source_start_seconds"], media["sha256"]) as recording:
        original = recording.frame(frame["decoded_frame"])
    with Image.open(BytesIO(original.image)) as full, Image.open(BytesIO(data)) as saved:
        pixels = full.convert("RGB").crop(crop)
        catalog_pixels = ImageOps.exif_transpose(saved).convert("RGB")
        if pixels.size != catalog_pixels.size or ImageChops.difference(pixels, catalog_pixels).getbbox() is not None:
            raise ValueError("The recording crop does not match the exact catalog image.")
    return original.image, crop, original.metadata()


def inspect_frame(server, db, frame, data, calibration, phase, *, classes=None):
    studio = server.studio
    definition = load_definition(data["pipeline"], studio.definitions_root)
    if definition["reader"] != "game.Game.inspect":
        raise ValueError("Choose a photo game pipeline.")
    image, crop, observation = input_frame(db, frame)
    if phase == "setup":
        context = Game(f"dataset:{frame['source_id']}", data["players"], revision_nonce=uuid4().hex)
    else:
        if not calibration.get("setup_run"):
            raise ValueError("Accept Board Setup first.")
        context = studio.saved_game(calibration["setup_run"],
                                    calibration.get("start_run") if phase == "gameplay" else None)
        if phase == "gameplay" and context.palette is None:
            raise ValueError("Accept Opening Complete first.")
        if phase == "start" and observation:
            setup_frame = studio.result(calibration["setup_run"])["summary"]["frame"]
            if (setup_frame and setup_frame["recording_sha256"] == observation["recording_sha256"]
                    and observation["index"] <= setup_frame["index"]):
                raise ValueError("Choose an Opening Complete frame after Board Setup.")
    run = run_frame(definition, image, context=context, observation=observation,
                    options={"weights": None, "number_templates": server.number_templates,
                             "orientation": data.get("orientation", 0)})
    if classes is not None and not run.issue:
        opening = context.opening_digest == run.provenance["image_sha256"]
        run.result["annotation_target"] = {"crop": crop, "boxes": piece_boxes(run, crop, classes, opening=opening)}
    name = f"Dataset · Frame {frame['id']}"
    item = studio.save_run(run, image, name, "dataset", phase, frame=observation,
                           request={"catalog": data["catalog"], "frame": frame["id"], "source": frame["source_id"],
                                    "setup": calibration.get("setup_run") if phase != "setup" else None})
    return item


def store_references(db, source, setup, start):
    with transaction(db):
        db.execute("INSERT INTO dataset_game_references VALUES (?,?,?) "
                   "ON CONFLICT(source_id) DO UPDATE SET setup_run=excluded.setup_run,start_run=excluded.start_run",
                   (source, setup, start))
    return references(db, source)


def dataset_proposal_action(server, db, kind, data, frame_id):
    studio = server.studio
    frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
    if frame is None:
        raise ValueError("Choose a catalog image.")
    source = frame["source_id"]
    calibration = references(db, source)
    if kind == "/marker":
        phase = data["phase"]
        if phase not in {"setup", "start"}:
            raise ValueError("Choose Board Setup or Opening Complete.")
        return {"preview": inspect_frame(server, db, frame, data, calibration, phase)}
    if kind == "/accept-marker":
        item = studio.result(data["id"])
        original = item["request"]
        phase = item["summary"]["phase"]
        if (item["summary"]["workflow"] != "dataset" or item["issue"] or phase not in {"setup", "start"}
                or original["catalog"] != data["catalog"] or original["source"] != source
                or original["frame"] != frame_id):
            raise ValueError("Preview a successful marker for this image first.")
        if phase == "setup":
            studio.saved_game(data["id"])
            if calibration.get("setup_run") == data["id"]:
                return {"calibration": calibration}
            return {"calibration": store_references(db, source, data["id"], None)}
        if original["setup"] != calibration.get("setup_run"):
            raise ValueError("Preview Opening Complete against the accepted Board Setup.")
        studio.saved_game(original["setup"], data["id"])
        return {"calibration": store_references(db, source, original["setup"], data["id"])}
    if kind == "/reuse-markers":
        if recording := data.get("recording"):
            video = studio.video_games.get(recording)
            if video is None or video.start_result is None:
                raise ValueError("Accept Board Setup and Opening Complete in Video Processing first.")
            digest = studio.recording(recording).digest
            source_media = {row["media_id"] for row in frame_origins(db, frame_id) if row["source_id"] == source}
            media_ids = {row["id"] for row in db.execute("SELECT id FROM media WHERE source_id=? AND sha256=?",
                                                        (source, digest))}
            if source_media.isdisjoint(media_ids):
                raise ValueError("Select an image from that recording first.")
            setup, start = video.setup_result, video.start_result
        else:
            setup, start = studio.setup, studio.opening
            if not setup or not start:
                raise ValueError("Accept Board Setup and Opening Complete in Image Processing first.")
            studio.keep_image_references(setup, start)
        studio.saved_game(setup, start)
        return {"calibration": store_references(db, source, setup, start)}
    model = data["model"]
    classes = model_config(model)["classes"]
    item = inspect_frame(server, db, frame, data, calibration, "gameplay", classes=classes)
    if item["issue"]:
        return {"result": item["summary"]["id"], "issue": item["issue"]}
    batch = {"id": item["summary"]["id"], "calibration": calibration, "image_sha256": frame["sha256"],
             "boxes": item["result"]["annotation_target"]["boxes"]}
    with transaction(db):
        db.execute("INSERT INTO dataset_proposal_runs VALUES (?,?,?,?)",
                   (batch["id"], frame_id, model, json.dumps(batch)))
    return {"proposal": batch}


def proposal_review(db, frame_id, model, data):
    review = data.get("proposal_review")
    if review is None:
        return None
    if not isinstance(review, dict):
        raise ValueError("Invalid proposal review.")
    row = db.execute("SELECT payload FROM dataset_proposal_runs WHERE id=? AND frame_id=? AND model=?",
                     (review["id"], frame_id, model)).fetchone()
    if row is None:
        raise ValueError("This proposal run belongs to a different image or model.")
    original = {box["id"]: box["yolo"] for box in json.loads(row["payload"])["boxes"]}
    boxes = parse_yolo(data["text"])
    links, rejected = review["links"], review["rejected"]
    if not isinstance(links, list) or not isinstance(rejected, list) or len(links) != len(boxes):
        raise ValueError("Proposal review does not match the draft boxes.")
    ids = [key for key in links if key is not None] + rejected
    if any(not isinstance(key, str) or key not in original for key in ids) or len(ids) != len(set(ids)):
        raise ValueError("Each reviewed proposal must belong to this run and have one decision.")
    decisions = {key: "rejected" for key in rejected}
    for key, box in zip(links, boxes):
        if key is not None:
            unchanged = all(abs(a - b) < 1e-7 for a, b in zip(box, original[key]))
            decisions[key] = "accepted" if unchanged else "corrected"
    return review["id"], json.dumps({"proposals": decisions, "links": links, "manual_boxes": links.count(None)},
                                   sort_keys=True)
