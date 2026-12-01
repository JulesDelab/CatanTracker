# Offline model commands

Run commands from the project root with the existing local runtime. The catalog and trainer preflight use standard Python. Sampling and optional inference, training and validation use pre-existing local packages and files.

```powershell
python -B -m vision.training.runtime benchmark --dry-run
python -B -m vision.dataset.cli sample --media 1 --every-seconds 10 --limit 60
python -B -m vision.training.runtime infer --weights C:/Catan/best.pt --image C:/Catan/frame.png --output vision/runs/inference.json
python -B -m vision.training.runtime train --weights C:/Catan/start.pt --dataset vision/models/yolo26n/exports/v1/data.yaml --name catan-v1 --output vision/runs/train-v1.json
python -B -m vision.training.runtime validate --weights C:/Catan/best.pt --dataset vision/models/yolo26n/exports/v1/data.yaml --name catan-v1 --output vision/runs/val-v1.json
```

The inference command reads the full image and reports the checkpoint's class names. Supply `--model MODEL --frame ID` to also save that result as unreviewed suggestions for the same selected image. Snapshot detection filters classes separately by board and tray, and the inspector calls the board crop only. Both invoke the offline loader through a separate process. The loader disables network connections in its own process.

The benchmark requires approved images for the selected split and local weights. Training and validation run the same `checked_dataset` preflight used to publish an export. The preflight checks the fixed class order, hashes, train and validation coverage, and game-group isolation.
