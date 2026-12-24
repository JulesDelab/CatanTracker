# Visualizer plan

The visualizer is a development tool for checking what the camera can see and preparing training examples. This plan describes the target UI. The [walkthrough](README.md) covers what runs today.

| Tab | What you can do today | First target |
| --- | --- | --- |
| Images | Process and rerun a temporary sequence of game photos | Start at Board Setup and inspect all three phases |
| Gameplay | No live input yet | Watch a camera feed and the reconstructed board together while the tab is open |
| Video | Inspect frames, copy a frame to Dataset and run automatic replay with a board map | Run a recording like Gameplay, then scrub through the reconstructed game |
| Pipelines | Inspect steps by phase, edit options and save versions | Maintain previews alongside each supported reader |
| Datasets | Create or open a portable Catan dataset, review boxes or crops and export training data | Restore the editor, allowed values and detection assistance from the folder |

## Images

Use one path through **Board Setup → Opening Complete → In Play**. Remove the Single photo choice from this tab. A Setup photo alone is enough to check geometry, terrain and numbers. Opening Complete establishes player colors. Process one or more In Play photos in selection order, with no invented capture times.

Keep the active sequence available for quick reruns and step inspection. Replacing Setup invalidates the opening and later readings. Replacing the opening invalidates later readings. No save, resume or image archive is required for this workflow. When someone explicitly adds an example to Datasets, copy the image and any required references so resetting Images cannot break the dataset.

## Gameplay and Video

Use one view with the source image on one side and the virtual board on the other. Reuse the current Map view. Draw terrain, numbers, roads, settlements, cities and the robber at stable board locations. Show the phase, source time, alignment, gaps and processing lag. Add dice and inferred turns when those observations and backend events are available.

**Gameplay** selects a camera, checks the board and tray framing, then starts and stops a live run. After starting, recognition follows play without clicks. The visualizer only needs to run while open. Release the camera on stop or exit. The [game-night tracker](../../README.md#data-flow) has its own requirement to keep observing when its frontend closes.

**Video** offers two modes.

- **Inspect frames** keeps seeking, stepping, range processing and copying frames to a dataset. Batch selection can follow later.
- **Play as live** starts before placements and feeds timestamped frames through the same recognition path as Gameplay. Let it run unattended at recording speed or accelerate the same sequence. Keep a timeline for this run so the viewer can pause, rewind and replay the virtual board alongside the footage, including after processing finishes.

Build the timeline from processed observations, including samples between UI refreshes. Use recording time even during accelerated processing. Seeking only changes the viewing position. At any time, show what was known then, distinguish last-seen pieces from fresh detections and mark gaps. If a hand hides a settlement and a city appears afterward, show the upgrade as uncertain during the gap. Never draw the city early or remove a piece just because it was hidden.

## Pipelines

Maintain the [stage and preview mapping](web/pipelines/trace.js) for each supported pipeline and phase. Update it alongside each new pipeline. The library reads saved definitions and the inspector uses the selected run's reader, phase, options and evidence.

Show each step's inputs, output and reason for skipping or rejecting it when available. For example, a relative-color Setup should show rectification and terrain grouping. An In Play frame should show alignment to Setup, visibility and piece readings. Keep parameter editing, duplication and versioning. Allow steps to be toggled only where the runner supports it. Automatic preview discovery and arbitrary step insertion, removal or reordering can wait.

## Datasets

### Choose what to detect

**Create dataset** opens a built-in Catan dictionary. Select a whole group or tick individual targets, then choose any attributes to record. Show compatible annotation formats and detection helpers for that selection. For example, selecting **Settlements** and **Cities** offers bounding boxes or intersection crops. Tick **Player color** to record ownership by color as well. Roads and number tokens stay out of this task.

| Group | Selectable targets | Optional details |
| --- | --- | --- |
| Player pieces | Settlement, city, road | Player color from the set in use, intersection or edge ID |
| Robber | Robber | Tile ID, presence or absence on each tile |
| Terrain | Terrain hex | Fields, forest, pasture, hills, mountains, desert |
| Numbers | Number token | Printed value of 2–6 or 8–12 |
| Dice | Individual die | Top face of 1–6 |
| Board and tray | Board, dice tray, harbor | Region bounds, harbor type |

Start with visible targets on a base-game table. The dictionary can include targets that still need manual labeling. Only offer automatic suggestions where a reader supports them. Let users select individual allowed values within an attribute, such as just 6 and 9 for a token comparison. An out-of-scope value never counts as an empty site.

### Save the selection

Generate the dataset's label mapping from the selection. **Open dataset** restores the saved choices and editor from the folder. Later additions to the shared dictionary must leave existing class IDs and reviews intact.

| Path | Purpose |
| --- | --- |
| `dataset.json` | Dictionary version, selected targets and attributes, annotation format, frozen label mapping and suggestion settings |
| `images/` | Original training images and any Setup or opening images needed for alignment |
| `labels.csv` | Image and game IDs, review status and task-specific fields such as normalized boxes or board location IDs |
| `history/` | Review revisions, original proposals and alignment references needed to reopen the dataset independently |

The Dataset page opens datasets from a dropdown backed by `vision/data/datasets/` and creates new folders there by name. SQLite stores review history inside the folder, and the photo CSV is generated from that history. A copied folder carries game grouping, references, proposal provenance and review revisions with it. Export all reviewed examples to a ZIP without assigning a split; the reusable Colab notebooks split games for training and validation.

### Detection assistance for pieces

Reuse the [piece detector's box proposals](../labeling/piece_proposals.py) and [grid projection](routes/datasets.py). Today **Generate proposals** uses Board Setup and Opening Complete to suggest roads and supported buildings. Grid review already locates intersections, edges and tiles from Setup. Make the amount of help depend on the dataset.

| Training task | What the helper proposes | What the reviewer decides |
| --- | --- | --- |
| Piece boxes | A tight box where visible pixels support it, optionally a piece class | Adjust the box, select or correct its class, reject it or draw a missing object |
| Building type at intersections | Projected intersection and crop, optionally a supported type | Empty, settlement, city, occluded or unknown |
| Piece color | A location or box and a recognized color if allowed | Confirm the color or choose another dictionary value |
| Printed numbers | The projected token crop only | Read the printed value or mark it absent, occluded or unknown |

Choosing settlements and cities with intersection crops generates settings like these in `dataset.json`. The editor includes a verified empty intersection as a negative example.

```json
{
  "dictionary_version": 1,
  "targets": ["settlement", "city"],
  "attributes": {},
  "task": "intersection",
  "labels": { "empty": 0, "settlement": 1, "city": 2 },
  "review_states": ["unknown", "occluded", "out_of_scope"],
  "suggest": ["location", "type"]
}
```

Use the dictionary for editor choices, validation and export IDs. Each dataset owns its mapping. Keep the [existing YOLO class order](../labeling/ANNOTATION.md) for its current exports. With only `location` enabled, center the crop and leave the class blank. With `type` enabled, suggest a class only when the current frame supports an allowed value. A known building at V12 with unclear type still gives the reviewer a useful crop.

Keep suggestions editable and separate from reviewed labels. Never infer an empty site from a missing detection. Keep unknown, occluded and unreviewed examples out of supervised training. Number review remains independent of piece suggestions.

## Build order and checks

| Order | Deliverable | How to verify it |
| --- | --- | --- |
| 1 · Implemented | Simplify Images and map pipeline previews by hand | Run Setup, opening and two play photos. Inspect the right stages for each phase, replace Setup and rerun without restoring a session. See [verification](README.md#step-1-verification). |
| 2 · Implemented | Add the shared Catan picker and dataset folder, starting with piece boxes and intersections | Select just settlements and cities. Check that unrelated labels and suggestions stay hidden. Reopen a copied folder after extending the dictionary and verify unchanged class IDs and game grouping. See [verification](README.md#step-2-verification). |
| 3 | Add virtual board playback to Video | Run a clip at both speeds. Seek across an occlusion and a change. Check identical board states at matching source times with no future readings shown. |
| 4 | Connect Gameplay to the same view and recognition path | Check a staged camera sequence against the [physical recording checklist](../PLAN.md#fresh-recording-acceptance). Verify automatic updates and camera release on exit. |

Video comes before camera integration so a repeatable clip can exercise the shared view and timing. Neither automatic pipeline discovery nor a trained model is required to start.
