# Catan Tracker project plan

This plan coordinates the four workstreams, their handoffs, and the first tabletop trial. See the [repository layout](architecture.md) and [workspace instructions](../AGENTS.md).

The [vision architecture decision records](adr/README.md) describe how vision represents board and dice observations.

## Current status

The local [vision visualizer](../vision/visualizer/README.md) supports photo sequences, sampled video replay, pipeline inspection, and portable dataset review and export. The [visualizer plan](../vision/visualizer/PLAN.md) tracks synchronized historical playback and live camera inspection as remaining work.

Hardware capture, backend ingestion and the product frontend are still at the planning stage. The next trial measures what the Logitech camera can capture in one view. In parallel, define the shared observation fixture and use it to develop backend interpretation and frontend diagnostics. Connect the baseline board and dice readers for the later staged run. Reader evaluation can proceed on separate recordings using the Colab workflow. [Vision implementation order](../vision/PLAN.md#implementation-order)

## Purpose and interaction requirement

Build a companion that observes a normal physical Catan game and automatically produces useful statistics. The primary question is **who benefited or suffered from the dice relative to what their board positions would normally produce**. Add more statistics over time. Replay is a nice-to-have, not the project's purpose or a prerequisite for statistics.

**Product target.** Set up the table, process the camera feed live during play, and show who was lucky with the dice within a few minutes of the game ending. Show live detection status for debugging without interrupting play.

**Confirmed initial scope.** Automatically observe dice and the full board, including placements, upgrades, and robber movement. Each accepted gameplay throw starts one inferred turn. Use that marker to group supported board changes and diagnose where recognition went wrong. Preserve timed placement history. Validate readable detail and temporary hand occlusions in the actual setup. Identifying the active player and tracking trades are future extensions.

**Confirmed priority:** keep play uninterrupted. Missed events and incomplete early statistics are acceptable. Use separate development recordings to improve recognition. Once a real game recap is ready, keep only the board history and statistics.

## Confirmed prototype resources

| Item | Current position |
| --- | --- |
| Processing | The user reports PC performance is not a limiting factor for this prototype |
| Camera | Existing Logitech 720p webcam; exact model and negotiated capture settings remain to be recorded during setup |
| Game | Base Catan first; the user can obtain access to a board |
| Space | Table/setup size is not a limiting constraint |
| Buying equipment | No camera upgrade or Pi/ESP purchase is needed before testing the available webcam |

There is enough information to begin the prototype. The important remaining unknown is whether the existing camera resolves the needed dice, terrain numbers and colored piece types in one full-board view. Treat that as a capture experiment, not another product-scope decision. Mounting and lighting can be adjusted during that trial.

Validate the luck calculations against known fixtures while preparing an initial vision dataset from suitable local footage. Use development recordings from the actual Logitech setup to measure transfer and camera limits before deciding on upgrades. See the [existing-footage dataset strategy](../vision/PLAN.md#reference-footage-and-dataset-preparation).

## Readiness to begin

The product scope and prototype resources are sufficiently defined to start. No further user decision is required before the initial software/data work. Readiness does not mean camera quality, detector accuracy, venue capacity or deployment performance has already been established.

Working defaults for the first experiment:

- Use ordinary dice in a designated tray for the first setup. Players can spend time before play aligning the camera, checking the dice area, and verifying the starting board layout when useful.
- A new throw in that area is the practical convention for an intended game roll. Detect a fresh rolling episode and settled values, rather than counting every stationary view. Fidgeting that is physically identical to an intended throw remains ambiguous; it must not lead to required player confirmations.
- Run recognition and event interpretation as frames arrive. Show the latest accepted throw, inferred turn, board changes, gaps, and processing lag in a local diagnostic view. Measure detection latency and time from ending capture to a usable recap.
- Use the documented expected-versus-roll-implied opportunity calculation as a versioned baseline to validate on known examples. It is a proposed first metric, not a universal final definition of luck.
- Keep color-based identification and explicit unknowns in the board history. Link temporary evidence while available. Preserve inferred-turn labels on board changes when their timing supports the association.

Choices to resolve during development are detector/labeling tools, camera framing and light, motion/stability thresholds, and final runtime requirements. These are engineering experiments, not reasons to keep reopening the agreed purpose.

Start the workstreams in parallel using representative local samples, synthetic examples, or both. Bring them together at the integration checks below.

## Interaction requirements

- No required roll entry, capture buttons, turn buttons, spoken announcements, or routine detection confirmations during play.
- Automatically record sufficiently supported events. Keep uncertain observations during processing and reflect gaps in the saved results.
- Ambiguity must not block capture or force an answer from a player.
- Allow optional corrections before publication while temporary data is available. Publish on time even if nobody reviews the session.
- Manual controls and labelled data are useful development tools. They are not evidence that the unattended product works.
- Useful dice-luck statistics from the supported observations are the first milestone. Save observations in enough detail to support additional statistics and optional replay later.

Automation coverage, correctness, and player effort must be measured together. Never increase apparent completeness by turning unsupported guesses into facts.

## The four parts

| Part | Owns | Document |
| --- | --- | --- |
| Backend | Observations, interpreted events, uncertainty, history, corrections, game logic and statistics | [Backend](../backend/README.md) |
| Frontend | Pre-game setup, passive status, player/color luck comparison, additional statistics and optional review | [Frontend](../frontend/README.md) |
| Hardware / electrical | Cameras, compute, lighting, mounting, power, optional sensors and packaging | [Hardware / electrical](../hardware/README.md) |
| Vision | Continuous observation, event detection, dice and board recognition, evidence and confidence | [Visualizer](../vision/README.md) and [plan](../vision/PLAN.md) |

Vision reports board and dice observations from two regions of the same camera frame. The board observations identify hexes, printed numbers, pieces, and the robber at stable locations. The dice observations include each readable face value and evidence of a distinct throw. Backend game logic interprets those observations. Hardware and vision need repeated joint experiments because framing and lighting affect recognition.

## Data flow

```mermaid
flowchart LR
    H[Hardware: live frames] --> V[Vision: live observations and episodes]
    V --> B[Backend: interpret and assess evidence]
    B --> A[Supported events]
    B --> U[Uncertain observations and gaps]
    A --> T[Roll-based inferred turns]
    A --> S[Dice-luck statistics and saved board history]
    T --> F[Frontend: live diagnostics and recap]
    U --> F
    S --> F
    F --> C[Audited correction]
    C --> B
```

The [development visualizer](../vision/visualizer/PLAN.md) will use the same board view in Gameplay and Video to check recognition against recordings.

## Parallel work and integration

| Workstream | Start independently | Handoff for integration |
| --- | --- | --- |
| Hardware | Try the Logitech webcam, dice tray, and pre-game alignment steps. | Timestamped live frames and capture health plus a development clip for repeatable tests. |
| Vision | Use local clips and reviewed labels to develop roll and board recognition. | Live session-timed observations with stable board locations, distinct throw episodes, and explicit uncertainty. |
| Backend | Build against a hand-checked sequence with an initial board, repeated dice values, a placement or upgrade, a robber change, and a gap. | Live events and inferred-turn boundaries plus reproducible statistics and board history. |
| Frontend | Build setup, live diagnostics, and recap against sample updates. | A live view of recent detections, inferred turns, and gaps, plus a recap with expected and roll-implied opportunities by color and usable-roll coverage. |

1. **Create and verify a shared fixture.** Include an initial board, two distinct throws with equal values, a placement or upgrade, a robber move, a gap and a retried observation. Record stable IDs, capture intervals and evidence references. Include expected inferred turns, eligible rolls and hand-calculated luck totals. Use the same fixture to verify producer output, backend ingestion and frontend diagnostics.
2. **Run a live staged session end to end.** Send webcam frames through vision and the backend into live diagnostics. Check inferred turns against accepted throws and verify board timing across repeated values, occlusion, and a camera interruption. Measure capture-to-event latency and backlog. Replay a development fixture to reproduce failures.
3. **Run a tabletop trial.** Use the webcam and tray on one base-game table. Count setup actions, confirm zero required actions during play, and check that detection keeps up over a full session. Time recap publication from session end. Verify that finalization preserves the board history and statistics and clears temporary evidence and diagnostics.
4. **Improve from measured failures.** Use independent development recordings for recall, false-event, and recovery tests. Validate later hardware changes against the tabletop baseline before packaging standalone Pi or venue ESP32 setups.

## Confirmed game-night choices

- **Setup.** Allow a deliberate setup phase before play. The prototype uses a dice tray, and camera alignment or checking the starting layout can happen before the first roll. Measure the effort in the tabletop trial.
- **Turns.** Each accepted distinct throw during play starts an inferred turn, even if its value is unreadable. A missed or extra throw can change the inferred count. Dice luck uses eligible rolls and their pre-roll board states independently of the inferred turn labels.
- **Recap.** Show useful results within a few minutes of ending the game. A partial recap may use the supported observations available in that window and should show its coverage.
- **Retention.** Once the recap is ready, publish it and the board history as fixed results. Keep only that history and the statistics. Keep any game-night frames, evidence clips, raw observations, and diagnostic traces temporary. Use separate development recordings for repeatable lab tests.

## Automatic feature ladder

| Capability | Information needed | Possible statistics / limits |
| --- | --- | --- |
| Dice and roll episodes | Readable faces plus evidence of distinct rolls | Roll totals, distributions and sequence; no player attribution required |
| Board layout | Terrain/number identification and stable board coordinates | Reference layout and number coverage; no resource inventory implied |
| Visible pieces and robber | Piece type/color/location and changes over time | Visible board progression and modeled production opportunities with explicit assumptions |
| Inferred turns | One accepted gameplay throw per inferred boundary | Live debugging and grouping supported board changes. Active player identity is a separate future capability. |
| Visible transactions / trades (future) | Observable card/object movement plus sufficiently clear identity/context | Some transaction observations; ambiguous or hidden details remain unknown |
| Hidden information | Additional legitimate observable evidence, if any | Exact hands, development cards, final scores or steals cannot simply be assumed from a board view |

Within dice and board work, the implementation order can change after examining development recordings. The first version includes board and robber observation and roll-based turn inference. Trade recognition can follow later.

## First release: who was lucky with the dice?

The first-version scope is live dice and full-board observation feeding a player/color luck comparison. Use the layout, numbers, and each color's settlements and cities as they stood at each eligible roll. Production opportunities can affect multiple colors on one roll, so inferred turns serve the timeline while the calculation uses the roll and board directly.

Proposed starting metric: compare the production opportunities implied by observed dice with their expected value under two fair six-sided dice, conditional on the recorded board footprint at each roll. Retain resource-specific contributions so richer statistics can follow.

Separate dice favorability from robber blocking. One baseline is unblocked potential production for both the observed and expected calculations, with robber-blocked opportunities reported separately when the robber state is known. See the [backend plan](../backend/README.md) for the proposed calculation.

Call the result modeled production opportunity, not verified cards received or net resources in hand. Bank availability, hidden transactions and other unobserved effects can differ. Compare players on a common supported set of rolls and show the sample size; missing observations are acceptable but prevent claiming a complete or unbiased account of the whole game.

Store the initial observed layout and pieces, then supported board changes with location, piece type, observed color, before/after state, time or time interval, and uncertainty. Color-based placement history is useful without knowing whose turn it was or requiring player names. Preserve enough detail to distinguish initial setup, later placements, upgrades, and unresolved changes. Raw visual evidence is temporary for ordinary game nights.

Do not reduce placements to counters such as how many pieces a color has. The spatial and temporal history will support later questions about starting positions, expansion routes, construction timing and interaction with robber/dice observations.

Prefer repeated board-state observation over reliance on a perfect sequence of moves. After an occluded robber move, a later clear view may establish its new location without recovering the exact movement time. Preserve that distinction and continue automatically.

A game can be useful even if the winner, names, final score or an obscured roll remains unknown. Report any facts entered before publication separately from automatic observations.

Acceptance checks:

1. Complete a session with zero required event-level player actions. Count setup actions separately.
2. Label the recording afterward and compare real rolls with logged events. Publish missed, duplicate, incorrect and correctly captured counts.
3. A persistent view never becomes multiple rolls; two genuine rolls with identical values remain distinct.
4. Ambiguity or a sensor outage creates an explicit gap/unresolved interval; it never pauses ordinary play or invents a complete record.
5. Restart or reprocess a development session without duplicate events or loss of corrections.
6. Recompute supported statistics from a development export and obtain the same results. Reload a published game-night recap and board history after clearing temporary inputs and verify they match the published values.
7. Evaluate on independent complete sessions, not only selected successful images.
8. Record initial and later supported board/robber states. After a missed change, reacquire current state without requiring a player correction or fabricating intermediate moves.
9. Measure recognition quality to guide updates. A fixed high event-recall threshold is not an initial release requirement; non-interruption and useful partial results take priority.
10. Associate each eligible roll with supported pre-roll board state. Hand-labelled examples with additions/upgrades produce the expected change in opportunity calculations; uncertain ordering is excluded or marked unknown.
11. Preserve location, type, color, and timing for placements. Use available evidence to distinguish a supported upgrade from two independent pieces at the same site.
12. Validate that luck totals are traceable to rolls, board footprints, and formula versions on development recordings. Preserve formula versions, coverage, and uncertain intervals in the saved game-night results.
13. Show expected and roll-implied production opportunity separately from their difference. A larger productive footprint must not automatically be labelled greater luck.

## Hardware and reuse decisions

**Confirmed game:** base Catan first. **Selected prototype:** existing Logitech 720p USB webcam plus the available PC (option A). PC performance and setup size are not currently limiting constraints; a board is obtainable. **Later deployment paths:** standalone Pi for individuals, and ESP32 camera nodes feeding one shared PC for multi-table venues. See the [hardware roadmap and comparison](../hardware/options.md).

Exact camera/kit models and venue capacity remain undecided until representative footage and runtime measurements exist. Prove the recognition/statistics pipeline on the USB prototype, keep capture adapters replaceable, then validate the Pi and ESP deployment paths against the same image requirements. Do not implement venue-scale management as a prerequisite for a useful first table.

Shared infrastructure can support many games. Each game still needs its own observation definitions, validation and statistics; automatic recognition of arbitrary games is not an assumed capability.

## References

Select the matching edition through the [official CATAN rulebook collection](https://www.catan.com/understand-catan/game-rules). Camera and vision references are linked in the part documents. Feature order, recognition methods and targets here are project proposals.
