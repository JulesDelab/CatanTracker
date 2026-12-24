# Vision implementation plan

Track remaining vision work here. Use the [README](README.md) for current usage and verification, the [visualizer plan](visualizer/PLAN.md) for development UI work, and the [project plan](../docs/project-plan.md) for cross-component milestones.

## Current baseline

The photo game reader accepts a Setup reference, learns opening colors and registers later frames to stable tile, edge and intersection IDs. It reports visible candidates and retains last-seen observations. The visualizer can sample recordings in order. Unlisted locations remain unknown. Retained board state is partial and does not establish the exact time of hidden changes.

Tray localization exists for framing checks. Dice face reading, throw episodes, live capture and the backend observation stream remain unimplemented. Training notebooks and dataset exports exist. Independent physical accuracy and trained-reader comparisons remain unverified.

## Implementation order

| Work | Status | Depends on |
| --- | --- | --- |
| [Physical recording and labels](#fresh-recording-acceptance) | Pending trial | Available webcam, board and tray |
| [Number evaluation](#number-recognition-at-setup) | Export and notebook ready, results pending | Independent board setups |
| [Piece comparison](#grid-based-classification-vs-yolo) | Exports and notebooks ready, scoring pending | Reviewed games and checkpoints for the measured comparison |
| [Dice episodes](#dice-tray-pipeline) | Pending | Representative continuous clips for tuning |
| [Live capture and observation handoff](#first-implementation-from-one-camera) | Pending | Hardware capture interface and backend contract |
| [Integrated acceptance](#board-and-dice-integration-checks) | Pending | Dice episodes, live capture and backend ingestion |

Develop readers independently with local examples and synthetic fixtures. Build the location scorer against fixture predictions before training data and checkpoints are ready. Use the existing board reader for live integration while model evaluations are pending. Record measured results under the relevant task and changes to shared interfaces in the project plan. [Project integration plan](../docs/project-plan.md#parallel-work-and-integration)

## Current board-only experiment

Use the existing reader as the control. [Game](pipelines/game.py) owns the Setup reference, palette and retained observations. [Board snapshots](board/snapshot.py) and [registration](board/registration.py) provide location readings and visibility. [run_frame](pipelines/runner.py) supplies provenance and timing.

Do not turn missing detections into verified empty sites. Preserve direct readings and their timestamps separately from inventory inference. Compare readers on identical frames, references and visibility masks.

### Number recognition at Setup

Read the ten printed classes 2, 3, 4, 5, 6, 8, 9, 10, 11 and 12. The desert has no token.

1. **Prepare** — Use [Number tokens](visualizer/README.md#number-tokens) to review independent setups. Keep the 2026 clip used for the bundled template bank out of independent evaluation. The [Setup utility](setup_board.py) builds a custom bank from a clear frame and tile map when needed.
2. **Train** — Export reviewed crops and run [MobileNet](training/notebooks/01-number-mobilenet.ipynb) in Colab. Save the result ZIP, split assignments and validation predictions. Hold final test setups separately.
3. **Compare** — Use the notebook's paired template and model predictions in `validation.json`. Each prediction has a unique crop path within the export, plus its Setup group and tile ID. Score direct readings as correct, incorrect or unknown. Check 6/9 and double digits separately. Tune thresholds on validation setups.
4. **Accept** — Add a full-Setup evaluation path that projects crops from the accepted grid, loads the saved MobileNet checkpoint and reports direct predictions alongside the template reader. Freeze thresholds and run on fresh games. Report fully correct boards, missing crops, alignment failures, wrong and unknown tiles, unsupported claims and latency. Retain templates if the model shows no clear gain. [Setup reader](board/layout/setup.py) · [Crop export](labeling/grid.py)

### Grid-based classification vs YOLO

Start with settlements and cities. Extend to edges and robber tiles once intersection scoring works.

#### Prepare one comparison set

1. Review grid locations and matching boxes on the same games and frames. Include verified empty sites and record occlusion separately. Preserve continuous clips for event and recovery checks. [Grid export](labeling/README.md#grid-cnn-export) · [YOLO export](labeling/README.md#yolo-export)
2. Train in Colab. Match physical game assignments across exports before augmentation and reserve separate final test games. Save checkpoints, dataset hashes and split manifests. [Piece CNN notebook](training/notebooks/02-piece-cnn.ipynb) · [YOLO26n notebook](training/notebooks/03-piece-yolo26n.ipynb)

#### Run and score the comparison

1. Add an offline scorer that accepts reader outputs, a reviewed frame set, fixed Setup references, palette and visibility. Use the existing visualizer comparison as a reference for scoring baseline candidates at stable locations. [Foreground comparison](visualizer/comparison.py)
2. Map grid predictions to their crop IDs. Map YOLO boxes to vertices, edges or tiles using projected geometry. Flag ambiguous assignments and conflicting boxes. Validate trained output labels against each export's frozen mapping before translating them to common labels. The current visualizer loader expects the fixed seven-class mapping, so subset-trained checkpoints need an evaluation adapter. Keep the scorer testable with fixture predictions. [Current detector loader](pipelines/zones.py) · [Checkpoint compatibility](data/models/README.md)
3. Score per-class precision and recall, color/type errors, false positives on verified empty sites and unsupported claims on occluded sites. Count unknowns at occupied sites as misses for recall. Report results per game and processing time including registration and assignment.
4. Replay the same clips in capture order. Score missed or duplicate changes, false removals, recovery time and pre-roll production footprints. Score robber blocking separately. Freeze thresholds on validation games and evaluate fresh games once.

**Acceptance** · A repeatable report compares the same locations and frames for all readers, with missing coverage visible. Select the simpler reader when results are close. Test assignment conflicts and unknowns with generated fixtures before relying on trained weights.

**Verification** · Run the vision suite after changes to projections, exports or readers. Exercise the scorer with a wrong building type, an occupied site with an unknown prediction, an occluded site and two boxes competing for one location. [Verification command](README.md#developer-entry-points)

## Visualizer gaps

The [visualizer plan](visualizer/PLAN.md) owns historical playback and the live development workspace. Current controls cover sampled replay, pipeline inspection and portable review.

### Number-template bank

The bundled bank and custom startup option work. Use [setup_board.py](setup_board.py) for bank creation. A visualizer bank editor is deferred until repeated bank creation justifies it.

### Building-template bank

A silhouette bank and reader are unimplemented. Consider them only if measured building-type errors justify the work.

### Other developer controls

Region editing, downloadable reports and a desktop launcher are optional. Keep runtime tuning in developer tools until a recurring workflow needs UI support.

## Fresh recording acceptance

1. With [hardware](../hardware/README.md), record the full board and tray using the Logitech webcam. Note actual resolution, frame rate, focus, light and framing. Inspect native pixels for numbers, pieces and dice pips.
2. Capture clear Setup and opening, a stationary road, camera shift and rotation, local hand occlusion, whole-board evidence loss and a robber moved under cover. Independently label location IDs, intervals and the first clear recovery frame.
3. Replay from before placements in [Video Processing](visualizer/README.md#video-processing). Compare projected IDs, colors, visibility and robber readings against labels. Check that a failed fit preserves the previous observation time.
4. Freeze thresholds before a separate acceptance recording. Report accepted and skipped frames, location coverage, missed, duplicate and incorrect readings, latency and time to recovery. Record physical limits even when software regressions pass.

## First implementation from one camera

### Shared capture and setup

1. Coordinate with [hardware](../hardware/README.md) on a frame source that provides a stream ID, sequence number, monotonic capture time and capture health. Use the existing PC and USB webcam first.
2. Feed board and tray regions from the same timestamped frame. Use bounded buffers and independent processing cadences. Report skipped intervals, backlog and reconnects. Keep capture alive independently of the browser.
3. Test with a synthetic frame source and then a recorded sequence. Verify stop releases capture, reconnect preserves the session clock, and frame identity stays unique across reconnects.

### Future locator upgrades

Compare corner markers or a trained board/tray locator only if the physical trial shows framing failures. Measure readability and setup effort before selecting an upgrade.

### Board pipeline

1. Reuse [Game.inspect](pipelines/game.py) and the existing Setup and opening stages. Pass capture metadata through [run_frame](pipelines/runner.py).
2. Register samples to Setup and preserve visibility and last-seen times. Schedule periodic full checks and a check after alignment recovery.
3. Add a timed observation adapter for the backend. Include stable location IDs, direct evidence, reference and detector versions, capture intervals and quality. Bound changes between supported sightings. A later clear view establishes current state without assigning an earlier change time.

### Dice-tray pipeline

1. Add a tray reader alongside the board readers. Start with motion and position changes to distinguish moving, settling, observed and occluded states. Use a stable episode ID for one throw across multiple frames.
2. Locate both dice in clear settled frames. Count pips and require agreement across frames. Preserve unknown faces and report a supported throw separately from its values.
3. Test two real throws with identical faces, stationary dice, hand removal and reappearance, touching dice, fidgeting and capture loss. Compare a die-crop classifier only if the pip baseline fails on representative clips.

### When to use a model

Keep terrain and number baselines until validation supports replacement. Select piece readers using the [paired comparison](#grid-based-classification-vs-yolo). Evaluate die-face classification separately from episode detection.

### Dice baseline and recovery

Leave ambiguous episode boundaries unresolved. Retain a short temporary evidence window for diagnosis. Flag framing changes, unreadable faces and gaps. Test recovery after occlusion without creating a duplicate throw.

## Backend handoff and uncertainty

1. Define observation envelopes with backend and capture their expected behavior in the shared fixture before wiring the integration. Include session and stream IDs, stable message and episode IDs, capture intervals, detector version, quality and temporary evidence references. [Backend interfaces](../backend/README.md#proposed-interfaces) · [Shared fixture](../docs/project-plan.md#parallel-work-and-integration)
2. Publish board observations and throw evidence independently. Retry with the same message ID. Report gaps and lag. The backend decides which throws start inferred turns and which pre-roll footprints are eligible.
3. Preserve original observations and correction provenance during processing. Leave actor identity unknown without evidence. Test retries, late observations and hidden upgrades across a roll against the shared fixture.

## Board and dice integration checks

1. Check a clear frame against hand-labeled layout, pieces, robber and both die faces.
2. Replay repeated equal throws, stationary dice, an upgrade, a robber move and occlusion. Verify distinct episode IDs and uncertain change intervals.
3. Stream a staged live sequence. Measure latency, missed and duplicate events, readable coverage and required player actions.
4. Check inferred turns and luck against a hand-checked backend fixture with gaps and retries. Verify common eligible rolls across colors, separate robber blocking, browser independence and recap publication within minutes. Clear temporary evidence after fixed results are published.

## Evaluation and acceptance criteria

Report event precision and recall independently of face-pair accuracy. Include unresolved values, end-to-end correct coverage, phantom events, board component errors, change timing, recovery, latency and backlog. Count setup effort and required gameplay actions. Ordinary play requires zero routine actions.

Exclude rolls with uncertain pre-roll footprints from the common eligible set. Never backfill a hidden change from a later clear frame. A partial recap is useful when coverage is explicit.

## Reference footage and dataset preparation

Audit physical footage for framing, resolution, continuity and reuse permissions. Record provenance. Sample diverse frames for objects and preserve continuous clips for events. Split by game before augmentation and review images before sharing exports.

### Prepare the comparison data

Use [Dataset](visualizer/README.md#dataset) and [versioned exports](labeling/README.md). Review labels independently, retain game IDs and mark cuts or gaps. Train in [Colab](training/README.md). Reserve fresh games for final testing.

### Physical session labels

Start with roughly 100 labeled physical rolls across at least three sessions as an exploratory target. Label after play. Record episode intervals, first readable settled views, faces when knowable and evidence distinguishing new throws. Include no-roll lookalikes, glare, hands, camera shifts and missed capture.

Label initial pieces, placements, upgrades and robber changes with stable IDs and time bounds. Record occlusion and the first clear recovery view. Reserve new sessions after tuning.

## Scope and later extensions

A manually supplied layout can exercise downstream fixtures. Product validation requires camera-observed setup. Active-player attribution, trades, hidden cards and final scores remain unknown or deferred. Compare Pi and ESP32 paths after measuring the USB prototype.

## Other games

Reuse capture timing and evaluation infrastructure where useful. Each game needs its own recognition and interpretation checks.

