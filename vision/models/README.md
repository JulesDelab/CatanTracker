# Model workspace

[Dataset](../visualizer/README.md#dataset) manages these files. Under the default catalog, `vision/models/boards/` holds [numbered board photos and labels.csv](../dataset/README.md#board-photos-and-csv). The `grid-cnn/exports/` and `number-tokens/exports/` folders contain reviewed crop datasets. Start a new export version to reflect a corrected review.

## Detector files

`images/` holds one physical, hash-verified copy of each image selected for development. YOLO26n, YOLO11n and YOLOv8n share that copy and each has its own annotation set. Their manifests record proposed training status and an optional checkpoint separately.

Each model directory can contain these local assets.

| Directory | Contents |
| --- | --- |
| `labels/` | Current approved YOLO text per image, materialized from SQLite |
| `predictions/` | Unreviewed detector boxes, scores, and checkpoint identity |
| `weights/` | Locally supplied trusted checkpoints |
| `exports/` | Immutable trainer-ready dataset versions after validation |

The [dataset catalog](../dataset/README.md) owns selection, label review and versioned exports. The [candidate benchmark configuration](experiment.json) expects weights at `<model>/weights/<model>.pt`. For the visualizer, put a compatible, trusted detector checkpoint in the model’s `weights/` folder before starting the server, then select it in **Processing options**. Grid and number-token checkpoints use a different format. See [training results](../training/README.md#google-colab).
