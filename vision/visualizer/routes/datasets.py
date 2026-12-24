"""Review and export operations for the Dataset page."""

from contextlib import closing
import json
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from ...labeling.annotations import materialize_pending, revisions, save_review
from ...labeling.assets import image_id, model_config, review_image, select_image
from ...labeling.catalog import add_media, add_source, connect, frame_rows, sha256, transaction
from ...labeling.export import export_directory, export_model
from ...labeling import boards, dictionary, grid, portable
from ...reporting.artifacts import atomic_write, scratch_directory
from ...recordings import Recording, register_frame
from .dataset_proposals import (current_proposals, dataset_proposal_action, input_frame, proposal_review,
                                references, store_references)


def dataset_data(db, config):
    photos = boards.photos(db)
    model = portable.workflow(config)
    workflow = (grid.workflow_config(db, model) if model in grid.WORKFLOWS else
                dict(id=model, title="Bounding boxes", classes=portable.classes(config), dataset=config))
    return {"models": [workflow], "dataset": config,
            "board_folder": str(boards.board_folder(db)),
            "frames": [{**dict(row), "image_id": image_id(row["id"]),
                        "board_file": photos[row["id"]]} for row in frame_rows(db)],
            "sources": [dict(row) for row in db.execute(
                "SELECT id,title,group_id FROM sources ORDER BY id")],
            "media": [dict(row) for row in db.execute(
                "SELECT id,source_id,path,source_start_seconds FROM media ORDER BY id")],
            "calibrations": {row["source_id"]: {"setup_run": row["setup_run"], "start_run": row["start_run"]}
                             for row in db.execute("SELECT * FROM dataset_game_references")}}


def grid_review(server, db, frame_id, model, config):
    from ...board.geometry import grid_geometry
    from ...board.pixels import image_pixels
    from ...board.registration import register_board

    frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
    if frame is None:
        raise ValueError("Unknown frame.")
    calibration = references(db, frame["source_id"])
    setup = calibration.get("setup_run")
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
    sites = grid.workflow_sites(json.loads(cached["sites"]), model, config)
    if not sites:
        return {**result, "issue": "Choose a frame containing at least one complete location."}
    batch = current_proposals(db, frame_id, model, calibration)
    if batch:
        result.update(suggestion_id=batch["id"], suggestions={
            key: value for key, value in batch["suggestions"].items() if key in sites})
    return {**result, "sites": sites}


def check_workflow(db, data):
    config = portable.config_for(db)
    if config is None:
        raise ValueError("Open a dataset folder first.")
    if "model" in data and data["model"] != portable.workflow(config):
        raise ValueError("Use the selected dataset workflow.")
    return config


def valid_dataset_name(name):
    return (isinstance(name, str) and bool(name) and name == name.strip() and not name.endswith(".")
            and all(ord(char) >= 32 and char not in '<>:"/\\|?*' for char in name)
            and not PureWindowsPath(name).is_reserved())


def dataset_folders(root):
    try:
        folders = list(root.iterdir())
    except FileNotFoundError:
        return []
    return sorted((folder.name for folder in folders
                   if valid_dataset_name(folder.name) and not folder.is_symlink()
                   and folder.is_dir() and folder.resolve() == folder and portable.folder_catalog(folder)),
                  key=str.casefold)


def dataset_get(server, kind, query):
    if kind == "/dictionary":
        return dictionary.dictionary()
    if kind == "/folders":
        return {"root": str(server.datasets_root), "names": dataset_folders(server.datasets_root)}
    if kind not in {"", "/image", "/review"}:
        return None
    with closing(connect(opened_dataset(server, query))) as db:
        config = check_workflow(db, query)
        if kind == "":
            return dataset_data(db, config)
        frame_id = int(query["frame"])
        if kind == "/image":
            frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
            if frame is None:
                raise ValueError("Unknown frame.")
            path = Path(frame["path"])
            if sha256(path) != frame["sha256"]:
                raise ValueError("The saved image changed.")
            return path.read_bytes()
        model = query["model"]
        if model in grid.WORKFLOWS:
            return grid_review(server, db, frame_id, model, config)
        annotation_set = model_config(model)["annotation_set"]
        with transaction(db):
            source = db.execute("SELECT source_id FROM frames WHERE id=?", (frame_id,)).fetchone()
            if source is None:
                raise ValueError("Unknown frame.")
            materialize_pending(db, frame_id, model)
            history = [dict(row) for row in revisions(db, frame_id, annotation_set)]
            for revision in history:
                revision["attributes"] = portable.attributes_for(db, revision["id"])
                linked = db.execute("SELECT run_id,decisions FROM annotation_proposal_reviews WHERE revision_id=?",
                                    (revision["id"],)).fetchone()
                if linked:
                    revision["proposal_review"] = {"run": linked["run_id"], **json.loads(linked["decisions"])}
            calibration = references(db, source["source_id"])
        return {"history": history, "calibration": calibration,
                "proposal": current_proposals(db, frame_id, model, calibration)}


def opened_dataset(server, values):
    path = server.open_datasets.get(values.get("catalog"))
    if path is None or not path.is_file():
        raise ValueError("Open or create a dataset folder first.")
    return path


def dataset_post(server, kind, data, *, image=None):
    if kind == "/folder":
        name = data.get("name")
        if not valid_dataset_name(name):
            raise ValueError("Enter a valid dataset folder name.")
        root = server.datasets_root / name
        if root.is_symlink() or root.resolve() != root:
            raise ValueError("Choose a folder in the dataset location.")
        path = portable.open_folder(root, server.studio, create=data.get("create") is True,
                                    selection=data.get("selection"))
        with closing(connect(path)) as db:
            contents = dataset_data(db, check_workflow(db, data))
        key = uuid4().hex
        server.open_datasets[key] = path
        return {"id": key, "contents": contents, "name": root.name, "path": str(root)}
    if kind not in {"/from-image", "/upload", "/csv", "/source", "/recording", "/frame", "/export",
                    "/marker", "/accept-marker", "/reuse-markers", "/propose", "/suitability", "/labels"}:
        return None
    with closing(connect(opened_dataset(server, data))) as db:
        config = check_workflow(db, data)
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
            if config["task"] == "number":
                opening = None
            source = data.get("source")
            current = references(db, source) if source else {}
            if setup and current and (current["setup_run"] != setup or
                                     (opening and current["start_run"] not in (None, opening))):
                raise ValueError("This source uses different markers. Review its references before importing.")
            result = boards.import_board(db, studio.source(item["id"]), source=source,
                                         game=data.get("game"), setup=data.get("setup"))
            if setup:
                portable.keep_runs(db, studio, setup, opening)
                start = None if config["task"] == "number" else opening or current.get("start_run")
                store_references(db, result["source"], setup, start)
                boards.write_labels(db)
            return result
        if kind == "/upload":
            return boards.import_board(db, image, source=data.get("source"),
                                       game=data.get("game"), setup=data.get("setup"))
        if kind == "/csv":
            boards.write_labels(db)
            return {"file": str(boards.csv_path(db))}
        if kind == "/source":
            if data.keys() - {"catalog", "id", "group", "locator", "title", "provenance", "reuse_notes"}:
                raise ValueError("Source registration accepts identity and provenance fields only.")
            add_source(db, data["id"], data["group"], "local", data["locator"],
                       data["title"], data["provenance"], data["reuse_notes"])
            return dataset_data(db, config)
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
            frame_id = register_frame(db, media, frame, boards.board_folder(db), crop=data.get("crop"))
            if data.get("crop"):
                atomic_write(portable.root_for(db) / "history" / "frames" / f"{frame_id}.png", frame.image)
            sync_reviews(db)
            image = select_image(db, frame_id)
            return {"frame": frame_id, "image_id": image["image_id"]}
        if kind == "/export":
            from ...training.dataset_zip import prepare_dataset_zip

            if data.keys() - {"catalog", "model", "version"}:
                raise ValueError("Export accepts only a dataset, model and version.")
            model = data["model"]
            version = data["version"]
            target = export_directory(db, model, version)
            if target.exists():
                raise ValueError("That export version already exists.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with scratch_directory(target.parent, ".training-export-") as scratch:
                staging = scratch / "dataset"
                if model in grid.WORKFLOWS:
                    grid.export_grid(db, version, model, destination=staging)
                else:
                    export_model(db, model, version, destination=staging)
                package = prepare_dataset_zip(staging)
                output = scratch / "output"
                output.mkdir()
                archive_name = f"{model}-{version}.zip"
                Path(package["archive"]).rename(output / archive_name)
                output.rename(target)
            return {**package, "archive": str(target / archive_name)}
        frame_id = data["frame"]
        if type(frame_id) is not int:
            raise ValueError("Choose a frame.")
        if kind in {"/marker", "/accept-marker", "/reuse-markers", "/propose"}:
            result = dataset_proposal_action(server, db, kind, data, frame_id, config)
            if kind in {"/accept-marker", "/reuse-markers"}:
                sync_reviews(db)
            return result
        if kind == "/suitability":
            review_image(db, frame_id, data["decision"], data.get("notes", ""))
            sync_reviews(db)
            return {"review": data["decision"]}
        params = dict(reviewer=data["reviewer"], notes=data.get("notes", ""))
        if data["model"] in grid.WORKFLOWS:
            revision = grid.save_grid(db, frame_id, data["setup"], data["labels"],
                                      model=data["model"], base=data.get("base"),
                                      suggestion_id=data.get("suggestion_id"), **params)
        else:
            revision = save_review(db, frame_id, data["text"], model=data["model"],
                                   allow_empty=data.get("reviewed_empty") is True, attributes=data.get("attributes"),
                                   proposal_review=proposal_review(db, frame_id, data["model"], data, config), **params)
        sync_reviews(db)
        return {"revision": revision}


def sync_reviews(db):
    try:
        boards.write_labels(db)
    except OSError as exc:
        raise ValueError("Dataset saved. Close labels.csv if open and use Refresh CSV to sync the file.") from exc
