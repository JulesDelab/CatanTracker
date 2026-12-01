# Saved recognition pipelines

Use an explicit ID and version for repeatable runs. Each JSON definition declares its reader, stage order, options, required inputs and optional checkpoint binding. Thresholds and mask formulas live in the Python readers.

| Definition | Behavior |
| --- | --- |
| `standalone-photo@1` | Automatic grid, tentative piece masks, optional number templates and exact-image review comparison |
| `photo-game@1` | Align a Setup photo, learn a palette and settlement sizes from a separate Start photo, and reuse the accepted context during gameplay |
| `calibrated-snapshot@1` | File calibration, optional opening palette, legacy masks, road history, building templates and exact-image review |
| `automatic-snapshot@1` | Automatic grid and piece readers that report the pending opening palette by default |

```python
from pathlib import Path

from vision.pipelines.runner import run_frame

image = Path("vision/fixtures/championship-2025/full-01h16m23s.jpg").read_bytes()
run = run_frame("standalone-photo@1", image, diagnostics=True)
print(run.result["board"]["robber"])
print(run.provenance["pipeline"], run.provenance["image_sha256"])
```

`FrameRun` returns recognition, optional raw diagnostic masks, resulting context, provenance and any issue. Pass the accepted `run.context` into the next photo-game frame. Use `options={"players": 3}` to initialize a three-player context. A failed attempt returns the previous context. For a calibrated snapshot, pass a calibration path in `options`, a loaded palette as `context`, and earlier images as `history_paths` when needed.

The runner returns the definition version and hash, implementation fingerprint, effective options, image and reference identities, calibration files, palette identity and checkpoint hash. The visualizer persists these with the input image and evidence. The snapshot command keeps its JSON and HTML report formats. Use `--provenance PATH.json` to save this metadata beside those reports.

Run the [recognition baseline check](../tests/recognition_baseline.py) with the local vision environment.

```powershell
python -B -m vision.tests.recognition_baseline --check
```
