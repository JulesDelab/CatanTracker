# Saved recognition pipelines

Choose **Processing options → Pipeline** in [Images](../visualizer/README.md#image-processing) for game photos. Manual video inspections also support the standalone and snapshot readers. Use [Pipelines](../visualizer/README.md#pipelines) to inspect a run or save a new version. Use an explicit ID and version for repeatable runs. The definition declares the reader, stages, supported options, required inputs and optional checkpoint. The runner returns recognition, optional raw diagnostic masks, the resulting context, provenance, processing latency and any issue.

The default library combines [bundled definitions](../data/defaults/pipelines/) with versions saved under `vision/data/settings/pipelines/`. The visualizer writes new versions to the settings directory. Use `--definitions` to work with a dedicated library.

| Definition | Behavior |
| --- | --- |
| `standalone-photo@2` | Inspect one photo and report terrain, optional numbers and tentative pieces on its own grid |
| `photo-game@2` | Fit Setup once, register later frames directly to it, and track supported board observations |
| `standalone-photo-relative@1` | Rectify one board photo, group its terrain colors, and run the single-photo readers |
| `photo-game-relative@1` | Use the rectified grid and board-relative colors at Setup, then register and track as in Photo Game |
| `automatic-snapshot@1` | Inspect an individual frame and optionally detect objects in board and tray regions |

`standalone-photo@1`, `photo-game@1`, `calibrated-snapshot@1` and derived definitions that use their retired stages or inputs can be viewed through saved results. The runner rejects execution of these definitions.

## Python runner for developers

```python
from pathlib import Path

from vision.pipelines.runner import run_frame

setup = run_frame("photo-game@2", Path("setup.png").read_bytes(), options={"players": 3})
if setup.issue:
    raise ValueError(setup.issue)

start = run_frame("photo-game@2", Path("start.png").read_bytes(), context=setup.context)
if start.issue:
    raise ValueError(start.issue)

play = run_frame("photo-game@2", Path("play.png").read_bytes(), context=start.context)
print(play.result["board"], play.result["last_accepted_board"])
```

Inspect the Setup overlay before adopting its context. Each game reference retains its orientation and full-precision grid-to-image matrix. Incoming SIFT matches are checked for coverage, residual, perimeter and corner agreement. Accepted frames project the original grid and record current observations separately from the last supported state. Pass the resulting context forward in timeline order. Recording callers supply frame metadata as `observation`. Stills record their inspection order and leave capture time unknown.

The relative pipelines fit a regular hexagon to the six blue frame corners and refine the homography against dark seams across the grid. If the frame or seams are unclear they try the existing land outline fit. The output keeps `grid_to_frame` in original image coordinates. The inverse warp produces a top-down image at 80 pixels per tile side, available as `run.evidence["top_down"]` with diagnostics enabled. Use `hex_layout.grid_to_top_down` for that image.

Six sectors per tile sample the artwork outside the token area. Ward clustering groups tiles by log channel ratios and brightness. A joint comparison against standardized print profiles names the six groups. `hex_layout.color_groups` reports each group's median RGB and member count. A tile needs four agreeing sectors and a distinct group with a supported name. Group IDs are local to the photo. The reader assumes all six terrain types are represented and does not impose tile counts. Strong spatial color casts, occlusion and extreme foreshortening can still cause missing or wrong readings.

For a timed frame stream, initialize `Game(session_id, player_count, opening_seen={}, confirmation_frames=2)` and pass it as the first context. A supported Setup advances to opening, where qualifying pairs can accumulate across samples. The palette locks when the expected number of distinct colors is confirmed. The caller chooses when to sample and passes the original observation time on every check. The recording replay defaults to circle-centered token templates and a five-second interval.

Provenance includes the pipeline version, definition hash, implementation fingerprint, source hash, reference revision and layout hash, measured palette identity and any checkpoint hash. The visualizer stores it alongside the exact input and evidence. Image sequences last until reset or server shutdown. See the [fresh recording acceptance](../PLAN.md#fresh-recording-acceptance) for the physical verification sequence.

## Developer verification

Run the full vision suite from the repository root after changing a reader, pipeline or visualizer route. Tests cover perspective and glare, registration, occlusion, catalog migrations, photo imports, review revisions, training exports and browser endpoints. The HTTP tests start local listeners. Physical recognition still needs the [recording check](../PLAN.md#fresh-recording-acceptance).

```powershell
& .\.venv\Scripts\python.exe -B -m unittest discover -s vision/tests -t . -v
```

The [snapshot CLI](snapshot_cli.py) and [Setup utility](../board/layout/setup.py) support [additional developer options](../PLAN.md#visualizer-gaps). Keep their shared recognition functions in sync with the visualizer.
