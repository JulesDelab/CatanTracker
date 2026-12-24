# Frontend plan

## Responsibility

Product frontend implementation is pending. Start with synthetic session updates for setup, live diagnostics and the recap. The local visualizer is the development interface for inspecting recognition. [Project integration plan](../docs/project-plan.md#parallel-work-and-integration) · [Visualizer guide](../vision/visualizer/README.md)

Let players start a live session, play normally, and see who was lucky with the dice afterward. Keep roll entry, turn selection, announcements, and per-event approvals out of ordinary play.

The frontend provides pre-game setup, a live diagnostic view, the recap, and optional pre-publication correction. Capture and processing continue when the browser is closed. See the [overall plan](../docs/project-plan.md) and [backend contract](../backend/README.md).

Show inferred turn numbers and recent detections during play. Compare dice luck by color in the recap using supported dice and board observations. Show expected and roll-implied production opportunities, their difference, and sample coverage.

## Proposed form

A responsive local web application on an existing phone, tablet or computer. Capture continues with the browser closed. One person can manage setup or optional corrections; spectators can view the recap if wanted.

The prototype targets one USB-camera table. Later, the same statistics UI can be served by an individual's standalone Pi or a shared PC for a venue. A venue extension must clearly select/display the table and game and keep each history separate; a multi-table management dashboard is not required for the first prototype.

Do not design a permanently attended recording station by default. Dedicated displays or physical controls should reduce effort, not create a new gameplay ritual.

## Build order

| Step | Deliverable | Evidence |
| --- | --- | --- |
| F1 | Sketch setup, live diagnostics, and the recap | Players can ignore the screen during normal turns |
| F2 | Minimal start/resume/stop and saved setup choices | Count and time setup actions; establish the smallest acceptable setup |
| F3 | Luck view with known fixtures: color cards/bars, expected/observed-implied comparison and dice distribution | Communicate luck relative to each footprint, not merely total production |
| F4 | Connect live detections, inferred turns, and diagnostic reasons | The latest events, gaps, and processing lag are visible during play |
| F5 | Optional pre-publication resolution and correction | Resolve an ambiguity while temporary inputs are available and recompute the draft recap |
| F6 | Recovery, presentation modes and real-game refinement | No required prompts during ordinary play, disconnections or low-confidence observations |
| F7 | More statistics, group trends, optional replay and other game profiles | Reuse saved observations without changing the primary passive statistics experience |

A small manual-entry form can exist for developer fixtures and optional rescue. It is not the primary play flow or the first product's success criterion.

## Main experiences

### Pre-game setup

Reuse a saved table configuration when possible. Let players choose a game, verify their setup, and optionally map names to colors before starting. Group-level statistics are available with color alone.

Allow time before play to align the camera, use the preview to check the board and dice tray, and verify the starting board layout if useful. Record how long setup takes during tabletop trials.

### During play

Provide a passive live diagnostic view. Show the latest accepted throw, its dice value when known, the current inferred turn number, and recent board changes. Label the turn as inferred. Show a short timeline of timestamped detections and gaps so someone watching can see where the tracker diverged from play.

On the timeline, show the reported reason for a gap or delay when available, such as a camera interruption, blocked view, unreadable dice, or processing backlog. A developer can inspect recent evidence while it is available. Keep capture automatic and the screen optional.

At session end, show finalization status while the last observations are resolved. Publish a useful recap within a few minutes. Live charts can follow once the diagnostic view is working.

### Dice-luck statistics: the primary view

For each color, show expected production opportunity, roll-implied opportunity and the above/below-expectation difference, alongside a common usable-roll count. Optional names are labels; color identity is sufficient. Show a global dice-total distribution as supporting context rather than treating it alone as an answer to who benefited.

Use clear language such as modeled opportunities from captured rolls. These are not verified cards received or net holdings. Display robber-blocked opportunity separately where known; do not silently count an opponent's robber choice as bad dice luck. Provide an expandable explanation of the proposed metric and the fair-dice assumption.

Indicate excluded rolls and uncertain board intervals. A smaller common sample is acceptable. Use the saved board history and coverage details to explain the recap after temporary media and observations have been cleared.

The raw difference is one proposed measure; pair it with its expectation and sample size. Do not label it a calibrated luck probability or proof of skill. More charts and multi-game analysis follow as the recorded data supports them.

### Optional later replay

The saved layout, placements, and robber history can support a board timeline later. Preserve uncertainty during gaps. Prioritize the luck dashboard for the first release.

A partial recap must be usable without completing a questionnaire. Leave unobserved facts such as the winner or exact final score unknown unless supplied before publication.

### Optional batch review and correction

Group related uncertainties. Use saved board states and coverage to show what is uncertain. In development sessions with retained footage, a relevant clip can help diagnose the gap.

Allow review while the draft recap is processing and publish on time even if nobody reviews it. After publication, show the recap and board history as read-only. Missed events can remain unknown.

Human corrections should clearly affect the appropriate historical point. Protect them during automatic reprocessing and show when a later analysis disagrees.

## Shared state and recovery

- Render backend events and uncertainty; do not keep a separate authoritative history.
- Use stable request IDs for setup and optional edits, and handle stale revisions explicitly.
- Reconnect/reload by fetching current session state. Closing/reopening the browser must not create a new game or restart capture unexpectedly.
- Backend capture and inference continue independently of the frontend.
- Distinguish camera failure, processing backlog, and browser connectivity problems. On reconnect, show the current inferred turn and recent events from the backend.
- Do not promise offline edits until a reconciliation policy exists. Retain unsent optional form contents and make their state visible.
- Manual recovery remains optional; unavailable camera evidence produces gaps rather than a forced recording task for players.

## Validation

Exercise the UI with a sequence of sample updates, then on a live staged session. Verify that repeated readings of one throw keep the same inferred turn, two distinct throws with equal values advance it twice, and camera or processing gaps remain visible. Check that the recap agrees with hand-calculated opportunities and shows sample coverage and separate robber effects. Time live updates and recap publication. Count required actions during normal play.

The primary interaction target is **zero required event-level actions during play**. Count actions honestly, including capture triggers, player selection and confirmation; moving these to a physical button does not remove the burden.

Check responsive layouts, readable evidence, touch controls, keyboard focus and player identification beyond color alone. Exercise browser closure, reconnect, delayed inference, out-of-order observations, correction conflicts and detector reprocessing.

## Deferred

A detailed manual scorekeeping interface, an always-attended control dashboard, elaborate themes, accounts and simultaneous correction editors. Voice announcements are not a default automation solution because requiring players to narrate actions is still input.
