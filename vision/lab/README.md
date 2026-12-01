# Catan vision lab

Local-only experiment workspace for finding the lightest useful YOLO detector and building a traceable physical-Catan dataset. Created November 16, 2026.

The prototype plan calls for live camera processing during play. Use saved images and clips in this lab to develop detectors and reproduce failures before validating the live pipeline on the tabletop. See the [vision plan](../README.md).

**Current state.** The catalog contains two candidate footage references and zero registered media or annotations. The lab environment has OpenCV, Ultralytics, and CPU-only PyTorch. A randomly initialized YOLO26n ran on a championship still as a runtime smoke test. Training, timing benchmarks, and Catan accuracy checks still need local weights and reviewed data. The current experiment uses locally available inputs under the instruction to defer downloads.

## What is ready

- SQLite catalog: source URL, provenance/reuse notes, game identity, split, local media hash, clip offset, frames, review state and annotation revisions.
- Whole-game train/validation/test separation. Multiple recordings of one game must share a group. Duplicate image hashes and duplicate YouTube URLs cannot silently cross splits.
- Local video sampling and image import. Sampling preserves source offsets and marks OpenCV-derived times as approximate; continuous clips remain necessary for episode evaluation.
- Reviewed YOLO label import and versioned dataset export. Unlabelled images never become negative examples; genuine empty scenes need explicit review.
- CPU/CUDA timing sweep, single-image inference, fine-tuning and object-detection validation commands for **existing local** runtimes, checkpoints and data.
- Readiness reporting with standard Python. Checkpoint-based inference and training need local `.pt` files.

## Start here: commands that work now

Run from this directory, using the available Python 3.10 interpreter:

```powershell
python lab.py init
python lab.py status
python vision_runtime.py benchmark --dry-run --output reports/readiness.json
python -m unittest discover -s . -p test_lab.py -v
```

The first two commands create/read `data/catalog.sqlite3`. The dry run records missing weights, runtime packages and approved images; it does not invent a benchmark. Core catalog commands use only Python's standard library.

The optional runtime requires a compatible existing PyTorch/torchvision installation, OpenCV and Ultralytics. `requirements.txt` describes optional dependencies and does not install them. Exact installed versions, CUDA version and checkpoint hashes are recorded in actual benchmark reports; resolve and freeze dependencies only when acquisition is allowed.

## OpenCV filter playground

Run this separate website from the project root with the lab interpreter.

```powershell
& .\vision\lab\.venv\Scripts\python.exe -B -m vision.lab.filter_playground
```

Open the [Filter Playground](http://127.0.0.1:8766). It uses OpenCV, NumPy, and Pillow from the local lab environment. Use `--port` to change the address. The playground serves the four [national championship fixtures](../fixtures/us-national-champ-2026/) and accepts PNG or JPEG uploads up to 20 MiB and 16 megapixels. Uploaded photos are held in memory for the running server.

- Choose or upload the **Reference image** and **Source image** independently in the toolbar. They appear side by side above **Filtered** and **Masked**.
- Choose **No filter**, **Gaussian**, **Median**, or **Bilateral** in **Filter**. Gaussian exposes kernel size and sigma, Median exposes kernel size, and Bilateral exposes diameter, color sigma, and space sigma.
- Click the reference, source, or filtered photo to sample an RGB pixel, or select a color manually. Try **Color**, **Change**, or **Both** to inspect the binary masks.
- In **Board crop**, change detection tries to register the selected image to a reference of the same board. In **Full image**, the reference must already be aligned and have the same dimensions. Both images use the selected filter before comparison.
- The filtered photo and mask can each be saved as a PNG.

For a smoke check, open the default 2:06:42 board with the 30:29 reference. Select **No filter** and confirm **Filtered** matches **Source**. Then choose **Bilateral** and adjust its parameters. Both the filtered photo and mask should update.

## Experiment: smallest first

`experiment.json` defines:

| Candidate | Role |
| --- | --- |
| YOLO26n | Current nano candidate; evaluate locally rather than assuming published speed transfers |
| YOLO11n | Earlier nano baseline |
| YOLOv8n | Established nano baseline |

All candidates use 320, 480 and 640 square inputs, batch one, float32, fixed confidence/IoU settings, 10 warmups after predictor setup and 60 measured iterations. CPU uses four torch threads. CUDA device `0` is a separate comparison. The detected laptop GPU is an NVIDIA RTX 3060 with 6 GiB VRAM. GPU verification requires a CUDA-enabled PyTorch build.

Place existing `.pt` checkpoints under `models/`, or edit the config to point at local `.pt` files. Missing files are reported, never fetched. If only CPU is available, set `devices` to `["cpu"]`. Once local inputs exist:

```powershell
python vision_runtime.py benchmark --output runs/baseline-v1.json
```

Each model/size/device combination runs in a fresh process. Reports include checkpoint size/hash, effective parameter count after predictor setup, environment versions, predict p50/p95, decode/pipeline latency, throughput, process peak RSS and separate peak CUDA allocation/reservation. GPU timing is synchronized. A failed configuration is recorded without erasing successful measurements.

Predict timing excludes file decoding and output transfer. Pipeline timing includes image decoding and result materialization, but **does not measure the full camera/video/event pipeline**. Images are reused for timing; the report records their identities. Default model postprocessing is retained and native end-to-end detection is recorded. Exported ONNX/TensorRT/quantized runtimes are separate later experiments, not results from this harness.

Generic pretrained checkpoints do not recognize the proposed Catan classes. This first sweep measures compute cost only. Choose the smallest model/input size meeting reviewed, held-out Catan accuracy after comparable training. Larger checkpoints are not in the initial sweep. Small dice and distant buildings may need a tighter camera crop or higher input resolution even with a nano model.

Official references: [YOLO26](https://docs.ultralytics.com/models/yolo26/), [prediction mode](https://docs.ultralytics.com/modes/predict/), [custom detection training and validation](https://docs.ultralytics.com/tasks/detect/).

## Candidate footage catalog

| Source | Provisional split | What is established |
| --- | --- | --- |
| [Official CATAN 2025 championship](https://www.youtube.com/watch?v=rBDWzpjFyjs) | train | Playback verified full overhead board views at [50:27](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=3027s) and [1:41:36](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=6096s). Suitable starting points for a board pilot. Dice episode coverage remains unverified. |
| [CATAN 2022 championship candidate](https://www.youtube.com/watch?v=JyDJqtv4DtU) | val | Reference retained from the project plan; metadata and suitability still need checking. |
| Third independent physical game | test | Not selected or registered yet. |

These assignments are for a pilot, not a claim that two games provide sufficient diversity. Do not split one broadcast into train/val by timestamps. Reuploads, alternate angles and local crops of the same game belong to the same group. Exact hashes catch identical files, not all near-duplicates or edited copies: source grouping and visual audit remain necessary.

When footage is already available locally, register its origin and a clip's start offset in the original broadcast:

```powershell
python lab.py add-media --source catan-world-2025 --file "D:\Catan\2025-local-clip.mp4" --source-start-seconds 2966
python lab.py sample --media 1 --every-seconds 10 --limit 60
python lab.py queue --output data/review-queue.csv
```

`2966` is 49:26. Use it only if that local clip actually begins there. A full recording starts at offset zero. No command in this project retrieves remote footage.

Sampling is a review queue, not a completed dataset. Inspect board readability, camera cuts, interviews, overlays, broadcast replays, hands and missing dice. Reject unsuitable frames, and prepare locally cropped board/dice views where necessary. Crops must keep the same source/game split. Do not let overlaid roll results become shortcut labels. Retain contiguous clips for eventual roll-episode and board-change evaluation; sparse images alone cannot validate those behaviors.

## Labels and dataset versions

See [ANNOTATION.md](ANNOTATION.md) for the fixed class mapping and review rules. A local annotation tool can produce YOLO detection `.txt` labels; this project imports them and keeps revisions. No annotation application has been installed.

```powershell
python lab.py review-image --frame 1 --decision approved --notes "Readable physical board; no answer overlays in the crop"
python lab.py import-labels --frame 1 --file "D:\Catan\labels\frame1.txt" --reviewer Jules
python lab.py export --output data/exports/catan-v1
```

Export requires approved, reviewed images in both train and validation. It creates `images/`, `labels/`, a YOLO-compatible `data.yaml` and a provenance manifest with image/label hashes and annotation revision IDs. Existing export versions cannot be overwritten. Training/validation accepts only these local exports, verifies hashes and rejects added unmanifested files.

## Inference, training and validation when local inputs exist

```powershell
python vision_runtime.py infer --weights models/yolo26n.pt --image "D:\Catan\frame.jpg" --output runs/prediction.json
python vision_runtime.py train --weights models/yolo26n.pt --dataset data/exports/catan-v1/data.yaml --device 0 --epochs 50 --name catan-nano-v1 --output runs/training-v1.json
python vision_runtime.py validate --weights runs/training/catan-nano-v1/weights/best.pt --dataset data/exports/catan-v1/data.yaml --split val --name catan-nano-v1-val --output runs/validation-v1.json
```

The first command writes unreviewed predictions with the model's actual class names. Generic pretrained predictions are not imported as ground truth. Train adapts the detector head to the seven Catan classes. Validation requires a checkpoint with that class mapping. Training disables automatic mixed-precision checks, plots and external integrations to avoid implicit acquisition. Python IP connections and framework download helpers are blocked in runtime processes. Commands fail clearly if a required local asset is missing.

Compare per-class precision/recall and mAP after the same dataset, image size, seed and training budget. Training's defaults are a pilot recipe, not validated hyperparameters. Keep the final test game untouched until model and thresholds are selected. Report object accuracy separately from dice face reading, piece color, board coordinates, roll deduplication and robber/roll timing, which this object detector does not yet implement.

## Later setup-specific fine-tuning

1. Register each locally recorded game as `kind=local`, with a stable group ID. Example: `python lab.py add-source --id local-01 --group local-game-01 --split train --kind local --locator "local:game-01" --title "Local webcam game 01" --provenance "Owned camera recording" --reuse-notes "Personal local recording"`.
2. Add full local footage or individual images with `add-media` / `add-image`, then review and label them with the same schema. Include occlusion, glare, crowded sites, repeated dice values and difficult piece colors.
3. Put separate local games in validation and test. Frames from a held-out game must never enter fine-tuning. Once validation footage informs tuning, it is not a final independent test.
4. Export a new dataset version mixing suitable general training footage with local training examples. Fine-tune from the existing Catan checkpoint, not just generic weights, and compare against the unchanged earlier model.
5. Rerun latency and held-out per-class accuracy. Retain the smallest model that gives useful supported observations. A larger model is a later option if better framing, labels or crops do not address measured failures.

## Next concrete milestone

Run a local nano checkpoint on representative frames and record inference latency. Measuring Catan accuracy requires a Catan-trained checkpoint and reviewed labels from independent games. The [initial readiness report](reports/readiness.json) records the inputs that were missing when the lab was set up.
