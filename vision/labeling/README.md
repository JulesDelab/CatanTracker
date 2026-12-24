# Dataset and reviewed labels

Start in [Dataset](../visualizer/README.md#dataset). Create a named dataset or open one from the dropdown. For number tokens, add photos by board setup. For piece labels, add photos by physical game. You can also copy a recording frame.

| What you want to label | What the visualizer needs |
| --- | --- |
| [Grid CNN locations](../visualizer/README.md#grid-cnn) | Accepted Board Setup and aligned locations |
| [Number tokens](../visualizer/README.md#number-tokens) | Accepted Board Setup and readable values |
| [YOLO boxes](../visualizer/README.md#yolo26n) | An image for manual boxes. Automatic proposals also need Board Setup and Opening Complete. |

Approve the image, enter a reviewer and save the review. Use **Export dataset** to name a ZIP version. During training, the number notebook splits by accepted board setup and the piece notebooks split by game. Each needs at least two groups.

## Portable datasets

The visualizer stores datasets in `vision/data/datasets/<name>/`. Choose targets and allowed values from the [shared dictionary](dictionary.py) when creating one. Each folder has one annotation format. Copy it as a unit while reviews are closed. A copy placed directly inside `vision/data/datasets/` appears in the dropdown when the page reloads.

- `dataset.json` freezes the dictionary version, targets, allowed attribute values, task, review states, class IDs and helpers. The editor checks these against the saved history on open.
- `images/` contains training images and `references/` for adopted markers. For a recording crop, history also retains the full decoded frame for alignment. The original recording is needed only to extract additional frames.
- `labels.csv` is a generated snapshot. It includes frame, board setup for numbers or game for pieces, source, image approval and current reviews. The notebook assigns the training split independently. Box coordinates are normalized. Crop locations use stable board IDs and image pixels. Unreviewed images and excluded labels have no class ID. Edit reviews in the visualizer.
- `history/` holds the SQLite review history, current box files, projections, marker runs and original proposals. Reopening a copy updates image paths inside that copy. Keep this directory when moving the dataset.

Versioned exports go under `exports/<workflow>/<version>/`. They contain the folder's classes in ID order and a manifest with the selected settings. Box attributes stay in the manifest and CSV. YOLO trains on the box class and coordinates. Grid exports include only reviewed, in-scope classes from approved frames. The visualizer ZIP includes all reviewed examples without splitting them; the notebooks split by board setup for numbers and by game for pieces.

See [Step 2 verification](../visualizer/README.md#step-2-verification) for local checks.

## Board photos and CSV

The [Dataset tab](../visualizer/README.md#dataset) saves uploaded PNG and JPEG files under `images/`. Files such as `000001.png` and `000002.jpg` retain their original bytes. The game name identifies the physical game across batches. Piece notebooks use that identity for their split; the number notebook uses the accepted board setup.

`labels.csv` is a generated UTF-8 snapshot for these numbered images. Edit reviews in the visualizer. Direct edits to the CSV will be replaced. SQLite keeps the history. A blank class identifies an image awaiting labels. Each saved grid or number-token location gets one row with the workflow, revision, Setup, class, optional color, crop center and span in pixels, and angle in radians. Unknown and occluded sites remain visible in the CSV. Each reviewed YOLO box has normalized center and size fields. A verified empty YOLO image has a `reviewed_empty` row. Review status is shared across workflows. Replacing Setup drops superseded grid rows from the snapshot.

The notebook chooses the training split without changing these photos or their CSV.

## YOLO export

Use a bounding-box dataset and check every visible object against the [annotation contract](ANNOTATION.md). Confirm or correct each proposal before saving. Use **Reviewed empty** only for a genuine negative.

Proposal runs retain the image hash and reference IDs. Reviews record accepted, corrected, rejected and manual boxes. Each visualizer detector ZIP contains reviewed images, labels and an unsplit manifest with anonymous game groups and hashes. The source catalog retains revision provenance.

## Grid CNN export

Use the [visualizer grid editor](../visualizer/README.md#grid-cnn) to review stable board locations. Each dataset configures one site type and keeps reviews keyed by frame and Setup run.

| Head | Site | Supervised classes |
| --- | --- | --- |
| Intersection | Vertex such as `V01` | `empty`, `settlement`, `city` |
| Edge | Road segment such as `E02` | `empty`, `road` |
| Tile | Hex such as `T11` | `absent`, `robber` |

The grid export writes a ZIP under `exports/grid-cnn/<version>/` containing 64 × 64 RGB crops and an unsplit manifest with anonymous game groups, locations, labels and crop hashes. The source catalog retains the full review history. The manifest defines the class order per head.

The first crop settings use 75% of the median projected edge length for a vertex, 80% of the local edge length for a horizontal road crop and twice the farthest corner distance for a tile. The local review history stores the projection geometry. Only the latest revision for the active Setup on an approved frame contributes. Only verified negatives enter training. Export requires at least one usable sample and a new version name. The training notebook requires at least two games for its split.

## Number token export

The [token workflow](../visualizer/README.md#number-tokens) uses Board Setup to project complete tile sites. The square at the center spans 72% of the estimated tile width. The ZIP includes 64 × 64 RGB PNGs for all reviewed number samples. The manifest records the bundled replay bank hash and direct template readings, even when the server uses a custom bank for inspection. Only reviewed numbers in the dataset's selected classes enter the comparison.

The visualizer exports a ZIP of all reviewed samples. The [reusable Colab notebook](../training/README.md#training-from-dataset) splits board setups during training. The local catalog remains the source of review provenance.

## Standalone catalog developer tools

The [catalog CLI](cli.py) uses a standalone SQLite database for batch development scripts. Its current default path is `vision/data/labeling/catalog.sqlite3`. The file contains source references, physical game groups, recording hashes and offsets, frame origins, image reviews and annotation revisions. One stable image ID can have multiple origins with identical bytes from the same game. A recording-frame origin carries the decoded index, source offset, estimated timestamp and any crop coordinates.

Existing catalogs migrate in place when opened. Older revisions keep their IDs, reviewer, order and source hashes in `legacy-catan-v1`. Importing a revision into the bundled YOLO26n annotation set records its origin. The default catalog keeps its workspace beside the database in `vision/data/labeling/`. A custom `catalog.sqlite3` uses a sibling `models/` folder. Other names use `<catalog-stem>/models/`. Detector weights live in the [local model directory](../data/models/README.md).

For batch automation, the [catalog module](cli.py) exposes source registration, sampling, image review, label imports and YOLO export. The optional `--db` selects the catalog to open and migrate. Use the [developer checks](../pipelines/README.md#developer-verification) to verify uploads, game grouping, crop geometry and review history.
