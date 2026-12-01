# Model workspace

`images/` holds one physical, hash-verified copy of each image selected for development. YOLO26n, YOLO11n and YOLOv8n share that copy and each has its own annotation set. Their manifests record proposed training status and an optional checkpoint separately.

Each model directory can contain these local assets.

| Directory | Contents |
| --- | --- |
| `labels/` | Current approved YOLO text per image, materialized from SQLite |
| `predictions/` | Unreviewed detector boxes, scores, and checkpoint identity |
| `weights/` | Locally supplied trusted checkpoints |
| `exports/` | Immutable trainer-ready dataset versions after validation |

The [dataset catalog](../dataset/README.md) owns selection, label review and versioned exports. The [candidate benchmark configuration](experiment.json) expects weights at `<model>/weights/<model>.pt` and also checks the legacy model folder for already supplied files.
