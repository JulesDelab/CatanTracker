# SQLite dataset catalog

The default catalog is `vision/dataset/data/catalog.sqlite3`. The SQLite file contains source references, physical game groups and splits, recording hashes and offsets, frame origins, image reviews, and annotation revisions. One stable image ID can have multiple origins with identical bytes from the same game. A recording-frame origin carries the decoded index, source offset through its recording, estimated timestamp and any crop coordinates.

Existing catalogs migrate when opened. Old revisions retain their IDs, reviewer, order and source hashes in `legacy-catan-v1`. Import one deliberately into a model to record the original revision ID. An explicitly supplied `--db` opens and migrates that catalog in place. The former default path resolves to the moved catalog when its old file is absent.

```powershell
python -B -m vision.dataset.cli status
python -B -m vision.dataset.cli add-image --source catan-world-2025 --file C:/Catan/frame.png --source-seconds 4583 --select
python -B -m vision.dataset.cli review-image --frame 1 --decision approved --notes "Readable physical scene"
python -B -m vision.dataset.cli import-labels --frame 1 --model yolo26n --file C:/Catan/reviewed.txt --reviewer Jules
python -B -m vision.dataset.cli export --model yolo26n --version v1
```

Use `select-image --frame ID` to copy a registered image later. When registering an existing crop, supply `--crop-xyxy LEFT TOP RIGHT BOTTOM`. For a recording-derived image, provide `--media`, `--decoded-frame` and the known timing basis as applicable.

Use `import-labels --model MODEL --external` to review a changed workspace label file, or `--revision ID` to import from another annotation set. The command requires the frame and reviewer. Pass `--allow-empty` only after reviewing a genuine negative. A missing model label is unreviewed. An external edit needs explicit import before export. SQLite remains the revision history and a retry can finish interrupted file materialization. The [annotation contract](ANNOTATION.md) specifies class order and normalized boxes.

The current model workspace is described in [Models](../models/README.md). A custom catalog named `catalog.sqlite3` uses its sibling `models/` directory. Other names use a directory named for the catalog stem.

Each model export includes train and validation images and labels, a trainer-compatible `data.yaml`, and a manifest with game groups, exact revision IDs, provenance and hashes. The export is verified before publication and checked again at its final absolute path. A training run still needs an available local checkpoint.
