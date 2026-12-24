"""Numbered dataset photos and a CSV snapshot of their current reviews."""

import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

from ..images import image_size
from ..reporting.artifacts import atomic_write
from .annotations import parse_yolo
from .catalog import add_frame, add_source, get_source, transaction
from .grid import workflow_sites
from . import portable


def board_folder(db):
    return portable.root_for(db) / "images"


def csv_path(db):
    return portable.root_for(db) / "labels.csv"


def photos(db):
    return {row["id"]: Path(row["path"]).name for row in db.execute("SELECT id,path FROM frames")}


def import_board(db, data, *, source=None, game=None, setup=None):
    width, height = image_size(data)
    digest = sha256(data).hexdigest()
    suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg"
    folder = board_folder(db)
    path = None
    try:
        with transaction(db):
            if not source:
                config = portable.config_for(db)
                number_task = bool(config and config["task"] == "number")
                label = "board setup" if number_task else "game"
                source = ((setup if number_task else game) or "").strip()
                if not source or len(source) > 100:
                    raise ValueError(f"Enter a {label} name of up to 100 characters.")
                if db.execute("SELECT 1 FROM sources WHERE id=? OR group_id=?", (source, source)).fetchone():
                    raise ValueError(f"That {label} exists. Choose it from the menu.")
                add_source(db, source, source, "local", "board:" + source, source,
                           "Direct board photo upload", "Local development")
            get_source(db, source)
            old = db.execute("SELECT id,source_id FROM frames WHERE sha256=?", (digest,)).fetchone()
            if old:
                if old["source_id"] != source:
                    raise ValueError("This exact image already belongs to another source.")
                filename = photos(db).get(old["id"])
                if filename:
                    if (folder / filename).read_bytes() != data:
                        raise ValueError("The numbered photo changed on disk.")
                    return dict(frame=old["id"], filename=filename, source=source, duplicate=True)
            folder.mkdir(parents=True, exist_ok=True)
            last = max((int(p.stem) for p in folder.iterdir() if p.stem.isdecimal()), default=0)
            number = max(last, max((int(Path(name).stem) for name in photos(db).values() if Path(name).stem.isdecimal()), default=0)) + 1
            target = folder / f"{number:06d}{suffix}"
            with target.open("xb") as stream:
                path = target
                stream.write(data)
            frame = add_frame(db, source, path, time_basis="board-upload", width=width, height=height)
            write_labels(db)
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return dict(frame=frame, filename=target.name, source=source, duplicate=False)


def current_labels(db, frame, config):
    # A replacement Setup may change orientation. Never apply a previous grid's labels to it.
    for row in db.execute(
            "SELECT g.*,p.sites FROM grid_revisions g JOIN grid_projections p USING(frame_id,setup_run) "
            "JOIN frames f ON f.id=g.frame_id JOIN dataset_game_references r "
            "ON r.source_id=f.source_id AND r.setup_run=g.setup_run WHERE g.frame_id=? "
            "AND g.id IN (SELECT max(id) FROM grid_revisions WHERE frame_id=? GROUP BY workflow,setup_run) "
            "ORDER BY g.workflow", (frame, frame)):
        sites = workflow_sites(json.loads(row["sites"]), row["workflow"], config)
        for key, label in json.loads(row["labels"]).items():
            yield dict(workflow=row["workflow"], revision=row["id"], setup=row["setup_run"],
                       location=key, **sites[key], **label)
    for row in db.execute("SELECT * FROM annotation_revisions WHERE id IN "
                          "(SELECT max(id) FROM annotation_revisions WHERE frame_id=? GROUP BY annotation_set_id) "
                          "ORDER BY annotation_set_id", (frame,)):
        base = dict(workflow=row["annotation_set_id"], revision=row["id"])
        if row["reviewed_empty"]:
            yield {**base, "class": "reviewed_empty"}
        classes = portable.classes(config)
        attrs = portable.attributes_for(db, row["id"])
        for index, (cls, cx, cy, width, height) in enumerate(parse_yolo(row["yolo_text"], classes)):
            yield {**base, **(attrs[index] if attrs else {}), "class": classes[cls], "cx_norm": cx, "cy_norm": cy,
                   "width_norm": width, "height_norm": height}


def write_labels(db):
    files = photos(db)
    config = portable.config_for(db)
    stream = StringIO(newline="")
    group_field = "board_setup" if config["task"] == "number" else "game"
    fields = ("filename", group_field, "source", "frame", "review", "workflow", "revision",
              "class_id", "class", *config["attributes"])
    fields += (("cx_norm", "cy_norm", "width_norm", "height_norm") if config["task"] == "boxes"
               else ("setup", "head", "location", "x", "y", "span", "angle"))
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for frame, filename in sorted(files.items(), key=lambda item: item[1]):
        row = db.execute("SELECT f.review,f.source_id,s.group_id FROM frames f JOIN sources s "
                         "ON s.id=f.source_id WHERE f.id=?", (frame,)).fetchone()
        for label in list(current_labels(db, frame, config)) or [{}]:
            values = dict(filename=filename, source=row["source_id"],
                          frame=frame, review=row["review"], **label)
            values[group_field] = row["group_id"]
            values.update(class_id=config["labels"].get(label.get("class")))
            if config["task"] == "number" and values["class_id"] is not None:
                values["number"] = label["class"]
            for key in (group_field, "source", "color"):
                if key in values and values[key].lstrip().startswith(("=", "+", "-", "@")):
                    values[key] = "'" + values[key]
            writer.writerow(values)
    atomic_write(csv_path(db), stream.getvalue().encode("utf-8-sig"))
