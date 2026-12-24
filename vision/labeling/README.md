# Dataset and reviewed labels

Start in [Dataset](../visualizer/README.md#dataset). Create a named dataset or open one from the dropdown, then add photos from one physical game or copy a recording frame. Keep every view of the same game together.

| What you want to label | What the visualizer needs |
| --- | --- |
| [Grid CNN locations](../visualizer/README.md#grid-cnn) | Accepted Board Setup and aligned locations |
| [Number tokens](../visualizer/README.md#number-tokens) | Accepted Board Setup and readable values |
| [YOLO boxes](../visualizer/README.md#yolo) | An image for manual boxes. Automatic proposals also need Board Setup and Opening Complete. |

Approve the image, enter a reviewer and save the review. Use **Export dataset** to name a version and choose the [split by game](../training/README.md#choosing-the-split). Keep at least two reviewed games outside the held-out test set so training and validation can each use a different game.

## Portable datasets

The visualizer stores datasets in `vision/data/datasets/<name>/`. Choose targets and allowed values from the [shared dictionary](dictionary.py) when creating one. Each folder has one annotation format. Copy it as a unit while reviews are closed. A copy placed directly inside `vision/data/datasets/` appears in the dropdown when the page reloads.

- `dataset.json` freezes the dictionary version, targets, allowed attribute values, task, review states, class IDs and helpers. The editor checks these against the saved history on open.
- `images/` contains training images and `references/` for adopted markers. For a recording crop, history also retains the full decoded frame for alignment. The original recording is needed only to extract additional frames.
- `labels.csv` is a generated snapshot. It includes frame, game, source, assigned split, image approval and current reviews. Box coordinates are normalized. Crop locations use stable board IDs and image pixels. Unreviewed images and excluded labels have no class ID. Edit reviews in the visualizer.
- `history/` holds the SQLite review history, current box files, projections, marker runs and original proposals. Reopening a copy updates image paths inside that copy. Keep this directory when moving the dataset.

Versioned exports go under `exports/<workflow>/<version>/`. They contain the folder's classes in ID order and a manifest with the selected settings. Box attributes stay in the manifest and CSV. YOLO trains on the box class and coordinates. Grid exports include only reviewed, in-scope classes from approved frames. Percentage splits apply to each export. The dataset retains its saved game assignments.

See [Step 2 verification](../visualizer/README.md#step-2-verification) for local checks.

## Board photos and CSV

The [Dataset tab](../visualizer/README.md#dataset) saves uploaded PNG and JPEG files under `images/`. Files such as `000001.png` and `000002.jpg` retain their original bytes. The game name identifies the physical game across batches. New photo games join the training pool and default to train if you keep game assignments.

`labels.csv` is a generated UTF-8 snapshot for these numbered images. Edit reviews in the visualizer. Direct edits to the CSV will be replaced. SQLite keeps the history. A blank class identifies an image awaiting labels. Each saved grid or number-token location gets one row with the workflow, revision, Setup, class, optional color, crop center and span in pixels, and angle in radians. Unknown and occluded sites remain visible in the CSV. Each reviewed YOLO box has normalized center and size fields. A verified empty YOLO image has a `reviewed_empty` row. Review status is shared across workflows. Replacing Setup drops superseded grid rows from the snapshot.

Choosing a [training split](../training/README.md#choosing-the-split) leaves these photos and their CSV unchanged.

## YOLO export

Use a bounding-box dataset and check every visible object against the [annotation contract](ANNOTATION.md). Confirm or correct each proposal before saving. Use **Reviewed empty** only for a genuine negative.

Proposal runs retain the image hash and reference IDs. Reviews record accepted, corrected, rejected and manual boxes. Each detector export contains training and validation images and labels, `data.yaml` and a manifest with game groups, revision IDs, provenance and hashes. The exporter checks the files before and after publishing the version.

## Grid CNN export

Use the [visualizer grid editor](../visualizer/README.md#grid-cnn) to review stable board locations. Each dataset configures one site type and keeps reviews keyed by frame and Setup run.

| Head | Site | Supervised classes |
| --- | --- | --- |
| Intersection | Vertex such as `V01` | `empty`, `settlement`, `city` |
| Edge | Road segment such as `E02` | `empty`, `road` |
| Tile | Hex such as `T11` | `absent`, `robber` |

The grid export writes `exports/grid-cnn/<version>/manifest.json` and 64 × 64 RGB PNGs under `<split>/<head>/<class>/`. Each sample records the source image ID and hash, game group, split, timing when available, Setup run, review revision, location, crop geometry, optional color and crop hash. The manifest defines the class order per head.

The first crop settings use 75% of the median projected edge length for a vertex, 80% of the local edge length for a horizontal road crop and twice the farthest corner distance for a tile. The manifest stores center and side length in image pixels and angle in radians. Only the latest revision for the active Setup on an approved frame contributes. Only verified negatives enter training. Export requires usable samples in both train and validation and a new version name.

## Number token export

The [token workflow](../visualizer/README.md#number-tokens) uses Board Setup to project complete tile sites. The square at the center spans 72% of the estimated tile width. The exported images are 64 × 64 RGB PNGs in `exports/number-tokens/<version>/<split>/number/<value>/`. The manifest records the bundled replay bank hash and direct template readings, even when the server uses a custom bank for inspection. Only reviewed numbers in the dataset's selected classes enter the comparison.

The optional [Colab export](../training/README.md#google-colab) writes a matching notebook and train/validation ZIP inside the export's `colab/` folder. The full local manifest remains the source of review provenance.

## Standalone catalog developer tools

The [catalog CLI](cli.py) uses a standalone SQLite database for batch development scripts. Its current default path is `vision/data/labeling/catalog.sqlite3`. The file contains source references, physical game groups and splits, recording hashes and offsets, frame origins, image reviews and annotation revisions. One stable image ID can have multiple origins with identical bytes from the same game. A recording-frame origin carries the decoded index, source offset, estimated timestamp and any crop coordinates.

Existing catalogs migrate in place when opened. Older revisions keep their IDs, reviewer, order and source hashes in `legacy-catan-v1`. Importing a revision records its origin. The default catalog keeps its workspace beside the database in `vision/data/labeling/`. A custom `catalog.sqlite3` uses a sibling `models/` folder. Other names use `<catalog-stem>/models/`. Detector weights live in the [local model directory](../data/models/README.md).

For batch automation, the [catalog module](cli.py) exposes source registration, sampling, image review, label imports and YOLO export. The optional `--db` selects the catalog to open and migrate. Use the [developer checks](../pipelines/README.md#developer-verification) to verify uploads, split isolation, crop geometry and review history.
