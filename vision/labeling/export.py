"""Publish an immutable, trainer-checked dataset from one annotation set."""

import json
from pathlib import Path
import re
from shutil import copyfile

from ..reporting.artifacts import scratch_directory
from ..training.split import assign_games
from . import portable
from .annotations import label_path, materialize_pending, parse_yolo, revisions
from .assets import image_id, image_path, model_config, selected_image, workspace_for
from .catalog import CLASSES, CLASS_MAP, LEGACY_SET, SPLITS, frame_origins, frame_rows, now, sha256, transaction


def export_directory(db, model, version):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", version):
        raise ValueError("Use a version with letters, digits, dots, underscores or hyphens.")
    previous = workspace_for(db) / model / "exports" / version
    if portable.config_for(db):
        if previous.exists():
            raise ValueError("That export version already exists.")
        return portable.root_for(db) / "exports" / model / version
    return previous


def export_model(db, model, version, *, train_percent=None, seed=42):
    return export_dataset(db, export_directory(db, model, version), model=model,
                          train_percent=train_percent, seed=seed)


def eligible(db, annotation_set, model, classes=CLASSES):
    for row in frame_rows(db, approved=True):
        history = revisions(db, row["id"], annotation_set)
        if not history:
            continue
        revision = history[0]
        if model:
            image = selected_image(db, row["id"])
            if image is None:
                continue
            materialize_pending(db, row["id"], model)
            label = label_path(db, row["id"], model)
            if not label.is_file():
                continue
            if label.read_bytes() != revision["yolo_text"].encode("utf-8"):
                raise ValueError(f"Label for {image['image_id']} changed. Import the external edit first.")
            path = image_path(db, image)
        else:
            path = Path(row["path"])
        if sha256(path) != row["sha256"]:
            raise ValueError(f"Image {row['id']} changed since registration")
        if bool(parse_yolo(revision["yolo_text"], classes)) == bool(revision["reviewed_empty"]):
            raise ValueError(f"Invalid empty-review state for image {row['id']}")
        yield row, revision, path


def export_dataset(db, destination, *, model=None, train_percent=None, seed=42):
    from ..training.runtime import checked_dataset

    annotation_set = model_config(model)["annotation_set"] if model else LEGACY_SET
    dataset = portable.config_for(db)
    if dataset and (dataset["task"] != "boxes" or model != portable.workflow(dataset)):
        raise ValueError("Use the selected dataset workflow.")
    classes = portable.classes(dataset) if dataset else CLASSES
    mapping = portable.mapping_version(dataset) if dataset else CLASS_MAP
    destination = Path(destination).resolve()
    with transaction(db):
        if destination.exists():
            raise ValueError("Export destination already exists; choose a new version directory")
        inputs = [(dict(row), revision, path) for row, revision, path in eligible(db, annotation_set, model, classes)]
        assign_games([row for row, _, _ in inputs], train_percent, seed)
        splits = {name: sum(row["split"] == name for row, _, _ in inputs) for name in SPLITS}
        for split in ("train", "val"):
            if not splits[split]:
                raise ValueError(f"No reviewed, approved {split} images; unlabelled images cannot become negatives")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with scratch_directory(destination.parent, ".export-") as scratch:
            staging = scratch / "dataset"
            staging.mkdir()
            items = []
            for row, revision, source in inputs:
                split = row["split"]
                stem = image_id(row["id"])
                image = staging / "images" / split / (stem + source.suffix.lower())
                label = staging / "labels" / split / (stem + ".txt")
                image.parent.mkdir(parents=True, exist_ok=True)
                label.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, image)
                label.write_bytes(revision["yolo_text"].encode("utf-8"))
                relative_path = image.relative_to(staging).as_posix()
                item = dict(row)
                item.pop("label_status", None)
                item.update(image_id=stem, original_filename=Path(row["path"]).name,
                            export_path=relative_path, annotation_revision=revision["id"],
                            annotation_set=annotation_set, class_map_version=revision["class_map_version"],
                            source_revision=revision["source_revision_id"], reviewer=revision["reviewer"],
                            reviewed_empty=bool(revision["reviewed_empty"]), label_sha256=sha256(label))
                item["origins"] = [dict(origin) for origin in frame_origins(db, row["id"])]
                if dataset:
                    item["attributes"] = portable.attributes_for(db, revision["id"])
                items.append(item)
            config = {"path": str(staging), "train": "images/train", "val": "images/val",
                      "names": dict(enumerate(classes))}
            if splits["test"]:
                config["test"] = "images/test"
            yaml = staging / "data.yaml"
            yaml.write_text(json.dumps(config, indent=2), encoding="utf-8")
            manifest = {"schema_version": 2, "created_at": now(), "classes": classes, "model": model,
                        "train_percent": train_percent, "split_seed": seed,
                        "annotation_set": annotation_set, "class_map_version": mapping, "frames": items}
            if dataset:
                manifest["dataset"] = dataset
            (staging / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            checked_dataset(yaml)
            config["path"] = str(destination)
            yaml.write_text(json.dumps(config, indent=2), encoding="utf-8")
            staging.rename(destination)
            try:
                checked_dataset(destination / "data.yaml")
            except BaseException:
                destination.rename(staging)
                raise
    return {"dataset": str(destination / "data.yaml"), "frames": len(inputs), "by_split": splits}
