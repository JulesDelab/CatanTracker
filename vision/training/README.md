# Training from Dataset

Use [Dataset → Export dataset](../visualizer/README.md#export-for-colab) to prepare a version for **Grid CNN**, **Number tokens** or a **YOLO** model. The visualizer reviews and exports examples locally. It does not train a model or upload your files.

For a browser-based training run, keep **Prepare Google Colab notebook and ZIP** selected. Check the export summary and review the files before sharing them. If you are working offline, keep the export local. Running a Colab notebook uses an external runtime and can download packages and weights.

## Choosing the split

The Dataset tab can partition approved examples at export. Set `TRAIN_PERCENT` and `SPLIT_SEED` in the first Colab cell to choose again when training. Use `None` for the percentage to keep the exported assignments. The results record the chosen games in `run.json`. The readiness summary in the tab applies to the exported split. Check the training output for missing classes if you change it.

The percentage applies to distinct physical games with usable reviews, rounded to the nearest whole game with at least one on each side. Two non-test games are the minimum. Every image and crop from a game stays together. Test games never enter the shuffle or the Colab ZIP. The same eligible games, percentage and seed reproduce the same membership across workflows. The number of photos or crops can differ between games.

## Google Colab

1. Use [Dataset](../visualizer/README.md#export-for-colab) to export a version. The visualizer writes a self-contained notebook and matching data ZIP inside the dataset folder under `exports/<workflow>/<version>/colab/`.
2. Open the generated `.ipynb` in [Google Colab](https://colab.research.google.com/). Select a GPU runtime if available. Set `EPOCHS` in the first code cell and run the cells in order. Upload the matching ZIP when prompted. The notebook checks the ZIP hash. The ZIP excludes test games, reviewer names, notes and local paths. Keep the original export for tracing predictions to reviews.
3. Save the results ZIP downloaded by the last cell before closing the runtime. Keep it with the export version. It includes `run.json`, `best.pt` and validation results. A crop checkpoint contains a PyTorch state dictionary, class order and active heads. Only a compatible YOLO detector can be selected in the [visualizer checkpoint menu](../data/models/README.md#detector-files).

| Workflow | Training and validation |
| --- | --- |
| Number tokens | Colab installs Tesseract and fetches MobileNetV3-Small ImageNet weights. Train all ten classes. Compare fixed OCR, template evidence computed locally and MobileNet on every reviewed validation crop. |
| Grid CNN | Train from scratch with a shared encoder. A head requires every class in training and at least one validation sample. Check the export summary for missing classes. |
| YOLO | Colab installs Ultralytics and fetches the selected pretrained detector. It uses the dataset's class IDs and relative image and label folders. Save detector metrics in `results.csv`. |

For crop models, the best epoch maximizes mean recall across represented validation classes before thresholding. Inspect `validation.json` for class counts, per-crop results and correct, incorrect and unknown counts after thresholding. Initial cutoffs are 0.65 for the CNNs and 0.50 for OCR. Tune on validation games only. Do not compare YOLO box metrics directly with crop accuracy. Follow the [board evaluation](../PLAN.md#grid-based-classification-vs-yolo) on the same locations.

## Optional local tools for developers

The [offline runtime](runtime.py) supports benchmarking, inference, training and validation with locally supplied weights. The [catalog tools](../labeling/README.md#standalone-catalog-developer-tools) support batch frame sampling. These tools require no browser session. Run from the repository root with the required packages and local files already present.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -B -m vision.training.runtime benchmark --dry-run
& $python -B -m vision.labeling.cli sample --media 1 --every-seconds 10 --limit 60
& $python -B -m vision.training.runtime infer --weights C:/Catan/best.pt --image C:/Catan/frame.png --output vision/data/runs/training/inference.json
& $python -B -m vision.training.runtime train --weights C:/Catan/start.pt --dataset vision/data/datasets/pieces/exports/yolo26n/v1/data.yaml --name catan-v1 --output vision/data/runs/training/train-v1.json
& $python -B -m vision.training.runtime validate --weights C:/Catan/best.pt --dataset vision/data/datasets/pieces/exports/yolo26n/v1/data.yaml --name catan-v1 --output vision/data/runs/training/val-v1.json
```

The inference command reads the full image and reports the checkpoint's class names. Supply `--model MODEL --frame ID` to save unreviewed suggestions for the selected image. The snapshot detector filters classes separately for board and tray crops. Detection runs in a separate worker with network connections disabled.

The benchmark requires approved images for the selected split and local weights. Training and validation run the same `checked_dataset` preflight used to publish an export. The preflight checks the fixed class order, hashes, train and validation coverage, and game-group isolation.

For local YOLO runs, pass `--train-percent 80 --split-seed 42` to both `train` and `validate` to override the exported assignments. The runner verifies the original export and writes separate image lists under `vision/data/runs/training/splits/`. For local grid or token training, call `train_crops(root, output, train_percent=80, split_seed=42)`. Omitting the percentage preserves the export. Rebuild a crop checkpoint with `build_model(checkpoint["heads"])` in [crops.py](crops.py) and the matching validation preprocessing.

The [vision suite](../pipelines/README.md#developer-verification) checks exports and notebook syntax. With torch and torchvision installed, the tests also run a CPU epoch on synthetic crops without fetching weights. OCR output is simulated.
