"""Create a data-only train/validation ZIP and matching self-contained Colab notebook."""

import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from ..labeling.catalog import sha256
from ..reporting.artifacts import scratch_directory


UPLOAD = """from google.colab import files
from hashlib import sha256
from pathlib import Path
import io, json, shutil, tempfile, zipfile

uploads = files.upload()
if len(uploads) != 1:
    raise ValueError("Select just the ZIP exported with this notebook.")
payload = next(iter(uploads.values()))
if sha256(payload).hexdigest() != EXPECTED_SHA256:
    raise ValueError("The ZIP does not match this notebook. Use the pair from the same export.")
work = Path(tempfile.mkdtemp(prefix="catan-"))
root, output = work / "data", work / "results"
with zipfile.ZipFile(io.BytesIO(payload)) as archive:
    archive.extractall(root)
del uploads, payload
manifest = json.loads((root / "manifest.json").read_text())
output.mkdir()
print(manifest["model"], "·", len(manifest["samples"]), "training and validation examples")
"""

PARTITION = """
assignments = assign_games(manifest["samples"], TRAIN_PERCENT, SPLIT_SEED)
(root / "manifest.json").write_text(json.dumps(manifest))
for split in ("train", "val"):
    print(split, sum(v == split for v in assignments.values()), "games,",
          sum(row["split"] == split for row in manifest["samples"]), "samples")
"""

YOLO = """from ultralytics import YOLO
import torch

config = {"path": str(root), **detector_lists(root, root, manifest["samples"]),
          "names": manifest["classes"]}
yaml = root / "data.yaml"
yaml.write_text(json.dumps(config))
detector = YOLO(manifest["model"] + ".pt")
detector.train(data=str(yaml), epochs=EPOCHS, imgsz=640, batch=8, seed=42,
               device=0 if torch.cuda.is_available() else "cpu", project=str(work), name="detector")
run = Path(detector.trainer.save_dir)
shutil.copyfile(run / "weights/best.pt", output / "best.pt")
shutil.copyfile(run / "results.csv", output / "results.csv")
"""

DOWNLOAD = """(output / "run.json").write_text(json.dumps(dict(model=manifest["model"], epochs=EPOCHS,
    train_percent=TRAIN_PERCENT, split_seed=SPLIT_SEED, games=assignments,
    dataset_sha256=EXPECTED_SHA256, torch=str(torch.__version__)), indent=2))
files.download(shutil.make_archive(str(work / (manifest["model"] + "-results")), "zip", output))
"""


def notebook(model, digest, train_percent=None, seed=42):
    cells = []

    def cell(source, kind="code"):
        item = dict(cell_type=kind, source=source.splitlines(keepends=True), metadata={})
        if kind == "code":
            item.update(execution_count=None, outputs=[])
        cells.append(item)

    tokens = model == "number-tokens"
    detector = model.startswith("yolo")
    purpose = ("Fine-tune MobileNetV3-Small and compare validation predictions with the local template "
               "reader and pretrained Tesseract. Running this notebook installs Tesseract and fetches "
               "ImageNet weights." if tokens else
               "Train the seven-class detector. Running this notebook installs Ultralytics and fetches "
               "its pretrained checkpoint." if detector else
               "Train a shared CNN from scratch. A head needs examples of every class in training and "
               "at least one validation example. Check skipped heads and class counts before using results.")
    cell(f"# Catan vision · {model}\n\n{purpose}\n\nChoose a GPU runtime if available. Run in order. "
         "Choose TRAIN_PERCENT (1–99) and SPLIT_SEED before running. None keeps the exported split. "
         "Every photo and crop from a game stays together. Upload the matching ZIP in the first code cell. "
         "The last cell downloads your best checkpoint "
         "and validation results. Keep test games separate.", "markdown")
    cell(f'TRAIN_PERCENT = {train_percent!r}\nSPLIT_SEED = {seed!r}\nEPOCHS = 10\n'
         f'EXPECTED_SHA256 = "{digest}"\n' + UPLOAD)
    cell(Path(__file__).with_name("split.py").read_text(encoding="utf-8") + PARTITION)
    if detector:
        cell('import subprocess, sys\nsubprocess.run([sys.executable, "-m", "pip", "install", '
             '"ultralytics>=8.4,<9"], check=True)')
        cell(YOLO)
    else:
        if tokens:
            cell('import subprocess\nsubprocess.run(["apt-get", "update", "-qq"], check=True)\n'
                 'subprocess.run(["apt-get", "install", "-y", "-qq", "tesseract-ocr", '
                 '"tesseract-ocr-eng"], check=True)')
        cell(Path(__file__).with_name("crops.py").read_text(encoding="utf-8"))
        cell(f"report = train_crops(root, output, epochs=EPOCHS, pretrained={tokens}, run_ocr={tokens})")
    cell(DOWNLOAD)
    return dict(nbformat=4, nbformat_minor=4, cells=cells,
                metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})


def prepare_colab(root):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    model = manifest["model"]
    target = root / "colab"
    name = f"{model}-{root.name}"
    samples, groups = [], {}
    rows = manifest.get("samples", manifest.get("frames", []))
    # Anonymize game names while preserving the ordering used for reproducible shuffles.
    ids = {key: index for index, key in enumerate(sorted({row["group_id"] for row in rows}))}
    portable = {k: manifest[k] for k in ("model", "heads", "classes", "size", "template_sha256") if k in manifest}
    with scratch_directory(root, ".colab-") as scratch:
        folder = scratch / "colab"
        folder.mkdir()
        archive = folder / (name + ".zip")
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for row in rows:
                split = row["split"]
                group, original = groups.setdefault(row["group_id"], (ids[row["group_id"]], split))
                if split != original:
                    raise ValueError("A physical game occurs in multiple splits.")
                if split == "test":
                    continue
                if split not in ("train", "val"):
                    raise ValueError("Invalid split.")
                item = {k: row[k] for k in ("head", "class", "location", "template", "sha256") if k in row}
                relative = row.get("path") if "head" in row else row["export_path"]
                item.update(split=split, path=relative, group_id=group)
                assets = [(relative, item["sha256"])]
                if "export_path" in row:
                    assets.append((f'labels/{split}/{Path(relative).stem}.txt', row["label_sha256"]))
                for path, digest in assets:
                    source = (root / path).resolve(strict=True)
                    if not source.is_relative_to(root.resolve()) or sha256(source) != digest:
                        raise ValueError("Training asset changed after export.")
                    bundle.write(source, path)
                samples.append(item)
            portable["samples"] = samples
            bundle.writestr("manifest.json", json.dumps(portable, indent=2))
        book = folder / (name + ".ipynb")
        book.write_text(json.dumps(notebook(model, sha256(archive), manifest.get("train_percent"),
                                            manifest.get("split_seed", 42)), indent=1), encoding="utf-8")
        folder.rename(target)
    readiness = []
    for head, classes in portable.get("heads", {}).items():
        train = {r["class"] for r in samples if r["head"] == head and r["split"] == "train"}
        val = {r["class"] for r in samples if r["head"] == head and r["split"] == "val"}
        missing = [cls for cls in classes if cls not in train]
        if missing or not val:
            reason = "missing training labels for " + ", ".join(missing) if missing else "no validation crops"
            readiness.append(f"{head} skipped until reviewed · {reason}")
        else:
            readiness.append(f"{head} ready · {len(val)}/{len(classes)} classes represented in validation")
    return {"notebook": str(target / book.name), "archive": str(target / archive.name), "readiness": readiness}
