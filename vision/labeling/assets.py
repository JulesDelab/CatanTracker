"""Keep one verified physical copy of each selected image."""

from contextlib import nullcontext
import json
from hashlib import sha256 as digest
from pathlib import Path
import re

from ..reporting.artifacts import atomic_write
from ..paths import DEFAULTS_ROOT
from .catalog import CLASSES, CLASS_MAP, CURRENT_DB, frame_origins, now, sha256, transaction
from . import portable


MODEL_MANIFESTS = DEFAULTS_ROOT / "models"


def workspace_for(db):
    catalog = Path(db.execute("PRAGMA database_list").fetchone()[2])
    if catalog == CURRENT_DB:
        return catalog.parent
    parent = catalog.parent if catalog.name == "catalog.sqlite3" else catalog.with_suffix("")
    return parent / "models"


def model_config(model):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", model):
        raise ValueError("Unknown model.")
    path = MODEL_MANIFESTS / model / "model.json"
    if not path.is_file():
        raise ValueError(f"Unknown model: {model}")
    config = json.loads(path.read_text(encoding="utf-8"))
    if (config["id"] != model or config["annotation_set"] != model or config["classes"] != CLASSES
            or config["class_map_version"] != CLASS_MAP):
        raise ValueError("This model has no compatible annotation class mapping.")
    return config


def image_id(frame_id):
    return f"frame_{frame_id:08d}"


def selected_image(db, frame_id):
    return db.execute("SELECT f.*,i.image_id,i.filename FROM frames f JOIN model_images i ON i.frame_id=f.id "
                      "WHERE f.id=?", (frame_id,)).fetchone()


def image_path(db, row):
    if portable.config_for(db):
        return portable.root_for(db) / "images" / row["filename"]
    return workspace_for(db) / "images" / row["filename"]


def select_image(db, frame_id):
    with nullcontext() if db.in_transaction else transaction(db):
        row = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown frame.")
        selected = selected_image(db, frame_id)
        original = Path(row["path"])
        stable_id = image_id(frame_id)
        filename = original.name if portable.config_for(db) else stable_id + original.suffix.lower()
        target = image_path(db, {"filename": filename})
        if not target.is_file():
            candidates = [Path(origin["path"]) for origin in frame_origins(db, frame_id)]
            copies = [candidate for candidate in candidates if candidate.is_file()]
            if not copies:
                raise ValueError("Original image is unavailable.")
            for candidate in copies:
                data = candidate.read_bytes()
                if digest(data).hexdigest() == row["sha256"]:
                    break
            else:
                raise ValueError("Original image changed since registration.")
            atomic_write(target, data)
        if sha256(target) != row["sha256"]:
            raise ValueError("Model image changed since selection.")
        if selected is None:
            db.execute("INSERT INTO model_images VALUES (?,?,?,?)", (frame_id, stable_id, filename, now()))
    return selected_image(db, frame_id)


def review_image(db, frame_id, decision, notes):
    with transaction(db):
        if db.execute("UPDATE frames SET review=?,notes=? WHERE id=?",
                      (decision, notes, frame_id)).rowcount != 1:
            raise ValueError("Unknown frame.")
