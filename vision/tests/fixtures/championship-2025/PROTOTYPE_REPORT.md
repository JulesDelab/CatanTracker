# Catan Tracker Vision Prototype Report

**November 22, 2026 · Archived prototype**

For the current workflow, see the [visualizer guide](../../../README.md) and [Dataset tab](../../../visualizer/README.md#dataset). The findings and catalog counts below describe the archived experiment.

The [original calibration](board-calibration.json) refers to `full-00h50m35s.jpg`, now stored as `championship-2025/final/in-play-00h50m35s.jpg` under `vision/data/images/`. The [reviewed labels](mid-review.json) refer to `in-play-01h16m23s.jpg` from the same game. The [screenshot log](../../../data/images/screenshots.json) records all three current names and hashes.

The review identifies 12 roads, 11 buildings by color and the robber on T35. Building types remain unknown. Before reusing these labels in training, verify the location IDs against the accepted Setup for the same game. The review does not establish that unlisted sites were empty.

## Summary

The vision prototype automatically located the board in all three full championship screenshots using color and shape. With a calibration for this game, it reports the tile layout, robber position, and visible placement candidates. The midgame review shows the robber on the rightmost pasture with number 5 and confirms 12 roads and 11 buildings. The road recheck finds 9 of the 12 reviewed roads, up from 7, with no extra candidates in that frame. The setup command locks printed values and saves the empty board for road comparisons. This setup workflow has been exercised with synthetic frames. It still needs hand-checked Logitech setup images and a separate physical evaluation recording. [Setup and replay instructions](../../../visualizer/README.md#image-processing)

## What is implemented and why

| Component | What it does | Why it is built this way |
| --- | --- | --- |
| Snapshot command | Accepts a PNG or JPEG, one manually supplied board rectangle, and an optional non-overlapping tray rectangle. It writes a JSON report and a self-contained HTML overlay. Preview mode uses standard Python and leaves detections unset. | You can verify framing and coordinate conventions before installing vision dependencies. JSON makes the result easy to check in code, and the overlay shows the exact pixels a person needs to inspect. [Snapshot code](../../../snapshot.py) · [Current framing controls](../../../visualizer/README.md#check-board-and-tray-framing) |
| Automatic board locator | Uses Pillow to search the whole picture for a warm region with the expected board proportions and blue tabletop in the corners. It returns a board rectangle or `board_not_found`. | It tests localization without supplied coordinates or a checkpoint. Its color assumptions suit this broadcast. Other tables need their own validation. [Locator code](../../../pipelines/regions.py) |
| Calibrated game snapshot | Aligns the located board with a reviewed reference, maps tiles, edges and intersections, and reads the robber and colored placement candidates from frame pixels. An optional image-bound review retains the original candidates. | The layout is fixed during the game. Reading moving pieces separately keeps token occlusion from erasing the supported initial layout. Ambiguous numbers, building types and unlisted placements stay unknown. [Screenshot log](../../../data/images/screenshots.json) |
| Optional object detection | Loads one local Catan checkpoint, runs it once per requested crop, filters classes by zone, and translates detection boxes back to the original image. The report records class, confidence and coordinates, plus the checkpoint hash and inference settings. | One coordinate system lets both crops share an overlay and gives reviewers a reproducible result. The tray searches for dice. The board searches for roads, settlements, cities, the robber, number tokens and terrain hexes. [Class definitions](../../../labeling/ANNOTATION.md) |
| Dataset and training tools | A SQLite catalog, source grouping, image review, versioned labels and dataset exports, plus commands for local sampling, inference, benchmarking, training and validation. The current catalog has two source references and zero registered images, reviewed labels or model experiments. | Frames from one game are highly correlated. Grouping them by game protects evaluation from train and test overlap. Review keeps unreadable or unlabelled frames from silently becoming examples of empty scenes. Versioned labels and image hashes make corrections traceable. [Dataset catalog](../../../labeling/README.md) |
| Model experiment | A configured sweep of YOLO26n, YOLO11n and YOLOv8n at 320, 480 and 640 pixels on CPU and CUDA. | This lets us compare accuracy, latency and memory on the same task. Select the smallest configuration that meets held-out recognition needs. Faster inference has limited value if small pieces disappear. [Experiment settings](../../../data/defaults/models/experiment.json) |

In the snapshot command, the two crops are processed sequentially when a model is available. The prototype has exercised the crop routing and box offsets with simulated predictions. A trained model is needed to measure real detection accuracy. Player colors, terrain types, printed numbers, die faces and stable board locations each need their own reading or calibration step.

## What the championship samples show

The primary samples are unedited 1265 × 712 screenshots of paused 720p browser playback. They include the surrounding table, broadcast graphics, and player views. The three shots show the same game. The locator returned a box around the board in each full image, including the midgame inset on the right. [Screenshot log](../../../data/images/screenshots.json)

| Time | What to inspect |
| --- | --- |
| 50:35 | The centered board with early placements and other objects around it. |
| 1:16:23 | A smaller overhead inset on the right. Check whether the detector finds the board objects when the layout shifts. |
| 1:41:36 | Crowded intersections and edges. Check for missed pieces and false detections off the board. |

The locator's bounding box can be used on the full screenshots to compare full-frame and calibrated-crop object detection without saving a second copy. Tile, edge and intersection assignment need grid calibration. A tabletop capture from the intended camera is needed to check the board and tray together. If screenshots or derived crops enter a training dataset, keep them together in the 2025 game's assigned training split.

## How the live board and tray branches should run

```mermaid
flowchart LR
    Camera[One overhead camera] --> Capture[Frame sequence and capture time]
    Capture --> Board[Board crop and calibrated hex grid]
    Capture --> Tray[Dice tray crop and motion tracking]
    Board --> Observations[Timed board and throw observations]
    Tray --> Observations
    Observations --> Backend[Backend timeline and recap]
```

At setup, align the camera and mark both regions once. Open the camera once and stamp each frame before either branch inspects it. Both branches run on the PC with the frontend closed. Keep their buffers bounded and report gaps when capture or processing falls behind. [Vision plan](../../../PLAN.md) · [Hardware plan](../../../../hardware/README.md)

**Board.** Calibrate the hex grid so terrain, number tokens and the robber map to tile IDs, roads map to edge IDs, and settlements and cities map to intersection IDs. Read the starting terrain and printed numbers, then check clear frames at a lower cadence for pieces, upgrades and robber moves. If a hand hides a change, report the interval between the last clear view of the old state and the first clear view of the new state. The later view can establish where a piece is even when its placement time remains unknown.

**Dice tray.** Prioritize a lightweight motion check in frame order. Open a throw episode when movement supports a fresh throw, wait for settling, and seek agreement on both faces across clear frames. Give each episode a stable ID. Two genuine throws of `3 + 5` get two IDs. Dice resting in the tray retain the ID of their original throw. If the camera confirms a throw but cannot read the faces, the episode can still support an inferred turn with an unknown value.

The backend uses the throw's capture-time boundary and the supported board state immediately before it. For example, if a hand hides an upgrade from 8 to 10 seconds and a throw starts at 9 seconds, the board state for that roll stays uncertain wherever the upgrade could change production. The later clear frame establishes the current board for future rolls. The recap compares roll-implied and fair-dice production opportunity across the same eligible rolls for every color, with robber blocking reported separately. Actual card holdings stay unknown. The published recap and timed board history persist after temporary gameplay frames and diagnostics are cleared. [Backend plan](../../../../backend/README.md)

## What I would change next

1. **Start with camera framing and one hand-checked still.** Put the whole physical board and two settled dice in one full-resolution Logitech frame. Record which tokens, colors, pieces and pips a person can read. Adjust lighting, focus, crop and tray position first if small details disappear. Revisit the one-camera setup if a tight board crop and a readable tray cannot fit together.
2. **Make the snapshot output a structured board.** Save the camera regions and grid calibration during setup. Show each piece's proposed tile, edge or intersection, its type and color, and visible empty and unknown locations. Start with geometry for location assignment. Compare simple pip counting and crop-based value readers with learned models on real images. Use the detector where it improves measured results. Also validate preview dimensions in the CLI so an invalid crop produces an actionable error before it writes a report. Today the preview checks image bounds in the HTML viewer.
3. **Add continuous throw and board-change tests before tuning models.** Record a short staged sequence with two equal-value throws, dice left stationary, an upgrade, a robber move and a hand briefly blocking the view. Score the still reads and the temporal behavior separately. Track correct, incorrect, unknown and missed board locations, and missed, duplicate and wrong-value throws. Use whole independent recordings for evaluation.
4. **Integrate one staged game-night run.** Stream both branches into the backend and inspect inferred turns, roll-to-board alignment, coverage and capture-to-observation latency. Confirm zero event-level input during play and a recap within the project target of a few minutes. Use failures from that run to choose the next investment, whether it is camera framing, calibration, a reader or model training. [Project integration plan](../../../../README.md)

## Archived fixture check

The original check used a file calibration and a retired command option. For current inspections, use [Image Processing](../../../visualizer/README.md#image-processing). The archived calibration and reviewed labels remain linked above.

The locator reported `board_located` when it found a board. With a matching calibration, the game snapshot reported `calibrated_snapshot` and showed the tile layout, robber and placement candidates. The learned object detector needs a trained checkpoint and a compatible Python runtime.
