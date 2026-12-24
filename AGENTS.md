# Catan Tracker

## Purpose

Build a companion for physical Catan that makes game nights more enjoyable. Start a session, play normally, and see useful statistics afterward. The first recap should show how the dice favored each color given the board positions it held when the dice were rolled.

- Start with base Catan and one table. Automatically observe distinct dice rolls and the full board, including terrain and numbers, piece placements and upgrades, and robber position and movement.
- Use a dice tray and allow time for alignment and calibration before play. Process the camera feed live once play begins. Capture and recognition continue without roll entry, turn buttons, routine confirmations, or an open frontend.
- Each accepted gameplay throw starts one inferred turn. Label it as inferred and keep player identity unknown unless supported. Use rolls and pre-roll board state directly for dice-luck statistics.
- Show live detection and turn status for debugging. Deliver the recap within a few minutes after the game, publish it and the timed board history as fixed results, and clear temporary evidence and diagnostic data. Use separate development recordings for repeatable vision evaluation.
- Catanatron is out of scope for now. Keep tracker code and dependencies independent of `catanatron/`.

## Develop in parallel

Use the [project plan](docs/project-plan.md) to coordinate work, decide when to integrate, and record decisions that affect multiple components. Keep `hardware/`, `vision/`, `backend/`, and `frontend/` runnable or verifiable on their own. Document each component's inputs, outputs, and local verification steps in its folder.

| Workstream | Owns | Independent starting point |
| --- | --- | --- |
| Hardware | Camera, mounting, lighting, dice area, and live capture | Try the Logitech 720p webcam and tray. Supply timestamped frames and capture-health updates. Use development clips to verify readability and occlusion. |
| Vision | Live board and dice recognition, evidence, and uncertainty | Use clips and reviewed labels to develop detection, then stream observations from the live feed. Check repeated values, stationary dice, occlusion, and board reacquisition. |
| Backend | Live interpretation, roll-based turn boundaries, history, and statistics | Use hand-checked fixtures to verify turn deduplication, roll-to-board association, and dice luck. |
| Frontend | Setup, live diagnostics, and recap | Build against synthetic backend updates. Show the inferred turn, latest roll, gaps and lag during play, and dice-luck statistics afterward. |

## Integrate through shared examples

- Document the handoffs when a second component needs them. Hardware supplies live frames and capture timing. Vision supplies observations and quality signals on the session timeline. The backend publishes derived events, inferred turns, diagnostic status, and statistics.
- Share a small, replayable fixture with an initial board, rolls, a placement or upgrade, a robber change, and an observation gap. Use stable session and board-location identifiers, capture-time intervals, and evidence references. Update affected producers, consumers, and fixtures together when the contract changes.
- Preserve uncertainty in the saved history. Keep original observations during processing and in development fixtures for retry and reprocessing checks. Keep corrections traceable and deduplicate retries and repeated detections. A later clear frame can establish the current board even when the time of a change remains unknown.
- For the first dice-luck metric, compare the opportunity implied by eligible rolls with the fair-dice expectation for each color's supported pre-roll footprint. Use a common set of eligible rolls across colors. Show modeled production opportunity and any robber blocking separately. Leave unobserved card holdings unknown.
- For the first end-to-end check, run a staged tabletop sequence from the live camera through recognition, inferred turns, diagnostics, and the recap. Check against a hand-verified sample and report latency, missed, duplicate, and incorrect events alongside coverage. Verify that ordinary play required zero event-level input.

## Planning references

Treat proposed tools and deployment options as experiments. Let representative tabletop recordings drive camera and model choices.

- [Vision workflow](vision/README.md), [visualizer guide](vision/visualizer/README.md) and [vision implementation plan](vision/PLAN.md). Use locally available inputs and defer downloading packages, checkpoints, and footage.
- [Hardware and electrical plan](hardware/README.md) and [hardware options](hardware/options.md)
- [Backend plan](backend/README.md)
- [Frontend plan](frontend/README.md)
