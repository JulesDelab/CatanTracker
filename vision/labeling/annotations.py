"""Reviewed labels and their provenance for one annotation set at a time."""
from __future__ import annotations

import math
import json
from pathlib import Path

from ..reporting.artifacts import atomic_write
from .assets import image_id, image_path, model_config, select_image, workspace_for
from .catalog import CLASSES, CLASS_MAP, LEGACY_SET, now, sha256, transaction
from . import portable

def parse_yolo(text, classes=CLASSES):
    boxes = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 5:
            raise ValueError(f"Label line {line_number}: expected class cx cy width height")
        try:
            cid = int(fields[0])
            cx, cy, width, height = map(float, fields[1:])
        except ValueError as exc:
            raise ValueError(f"Label line {line_number}: invalid numeric value") from exc
        if not 0 <= cid < len(classes):
            raise ValueError(f"Label line {line_number}: unknown class {cid}")
        if not all(math.isfinite(v) for v in (cx, cy, width, height)):
            raise ValueError(f"Label line {line_number}: nonfinite coordinates")
        if width <= 0 or height <= 0 or min(cx-width/2, cy-height/2) < -1e-6 or max(cx+width/2, cy+height/2) > 1+1e-6:
            raise ValueError(f"Label line {line_number}: box must lie inside normalized image bounds")
        boxes.append((cid, cx, cy, width, height))
    return boxes


def label_path(db, frame_id, model):
    return workspace_for(db) / model / "labels" / f"{image_id(frame_id)}.txt"


def revisions(db, frame_id, annotation_set):
    return db.execute("SELECT * FROM annotation_revisions WHERE frame_id=? AND annotation_set_id=? "
                      "ORDER BY id DESC", (frame_id, annotation_set)).fetchall()


def materialize_pending(db, frame_id, model):
    # The SQLite commit records pending work before touching the reviewed file.
    # A retry can finish that write without overwriting an unrelated external edit.
    pending = db.execute("SELECT r.yolo_text FROM pending_labels p JOIN annotation_revisions r "
                         "ON r.id=p.revision_id WHERE p.frame_id=? AND p.annotation_set_id=?",
                         (frame_id, model)).fetchone()
    if pending is not None:
        atomic_write(label_path(db, frame_id, model), pending["yolo_text"].encode("utf-8"))
        db.execute("DELETE FROM pending_labels WHERE frame_id=? AND annotation_set_id=?", (frame_id, model))


def save_review(db, frame_id, text, reviewer, allow_empty=False, notes="", *, model=None,
                source_revision=None, replace_external=False, proposal_review=None, attributes=None):
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("Reviewer is required")
    config = portable.config_for(db)
    if config and (config["task"] != "boxes" or model != portable.workflow(config)):
        raise ValueError("Use the selected dataset workflow.")
    boxes = parse_yolo(text, portable.classes(config) if config else CLASSES)
    if config:
        attributes = portable.validate_attributes(config, boxes, attributes)
    mapping = portable.mapping_version(config) if config else CLASS_MAP
    if not boxes and not allow_empty:
        raise ValueError("Empty labels need --allow-empty after verifying a genuine negative image")
    normalized = "".join(f"{cid} {cx:.8f} {cy:.8f} {w:.8f} {h:.8f}\n" for cid, cx, cy, w, h in boxes)
    frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
    if not frame or frame["review"] != "approved":
        raise ValueError("Approve the image's visual suitability before accepting labels")
    annotation_set = model_config(model)["annotation_set"] if model else LEGACY_SET
    path = image_path(db, select_image(db, frame_id)) if model else Path(frame["path"])
    with transaction(db):
        frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
        if frame["review"] != "approved":
            raise ValueError("Approve the image's visual suitability before accepting labels")
        if sha256(path) != frame["sha256"]:
            raise ValueError("Image changed since registration")
        db.execute("INSERT OR IGNORE INTO annotation_sets VALUES (?,?)", (annotation_set, mapping))
        history = revisions(db, frame_id, annotation_set)
        previous = history[0] if history else None
        if model is not None:
            materialize_pending(db, frame_id, model)
            label = label_path(db, frame_id, model)
            if (label.exists() and label.read_bytes() != (previous["yolo_text"].encode("utf-8") if previous else None)
                    and not replace_external):
                raise ValueError("The label file has external edits. Import them before saving.")
        fields = (normalized, reviewer.strip(), notes, int(not boxes), source_revision)
        previous_proposals = (db.execute("SELECT run_id,decisions FROM annotation_proposal_reviews WHERE revision_id=?",
                                         (previous["id"],)).fetchone() if previous else None)
        same_attributes = not config or not previous or attributes == portable.attributes_for(db, previous["id"])
        if model and previous and same_attributes and fields == tuple(previous[k] for k in
                ("yolo_text", "reviewer", "notes", "reviewed_empty", "source_revision_id")) and (
                    tuple(previous_proposals) if previous_proposals else None) == proposal_review:
            revision_id = previous["id"]
        else:
            revision_id = db.execute(
                "INSERT INTO annotation_revisions (frame_id,annotation_set_id,class_map_version,created_at,"
                "yolo_text,reviewer,notes,reviewed_empty,source_revision_id) VALUES (?,?,?,?,?,?,?,?,?)",
                (frame_id, annotation_set, mapping, now(), *fields)).lastrowid
            if config:
                db.execute("INSERT INTO box_attributes VALUES (?,?)", (revision_id, json.dumps(attributes)))
            if proposal_review is not None:
                db.execute("INSERT INTO annotation_proposal_reviews VALUES (?,?,?)", (revision_id, *proposal_review))
        if model:
            db.execute("INSERT INTO pending_labels VALUES (?,?,?)", (frame_id, annotation_set, revision_id))
        else:
            db.execute("UPDATE frames SET label_status='reviewed' WHERE id=?", (frame_id,))
    if model:
        with transaction(db):
            materialize_pending(db, frame_id, model)
    return revision_id


def annotate(db, frame_id, label_file, reviewer, allow_empty=False, notes="", *, model=None):
    path = Path(label_file)
    if model and path.resolve() == label_path(db, frame_id, model).resolve():
        return import_external(db, frame_id, model, reviewer, allow_empty, notes)
    return save_review(db, frame_id, path.read_text(encoding="utf-8-sig"), reviewer,
                       allow_empty, notes, model=model)


def import_external(db, frame_id, model, reviewer, allow_empty=False, notes=""):
    model_config(model)
    with transaction(db):
        materialize_pending(db, frame_id, model)
        text = label_path(db, frame_id, model).read_text(encoding="utf-8-sig")
    return save_review(db, frame_id, text, reviewer, allow_empty, notes, model=model, replace_external=True)


def import_revision(db, frame_id, model, revision_id, reviewer, notes=""):
    row = db.execute("SELECT * FROM annotation_revisions WHERE id=? AND frame_id=?",
                     (revision_id, frame_id)).fetchone()
    if row is None:
        raise ValueError("The source revision does not belong to this image.")
    if row["annotation_set_id"] == model_config(model)["annotation_set"]:
        raise ValueError("Select a revision from a different annotation set.")
    return save_review(db, frame_id, row["yolo_text"], reviewer, bool(row["reviewed_empty"]),
                       notes, model=model, source_revision=revision_id)


