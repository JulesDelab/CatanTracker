"""A self-contained labeling folder backed by the existing review catalog."""

from contextlib import closing
from hashlib import sha256 as digest
import json
from pathlib import Path
from shutil import copyfile

from .catalog import connect, sha256, transaction
from ..reporting.artifacts import atomic_write, scratch_directory, write_json


def config_for(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dataset_config'").fetchone():
        return None
    return json.loads(db.execute("SELECT config FROM dataset_config").fetchone()[0])


def root_for(db):
    return Path(db.execute("PRAGMA database_list").fetchone()[2]).parent.parent


def classes(config):
    return sorted(config["labels"], key=config["labels"].get)


def mapping_version(config):
    return "catan-selection-" + digest(json.dumps(classes(config)).encode()).hexdigest()


def workflow(config):
    return {"boxes": "yolo26n", "number": "number-tokens"}.get(config["task"], "grid-cnn")


def create_folder(root, selection):
    from .boards import write_labels
    from .dictionary import freeze

    config = freeze(selection)
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("That dataset name is already in use. Choose another name.")
    root.parent.mkdir(parents=True, exist_ok=True)
    with scratch_directory(root.parent, ".dataset-") as scratch:
        staging = scratch / "dataset"
        (staging / "images").mkdir(parents=True)
        write_json(staging / "dataset.json", config)
        with closing(connect(staging / "history" / "catalog.sqlite3")) as db:
            db.executescript("""
                CREATE TABLE dataset_config (config TEXT NOT NULL);
                CREATE TABLE box_attributes (
                    revision INTEGER PRIMARY KEY REFERENCES annotation_revisions(id), data TEXT NOT NULL
                );
                CREATE TABLE grid_proposal_reviews (
                    revision INTEGER PRIMARY KEY REFERENCES grid_revisions(id),
                    run_id TEXT NOT NULL REFERENCES dataset_proposal_runs(id)
                );
            """)
            with transaction(db):
                db.execute("INSERT INTO dataset_config VALUES (?)", (json.dumps(config),))
            write_labels(db)
        if root.is_dir():
            # Keep a user-selected empty directory in place.
            for entry in staging.iterdir():
                entry.rename(root / entry.name)
        else:
            staging.rename(root)


def folder_catalog(root):
    catalog = root / "history" / "catalog.sqlite3"
    if catalog.is_file() and (root / "images").is_dir() and (root / "dataset.json").is_file():
        return catalog
    return None


def open_folder(root, studio, *, create=False, selection=None):
    from .dictionary import validate_frozen

    if create:
        create_folder(root, selection)
    catalog = folder_catalog(root)
    if catalog is None:
        raise ValueError("This dataset is missing its settings, images or review history.")
    config = json.loads((root / "dataset.json").read_text(encoding="utf-8"))
    validate_frozen(config)
    with closing(connect(catalog)) as db:
        if config_for(db) != config:
            raise ValueError("The label mapping or settings differ from the saved review history.")
        # Catalog files can move together. Never fall back to an original image outside the copy.
        with transaction(db):
            for table in ("frames", "frame_origins"):
                for row in db.execute(f"SELECT id,path FROM {table}").fetchall():
                    filename = Path(row["path"].replace(chr(92), "/")).name
                    image = root / "images" / filename
                    if not image.is_file() or not image.resolve().is_relative_to(root):
                        raise ValueError(f"Missing dataset image: {filename}")
                    if str(image) != row["path"]:
                        db.execute(f"UPDATE {table} SET path=? WHERE id=?", (str(image), row["id"]))
    studio.dataset_folders.add(root / "history" / "runs")
    return catalog


def keep_runs(db, studio, *ids):
    """Include accepted references and draft evidence in a moved folder."""
    root = root_for(db)
    for run_id in filter(None, ids):
        source = studio.root_for(run_id)
        target = root / "history" / "runs" / run_id
        if (target / "result.json").is_file():
            continue
        payload = studio.result(run_id)
        if sha256(source / "input") != payload["provenance"]["image_sha256"]:
            raise ValueError("The reference image has changed.")
        target.mkdir(parents=True, exist_ok=True)
        for path in source.glob("*.png"):
            copyfile(path, target / path.name)
        image = studio.source(run_id)
        if payload["summary"]["phase"] in {"setup", "start"}:
            suffix = ".png" if image.startswith(b"\x89PNG") else ".jpg"
            atomic_write(root / "images" / "references" / (run_id + suffix), image)
        atomic_write(target / "input", image)
        if payload["display"].get("registration_setup") and ids[0] != run_id:
            payload["display"]["registration_setup"] = f"/api/studio/image?id={ids[0]}"
        write_json(target / "result.json", payload)


def attributes_for(db, revision):
    row = db.execute("SELECT data FROM box_attributes WHERE revision=?", (revision,)).fetchone()
    return json.loads(row["data"]) if row else []


def validate_attributes(config, boxes, attributes):
    from .dictionary import allowed_attributes

    if attributes is None:
        attributes = [{} for _ in boxes]
    if not isinstance(attributes, list) or len(attributes) != len(boxes):
        raise ValueError("Provide attributes for each box in order.")
    names = classes(config)
    for box, values in zip(boxes, attributes):
        allowed = allowed_attributes(config, names[box[0]])
        if not isinstance(values, dict) or any(value not in allowed.get(key, ()) for key, value in values.items()):
            raise ValueError("This box contains a value outside the dataset selection.")
    return attributes
