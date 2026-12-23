"""Shared catalog operations exposed by the Dataset page."""

from contextlib import closing
import json
from pathlib import Path
from uuid import uuid4

from ..dataset.annotations import import_external, import_revision, label_path, materialize_pending, revisions, save_review
from ..dataset.assets import image_id, image_path, model_config, model_configs, review_image, select_image, selected_image
from ..dataset.catalog import add_media, add_source, connect, frame_rows, sha256, transaction
from ..dataset.export import export_model
from ..dataset import boards, grid
from ..dataset.predictions import predictions
from ..frame.video import Recording, register_frame
from .dataset_proposals import (current_proposals, dataset_proposal_action, input_frame, proposal_review,
                                references, store_references)


def catalog_data(db):
    photos = boards.photos(db)
    return {"models": [*grid.WORKFLOWS.values(), *model_configs()],
            "board_folder": str(boards.board_folder(db)),
            "frames": [{**dict(row), "image_id": image_id(row["id"]),
                        "board_file": photos.get(row["id"]),
                        "selected": selected_image(db, row["id"]) is not None} for row in frame_rows(db)],
            "sources": [dict(row) for row in db.execute(
                "SELECT s.id,s.title,s.group_id,g.split FROM sources s JOIN game_groups g ON g.id=s.group_id "
                "ORDER BY s.id")],
            "media": [dict(row) for row in db.execute(
                "SELECT id,source_id,path,source_start_seconds FROM media ORDER BY id")],
            "calibrations": {row["source_id"]: {"setup_run": row["setup_run"], "start_run": row["start_run"]}
                             for row in db.execute("SELECT * FROM dataset_game_references")}}


def grid_review(server, db, frame_id, model):
    from ..board.geometry import grid_geometry
    from ..board.pixels import image_pixels
    from ..board.registration import register_board

    frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
    if frame is None:
        raise ValueError("Unknown frame.")
    setup = references(db, frame["source_id"]).get("setup_run")
    result = {"setup": setup, "sites": {}, "history": grid.grid_history(db, frame_id, model)}
    if not setup:
        return {**result, "issue": "Accept Board Setup for this source to project the grid."}
    cached = db.execute("SELECT sites FROM grid_projections WHERE frame_id=? AND setup_run=?",
                        (frame_id, setup)).fetchone()
    if not cached:
        reference = server.studio.saved_game(setup).reference
        image, crop, _ = input_frame(db, frame)
        if image == reference.image:
            geometry = grid_geometry(reference.registration.transform)
        else:
            _, geometry, details = register_board(image_pixels(image), reference.registration)
            if geometry is None:
                return {**result, "issue": "Cannot align this frame to Board Setup. " + details["reason"]}
        sites = grid.projected_sites(geometry, crop)
        if not sites:
            return {**result, "issue": "No complete board locations fit inside this crop."}
        # Keep the exact projection seen by the reviewer for later crop export.
        with transaction(db):
            db.execute("INSERT OR IGNORE INTO grid_projections VALUES (?,?,?)",
                       (frame_id, setup, json.dumps(sites)))
        cached = db.execute("SELECT sites FROM grid_projections WHERE frame_id=? AND setup_run=?",
                            (frame_id, setup)).fetchone()
    sites = grid.workflow_sites(json.loads(cached["sites"]), model)
    if not sites:
        return {**result, "issue": "Choose a frame containing at least one complete tile."}
    return {**result, "sites": sites}


def dataset_get(server, kind, query):
    with closing(connect(opened_catalog(server, query))) as db:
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
            if model in grid.WORKFLOWS:
                return grid_review(server, db, frame_id, model)
            annotation_set = model_config(model)["annotation_set"]
            with transaction(db):
                materialize_pending(db, frame_id, model)
                history = [dict(row) for row in revisions(db, frame_id, annotation_set)]
                for revision in history:
                    linked = db.execute("SELECT run_id,decisions FROM annotation_proposal_reviews WHERE revision_id=?",
                                        (revision["id"],)).fetchone()
                    if linked:
                        revision["proposal_review"] = {"run": linked["run_id"], **json.loads(linked["decisions"])}
                label = label_path(db, frame_id, model)
                current = label.read_bytes() if label.is_file() else None
                expected = history[0]["yolo_text"].encode("utf-8") if history else None
                foreign = [dict(row) for row in db.execute(
                    "SELECT id,annotation_set_id,reviewer,created_at,reviewed_empty FROM annotation_revisions "
                    "WHERE frame_id=? AND annotation_set_id!=? ORDER BY id DESC", (frame_id, annotation_set))]
                source = db.execute("SELECT source_id FROM frames WHERE id=?", (frame_id,)).fetchone()
                if not source:
                    raise ValueError("Unknown frame.")
                calibration = references(db, source["source_id"])
            return {"history": history, "foreign": foreign, "label_present": current is not None,
                    "external_edit": current is not None and current != expected,
                    "predictions": predictions(db, frame_id, model), "calibration": calibration,
                    "proposal": current_proposals(db, frame_id, model, calibration)}
    return None


def opened_catalog(server, values):
    path = server.open_catalogs.get(values.get("catalog"))
    if path is None or not path.is_file():
        raise ValueError("Open or create the catalog first.")
    return path


def dataset_post(server, kind, data, *, image=None):
    if kind == "/open":
        entered = data.get("path", "").strip()
        path = Path(entered).expanduser().resolve() if entered else Path(server.catalog).resolve()
        if data.get("create") is True:
            if path.exists():
                raise ValueError("This catalog already exists. Open it instead.")
        elif not path.is_file():
            raise ValueError("This catalog does not exist. Use Create catalog.")
        with closing(connect(path)) as db:
            contents = catalog_data(db)
        key = uuid4().hex
        server.open_catalogs[key] = path
        return {"id": key, "contents": contents}
    with closing(connect(opened_catalog(server, data))) as db:
        if kind == "/from-image":
            studio = server.studio
            item = studio.result(data["id"])["summary"]
            if item["workflow"] != "image" or item["batch"] != studio.batch_id or studio.stale_image(item):
                raise ValueError("Choose a photo from the current sequence.")
            setup, opening = item["setup"], item["opening"]
            if item["id"] == studio.setup:
                setup = item["id"]
            if item["id"] == studio.opening:
                opening = item["id"]
            source = data.get("source")
            current = references(db, source) if source else {}
            if setup and current and (current["setup_run"] != setup or
                                     (opening and current["start_run"] not in (None, opening))):
                raise ValueError("This game uses different markers. Review its references before importing.")
            result = boards.import_board(db, studio.source(item["id"]), source=source, game=data.get("game"))
            if setup:
                studio.keep_image_references(setup, opening)
                store_references(db, result["source"], setup, opening or current.get("start_run"))
                boards.write_labels(db)
            return result
        if kind == "/upload":
            return boards.import_board(db, image, source=data.get("source"), game=data.get("game"))
        if kind == "/csv":
            boards.write_labels(db)
            return {"file": str(boards.board_folder(db) / "labels.csv")}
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
            model = data["model"]
            split = dict(train_percent=data.get("train_percent"), seed=data.get("split_seed", 42))
            export = (grid.export_grid(db, data["version"], model, **split) if model in grid.WORKFLOWS
                      else export_model(db, model, data["version"], **split))
            if data.get("colab") is True:
                from ..training.colab import prepare_colab
                export.update(prepare_colab(Path(export["dataset"]).parent))
            return export
        frame_id = data["frame"]
        if type(frame_id) is not int:
            raise ValueError("Choose a frame.")
        if kind in {"/marker", "/accept-marker", "/reuse-markers", "/propose"}:
            result = dataset_proposal_action(server, db, kind, data, frame_id)
            if kind in {"/accept-marker", "/reuse-markers"}:
                sync_reviews(db)
            return result
        if kind == "/select":
            return {"image_id": select_image(db, frame_id)["image_id"]}
        if kind == "/suitability":
            review_image(db, frame_id, data["decision"], data.get("notes", ""))
            sync_reviews(db)
            return {"review": data["decision"]}
        params = dict(reviewer=data["reviewer"], notes=data.get("notes", ""))
        if kind == "/labels":
            if data["model"] in grid.WORKFLOWS:
                revision = grid.save_grid(db, frame_id, data["setup"], data["labels"],
                                          model=data["model"], base=data.get("base"), **params)
            else:
                revision = save_review(db, frame_id, data["text"], model=data["model"],
                                       allow_empty=data.get("reviewed_empty") is True,
                                       proposal_review=proposal_review(db, frame_id, data["model"], data), **params)
        elif kind == "/import-external":
            revision = import_external(db, frame_id, data["model"],
                                       allow_empty=data.get("reviewed_empty") is True, **params)
        elif kind == "/import-revision":
            revision = import_revision(db, frame_id, data["model"], data["revision"], **params)
        else:
            return None
        sync_reviews(db)
        return {"revision": revision}


def sync_reviews(db):
    try:
        boards.write_labels(db)
    except OSError as exc:
        raise ValueError("Catalog saved. Close labels.csv if open and use Refresh CSV to sync the file.") from exc
