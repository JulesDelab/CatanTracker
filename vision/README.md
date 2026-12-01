# Vision plan

## Objective

Observe one physical base-game Catan table live. From an overhead camera, report what is on the board and what each distinct throw rolled, with enough timing and evidence for the backend to match a roll to the board state immediately before it. Allow alignment and calibration before the game. During play, capture and recognition run automatically, including when the browser is closed. Players can ignore the tracker.

Vision publishes board observations, throw episodes, and gaps in what the camera could see. The backend decides which throws start inferred turns and uses eligible rolls and their pre-roll board states to calculate dice luck. See the [project plan](../README.md) and [backend plan](../backend/README.md).

## Recognition tasks

The tasks share a camera and can reuse crops and geometry. Each has its own input, output, and schedule so it can be evaluated independently.

| Task | When it runs | Output and approach to try |
| --- | --- | --- |
| **1. Locate the board and tray** | Setup and whenever the framing changes or alignment is lost. | Look for the blue water border around the tile center and a compact red tray silhouette. Return a full-frame bounding box for each supported region and reuse those bounds during play. |
| **2. Read the hex layout** | Once per new board layout. Verify it if the saved map becomes uncertain. | Fit the 19-hex grid from the land outline and tile seams. Read each terrain from color samples inside its hex. Use the separate pregame number setup to lock printed values. |
| **3. Read pieces and the robber** | At the start of play and on selected clear frames after a visible change or occlusion. | Report roads by edge, settlements (colonies) and cities by intersection, and the robber by tile. Include player color where readable. Start with the grid-based readers. Compare a shared piece detector on selected frames with using it only for ambiguous visible objects. |
| **4. Read the dice** | For each distinct throw, once the dice settle. | Locate each die in the tray crop and return its top face from 1 to 6. Try pip counting and test a die-crop classifier if needed. The live tray branch tracks motion between these reads to distinguish throws. |

Board localization and layout reading can use the same clear empty-board image. The piece reader compares it with the completed opening to learn the colors in play, then reuses those colors and the saved layout. Roads, settlements, cities, and the robber are candidates for the same learned detector because they are read from the same board crops. Select models based on their measured contribution to each task.

## Current board-only experiment

Use clean overhead board footage to check the board portions of tasks 1–3. Check the board crop across relevant views, read the layout from clear frames, and score the pieces on frames from visibly different board states. Dice and tray evaluation belong to a later tabletop trial.

Start with the existing readers. Hand-check tile readings and piece type, color, and location on selected frames, including placements, upgrades, or robber changes where the clip shows them. Score correct, incorrect, and unknown readings separately. Record which terrain and number values came from the calibration and which were read from the image.

The championship baseline found 9 of 12 reviewed roads and all 11 reviewed building locations, with one extra building candidate in the reviewed midgame frame. It used supplied terrain and number values. Use the same reviewed evaluation frames when comparing a learned method with an existing reader. Split footage by physical game before sampling frames for training and evaluation. See the [championship comparison](fixtures/championship-2025/README.md#read-the-game-state) and [labeling guide](dataset/ANNOTATION.md).

## First implementation from one camera

The following is the proposed live integration after the board-only experiment.

### Shared capture and setup

Start with the existing Logitech 720p USB webcam, PC, ordinary dice, and a shallow red tray. Frame the full blue water border and the full tray with space between them. Find both regions during setup and check whether the smallest tokens, pieces, and pips are readable in the original pixels. Save the bounds for play and check alignment if anything moves.

Open one capture stream and stamp each frame with a sequence number and capture time before splitting it into a board crop and a tray crop. Give each branch a bounded frame buffer so board processing can run at a lower cadence while the tray checks frames in capture order. Report capture and processing gaps on the same session timeline.

### Future locator upgrades

If color and shape are unreliable in the tabletop trial, compare printed corner markers as an option that requires no training data. Once representative full-frame images are available, evaluate a single detector fine-tuned on two classes, `board` and `dice_tray`. Include empty trays and changes in lighting and occlusion. Reviewed marker-based boxes can help label those frames. Both approaches can return the same full-frame boxes to the crop readers.

### Board pipeline

1. **Read the layout at setup.** Find the board and align its hex grid. Resolve the terrain on each tile and read its number token where applicable. Save stable IDs for tiles, intersections, and edges. When available, save a clear empty-board image for comparisons during play.
2. **Learn colors during the opening.** Use the session's player count and compare against the empty board. Lock the measured colors once the clear frame supports two same-color settlement-and-road pairs per player. Keep the palette for the rest of the game. [Opening color setup](SNAPSHOT.md#learn-player-colors-from-the-opening)
3. **Read visible pieces.** Choose clear frames after visible changes or lost alignment, and occasionally check an apparently unchanged board. Use the saved masks and grid to read settlements and cities at intersections and roads on edges. Read the robber by tile. A model can help identify a visible but ambiguous object or piece type.
4. **Publish the supported board state.** Compare clear readings to report placements, upgrades, and robber changes. If a hand hides a change, the next clear view can confirm the new state. Keep the change time bounded by the observations. Record unreadable locations as unknown and clearly visible empty locations as empty.

### Dice-tray pipeline

1. **Watch the tray for a new throw.** Use motion and changes in dice position to open a distinct episode. Record its capture-time start or the interval that bounds it. Stationary dice and their reappearance after a hand clears can belong to the same episode.
2. **Wait for settling and read the faces.** Locate each die in clear frames, count its pips, and look for agreement over several frames. If a visible die stays ambiguous, try a small 1–6 classifier on its crop. Leave an unreadable face unknown.
3. **Publish one observation per supported throw.** Include the episode ID, the two face readings where known, and the total when both are readable. Report evidence for a new throw even if the faces remain unreadable. Two genuine throws with the same faces receive distinct episode IDs. Keep ambiguous tray handling unresolved.

### When to use a model

Test YOLO26n first where the board readers need help locating or identifying visible pieces. Compare a conditional second pass with running the detector on every clear candidate frame for that task. Measure model calls, latency, and missed and incorrect readings, including cases where the first pass accepted an incorrect result. Evaluate tile values and later dice values on their own crops. The existing lab experiment uses a seven-class localization checkpoint format. See the [annotation contract](dataset/ANNOTATION.md).

## Prototype status

The [still-image tools](SNAPSHOT.md) and [browser inspector](visualizer/README.md) locate the board, read terrain, and use the opening palette to find colored piece candidates. On the reviewed 2025 midgame still, the legacy masks on the automatic grid matched 8 of 12 road locations and colors with one extra candidate, all 11 reviewed building locations, and the robber tile. The terrain reader matched all 19 reviewed tiles in three 2025 World Championship stills and four 2026 US National Championship stills. Each group shows one physical board. The opening palette, red-tray locator, and pregame number setup have been exercised with synthetic frames. The Logitech setup still needs its own check. A trained Catan detector, die-face reading, and live change and throw tracking belong to the later integration.

## Code layout

| Folder | Responsibility |
| --- | --- |
| [`frame/`](frame/) | Locate the board and tray, handle their crops, and coordinate a single-frame read. |
| [`board/`](board/) | Share grid geometry and pixel helpers and assemble a calibrated board snapshot. |
| [`board/layout/`](board/layout/) | Align a board crop and read terrain colors. Resolve and lock the pregame number layout from setup frames. |
| [`board/pieces/`](board/pieces/) | Read roads, settlements, cities, and the robber on the calibrated board. |
| [`reporting/`](reporting/) | Render frame overlays and write versioned JSON and generated replay outputs. |
| [`pipelines/`](pipelines/README.md) | Run versioned approaches from Python on image bytes. |
| [`dataset/`](dataset/README.md) | Catalog sources and frames, review model-specific labels, and export verified datasets. |
| [`models/`](models/README.md) | Keep one image copy for model development and independent assets for each proposed detector. |
| [`training/`](training/README.md) | Sample local footage, infer, benchmark, train, and validate. |
| [`experiments/filters/`](experiments/filters/) | Run experimental color and change masks with OpenCV. |
| [`visualizer/`](visualizer/README.md) | Inspect images and recordings, save approaches, and curate model datasets from one local site. |
| [`tests/`](tests/) | Verify recognition, the saved approaches, and the catalog and trainer boundary. |
| [`fixtures/`](fixtures/) | Versioned test and demo images with their calibration and review files. |
| `samples/` | Local replay collections and ad hoc captures. Git ignores this directory. |
| `runs/` | Generated reports and replay outputs. |

The [single-frame guide](SNAPSHOT.md) documents the `snapshot.py`, `setup_board.py`, and `refresh_championship.py` commands. Run from the project root with the existing Pillow, NumPy, and OpenCV environment.

```powershell
$visionPython = ".\vision\lab\.venv\Scripts\python.exe"
& $visionPython -B -m unittest discover -s vision/tests -t . -v
& $visionPython -B -m vision.tests.recognition_baseline --check
```

## Active YOLO experiment

November 16, 2026: the user selected a lightweight-YOLO experiment using suitable YouTube footage for a general dataset, followed later by setup-specific images for fine-tuning. The user subsequently instructed **do everything except download**. Do not acquire packages, weights or footage under that instruction.

The [SQLite dataset catalog](dataset/README.md) protects game-level splits and stores a separate review history for each model. The [offline training commands](training/README.md) sample, infer, benchmark, train and validate using local files. Start with YOLO26n and compare YOLO11n or YOLOv8n if the measured results warrant it. The lab has run a CPU smoke test with randomly initialized YOLO26n. The catalog contains two candidate references and no registered media or labels. Catan accuracy and deployment latency still need to be measured with trained weights. Three [championship stills](fixtures/championship-2025/README.md) are available for the board-only preview.

## Reference footage and dataset preparation

Use suitable footage of physical base-game Catan as a candidate initial dataset. First audit framing, resolution, visible piece colors/types, readable dice and numbers, continuity, and availability for the intended use. Public availability alone does not establish dataset suitability or reuse permission; record source and provenance alongside any collected data.

### Championship board pilot

The 2025 final supplied the first board examples. A playback check found a full overhead board view at [50:27](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=3027s) and a more crowded board at [1:41:36](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=6096s). Use the first view to check the board crop, hex positions, terrain, and number tokens. Use the later view to check assignment of roads and buildings to edges and intersections, and to identify where colors or piece types are hard to distinguish.

The broadcast cuts between a full overhead shot and a smaller inset. Use the physical board crop and disregard broadcast score and roll graphics. Mark unclear details unknown. Treat the two views as samples from one game for dataset splitting. Playback verified the board views. A complete physical throw sequence and a stable dice-tray view remain unverified in the sampled footage.

The local 2022 collection under `samples/championship-2022/` contains 29 ordered playback frames, a manifest, and a contact sheet. The [semifinal at 3:47:32](https://www.youtube.com/watch?v=JyDJqtv4DtU&t=13652s) shows a throw of 5 + 2 followed by hand occlusion over the robber. The [final at 6:13:55](https://www.youtube.com/watch?v=JyDJqtv4DtU&t=22435s) shows dice pickup, a new throw, and settling. The manifest includes manual crop bounds for the gray tray and the still-image results. The broadcast cuts and moving tray make this a source for short replay checks.

Dataset workflow:

1. Identify stable, readable board-view segments. Track camera cuts, zooms, crops, replays, overlays and missing intervals. A broadcast replay is not a fresh physical placement.
2. Sample diverse frames for object recognition and preserve contiguous clips for event/change detection. Thousands of neighboring frames do not represent thousands of independent board situations.
3. Label piece type/color, board locations, terrain/number tokens, robber and readable dice as required by each task. Annotate changes and uncertain intervals. Assisted labels and commentary may help, but visually check them; raw video is not automatically ground truth.
4. Fine-tune an existing detector where appropriate, compare against simple baselines, and keep luck calculations as deterministic, tested backend logic. The model learns what is visible; it does not need to learn the probability formula from videos.
5. Split by game/recording source before sampling or augmentation. Keep tuning and final evaluation separate. Avoid showing the detector a broadcast score/dice overlay that provides answers unavailable at the physical table.
6. Add downsampling, blur/compression and lighting variations to training examples to test robustness. These help explore 720p conditions but do not establish actual Logitech-camera performance.
7. Evaluate and, if necessary, adapt on separate local recordings once the physical board/camera arrangement is available. Source footage and local footage can remain complementary parts of the dataset.

Prefer real tabletop footage for visual transfer. Digital Catan footage may help validate statistics or exercise event fixtures, but its clean graphics and interfaces are not evidence that a detector recognizes physical pieces.

Reference: [Ultralytics model-testing guidance](https://docs.ultralytics.com/guides/model-testing) covers independent evaluation, camera/environment diversity and leakage risks. [CVAT video tracking](https://docs.cvat.ai/docs/annotation/tools/track-mode-advanced/) offers keyframe/interpolation tools that may reduce labeling effort; interpolated labels still need checking around cuts and discrete piece changes. Tool choice remains open.

## Later board and dice integration checks

1. **One clear frame.** Verify both crops, the terrain and numbers, piece locations, robber tile, and each settled die face against the physical scene. Score each face individually because different pairs can add up to the same total.
2. **One continuous clip.** Include two genuine throws of the same values, dice left sitting in the tray, a placement or upgrade, a robber change, and a brief occlusion. Verify distinct throw IDs, recovery of the board after occlusion, and uncertainty where the change time is hidden.
3. **One live tabletop sequence.** Stream both observations on the capture clock. Verify capture-to-observation latency, missed and duplicate events, readable coverage, and zero required gameplay actions.

## Live product build order and outputs

| Step | Work | Output / exit check |
| --- | --- | --- |
| V1 | Record representative sessions with the hardware setup | Readable examples and an observability map including occlusion and information outside view |
| V2 | Label real rolls, timeline intervals, board changes and capture failures afterward | Independent ground truth; no player logging needed during capture |
| V3 | Build live throw detection, board snapshots, and placement and robber recognition | Supported board states and distinct throw episodes arrive during play |
| V4 | Separate supported, ambiguous and missing evidence | Useful automatic events plus explicit unresolved intervals |
| V5 | Evaluate on separate development recordings and a live tabletop run | Event precision, recall, value errors, recognition latency, and coverage |
| V6 | Supply live observations for inferred turns, diagnostics, and dice-luck statistics | The timeline shows distinct throws, known or unreadable values, board changes, and reasons for gaps when available |
| V7 | Improve dice and board coverage from real failures, then consider future extensions | Better automatic observations without increased player work |

## Dataset and labeling

Start with roughly 100 labelled physical rolls from at least three separately recorded sessions to expose early failure modes. Record as players normally play. Label footage afterward; development labeling is separate from required product input.

Include all faces, varied pairings, positions and lighting, plus rolling dice, resting dice, hands, one/no dice, touching dice, glare, dice left in view, immediate rerolls, repeated identical outcomes, interrupted capture and camera movement. Mark cocked/unclear dice as ambiguous when ground truth is not knowable from the evidence.

For each ground-truth roll, label its session and approximate episode interval, first readable settled view, faces if knowable, and what makes a new roll distinct. Include false-looking opportunities where no roll occurred. For board work, label geometry, tile/number identity, visible piece changes and occlusion intervals.

Include initial board layouts, robber locations before/after movement, hands covering the robber, and the first clear view after an unseen move. Label state accuracy separately from whether the exact movement was observed. Development labels can be thorough without asking players to log anything during the game.

Label initial pieces separately from later placements, piece type/color and stable board location, settlement-to-city upgrades, nearby pieces of similar colors, and several changes hidden by one obstruction. Preserve before/after evidence and time bounds. Board-space references should identify the relevant vertex/edge/tile rather than only camera pixels. Test camera realignment so a shifted image does not create false placements.

Split by recording session, not neighboring random frames. Once evaluation footage is used for tuning, reserve new footage for final assessment. Expand to independent complete games before making unattended-use claims.

## Baseline to try

For faces: fixed or detected region, normalization when necessary, plausible face geometry, threshold/contour/blob analysis for pips, and agreement across time. Compare a trained detector/classifier if actual recordings show a baseline limitation after capture improvements.

For episodes: evaluate motion, dice disappearance/reappearance, trajectories and settled-state transitions. A possible state machine is clear/moving, settling, observed and waiting-for-new-evidence, with additional states for occlusion and capture loss.

Replay labeled clips through the [proposed fallback policy](#when-to-use-a-model), including hands entering the tray, shifted framing, and ambiguous practice throws or fidgeting.

Keep a short temporary evidence window around each event during play. Flag camera alignment changes, occlusion, unreadable faces, and quality loss when detectable so developers can trace the source of a gap.

OpenCV's [camera calibration](https://docs.opencv.org/4.x/dc/dbb/tutorial_py_calibration.html) and [ArUco marker detection](https://docs.opencv.org/4.13.0/d5/dae/tutorial_aruco_detection.html) are references for distortion handling and optional spatial references. Whether either is necessary, and whether printed markers are acceptable, must be established experimentally. These techniques do not establish game recognition accuracy.

## Backend handoff and uncertainty

Publish stream and episode IDs, capture-time intervals, observations, detector version, quality indicators, and temporary evidence references as events are processed. Report lag and skipped intervals when recognition falls behind. Use stable message IDs for retries and development replay so overlapping frames do not create duplicate episodes.

The backend decides which distinct throws to accept as inferred turn boundaries. Report evidence for the occurrence of a new throw separately from evidence for its face values. A supported throw can advance the inferred turn while its value remains unknown. Ambiguous episode boundaries stay unresolved.

Use later frames and any processing time available within the recap window to improve the history. Preserve detector versions and human edits when reconciling temporary observations. Leave unsupported events unknown.

Report suspected missing throws as uncertain intervals. Keep the inferred count driven by accepted throws and leave active player identity unknown.

## Evaluation

Use independently labelled complete recordings, not only images selected by the detector.

| Metric | Meaning |
| --- | --- |
| Event precision | Logged roll events that correspond to real physical rolls, independent of whether faces were correct |
| Event recall | Real physical rolls matched by the system, including missed episodes in the denominator |
| Value accuracy | Correct face pairs among matched rolls, with unresolved values reported separately |
| End-to-end correct coverage | Real ground-truth rolls captured once with correct values and no required human input |
| Duplicate/phantom count | Extra events from persistent dice, occlusion, replay or noise |
| Inferred-turn boundaries | Accepted distinct throws, duplicates, missed boundaries, and throws whose values remain unreadable |
| Board-state quality | Correct/incorrect/unknown layout and visible-piece observations, scored separately by component |
| Placement/change quality | Correct location, type, color and addition/upgrade classification, with uncertain times/orders reported honestly |
| Roll/board alignment | Correct productive footprint associated with each eligible roll; uncertain change timing is retained |
| Robber-state quality | Correct tile assignment, unknown intervals and supported position changes |
| State recovery | Time and success in reacquiring the board/robber after an occlusion or missed change |
| Timing and runtime | Capture-to-observation latency, sustained throughput, backlog, and time needed to finish the recap |
| Player effort | Setup actions/minutes, required in-game actions, prompts and optional review minutes |

The initial prototype does not have a fixed high-recall acceptance gate. The user accepts missed events while setup and recognition improve. Its goal is useful dice-luck statistics from passive observations, with no required gameplay input. Report missed, incorrect, duplicate and correctly captured observations honestly and preserve uncertainty. Board changes affecting production must be aligned with rolls: exclude uncertain intervals rather than borrowing later board state for earlier rolls. Replay is optional.

Start with independent development recordings that include known failure cases. Compare updates against those recordings to measure progress. For ordinary games, release temporary footage and detections once the recap is ready. Prioritize stable framing, reliable observations, and recovery after gaps.

Required routine actions are targeted at zero. Log any prompts or corrections actually needed. Optional post-game review time is a separate cost; long recurring cleanup means the automation is not yet convenient enough.

## Scope and later extensions

A temporary manually supplied layout can exercise downstream calculations during development. For product validation, the setup pipeline must observe the layout from the camera. Evaluate active-player attribution and trade recognition independently if those features are added.

After testing the USB prototype, compare a standalone Pi and ESP32 capture nodes feeding a shared PC as described in the [hardware plan](../hardware/README.md). Measure focus, detail, compression, and missing frames for each camera transport.

Hidden cards, exact hands, steals, trades or final scores may remain unobservable with the chosen setup. Consider extra legitimate sensing only if its gain is worth its equipment/setup burden; otherwise omit those claims or label them unknown.

## Other games

Reuse capture, time mapping, evidence, episode transport and evaluation infrastructure. Each game adds recognition and interpretation specific to its observable objects and actions. Evaluate unattended capture for that game rather than substituting a manual logging form and calling the automation generalized.
