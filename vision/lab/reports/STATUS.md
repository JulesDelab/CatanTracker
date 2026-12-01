# First experiment preparation

Date: November 16, 2026 (America/Toronto).

**No packages, checkpoints, footage or images were downloaded.** The download/install approval was declined, and the user then explicitly instructed proceeding without downloads. No acquisition was retried.

Implemented: local SQLite source/media/frame catalog, reviewed label revisions, immutable YOLO dataset export, optional local-only video sampling, CPU/CUDA nano benchmark orchestration, inference, training and validation commands.

Catalog: two candidate YouTube references; zero local media files, zero images, zero labels, zero executed model experiments. The 2025 source's description was checked before the no-download instruction; its video was not visually audited. The 2022 reference remains unverified.

Host observation: Python 3.10.11 and NVIDIA GeForce RTX 3060 Laptop GPU, 6144 MiB VRAM. PyTorch, Ultralytics and OpenCV are absent from the selected Python environment. CUDA execution has not been tested.

Planned sweep: YOLO26n / YOLO11n / YOLOv8n, 320 / 480 / 640 pixels, CPU and GPU, batch one and float32. No latency, memory use, throughput or Catan accuracy result is available. Official published performance is not substituted for local measurements.

Verification: 22 standard-library tests passed for source grouping, duplicate protection, annotation validation/revisions, export integrity, readiness reporting and offline/missing-input behavior. The optional vision runtime commands remain untested against real frameworks, weights or video because those inputs are absent.

Next: once existing local assets/runtime are available, audit representative frames, run the timing sweep, build reviewed training/validation labels, train a nano detector and measure per-class accuracy on independent games. Add setup-specific training footage later while keeping separate local validation/test games.
