# Vision implementation plan

For current controls and limitations, start with [Using vision](README.md). This plan covers the experiments and acceptance checks for live play. Use existing local inputs and defer downloads of packages, checkpoints and footage.

**Next decision** — Measure the current board readers on a [fresh recording](#fresh-recording-acceptance). Compare [number readers](#number-recognition-at-setup) and [piece readers](#grid-based-classification-vs-yolo) using separate validation games before choosing models for [live integration](#first-implementation-from-one-camera).

## Objective

Observe one physical base-game Catan table live. From an overhead camera, report what is on the board and what each distinct throw rolled, with enough timing and evidence for the backend to match a roll to the board state immediately before it. Allow alignment and calibration before the game. During play, capture and recognition run automatically, including when the browser is closed. Players can ignore the tracker.

Vision publishes board observations, throw episodes, and gaps in what the camera could see. The backend decides which throws start inferred turns and uses eligible rolls and their pre-roll board states to calculate dice luck. See the [project plan](../README.md) and [backend plan](../backend/README.md).

## Hybrid recognition plan

Use classical computer vision for board geometry, alignment, visibility and player colors. Evaluate [three number readers](#number-recognition-at-setup) during Setup and compare [grid-based classification against YOLO](#grid-based-classification-vs-yolo) during play. Keep the dice tray on its own schedule and infer changes from timed observations in code.

| Task | When it runs | Output and approach to try |
| --- | --- | --- |
| **1. Locate the board and tray** | Setup and whenever the framing changes or alignment is lost. | Look for the blue water border around the tile center and a compact red tray silhouette. Return a full-frame bounding box for each supported region and reuse those bounds during play. |
| **2. Read the hex layout** | Once per new board layout. Verify it if the saved map becomes uncertain. | Fit the 19-hex grid from the land outline and tile seams. Read terrain from color samples. Compare templates, pretrained OCR and fine-tuned MobileNetV3-Small on the same token locations. |
| **3. Read pieces and the robber** | At opening, after changes or occlusion, on alignment recovery and at periodic full-board checks. | Read buildings by intersection, roads by edge and the robber by tile. Compare the existing readers, a shared crop classifier and a board-crop detector. Use the same opening palette to assign player color where supported. |
| **4. Read the dice** | For each distinct throw, once the dice settle. | Locate each die in the tray crop and return its top face from 1 to 6. Try pip counting and test a die-crop classifier if needed. The live tray branch tracks motion between these reads to distinguish throws. |

## Live product build order and outputs

| Step | Work | Output / exit check |
| --- | --- | --- |
| V1 | Record representative sessions with the hardware setup | Readable examples and an observability map including occlusion and information outside view |
| V2 | Review board locations and matching boxes, real rolls, board changes and capture failures after recording | Independent labels split by game, with no player logging during capture |
| V3 | [Compare the baseline, grid classifier and YOLO](#grid-based-classification-vs-yolo), then connect shortlisted readers and live throw detection | Paired board results, timed board states and distinct throw episodes |
| V4 | Separate supported, ambiguous and missing evidence | Useful automatic events plus explicit unresolved intervals |
| V5 | Select the reader on validation replays and verify it on independent recordings and a live tabletop run | Pre-roll board accuracy and coverage, event precision and recall, value errors and recognition latency |
| V6 | Supply live observations for inferred turns, diagnostics, and dice-luck statistics | The timeline shows distinct throws, known or unreadable values, board changes, and reasons for gaps when available |
| V7 | Improve dice and board coverage from real failures, then consider future extensions | Better automatic observations without increased player work |

## Current board-only experiment

Use clean overhead board footage to check the board portions of tasks 1–3. Check the board crop across relevant views, read the layout from clear frames, and score the pieces on frames from visibly different board states. Dice and tray evaluation belong to a later tabletop trial.

Start with the existing readers. Hand-check tile readings and piece type, color, and location on selected frames, including placements, upgrades, or robber changes where the clip shows them. Score correct, incorrect, and unknown readings separately. Record direct readings, unknown values and any separate inventory inference.

Use the same independently reviewed frames to compare different readers. Reserve fresh physical footage for acceptance after tuning and follow the [recording checklist](#fresh-recording-acceptance).

### Number recognition at Setup

Read the whole printed value on each of the 18 numbered tiles. The ten possible classes are 2, 3, 4, 5, 6, 8, 9, 10, 11 and 12. The desert has no number. A covered or unreadable token stays unknown.

| Reader | How to run the experiment |
| --- | --- |
| Existing template matching | Keep the circle-centered replay bank, digit masks, rotation search, pip evidence and current acceptance thresholds. Save the direct reading and match evidence at export. |
| Pretrained OCR | Run Tesseract with English weights, digits only, on four orientations of each crop. Reject invalid values, low confidence and ties. Keep the weights fixed. |
| Fine-tuned MobileNetV3-Small | Start from ImageNet weights, replace the classifier with ten outputs and fine-tune on reviewed RGB crops. Augment rotation and lighting on training images only. |

1. **Label once.** Use [Number tokens](visualizer/README.md#number-tokens) in Dataset. Split by physical game before sampling. Keep the 2026 championship game used to build the replay bank in training only. Include different boards, orientations, lighting and print wear. Keep a fresh physical game for final acceptance.
2. **Compare the same observations.** Freeze Setup registration and tile IDs. The baseline uses the native image at each projected center. OCR and MobileNet share the exported RGB crop of that region. The [Colab notebook](training/README.md#google-colab) joins all three validation readings by sample. Compare direct predictions before any inventory-based correction.
3. **Decide on validation games.** Count correct, incorrect and unknown readings per reader. Check 6 versus 9 and double digits separately. Review per-game results so repeated frames from one board do not dominate. Favor fewer wrong readings, then more supported values. Keep templates if results are close.
4. **Confirm on the intended camera.** Freeze thresholds and evaluate complete Setup frames on held-out games. Count missing crops and alignment failures. Report fully correct 18-token boards, unknown tiles, unsupported claims on occluded sites, and time to a usable layout on the PC. Keep inventory inference separate. These full-board checks follow the crop experiment.

### Grid-based classification vs YOLO

Start with settlements and cities because a missed upgrade changes modeled production on subsequent rolls. Extend the comparison to roads and the robber once the intersection evaluation works. Use the [Dataset tab](visualizer/README.md#grid-cnn) for review and [training exports](training/README.md) for each model. Match the actual game IDs across exports. A common split seed alone cannot compensate for different eligible games. Mapping all four YOLO piece classes to grid IDs and comparing complete game histories remain planned work.

| Reader | Input and prediction | Assignment to the Setup grid |
| --- | --- | --- |
| Existing baseline | Current foreground, color, shape and size readers | Keep the current [game pipeline](pipelines/README.md) as the control. |
| Grid classifier | Batch local crops through one small CNN with a shared feature extractor and a separate output head for each location type. | Each crop inherits its projected location ID. |
| YOLO26n | Run once on the board crop. Use settlement, city, road and robber detections. | Map boxes back to the frame. Match buildings to nearby intersections, roads to edge segments and the robber to its containing tile. Flag ambiguous matches and conflicting boxes. |

For the classifier, sample original camera pixels at the scale of the projected grid. A full check covers up to 145 locations.

| Location | Crop | Classes |
| --- | --- | --- |
| 54 intersections | Center on the vertex with room for an off-center building | Empty, settlement, city |
| 72 edges | Rotate the edge to horizontal and limit interference from buildings at its ends | Empty, road |
| 19 tiles | Include the tile interior so an off-center robber remains visible | Robber absent, robber present |

All readers report the same location ID, capture time, visibility, observed class, color where applicable, and confidence or reason for uncertainty. Keep unknown distinct from empty. A missing YOLO box alone cannot establish an empty site. Require visible evidence of an unobstructed site consistent with the empty Setup reference. Reject readings on failed registration and keep occluded locations unknown. Preserve the last supported state with its original time.

#### Prepare one comparison set

1. Split by physical game before extracting frames or crops. Keep all views of a game together. Include sparse openings, crowded boards, adjacent pieces of similar color, off-center pieces, glare, hand occlusion and camera shifts. Keep continuous clips for timing and recovery tests.
2. Independently review each sampled frame against the Setup IDs. Record visible occupancy, type, color, verified empty sites and unreadable locations. Review boxes for the same objects for YOLO training. Keep obscured or unreviewed sites out of supervised crop labels. Include hard negatives such as empty vertices beside roads.
3. Derive both training sets from the same reviewed games and frames. Store location labels separately from the [seven-class YOLO format](labeling/ANNOTATION.md). Use its existing class IDs and filter predictions to the four piece classes. Record source frames, label revisions, crop settings, weights and pipeline versions for replay.

#### Run and score the comparison

1. **Compare readers in isolation.** Replay identical frames with the same Setup, registration, visibility masks and opening palette. Evaluate all visible locations, including those the baseline calls confidently. Tune each reader's thresholds and matching tolerances on validation games, then freeze them. Keep the test games untouched until final evaluation.
2. **Compare complete histories.** Replay the same clips in capture order with the same tracking rules. Include alignment failures and skipped frames in coverage. Check placements, upgrades, robber moves and recovery after hands clear. At dice integration, use the same hand-verified throw times for every reader. An upgrade hidden across a throw leaves that roll uncertain even if the city is visible afterward.
3. **Compare running costs.** On the same PC, time the whole board read including registration, crop extraction, inference and location assignment. Then compare full checks with checking changed locations or invoking a model only on uncertain readings. Keep periodic full checks and measure confidently wrong first-pass readings that bypass a fallback.

Report paired results for each game and reader on the same reviewed locations and throws. Count an unknown prediction at a verified occupied site as a miss for recall. Report empty sites separately so they cannot dominate the score.

| Measure | What to report |
| --- | --- |
| Board readings | Per-class precision and recall at the correct ID, settlement/city confusion, color errors, false positives on verified empty sites and unknown rate. Count unsupported claims on occluded sites separately. |
| History | Missed, duplicate and incorrect changes, false removals, timing uncertainty and time from the first clear frame to recovery. |
| Recap impact | Counts of correct, wrong and unresolved pre-roll production footprints across all colors. Score robber blocking separately. |
| Cost | Median and 95th-percentile processing time per board frame, model calls, backlog and annotation time per reviewed frame. |

For the board-only trial, shortlist readers by how often they recover the correct building type and color at the correct intersection, then check upgrade errors, road and robber accuracy and latency. Use YOLO box metrics only to diagnose detection errors.

At integration, prefer the reader that correctly reconstructs all colors' production positions before more throws without increasing the share of throws assigned an incorrect board. Confirm it keeps up live and preserves road and robber tracking. Choose on validation games and confirm on fresh physical footage. If results are close, keep the simpler reader. Retain the baseline for any task without a demonstrated gain.

## Visualizer gaps

Follow the [five-tab visualizer plan](visualizer/PLAN.md) for UI priorities, virtual board playback and assisted labeling. The developer controls below are optional follow-ups.

The [visualizer](visualizer/README.md) already supports inspecting a single photo, locating the board and tray, projecting the grid, inspecting overlays and using registered detector weights. The following features still need controls or an explicit decision to keep them as developer tools.

### Number-template bank

Automatic replay uses a [bundled bank](data/defaults/calibration/replay-number-templates.json). Dataset reviews record printed values for training and comparison. Saving those reviews does not rebuild the bank.

- **Today** the [Setup utility](setup_board.py) builds a bank with `templates` from one clear training frame and a separate JSON map of Setup tile IDs to `number` and optional `upright_degrees`. It requires readable examples of all ten values. Its `resolve` operation reports readings for a second frame. A custom bank requires the visualizer startup option `--number-templates`.
- **Proposed controls** let a reviewer select a training Setup in Dataset, confirm tile IDs and rotation, preview digit masks and resolve missing values. Save a versioned bank with source hashes. Let Image and Video Processing select the bank and show which one ran.
- **Check** that the same frame and bank reproduce the [reader](board/layout/setup.py) candidates, scores, margins and unknowns. Display inventory inference separately. Keep the bundled bank available and exclude validation and test games from bank creation.

### Building-template bank

Grid CNN labels and YOLO boxes do not create silhouette templates. The [building reader](board/pieces/buildings.py) currently loads a manually prepared version 1 JSON sample list through the [snapshot tool](snapshot.py) with `--building-templates` or through the Python runner. There is no building-bank generator or visualizer selector.

- **Proposed controls** let a reviewer pick isolated, known settlements and cities in full-resolution training photos from the same physical set. Use the projected intersection and scale as defaults. Confirm each sample's image, type, color, center (`frame_xy`) and neighboring tile-center distance (`tile_width`) in pixels. Preview the extracted silhouette and save a reusable bank.
- **Check** that both types have a readable sample. Test rotations, lighting, scale and nearby roads on held-out games. Keep clipped, ambiguous or conflicting type evidence unresolved. Compare against current size and detector evidence before adding this option to game tracking. The [2025 review](tests/fixtures/championship-2025/mid-review.json) leaves building types unknown.

### Other developer controls

Exact manual board and tray rectangles for a still, standalone JSON and HTML reports, optional provenance output and detector device, size and confidence overrides remain available through the [snapshot interface](pipelines/snapshot_cli.py). Dataset's recording crop selects training pixels only. Consider adding region editing and downloadable reports if repeated framing checks need them. Keep batch automation and runtime tuning in developer tools.

The local server currently needs a separate start. A desktop launcher could start it and open the browser. Dataset prepares files for training and checkpoint evaluation outside the visualizer. **Compare runs** currently varies a foreground threshold. A paired grid CNN versus YOLO evaluation still needs location matching and scoring across the same games.

## Fresh recording acceptance

Use separate footage to tune registration and occlusion thresholds. Freeze them before the acceptance recording.

1. Record a physical base-game board with a clear view before placements and after the completed opening, a stationary road, a camera shift and rotation, local hand occlusion, an interval with insufficient whole-board evidence, and a robber moved under cover.
2. Independently label the stationary road edge, old and new robber tiles, occlusion intervals, and the first clear frame against the accepted Board Setup overlay.
3. Use [Video Processing](visualizer/README.md#video-processing) to replay the sequence from before placements. Check the automatic markers and the reported colors, then compare projected IDs, visibility and observations on selected play frames with Image Processing.
4. Verify that the road keeps its ID across the bump, occlusion does not cause false removals, failed fits produce zero placement readings and preserve the prior observation time, and the new robber position is read after the obstruction clears.
5. Report accepted and skipped frames, supported location coverage, missed, duplicate and incorrect readings, per-frame processing latency, and time from the first clear frame to recovery.

Generated regressions exercise those software paths. Physical acceptance measurements are pending.

## First implementation from one camera

The following is the proposed live integration after the board-only experiment.

### Shared capture and setup

Start with the existing Logitech 720p USB webcam, PC, ordinary dice, and a shallow red tray. Frame the full blue water border and the full tray with space between them. Find both regions during setup and check whether the smallest tokens, pieces, and pips are readable in the original pixels. Save the bounds for play and check alignment if anything moves.

Open one capture stream and stamp each frame with a sequence number and capture time before splitting it into a board crop and a tray crop. Give each branch a bounded frame buffer so board processing can run at a lower cadence while the tray checks frames in capture order. Report capture and processing gaps on the same session timeline.

### Future locator upgrades

If color and shape are unreliable in the tabletop trial, compare printed corner markers as an option that requires no training data. Once representative full-frame images are available, evaluate a single detector fine-tuned on two classes, `board` and `dice_tray`. Include empty trays and changes in lighting and occlusion. Reviewed marker-based boxes can help label those frames. Both approaches can return the same full-frame boxes to the crop readers.

### Board pipeline

1. **Read the layout at setup.** Find the board and align its hex grid. Resolve the terrain on each tile and read its number token where applicable. Save stable IDs for tiles, intersections, and edges. Save the accepted empty-board frame and grid transform as the reference for play.
2. **Learn colors during the opening.** Compare incoming frames with the empty board and accumulate same-color settlement-and-road pair sightings. Use the session's player count to decide when to lock the distinct measured colors. Keep the palette for the rest of the game. [Video replay](visualizer/README.md#video-processing)
3. **Read visible pieces.** Register each sampled frame directly to Setup using SIFT matches and a checked homography. Project the saved grid, mask occlusions and apply the selected piece reader. Run a full check after alignment recovery and periodically during play to catch missed changes.
4. **Publish the supported board state.** Compare clear readings to report placements, upgrades, and robber changes. If a hand hides a change, the next clear view can confirm the new state. Keep the change time bounded by the observations. Record unreadable locations as unknown and clearly visible empty locations as empty.

### Dice-tray pipeline

1. **Watch the tray for a new throw.** Use motion and changes in dice position to open a distinct episode. Record its capture-time start or the interval that bounds it. Stationary dice and their reappearance after a hand clears can belong to the same episode.
2. **Wait for settling and read the faces.** Locate each die in clear frames, count its pips, and look for agreement over several frames. If a visible die stays ambiguous, try a small 1–6 classifier on its crop. Leave an unreadable face unknown.
3. **Publish one observation per supported throw.** Include the episode ID, the two face readings where known, and the total when both are readable. Report evidence for a new throw even if the faces remain unreadable. Two genuine throws with the same faces receive distinct episode IDs. Keep ambiguous tray handling unresolved.

### When to use a model

Select the piece reader and its schedule using the [board comparison](#grid-based-classification-vs-yolo). Keep the terrain color reader and digit templates as Setup baselines until the [number comparison](#number-recognition-at-setup) supports a change. Evaluate any die-face classifier independently against pip counting on settled tray crops.

### Dice baseline and recovery

For faces, normalize the tray region as needed. Check face geometry, use thresholds, contours or blobs to count pips, and require agreement across frames. Compare a trained detector/classifier if actual recordings show a baseline limitation after capture improvements.

For episodes, evaluate motion, dice disappearance/reappearance, trajectories and settled-state transitions. A possible state machine is clear/moving, settling, observed and waiting-for-new-evidence, with additional states for occlusion and capture loss.

Replay labeled clips through the [dice-tray pipeline](#dice-tray-pipeline), including hands entering the tray, shifted framing, and ambiguous practice throws or fidgeting.

Keep a short temporary evidence window around each event during play. Flag camera alignment changes, occlusion, unreadable faces, and quality loss when detectable so developers can trace the source of a gap.

OpenCV's [camera calibration](https://docs.opencv.org/4.x/dc/dbb/tutorial_py_calibration.html) and [ArUco marker detection](https://docs.opencv.org/4.13.0/d5/dae/tutorial_aruco_detection.html) are references for distortion handling and optional spatial references. Whether either is necessary, and whether printed markers are acceptable, must be established experimentally. These techniques do not establish game recognition accuracy.

## Backend handoff and uncertainty

Publish stream and episode IDs, capture-time intervals, observations, detector version, quality indicators, and temporary evidence references as events are processed. Report lag and skipped intervals when recognition falls behind. Use stable message IDs for retries and development replay so overlapping frames do not create duplicate episodes.

The backend decides which distinct throws to accept as inferred turn boundaries. Report evidence for the occurrence of a new throw separately from evidence for its face values. A supported throw can advance the inferred turn while its value remains unknown. Ambiguous episode boundaries stay unresolved.

Use later frames and any processing time available within the recap window to improve the history. Preserve detector versions and human edits when reconciling temporary observations. Leave unsupported events unknown.

Report suspected missing throws as uncertain intervals. Keep the inferred count driven by accepted throws and leave active player identity unknown.

## Board and dice integration checks

1. **One clear frame.** Verify both crops, the terrain and numbers, piece locations, robber tile, and each settled die face against the physical scene. Score each face individually because different pairs can add up to the same total.
2. **One continuous clip.** Include two genuine throws of the same values, dice left sitting in the tray, a placement or upgrade, a robber change, and a brief occlusion. Verify distinct throw IDs, recovery of the board after occlusion, and uncertainty where the change time is hidden.
3. **One live tabletop sequence.** Stream both observations on the capture clock. Verify capture-to-observation latency, missed and duplicate events, readable coverage, and zero required gameplay actions.
4. **One end-to-end check.** Replay a hand-verified fixture through the backend, including a gap and retried messages. On a staged table, check inferred turns, diagnostics and dice luck against the timed board history. Use the same eligible rolls for all colors. Verify that closing the frontend does not interrupt capture and that the fixed recap is ready within a few minutes. Clear temporary session evidence after publication and keep separate development recordings.

## Evaluation and acceptance criteria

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
| Roll/board alignment | Correct productive footprint associated with each eligible roll, with uncertain change timing retained |
| Robber-state quality | Correct tile assignment, unknown intervals and supported position changes |
| State recovery | Time and success in reacquiring the board/robber after an occlusion or missed change |
| Timing and runtime | Capture-to-observation latency, sustained throughput, backlog, and time needed to finish the recap |
| Player effort | Setup actions/minutes, required in-game actions, prompts and optional review minutes |

The initial prototype does not have a fixed high-recall acceptance gate. Its goal is useful dice-luck statistics from passive observations, with no required gameplay input. Report missed, incorrect, duplicate and correctly captured observations honestly and preserve uncertainty. Board changes affecting production must be aligned with rolls. Exclude rolls whose pre-roll footprint is uncertain and never backfill them from a later clear frame. Players need not review a replay.

Start with independent development recordings that include known failure cases. Compare updates against those recordings to measure progress. For ordinary games, release temporary footage and detections once the recap is ready. Prioritize stable framing, reliable observations, and recovery after gaps.

Ordinary play must require zero routine actions. Log any prompts or corrections actually needed. Optional post-game review time is a separate cost. Long recurring cleanup means the automation is not yet convenient enough.

## Reference footage and dataset preparation

Use suitable footage of physical base-game Catan as a candidate initial dataset. First audit framing, resolution, visible piece colors/types, readable dice and numbers, continuity, and availability for the intended use. Public availability alone does not establish dataset suitability or reuse permission. Record source and provenance alongside any collected data.

### Championship board pilot

The 2025 final supplied the first board examples. A playback check found a full overhead board view at [50:27](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=3027s) and a more crowded board at [1:41:36](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=6096s). Use the first view to check the board crop, hex positions, terrain, and number tokens. Use the later view to check assignment of roads and buildings to edges and intersections, and to identify where colors or piece types are hard to distinguish.

The broadcast cuts between a full overhead shot and a smaller inset. Use the physical board crop and disregard broadcast score and roll graphics. Mark unclear details unknown. Treat the two views as samples from one game for dataset splitting. Playback verified the board views. A complete physical throw sequence and a stable dice-tray view remain unverified in the sampled footage.

The 2022 fixture screenshots are grouped by semifinal and final in the [screenshot log](data/images/screenshots.json). The [semifinal at 3:47:32](https://www.youtube.com/watch?v=JyDJqtv4DtU&t=13652s) shows a throw of 5 + 2 followed by hand occlusion over the robber. The [final at 6:13:55](https://www.youtube.com/watch?v=JyDJqtv4DtU&t=22435s) shows dice pickup, a new throw, and settling. The clips support short replay checks with broadcast cuts and a moving tray.

### Prepare the comparison data

Use [Dataset](visualizer/README.md#dataset) for review and [versioned exports](labeling/README.md). Start the detector experiment with YOLO26n on diverse physical games, then try setup-specific training examples. Compare YOLO11n or YOLOv8n if the first results warrant it. A CPU smoke test with random weights establishes no recognition accuracy or deployment speed.

1. Identify stable, readable board-view segments. Track camera cuts, zooms, crops, replays, overlays and missing intervals. A broadcast replay is not a fresh physical placement.
2. Sample diverse frames for object recognition and preserve contiguous clips for event/change detection. Thousands of neighboring frames do not represent thousands of independent board situations.
3. Label piece type/color, board locations, terrain/number tokens, robber and readable dice as required by each task. Annotate changes and uncertain intervals. Assisted labels and commentary may help, but visually check them. Raw video is not automatically ground truth.
4. Fine-tune an existing detector where appropriate, compare against simple baselines, and keep luck calculations as deterministic, tested backend logic. The model learns what is visible. It does not need to learn the probability formula from videos.
5. Split by game/recording source before sampling or augmentation. Keep tuning and final evaluation separate. Avoid showing the detector a broadcast score/dice overlay that provides answers unavailable at the physical table.
6. Add downsampling, blur/compression and lighting variations to training examples to test robustness. These help explore 720p conditions but do not establish actual Logitech-camera performance.
7. Evaluate and, if necessary, adapt on separate local recordings once the physical board/camera arrangement is available. Source footage and local footage can remain complementary parts of the dataset.

Prefer real tabletop footage for visual transfer. Digital Catan footage may help validate statistics or exercise event fixtures, but its clean graphics and interfaces are not evidence that a detector recognizes physical pieces.

[Ultralytics model-testing guidance](https://docs.ultralytics.com/guides/model-testing) covers independent evaluation, camera/environment diversity and leakage risks. [CVAT video tracking](https://docs.cvat.ai/docs/annotation/tools/track-mode-advanced/) offers keyframe/interpolation tools that may reduce labeling effort. Interpolated labels still need checking around cuts and discrete piece changes. Tool choice remains open.

### Physical session labels

Start with roughly 100 labelled physical rolls from at least three separately recorded sessions to expose early failure modes. Record as players normally play. Label footage afterward. Development labeling is separate from required product input.

Include all faces, varied pairings, positions and lighting, plus rolling dice, resting dice, hands, one/no dice, touching dice, glare, dice left in view, immediate rerolls, repeated identical outcomes, interrupted capture and camera movement. Mark cocked/unclear dice as ambiguous when ground truth is not knowable from the evidence.

For each ground-truth roll, label its session and approximate episode interval, first readable settled view, faces if knowable, and what makes a new roll distinct. Include false-looking opportunities where no roll occurred. For board work, label geometry, tile/number identity, visible piece changes and occlusion intervals.

Include initial board layouts, robber locations before/after movement, hands covering the robber, and the first clear view after an unseen move. Label state accuracy separately from whether the exact movement was observed. Development labels can be thorough without asking players to log anything during the game.

Label initial pieces separately from later placements, piece type/color and stable board location, settlement-to-city upgrades, nearby pieces of similar colors, and several changes hidden by one obstruction. Preserve before/after evidence and time bounds. Board-space references should identify the relevant vertex/edge/tile rather than only camera pixels. Test camera realignment so a shifted image does not create false placements.

Split by recording session, not neighboring random frames. Once evaluation footage is used for tuning, reserve new footage for final assessment. Expand to independent complete games before making unattended-use claims.

## Scope and later extensions

A temporary manually supplied layout can exercise downstream calculations during development. For product validation, the setup pipeline must observe the layout from the camera. Evaluate active-player attribution and trade recognition independently if those features are added.

After testing the USB prototype, compare a standalone Pi and ESP32 capture nodes feeding a shared PC as described in the [hardware plan](../hardware/README.md). Measure focus, detail, compression, and missing frames for each camera transport.

Hidden cards, exact hands, steals, trades or final scores may remain unobservable with the chosen setup. Consider extra legitimate sensing only if its gain is worth its equipment/setup burden. Otherwise omit those claims or label them unknown.

## Other games

Reuse capture, time mapping, evidence, episode transport and evaluation infrastructure. Each game adds recognition and interpretation specific to its observable objects and actions. Evaluate unattended capture for that game rather than substituting a manual logging form and calling the automation generalized.
