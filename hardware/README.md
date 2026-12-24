# Hardware / electrical and physical integration plan

## Responsibility

This directory describes the planned hardware work. The first task is to record and inspect one full-board and tray sequence using the available Logitech webcam. [First trial](#first-trial-with-the-available-camera)

Make passive observation reliable and practical: camera coverage, compute, lighting, mounting, power and optional sensors. The user wants maximum useful tracking with minimal player effort, so equipment should reduce the need for logging or confirmations.

This part includes mechanical and optical integration even if no custom circuit is needed. Begin with temporary capture experiments, then choose dedicated parts from measurements. See the [overall plan](../docs/project-plan.md) and [vision plan](../vision/PLAN.md#first-implementation-from-one-camera).

Dice and the full board, including numbered terrain, colored settlements and cities, placements, upgrades, and the robber, must be observable in the initial setup. The webcam feeds recognition during play. Measure capture-to-event delay and sustained processing on the prototype PC, then time recap publication at session end. Allow time before play to tune camera position and lighting.

## Build order

| Step | Work | Deliverable / exit check |
| --- | --- | --- |
| E1 | Inventory available cameras, computers, phones, stands and other parts | Known starting equipment; no assumed purchase |
| E2 | Send live frames from a temporary tabletop setup | The stream covers dice and board activity with no required event-level input |
| E3 | Compare camera position, lighting, coverage and tolerated setup changes | Documented tradeoffs between reliable observation and game disruption |
| E4 | Compare one camera, a second view, or optional passive sensors only where recordings show gaps | Each proposed addition closes a measured observation problem |
| E5 | Benchmark simultaneous capture and inference | Measure sustained lag, dropped frames, temporary storage, and recovery over a full session |
| E6 | Stabilize mounting, cables, lighting and setup detection | Repeatable whole-game operation with little setup |
| E7 | Package and document the chosen system | Inventory, assembly notes, wiring if needed, startup/recovery and calibration guidance |

## Candidate equipment paths

Base Catan is the first target. **Available now:** Logitech 720p USB webcam and a PC whose performance the user says is not a constraint. A board can be obtained, and setup size is not limiting. **Selected sequence:** use that webcam/PC, followed later by standalone Pi systems for individuals and ESP32 camera nodes feeding a shared PC for venues. See the [hardware roadmap and comparison](options.md). No hardware upgrade is required before the first capture trial.

| Path | Possible role | Evidence needed |
| --- | --- | --- |
| Existing computer and USB webcam | Reference capture/processing | Focus, dice readability, field of view, stability and runtime |
| Old phone and computer | Footage collection or a candidate continuous camera stream | Validated capture/transport, continuous power, heat and connection behavior |
| Pi and compatible camera | Potential dedicated capture/processing appliance | Actual camera compatibility, throughput, memory, storage, power and cooling |
| Second camera | Cover occlusion or separate board/dice scale requirements | Improvement on real failure cases relative to added setup and synchronization |
| ESP / existing STM32 | Optional passive sensors or setup/status controls | A concrete gap it solves, suitable electrical interfaces and stable host transport |
| Shared display | Optional glanceable status or recap | Useful presentation that does not require player attention |

These are experiment paths, not a shopping list. The available STM32s do not constrain the design. A second camera, instrumented accessory or different host may be worthwhile if it materially reduces human work, but no performance is assumed before a trial.

For the selected venue branch, a camera-equipped ESP32 is intended as a per-table capture node, not only a peripheral. Its image/detail/transport suitability must be established against the USB prototype before deployment. For the individual branch, the Pi must meet capture and inference needs together. Venue installation also includes one mount, light and power arrangement per table; node price alone is not the installed cost.

## Observe play before changing it

### First trial with the available camera

1. When the board is available, arrange a stable overhead view with the full board and a representative dice area visible.
2. Record actual image dimensions/frame rate, exact camera model if obtainable, focus behavior, compression and lighting. A camera described as 720p still needs its actual output checked rather than assumed.
3. Run a live staged sequence with an initial board view, ordinary dice throws, a placement or upgrade, robber movement, and brief hand occlusion. Save a development clip for repeatable checks. Compare what happened at the table with the live event and inferred-turn timeline.
4. Inspect native-resolution crops: can a person distinguish dice faces, printed numbers, piece colors/types and placement locations? Upscaling the preview is not itself evidence of additional captured detail.
5. Adjust light, focus, framing and height, then compare. If one 720p view cannot support both scales, continue software development and record the limitation before considering closer/separate views or a higher-detail camera.

There is no fixed camera-quality conclusion before these frames exist. Use the webcam to learn the requirements rather than replacing it speculatively.

Use a shallow dice tray with ordinary dice for the first setup. Favor a wide opening, low sides, a matte interior and contrast with the dice. Test that both dice settle visibly and include the tray in the overhead framing.

Record the actual dice, board, hands and lighting under ordinary game conditions. Compare an overhead view, another angle and a defined dice region. A tray or fixed seats might simplify recognition, but acceptable changes to play must be established rather than assumed.

A wide board view can lose die-face detail; a close dice view can miss the board. Evaluate whether one view suffices before adding cameras. Measure glare, shadows, motion blur, obstructions and dice at the frame edge.

Include robber visibility, road/settlement/city type and color detail, placement locations, and board-state recovery after hands clear in capture trials. Full-board framing alone does not establish that small pieces can be distinguished. If a second view is needed to cover both scales, evaluate its setup burden against the observed benefit.

A camera mounted out of the way and stable lighting can be more valuable than a complex controller. Save position, focus/exposure behavior, resolution and sample images so recordings are reproducible.

## Live capture and evidence

Feed timestamped webcam frames and capture-health updates to vision continuously. Retain labelled development recordings to reproduce missed events and duplicate detections.

Use a monotonic session time for frame capture, throw episodes, and board changes. Preserve it across reconnects and mark missing intervals explicitly. Record an initial board baseline before the first roll when visible. Capture timestamps let the backend distinguish events that happened late from events processed late.

Measure memory and temporary storage for frame buffering and recent evidence. Keep the buffer bounded, report skipped frames or gaps when processing falls behind, and clear temporary capture files once the recap is published. Keep separate labelled development recordings for missed-event and recovery tests.

For multiple views, measure clock offset/drift and map their frames into a common session timeline. Test reconnects, dropped frames and alignment changes. Losing a view should create an explicit coverage gap and recovery state.

A phone recording useful sample clips is not proof that its live stream integrates reliably. Validate actual transport and sustained operation separately.

## Controls, sensors and displays

No per-roll button, next-player switch or required spoken announcement belongs in the normal workflow. Optional start/stop, correction or setup controls may be useful, but count their effort.

If automatic sensing or an instrumented accessory is explored, record exactly which physical occurrence it detects and how it joins camera evidence. A sensor pulse alone does not establish a die value, player identity or complete game action. Validate whether the accessory is acceptable to use.

Device messages need stable device/message identities and timestamps, with retries that cannot duplicate a recorded occurrence. Debounce optional buttons and reject stale commands after reconnect. Optional peripherals must not become a dependency for ordinary recording unless their benefit is demonstrated.

Status outputs should be passive by default. Decorative lighting must not destabilize the camera view.

## Wiring, power and packaging after selection

Create the pin table and wiring diagram for the chosen parts, including voltage, supply, ground, connectors and signal roles. Verify the manufacturers' limits before connection. No board-specific pinout or current rating is fixed before parts are selected.

Size regulated power, cooling and storage for measured sustained capture and processing. Secure cables and mounting so ordinary play does not shift the calibrated view. Detect a changed camera alignment and recover automatically where possible; otherwise mark affected observations uncertain without requesting routine player calibration mid-game.

Keep battery operation optional until consumption and session duration are measured.

## Validation and deliverables

- Run for the longest observed session plus a proposed 30-minute margin; use a two-hour initial bench run until representative durations exist.
- Measure dropped frames, connection resets, capture-to-event latency, backlog during a full live session, temporary storage, and relevant temperature and power indications.
- Test normal hands crossing the view, players leaning over the board, table vibration and changes in room light.
- Test camera/host reconnect and partial-view loss; no duplicated history and no forced manual logging.
- Measure setup time and equipment footprint alongside recognition quality.
- Deliver equipment inventory, capture-position photos/sketches, configuration notes, selected bill of materials, wiring/pin diagrams where applicable, and repeatable startup/recovery instructions.

## Reference

For a Pi candidate, use the official [Raspberry Pi camera software documentation](https://www.raspberrypi.com/documentation/accessories/camera-software.html). Its capture tools are a starting point; compatibility and sustained performance remain equipment-specific measurements. Consult exact component documentation before wiring selected peripherals.
