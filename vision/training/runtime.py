"""Optional local-only vision runtime. Importing this module requires no third-party packages."""
from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import math
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..labeling.catalog import CLASSES, CLASS_MAP, SPLITS, connect, default_db, frame_rows, now, sha256
from ..paths import DATA_ROOT, DEFAULTS_ROOT, VISION_ROOT
from ..labeling.annotations import parse_yolo
from ..labeling.assets import image_path, selected_image
from ..recordings import sample_video
from .split import assign_games, detector_lists

MODEL_ROOT = DATA_ROOT / "models"
BENCHMARK_CONFIG = DEFAULTS_ROOT / "models" / "experiment.json"
RUNS = DATA_ROOT / "runs" / "training"


def offline():
    """Disable Ultralytics auto-install/telemetry and reject all IP connections in this process."""
    os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_VERBOSE="false",
                      YOLO_CONFIG_DIR=str(DATA_ROOT / "settings" / "ultralytics"), WANDB_MODE="disabled",
                      COMET_MODE="DISABLED", CLEARML_OFFLINE_MODE="1")
    if not getattr(socket.socket.connect, "_catan_offline", False):
        original = socket.socket.connect
        original_ex = socket.socket.connect_ex

        def blocked(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                raise RuntimeError("Network disabled: this lab only uses local files")
            return original(sock, address)

        blocked._catan_offline = True
        socket.socket.connect = blocked

        def blocked_ex(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                raise RuntimeError("Network disabled: this lab only uses local files")
            return original_ex(sock, address)

        socket.socket.connect_ex = blocked_ex


def require_modules(*names):
    missing = [name for name in names if importlib.util.find_spec(name) is None]
    if missing:
        raise RuntimeError("Runtime unavailable: " + ", ".join(missing) +
                           ". No installation or download was attempted. Catalog commands still work.")


def local_file(path, suffixes=None):
    path = Path(path).resolve(strict=True)
    if not path.is_file() or (suffixes and path.suffix.lower() not in suffixes):
        raise ValueError(f"Expected a local file with extension {suffixes}: {path}")
    return path


def block_framework_downloads(torch):
    """Block download helpers as well as sockets, including curl-based fallback paths."""
    from ultralytics.utils import downloads

    def denied(*args, **kwargs):
        raise RuntimeError("Downloads disabled: supply existing local model, dataset and font files")

    def existing_asset(file, *args, **kwargs):
        return str(local_file(file))

    replacements = []
    for name in ("download", "safe_download", "attempt_download_asset"):
        old = getattr(downloads, name, None)
        if old is not None:
            replacements.append((old, existing_asset if name == "attempt_download_asset" else denied))
    # Replace already-imported aliases, too; future imports see the replaced module attributes.
    for name, module in list(sys.modules.items()):
        if name.startswith("ultralytics") and module is not None:
            for attribute, value in list(vars(module).items()):
                for old, replacement in replacements:
                    if value is old:
                        setattr(module, attribute, replacement)
    torch.hub.download_url_to_file = denied
    torch.hub.load_state_dict_from_url = denied


def positive(value, name):
    if not math.isfinite(float(value)) or value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def percentile(values, fraction):
    if not values:
        raise ValueError("Cannot summarize empty measurements")
    values = sorted(values)
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def summary(values):
    return {"mean": statistics.mean(values), "p50": percentile(values, .5), "p95": percentile(values, .95)}


def process_peak_rss_mb():
    if sys.platform == "win32":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (field, ctypes.c_size_t) for field in ("PeakWorkingSetSize", "WorkingSetSize",
                "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        get_process = ctypes.windll.kernel32.GetCurrentProcess
        get_process.restype = wintypes.HANDLE
        get_memory = ctypes.windll.psapi.GetProcessMemoryInfo
        get_memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if get_memory(get_process(), ctypes.byref(counters), counters.cb):
            return counters.PeakWorkingSetSize / 1024**2
    else:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value / (1024**2 if sys.platform == "darwin" else 1024)
    return None


def load_model(weights, device, threads):
    weights = local_file(weights, (".pt",))
    offline()
    require_modules("ultralytics", "cv2", "torch")
    import torch
    import ultralytics
    from ultralytics import YOLO, settings
    block_framework_downloads(torch)
    torch.set_num_threads(threads)
    settings.update({"sync": False})
    if device != "cpu":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable; select cpu or provide an existing CUDA-enabled runtime")
        if not device.isdigit() or int(device) >= torch.cuda.device_count():
            raise ValueError("Device must be cpu or one local CUDA device index")
        torch.cuda.set_device(int(device))
    model = YOLO(str(weights), task="detect")
    return model, torch, ultralytics


def sync(torch, device):
    if device != "cpu":
        torch.cuda.synchronize(int(device))


def benchmark_worker(job):
    weights = local_file(job["weights"], (".pt",))
    model, torch, ultralytics = load_model(weights, job["device"], job["cpu_threads"])
    import cv2
    options = dict(imgsz=job["size"], device=job["device"], half=False, rect=False, batch=1,
                   conf=job["confidence"], iou=job["iou"], max_det=job["max_detections"],
                   verbose=False, save=False)
    first = cv2.imread(job["images"][0]["path"])
    if first is None:
        raise ValueError("Cannot decode benchmark image")
    # Predictor setup can change torch's thread count. Set the requested count after setup.
    model.predict(first, **options)
    torch.set_num_threads(job["cpu_threads"])
    cv2.setNumThreads(1)
    for _ in range(job["warmup"]):
        model.predict(first, **options)
    sync(torch, job["device"])
    if job["device"] != "cpu":
        torch.cuda.reset_peak_memory_stats(int(job["device"]))
    stages = {name: [] for name in ("preprocess", "inference", "postprocess")}
    totals, decode_times, pipeline, detections = [], [], [], []
    for index in range(job["iterations"]):
        sync(torch, job["device"])
        started = time.perf_counter()
        image = cv2.imread(job["images"][index % len(job["images"])]["path"])
        if image is None:
            raise ValueError("Cannot decode benchmark image")
        decoded = time.perf_counter()
        result = model.predict(image, **options)[0]
        sync(torch, job["device"])
        predicted = time.perf_counter()
        # Include CPU transfer/materialization in pipeline timing, but exclude it from predict timing.
        boxes = result.boxes.data.cpu().tolist()
        finished = time.perf_counter()
        totals.append((predicted - decoded) * 1000)
        decode_times.append((decoded - started) * 1000)
        pipeline.append((finished - started) * 1000)
        detections.append(len(boxes))
        for name in stages:
            stages[name].append(result.speed[name])
    gpu = None
    if job["device"] != "cpu":
        gpu = {"name": torch.cuda.get_device_name(int(job["device"])),
               "peak_allocated_mb": torch.cuda.max_memory_allocated(int(job["device"])) / 1024**2,
               "peak_reserved_mb": torch.cuda.max_memory_reserved(int(job["device"])) / 1024**2}
    return {"weights": str(weights), "weights_sha256": sha256(weights),
        "checkpoint_mb": weights.stat().st_size / 1024**2,
        "parameters_after_predict_setup": sum(p.numel() for p in model.model.parameters()),
        "model_class_names": model.names, "native_end2end": bool(getattr(model.model, "end2end", False)),
        "device": job["device"], "image_size": job["size"], "batch": 1, "precision": "float32",
        "iterations": job["iterations"], "warmup": job["warmup"], "cpu_threads": torch.get_num_threads(),
        "opencv_threads": cv2.getNumThreads(),
        "predict_ms": summary(totals), "decode_ms": summary(decode_times), "pipeline_ms": summary(pipeline),
        "predict_fps": 1000 / statistics.mean(totals), "pipeline_fps": 1000 / statistics.mean(pipeline),
        "engine_stage_ms": {name: summary(values) for name, values in stages.items()},
        "mean_detections": statistics.mean(detections), "process_peak_rss_mb": process_peak_rss_mb(), "gpu": gpu,
        "environment": {"python": sys.version, "platform": platform.platform(), "processor": platform.processor(),
                        "torch": torch.__version__, "ultralytics": ultralytics.__version__,
                        "opencv": cv2.__version__, "cuda_runtime": torch.version.cuda},
        "accuracy": None, "accuracy_note": "Timing only. Generic pretrained classes do not measure Catan recognition."}


def make_jobs(db, config, split, image_limit):
    rows = frame_rows(db, split=split, approved=True)
    images = []
    for row in rows[:image_limit]:
        selected = selected_image(db, row["id"])
        path = image_path(db, selected) if selected else Path(row["path"])
        local_file(path, (".jpg", ".jpeg", ".png"))
        if sha256(path) != row["sha256"]:
            raise ValueError(f"Benchmark image {row['id']} changed")
        images.append({"frame_id": row["id"], "path": str(path), "sha256": row["sha256"],
                       "source_id": row["source_id"], "group_id": row["group_id"], "split": row["split"]})
    existing, missing = [], []
    for model in config["models"]:
        path = (MODEL_ROOT / model).resolve()
        (existing if path.is_file() else missing).append(str(path))
    jobs = [dict(config, weights=weight, size=size, device=device, images=images)
            for weight in existing for size in config["image_sizes"] for device in config["devices"]]
    return jobs, missing, images


def validate_config(config):
    if config.get("batch") != 1 or config.get("precision") != "float32":
        raise ValueError("Initial comparison fixes batch=1 and precision=float32")
    for name in ("cpu_threads", "iterations", "warmup", "max_detections"):
        value = config[name]
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
        positive(value, name)
    for size in config["image_sizes"]:
        if not isinstance(size, int) or size <= 0 or size % 32:
            raise ValueError("Image sizes must be positive multiples of 32")
    if not config["models"] or not config["devices"] or not config["image_sizes"]:
        raise ValueError("Models, devices and image sizes must be nonempty")
    for device in config["devices"]:
        if not isinstance(device, str) or (device != "cpu" and not device.isdigit()):
            raise ValueError("Device must be cpu or one CUDA index, as strings")
    for name in ("confidence", "iou"):
        if not isinstance(config[name], (float, int)) or not 0 < config[name] <= 1:
            raise ValueError(f"{name} must be in (0,1]")


def write_report(output, report):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")


def benchmark(db, args):
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    validate_config(config)
    jobs, missing, images = make_jobs(db, config, args.split, args.image_limit)
    missing_modules = [name for name in ("ultralytics", "torch", "cv2") if importlib.util.find_spec(name) is None]
    report = {"created_at": now(), "config": config, "split": args.split, "images": images,
              "missing_weights": missing, "missing_modules": missing_modules, "results": [], "failures": [],
              "status": "planned", "scope": "Model timing, not Catan accuracy or continuous event capture.",
              "network": "Disabled. No packages, weights or media will be downloaded."}
    if not images or not jobs or missing_modules:
        report["status"] = "waiting_for_local_inputs"
        write_report(args.output, report)
        if not args.dry_run:
            raise RuntimeError(f"Cannot benchmark yet; readiness saved to {args.output}")
        return report
    if args.dry_run:
        report["jobs"] = len(jobs)
        write_report(args.output, report)
        return report
    job_dir = args.output.parent / (args.output.stem + "_jobs")
    job_dir.mkdir(parents=True, exist_ok=False)
    for index, job in enumerate(jobs):
        job_path = job_dir / f"{index:03d}.json"
        result_path = job_dir / f"{index:03d}_result.json"
        write_report(job_path, job)
        print(f"Benchmarking {Path(job['weights']).name}, {job['size']}px, {job['device']}", flush=True)
        try:
            process = subprocess.run(
                [sys.executable, "-m", "vision.training.runtime", "_worker",
                 str(job_path.resolve()), str(result_path.resolve())],
                cwd=VISION_ROOT.parent, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            report["failures"].append({"weights": job["weights"], "size": job["size"], "device": job["device"],
                                       "error": f"Timed out after {args.timeout}s"})
        else:
            if process.returncode or not result_path.is_file():
                report["failures"].append({"weights": job["weights"], "size": job["size"], "device": job["device"],
                                           "error": (process.stderr or process.stdout)[-3000:]})
            else:
                report["results"].append(json.loads(result_path.read_text(encoding="utf-8")))
        report["status"] = "running"
        write_report(args.output, report)
    report["status"] = "complete" if not report["failures"] else "partial_failure"
    write_report(args.output, report)
    lines = ["# Local YOLO timing results", "", "Timing only; Catan accuracy has not been measured.", "",
             "| Model | Input | Device | Predict p50 ms | Predict p95 ms | Pipeline FPS | Checkpoint MiB |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in report["results"]:
        lines.append(f"| {Path(r['weights']).name} | {r['image_size']} | {r['device']} | "
                     f"{r['predict_ms']['p50']:.2f} | {r['predict_ms']['p95']:.2f} | "
                     f"{r['pipeline_fps']:.1f} | {r['checkpoint_mb']:.2f} |")
    lines += ["", "Predict timing excludes image-file decoding and result transfer. Pipeline includes both,",
              "but excludes camera capture, video decoding, board mapping and episode recognition.",
              "GPU calls are synchronized; each configuration runs in a fresh process.",
              "RSS includes interpreter, framework, model and allocator peaks. GPU memory is separate.",
              f"Failures: {len(report['failures'])}; missing checkpoints: {len(missing)}."]
    args.output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with db:
        db.execute("INSERT INTO experiments(kind,report_path,created_at) VALUES (?,?,?)",
                   ("timing", str(args.output.resolve()), now()))
    return {"status": report["status"], "report": str(args.output.resolve()), "measurements": len(report["results"])}


def checked_dataset(path):
    path = local_file(path, (".yaml",))
    # Accept only this lab's offline export; avoids remote URLs and autodownload hooks in arbitrary YAML.
    config = json.loads(path.read_text(encoding="utf-8"))
    allowed = {"path", "train", "val", "test", "names"}
    if set(config) - allowed:
        raise ValueError("Use this lab's exported data.yaml with the fixed class schema")
    root = Path(config["path"]).resolve(strict=True)
    if root != path.parent:
        raise ValueError("Dataset root must match the export directory")
    for split in SPLITS:
        if split in config and config[split] != f"images/{split}":
            raise ValueError("Dataset paths must use the lab export layout")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    classes, mapping = CLASSES, CLASS_MAP
    if "dataset" in manifest:
        from ..labeling import portable
        from ..labeling.dictionary import validate_frozen

        selection = validate_frozen(manifest["dataset"])
        if selection["task"] != "boxes" or manifest.get("schema_version") != 2:
            raise ValueError("Expected a reviewed box dataset.")
        classes, mapping = portable.classes(selection), portable.mapping_version(selection)
    if config["names"] != {str(index): name for index, name in enumerate(classes)}:
        raise ValueError("Use this lab's exported data.yaml with the fixed class schema")
    reviewed_manifest = manifest.get("schema_version") == 2
    if reviewed_manifest and (manifest.get("classes") != classes or manifest.get("class_map_version") != mapping):
        raise ValueError("Exported class mapping is incompatible with the trainer")
    groups = {}
    expected_images, expected_labels, hashes = set(), set(), set()
    for item in manifest["frames"]:
        if item["split"] not in SPLITS:
            raise ValueError("Invalid manifest split")
        old = groups.setdefault(item["group_id"], item["split"])
        if old != item["split"]:
            raise ValueError("Game-group split leakage in manifest")
        image = (root / item["export_path"]).resolve(strict=True)
        if not image.is_relative_to(root / "images" / item["split"]) or sha256(image) != item["sha256"]:
            raise ValueError("Dataset image path or hash changed")
        if image in expected_images or item["sha256"] in hashes:
            raise ValueError("Duplicate image in dataset manifest")
        expected_images.add(image)
        hashes.add(item["sha256"])
        label = root / "labels" / item["split"] / (image.stem + ".txt")
        if not label.resolve().is_relative_to(root) or sha256(label) != item["label_sha256"]:
            raise ValueError("Dataset label changed since export")
        expected_labels.add(label.resolve())
        boxes = parse_yolo(label.read_text(encoding="utf-8"), classes)
        if reviewed_manifest and (item.get("annotation_set") != manifest.get("annotation_set")
                                  or item.get("class_map_version") != mapping
                                  or type(item.get("annotation_revision")) is not int
                                  or type(item.get("reviewed_empty")) is not bool
                                  or bool(boxes) == item["reviewed_empty"]):
            raise ValueError("Dataset label has invalid review provenance")
    actual_images = {p.resolve() for p in (root / "images").rglob("*") if p.is_file()}
    # Ultralytics writes generated per-split caches beside the label directories.
    cache_paths = {root / "labels" / f"{split}.cache" for split in SPLITS}
    actual_labels = {p.resolve() for p in (root / "labels").rglob("*") if p.is_file() and p not in cache_paths}
    if actual_images != expected_images or actual_labels != expected_labels:
        raise ValueError("Export contains unmanifested or missing image/label files; create a new version")
    for split in ("train", "val"):
        if not config.get(split) or not any(item["split"] == split for item in manifest["frames"]):
            raise ValueError(f"Dataset requires reviewed {split} images")
    return path


def train_or_validate(args):
    weights = local_file(args.weights, (".pt",))
    dataset = checked_dataset(args.dataset)
    config_path = dataset
    assignments = None
    if getattr(args, "train_percent", None) is not None:
        root = dataset.parent
        rows = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["frames"]
        assignments = assign_games(rows, args.train_percent, args.split_seed)
        folder = RUNS / "splits"
        folder.mkdir(parents=True, exist_ok=True)
        run = Path(tempfile.mkdtemp(prefix="games-", dir=folder))
        config = json.loads(dataset.read_text(encoding="utf-8"))
        config.update(detector_lists(root, run, rows))
        config_path = run / "data.yaml"
        config_path.write_text(json.dumps(config), encoding="utf-8")
    model, torch, ultralytics = load_model(weights, args.device, args.cpu_threads)
    if args.command == "train":
        # AMP's automatic check can fetch a reference model; force it off for this offline lab.
        result = model.train(data=str(config_path), epochs=args.epochs, imgsz=args.size, batch=args.batch,
            device=args.device, workers=0, amp=False, plots=False, cache=False, seed=0,
            deterministic=True, project=str(RUNS / "training"), name=args.name, exist_ok=False)
    else:
        config = json.loads(dataset.read_text(encoding="utf-8"))
        if list(model.names.values()) != list(config["names"].values()):
            raise ValueError("Validation requires a checkpoint trained with this dataset's classes")
        if args.split == "test" and "test" not in config:
            raise ValueError("No independent test set in this dataset export")
        result = model.val(data=str(config_path), split=args.split, imgsz=args.size, device=args.device,
            batch=1, workers=0, plots=False, project=str(RUNS / "validation"),
            name=args.name, exist_ok=False)
    report = {"created_at": now(), "mode": args.command, "weights": str(weights),
              "weights_sha256": sha256(weights), "dataset": str(dataset), "device": args.device,
              "image_size": args.size, "metrics": result.results_dict,
              "artifact_directory": str(result.save_dir),
              "ultralytics": ultralytics.__version__, "torch": torch.__version__,
              "scope": "Object detection only; dice face values, player colors, board coordinates and event detection require separate evaluation."}
    if assignments is not None:
        report.update(train_percent=args.train_percent, split_seed=args.split_seed, games=assignments)
    write_report(args.output, report)
    return report


def infer(args):
    weights = local_file(args.weights, (".pt",))
    image = local_file(args.image, (".png", ".jpg", ".jpeg"))
    model, _, ultralytics = load_model(weights, args.device, args.cpu_threads)
    import cv2
    decoded = cv2.imread(str(image))
    if decoded is None:
        raise ValueError("Cannot decode local image")
    result = model.predict(decoded, imgsz=args.size, device=args.device, rect=False,
                           half=False, conf=args.confidence, save=False, verbose=False)[0]
    report = {"created_at": now(), "weights": str(weights), "weights_sha256": sha256(weights),
              "image": str(image), "image_sha256": sha256(image), "class_names": model.names,
              "image_size": args.size, "device": args.device, "ultralytics": ultralytics.__version__,
              "detections_xyxy_conf_class": result.boxes.data.cpu().tolist(),
              "note": "Predictions are unreviewed; they are never automatically imported as ground-truth labels."}
    write_report(args.output, report)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=default_db())
    sub = p.add_subparsers(dest="command", required=True)
    bench = sub.add_parser("benchmark")
    bench.add_argument("--config", type=Path, default=BENCHMARK_CONFIG)
    bench.add_argument("--split", choices=SPLITS, default="val")
    bench.add_argument("--image-limit", type=int, default=30)
    bench.add_argument("--output", type=Path, default=RUNS / "benchmark.json")
    bench.add_argument("--dry-run", action="store_true")
    bench.add_argument("--timeout", type=int, default=600)
    worker = sub.add_parser("_worker", help=argparse.SUPPRESS)
    worker.add_argument("job", type=Path)
    worker.add_argument("result", type=Path)
    for command in ("train", "validate", "infer"):
        cmd = sub.add_parser(command)
        cmd.add_argument("--weights", type=Path, required=True)
        cmd.add_argument("--size", type=int, default=640)
        cmd.add_argument("--device", default="cpu")
        cmd.add_argument("--cpu-threads", type=int, default=4)
        cmd.add_argument("--output", type=Path, required=True)
        if command == "infer":
            cmd.add_argument("--image", type=Path, required=True)
            cmd.add_argument("--confidence", type=float, default=.25)
            cmd.add_argument("--model", help="Also record suggestions in this model's workspace")
            cmd.add_argument("--frame", type=int, help="Selected catalog frame for the same image")
        else:
            cmd.add_argument("--dataset", type=Path, required=True)
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--train-percent", type=int, help="Percentage of non-test games used for training")
            cmd.add_argument("--split-seed", type=int, default=42)
        if command == "train":
            cmd.add_argument("--epochs", type=int, default=50)
            cmd.add_argument("--batch", type=int, default=4)
        elif command == "validate":
            cmd.add_argument("--split", choices=("val", "test"), default="val")
    args = p.parse_args(argv)
    if args.command == "_worker":
        write_report(args.result, benchmark_worker(json.loads(args.job.read_text(encoding="utf-8"))))
        return
    if args.command == "benchmark":
        positive(args.image_limit, "Image limit")
        positive(args.timeout, "Timeout")
        db = connect(args.db)
        try:
            report = benchmark(db, args)
        finally:
            db.close()
    else:
        positive(args.cpu_threads, "CPU threads")
        if args.size <= 0 or args.size % 32:
            raise ValueError("Image size must be a positive multiple of 32")
        if args.command == "train":
            positive(args.epochs, "Epochs")
            positive(args.batch, "Batch")
        if args.command == "infer" and not 0 < args.confidence <= 1:
            raise ValueError("Confidence must be in (0,1]")
        if args.command == "infer" and bool(args.model) != (args.frame is not None):
            raise ValueError("Use --model and --frame together to store suggestions.")
        report = infer(args) if args.command == "infer" else train_or_validate(args)
        if args.command == "infer" and args.model:
            from contextlib import closing
            from ..labeling.predictions import save_predictions

            with closing(connect(args.db)) as db:
                save_predictions(db, args.frame, args.model, report)
    print(json.dumps(report, indent=2))


def cli():
    try:
        main()
    except (ValueError, OSError, RuntimeError, ImportError, subprocess.TimeoutExpired) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli()
