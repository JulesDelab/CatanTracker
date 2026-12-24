# Visualizer implementation plan

Use the [walkthrough](README.md) for operating the current interface and running checks. The [vision plan](../PLAN.md) owns recognition and capture work. The [project plan](../../docs/project-plan.md) owns cross-component integration. This file tracks the visualizer changes remaining.

## Current baseline

Images supports ordered Setup, Opening Complete and In Play photos with invalidation. Pipelines supports stage previews, provenance, versioning, filters and foreground comparisons. Dataset supports portable review, proposals and exports. Video supports manual inspection and paced or accelerated board replay.

Automatic replay currently keeps its latest display in [VideoReplay](replay.py). [VideoGame](studio.py) already stores observations for manual inspection and reconstructs context before a frame. There is no synchronized historical playback view or live camera workspace. Dice and inferred-turn outputs are unavailable.

## Implementation order

### UI1 · Retain automatic replay observations

**Status** · Pending. This is independent of live camera integration.

1. In [replay.py](replay.py), record each processed frame's metadata, supported board observation, alignment outcome and reference revision. Keep the existing Setup and opening markers. Store enough information to reconstruct the board at a source frame without retaining diagnostic image payloads for every sample.
2. Reuse or extend `VideoGame.context_before` and `VideoGame.record` for ordered reconstruction. Preserve the initial opening state and represent rejected frames as gaps without updating last-seen times. Use the recording and replay revision to isolate history. Keep it after stop or completion while the recording is open. Release it when a new replay replaces it or the user closes the recording. Close currently clears browser state only, so add server cleanup for resources owned by the closed recording. [Replay state](studio.py) · [Close recording handler](web/shared/app.js)
3. Add a read-only history lookup through [StudioHTTP](routes/__init__.py). Validate the recording, run revision and frame index. Return the latest supported state at or before the requested frame, the observation time and any intervening gap. Keep polling independent from seeking and protect reads while replay writes.

**Acceptance** · Automatic replay and manual reconstruction agree for the same sampled observations. A lookup before Setup returns no board. Failed alignment preserves the last supported timestamp. A new replay cannot expose the previous run's state.

**Verification** · Extend the generated replay regression to cover historical reconstruction and add HTTP tests for forward and backward lookups, recording close and stale revisions. Run `python -B -m unittest vision.tests.test_saved_pipelines vision.tests.test_visualizer` from the repository root in the project environment. The HTTP tests require loopback access. [Replay regression](../tests/test_saved_pipelines.py) · [HTTP tests](../tests/test_visualizer.py)

### UI2 · Synchronize the video and board views

**Status** · Pending. Depends on UI1.

1. Update [app.js](web/shared/app.js) video seek and replay polling to request history for the displayed recording frame. Discard responses from older seeks or runs. Keep the existing manual inspection controls.
2. Extend [viewer.js](web/shared/viewer.js) and [canvas.js](web/shared/canvas.js) to render the historical board beside the source frame. Show source time, last-seen time and visibility. Mark hidden changes with their supported time bounds. Do not show a new city or robber position before its first supporting observation.
3. Add a playback control in [video/index.html](web/video/index.html) for the retained timeline. Seeking must not rerun recognition or modify history. Use recording time for both replay speeds.

**Acceptance** · Pause and seek across an occlusion and upgrade. Earlier views never show future pieces. At matching source frames, paced and accelerated runs produce the same board. Playback remains usable after processing completes.

**Verification** · Run the replay and history tests. In the browser, start replay at both speeds from the same source frame. After each run, seek before and after the same upgrade and compare the board and observation times. Check rapid seeks and replay replacement for stale responses. [Current video controls](README.md#video-processing)

### UI3 · Add the live development workspace

**Status** · Pending. The live board view depends on the capture interface. Dice and turn diagnostics depend on their respective vision and backend outputs. Use synthetic updates to develop the viewer while the capture work is in progress. [Capture and observation plan](../PLAN.md#first-implementation-from-one-camera)

1. Add a Gameplay page and navigation entry using the existing [server](server.py), [shared styles](web/shared/styles.css) and viewer components. Expose camera selection, framing checks and start/stop through the capture service when available.
2. Show the latest source frame, board, capture time, alignment, gaps and lag. Release the camera on stop. Closing the browser must leave an active product session running; reconnect to its state on reload.
3. Display dice episodes and inferred turns once the vision and backend contracts provide them. Keep unknown values and player identity visible as unknown. Do not require in-game confirmations.

**Acceptance** · A staged tabletop sequence updates automatically. Closing and reopening the page preserves the session; stopping releases capture. Camera loss shows a gap and recovery state. Repeated equal rolls produce separate inferred turns when accepted by the backend.

**Verification** · Test lifecycle and reconnect with a synthetic capture source before the physical trial. Check the [fresh recording acceptance](../PLAN.md#fresh-recording-acceptance) and the project integration fixture.

## Existing workflows

### Images

Retain Setup → Opening Complete → In Play, reference invalidation and copying examples into Dataset. Use [Step 1 verification](README.md#step-1-verification) after changes.

### Pipelines

Update [trace.js](web/pipelines/trace.js) when adding a reader or stage. Keep previews tied to saved run options and evidence. Use [Compare runs](README.md#pipelines) for foreground-threshold checks. Automatic preview discovery and arbitrary stage reordering are deferred.

### Datasets

Retain frozen class mappings, game grouping and review revisions in portable folders. Missing detections remain unreviewed. Use [Step 2 verification](README.md#step-2-verification) after changing review or export behavior. Training runs separately in [Colab](../training/README.md).

## Deferred work

Batch selection, a desktop launcher and additional bank editors can wait until repeated use demonstrates a need. Historical playback is a development aid and does not block the product recap.

