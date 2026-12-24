"""Package all reviewed data for the reusable training notebooks."""

import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from ..labeling.catalog import sha256
from ..reporting.artifacts import scratch_directory


def prepare_dataset_zip(root):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    model = manifest["model"]
    if model not in {"number-tokens", "grid-cnn", "yolo26n"}:
        raise ValueError("Choose Number tokens, Grid CNN or YOLO26n for training.")
    target = root / "training"
    name = f"{model}-{root.name}"
    samples = []
    rows = manifest.get("samples", manifest.get("frames", []))
    # Anonymize game names while preserving the ordering used for reproducible shuffles.
    ids = {key: index for index, key in enumerate(sorted({row["group_id"] for row in rows}))}
    if model == "number-tokens":
        if any(not row.get("setup_run") for row in rows):
            raise ValueError("Number samples require a board setup reference.")
        setup_ids = {key: index for index, key in enumerate(sorted({row["setup_run"] for row in rows}))}
    else:
        setup_ids = {}
    portable = {k: manifest[k] for k in ("model", "heads", "classes", "size", "template_sha256") if k in manifest}
    with scratch_directory(root, ".training-") as scratch:
        folder = scratch / "training"
        folder.mkdir()
        archive = folder / (name + ".zip")
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for row in rows:
                item = {k: row[k] for k in ("head", "class", "class_id", "color", "attributes", "location",
                                             "template", "sha256", "image_sha256", "label_sha256") if k in row}
                relative = row.get("path") if "head" in row else row["export_path"]
                item.update(path=relative, group_id=ids[row["group_id"]])
                if model == "number-tokens":
                    item["setup_id"] = setup_ids[row["setup_run"]]
                assets = [(relative, item["sha256"])]
                if "export_path" in row:
                    item["label"] = f'labels/{Path(relative).parent.name}/{Path(relative).stem}.txt'
                    assets.append((item["label"], row["label_sha256"]))
                for path, digest in assets:
                    source = (root / path).resolve(strict=True)
                    if not source.is_relative_to(root.resolve()) or sha256(source) != digest:
                        raise ValueError("Training asset changed after export.")
                    bundle.write(source, path)
                samples.append(item)
            portable["samples"] = samples
            bundle.writestr("manifest.json", json.dumps(portable, indent=2))
        folder.rename(target)
    groups, group_name = (setup_ids, "board setups") if model == "number-tokens" else (ids, "games")
    readiness = [] if len(groups) >= 2 else [f"Review examples from at least two {group_name} before splitting for training."]
    for head, classes in portable.get("heads", {}).items():
        present = {r["class"] for r in samples if r["head"] == head}
        missing = [cls for cls in classes if cls not in present]
        if missing:
            readiness.append(f"{head} missing reviewed classes: {', '.join(missing)}")
    return {"archive": str(target / archive.name), "examples": len(samples), "games": len(ids),
            "groups": len(groups), "group_type": group_name, "readiness": readiness}
