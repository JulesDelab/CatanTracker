# Dataset and reviewed labels

Start in [Dataset](../visualizer/README.md#dataset). Open a catalog, add photos from one physical game or copy a recording frame, then select the annotation workflow. Keep every view of the same game together.

| What you want to label | What the visualizer needs |
| --- | --- |
| [Grid CNN locations](../visualizer/README.md#grid-cnn) | Accepted Board Setup and aligned locations |
| [Number tokens](../visualizer/README.md#number-tokens) | Accepted Board Setup and readable values |
| [YOLO boxes](../visualizer/README.md#yolo) | An image for manual boxes. Automatic proposals also need Board Setup and Opening Complete. |

Approve the image, enter a reviewer and save the review. Use **Export dataset** to name a version and choose the [split by game](../training/README.md#choosing-the-split). Keep at least two reviewed games outside the held-out test set so training and validation can each use a different game.

## Board photos and CSV

The [Dataset tab](../visualizer/README.md#dataset) saves uploaded PNG and JPEG files under `vision/models/boards/` by default. Custom catalogs use the `boards/` folder in their own model workspace. Files such as `000001.png` and `000002.jpg` retain their original bytes. The game name identifies the physical game across batches. New photo games join the training pool and default to train if you explicitly keep catalog assignments.

`labels.csv` is a generated UTF-8 snapshot for these numbered images. Edit reviews in the visualizer. Direct edits to the CSV will be replaced. SQLite keeps the history. A blank class identifies an image awaiting labels. Each saved grid or number-token location gets one row with the workflow, revision, Setup, class, optional color, crop center and span in pixels, and angle in radians. Unknown and occluded sites remain visible in the CSV. Each reviewed YOLO box has normalized center and size fields. A verified empty YOLO image has a `reviewed_empty` row. Review status is shared across workflows. Replacing Setup drops superseded grid rows from the snapshot.

Choosing a [training split](../training/README.md#choosing-the-split) leaves these photos and their CSV unchanged.

## YOLO export

Select a model and check every visible object against the [annotation contract](ANNOTATION.md). A proposal is a draft. A missing label file means the image is unreviewed. Use **Reviewed empty** only for a genuine negative. To reuse a saved revision from a different annotation set, choose **Import as new revision**. Use **Import external edit** to review changed workspace labels before exporting.

Proposal runs retain the image hash and reference IDs. Reviews record accepted, corrected, rejected and manual boxes. Each detector export contains training and validation images and labels, `data.yaml` and a manifest with game groups, revision IDs, provenance and hashes. The exporter checks the files before and after publishing the version.

## Grid CNN export

Use the [visualizer grid editor](../visualizer/README.md#grid-cnn) to review stable board locations. Opening a catalog upgrades it to schema 6 with separate grid and number-token histories keyed by frame and Setup run. The workflows share the image copy, suitability decision and physical game group.

| Head | Site | Supervised classes |
| --- | --- | --- |
| Intersection | Vertex such as `V01` | `empty`, `settlement`, `city` |
| Edge | Road segment such as `E02` | `empty`, `road` |
| Tile | Hex such as `T11` | `absent`, `robber` |

The grid export writes `models/grid-cnn/exports/<version>/manifest.json` and 64 × 64 RGB PNGs under `<split>/<head>/<class>/`. Each sample records the source image ID and hash, game group, split, timing when available, Setup run, review revision, location, crop geometry, optional color and crop hash. The manifest defines the class order per head. Use image IDs and hashes to match frames with YOLO exports. The existing YOLO trainer consumes its own `data.yaml`.

The first crop settings use 75% of the median projected edge length for a vertex, 80% of the local edge length for a horizontal road crop and twice the farthest corner distance for a tile. The manifest stores center and side length in catalog image pixels and angle in radians. Only the latest revision for the active Setup on an approved frame contributes. Unknown, occluded, clipped and unreviewed locations never become training negatives. Export requires usable samples in both train and validation and refuses to overwrite an existing version.

## Number token export

The [token workflow](../visualizer/README.md#number-tokens) shares the Setup projection with the grid reader. Catalog version 6 adds an independent workflow field to crop revisions. Existing reviews remain assigned to `grid-cnn`. Only complete projected tile sites are offered. The square at the center spans 72% of the estimated tile width. The exported images are 64 × 64 RGB PNGs in `models/number-tokens/exports/<version>/<split>/number/<value>/`. The manifest records the bundled replay bank hash and direct template readings, even when the server uses a custom bank for inspection. Number reviews do not create a new [template bank](../PLAN.md#number-template-bank). Only reviewed numbers enter the comparison. Unreviewed sites, unknown values, occlusions and absent tokens never become examples.

The optional [Colab export](../training/README.md#google-colab) writes a matching notebook and train/validation ZIP inside the export's `colab/` folder. The full local manifest remains the source of review provenance.

## Catalog storage and developer tools

The default catalog is `vision/dataset/data/catalog.sqlite3`. The SQLite file contains source references, physical game groups and splits, recording hashes and offsets, frame origins, image reviews, and annotation revisions. One stable image ID can have multiple origins with identical bytes from the same game. A recording-frame origin carries the decoded index, source offset through its recording, estimated timestamp and any crop coordinates.

Existing catalogs migrate in place when opened. Older revisions keep their IDs, reviewer, order and source hashes in `legacy-catan-v1`. Importing a revision records its origin. The [model workspace](../models/README.md) keeps image files and current labels. A custom `catalog.sqlite3` uses a sibling `models/` folder. Other names use `<catalog-stem>/models/`.

For batch automation, the [catalog module](cli.py) exposes source registration, sampling, image review, label imports and YOLO export. The optional `--db` selects the catalog to open and migrate. Use the [developer checks](../pipelines/README.md#developer-verification) to verify uploads, split isolation, crop geometry and review history.
