"""Shared catalog operations exposed by the Dataset page."""

from contextlib import closing
import json
from pathlib import Path

from ..dataset.annotations import import_external, import_revision, label_path, materialize_pending, revisions, save_review
from ..dataset.assets import image_id, image_path, model_config, model_configs, review_image, select_image, selected_image
from ..dataset.catalog import LEGACY_SET, add_media, add_source, connect, frame_rows, sha256, transaction
from ..dataset.export import export_model
from ..dataset.predictions import predictions
from ..frame.video import Recording, register_frame


def catalog_data(db):
    return {"models": model_configs(),
            "frames": [{**dict(row), "image_id": image_id(row["id"]),
                        "selected": selected_image(db, row["id"]) is not None} for row in frame_rows(db)],
            "sources": [dict(row) for row in db.execute(
                "SELECT s.id,s.title,s.group_id,g.split FROM sources s JOIN game_groups g ON g.id=s.group_id "
                "ORDER BY s.id")],
            "media": [dict(row) for row in db.execute(
                "SELECT id,source_id,path,source_start_seconds FROM media ORDER BY id")]}


def dataset_get(server, kind, query):
    with closing(connect(server.catalog)) as db:
        if kind == "":
            return catalog_data(db)
        frame_id = int(query["frame"])
        image = selected_image(db, frame_id)
        if kind == "/image":
            frame = image or db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
            if frame is None:
                raise ValueError("Unknown frame.")
            path = image_path(db, image) if image else Path(frame["path"])
            if sha256(path) != frame["sha256"]:
                raise ValueError("The saved image changed.")
            return path.read_bytes()
        if kind == "/review":
            model = query["model"]
            annotation_set = model_config(model)["annotation_set"]
            with transaction(db):
                materialize_pending(db, frame_id, model)
                history = [dict(row) for row in revisions(db, frame_id, annotation_set)]
                label = label_path(db, frame_id, model)
                current = label.read_bytes() if label.is_file() else None
                expected = history[0]["yolo_text"].encode("utf-8") if history else None
                foreign = [dict(row) for row in db.execute(
                    "SELECT id,annotation_set_id,reviewer,created_at,reviewed_empty FROM annotation_revisions "
                    "WHERE frame_id=? AND annotation_set_id!=? ORDER BY id DESC", (frame_id, annotation_set))]
            return {"history": history, "foreign": foreign, "label_present": current is not None,
                    "external_edit": current is not None and current != expected,
                    "predictions": predictions(db, frame_id, model)}
    return None


def dataset_post(server, kind, data):
    with closing(connect(server.catalog)) as db:
        if kind == "/source":
            add_source(db, data["id"], data["group"], data["split"], "local", data["locator"],
                       data["title"], data["provenance"], data["reuse_notes"])
            return catalog_data(db)
        if kind == "/recording":
            recording = server.studio.recording(data["recording"])
            media_id = add_media(db, data["source"], recording.path, recording.offset)
            return {"media": media_id}
        if kind == "/frame":
            media = db.execute("SELECT * FROM media WHERE id=?", (data["media"],)).fetchone()
            if media is None:
                raise ValueError("Choose a registered recording.")
            if sha256(media["path"]) != media["sha256"]:
                raise ValueError("The recording has changed since registration.")
            with Recording(media["path"], media["source_start_seconds"], media["sha256"]) as recording:
                frame = recording.frame(data["index"])
            catalog = Path(db.execute("PRAGMA database_list").fetchone()[2])
            frame_id = register_frame(db, media, frame, catalog.parent / "frames", crop=data.get("crop"))
            image = select_image(db, frame_id)
            return {"frame": frame_id, "image_id": image["image_id"]}
        if kind == "/export":
            return export_model(db, data["model"], data["version"])
        frame_id = data["frame"]
        if type(frame_id) is not int:
            raise ValueError("Choose a frame.")
        if kind == "/select":
            return {"image_id": select_image(db, frame_id)["image_id"]}
        if kind == "/suitability":
            review_image(db, frame_id, data["decision"], data.get("notes", ""))
            return {"review": data["decision"]}
        params = dict(reviewer=data["reviewer"], notes=data.get("notes", ""))
        if kind == "/labels":
            revision = save_review(db, frame_id, data["text"], model=data["model"],
                                   allow_empty=data.get("reviewed_empty") is True, **params)
        elif kind == "/import-external":
            revision = import_external(db, frame_id, data["model"],
                                       allow_empty=data.get("reviewed_empty") is True, **params)
        elif kind == "/import-revision":
            revision = import_revision(db, frame_id, data["model"], data["revision"], **params)
        else:
            return None
        return {"revision": revision}
