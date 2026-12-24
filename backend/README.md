# Backend plan

## Responsibility

Backend implementation is pending. Start by creating the shared fixture and checking the inferred turns and dice-luck totals by hand. [Project integration plan](../docs/project-plan.md#parallel-work-and-integration)

Interpret observations live, maintain an evidence-backed board history, and calculate player/color dice luck. Publish supported events, inferred turns, and diagnostic status as observations arrive. Capture and interpretation continue when the frontend is closed.

The product requirement is zero required event-level input during ordinary play. Manual input is optional correction or development scaffolding. See the [overall plan](../docs/project-plan.md).

Initial inputs are live dice and full-board observations, including piece placements, upgrades, and robber changes. Use accepted throws to infer turn boundaries and use observed colors for production footprints. Leave active player identity unknown and keep trade modeling deferred.

## Proposed shape and build order

Start with a local service and a file-backed database such as SQLite. Python is a practical candidate for service/vision integration; exact libraries and versions remain undecided. Keep capture/vision work outside ordinary request handlers.

The selected prototype is one USB camera and computer. Keep one processing/statistics engine with replaceable capture inputs so it can later run on a standalone Pi for an individual or on a shared PC receiving ESP camera streams from multiple venue tables. These deployment targets do not require a distributed backend in the prototype.

Current prototype resources are an existing Logitech 720p webcam and ample PC performance according to the user. Backend luck fixtures and persistence can start without waiting for new hardware; camera image quality remains a separate validation task. Constrained Pi/ESP deployment optimization belongs to the later branches.

| Step | Build | Evidence of completion |
| --- | --- | --- |
| B1 | Shared spatial references, observation and event examples, and diagnostic status | A fixture covers initial pieces, repeated dice values, inferred turns, placement changes, robber changes, and gaps |
| B2 | Session lifecycle, live ingestion, and processing lag | Observations arrive during play with stable IDs and capture timestamps |
| B3 | Automatic event admission, inferred turns, board snapshots, and uncertainty | Accepted throws and corresponding inferred boundaries appear live. Gaps remain visible as later observations arrive. |
| B4 | Idempotency, capture recovery, correction revisions and deterministic reprocessing | A retry/restart/replay does not duplicate events or erase human corrections |
| B5 | Roll-to-board association, expected/roll-implied production opportunity, luck comparison and export | Hand-calculated fixtures and development export/rebuild reproduce the statistics and excluded intervals |
| B6 | Live end-to-end integration and recap publication | The diagnostic view updates during play and the recap publishes within a few minutes of stopping |
| B7 | More statistics, optional replay, richer profiles and future extensions | Reuse retained placement history without replacing shared storage |

## Keep three kinds of information separate

1. **Observations:** what a detector saw, when, where, with what evidence and quality. Preserve competing readings when relevant.
2. **Interpreted events:** the backend's current conclusion, such as one physical roll with a particular pair of faces.
3. **Uncertainty and capture gaps:** ambiguous values, unknown attribution, disputed timing, or intervals without usable observation.

An admission policy decides which observations support an automatically recorded event. It uses validated detector behavior, temporal evidence and consistency checks; an arbitrary model score is not sufficient by itself. Policy and detector versions must be stored so a later analysis can explain a decision.

Keep human-supplied facts distinguishable from automatic ones. A rule-compatible interpretation is not proof an unseen action occurred.

## Data used during processing

Use a bounded buffer for recent evidence and diagnostic traces. Keep interpreted rolls and board observations available while the session is in progress so late evidence can update the draft. Save the recap and board history before clearing temporary inputs. Keep both published results fixed and able to load independently. Retain only the board history and statistics, including coverage and formula version. Use separate development fixtures for replay and reprocessing tests.

| Record | Contents |
| --- | --- |
| Player / membership | Stable ID, optional name, match color/seat mapping and mapping provenance; unknown identity is permitted |
| Session | ID, game/profile version, edition/variants, capture configuration, start/end, capture state |
| Capture stream | Stable stream/capture ID, media manifest, time mapping, camera configuration, health intervals and processing cursor |
| Observation | Detector/version, capture/frame interval, observed objects/values, coordinates, quality, evidence references |
| Episode | Stable identity for a distinct physical occurrence, interval, related observations, interpretation status |
| Event | Stable ID, episode reference, event type, effective time/interval, payload, optional player/turn, provenance and evidence |
| Inferred turn | Stable ID derived from the accepted throw, capture-time boundary or interval, provisional sequence number, and inference provenance |
| Board-state snapshot | Stable spatial references, observed layout/pieces/robber, per-component observation time and known/unknown status |
| Placement/change record | Stable edge/vertex or other profile location ID, piece type/color, before/after state, observation/transition interval, provenance and evidence |
| Revision | Event ID, revision number, revised values/attribution/status, source, reason, recorded time and analysis version |
| Unresolved interval | Evidence, possible interpretations if useful, affected statistics and resolution state |

Use capture-time intervals and explicit clock mappings for the game timeline. Track ingestion and revision order for diagnostics. Reconcile late observations at their capture times and preserve ambiguous ordering. Expose capture gaps, recognition uncertainty, and backlog separately so the live view can show where a delay or omission arose.

Keep raw observations and prior revisions while reprocessing temporary inputs or a development fixture. Reconcile each new detector interpretation with existing episodes and corrections so retries avoid duplication or silently losing a human edit.

For the future venue path, associate captures with stable device/table IDs and separate sessions. Scope deduplication, processing cursors, uncertainty and statistics to the correct session/stream. One device reconnect or frame-delivery delay must not attach observations to another table's game. Add scheduling and capacity tests when introducing a second simultaneous table; do not assume the current single-table compute estimate applies to an entire venue.

## Initial vocabulary

- `dice.rolled`: an accepted throw with faces or total when readable. A supported throw with unreadable values keeps its values unknown.
- `board.observed`: a snapshot or proposed board-state change with coordinates and evidence; richer interpretation follows later.
- `piece.placement_observed`: location, type, color, evidence and time/interval of a supported addition, including whether it belongs to initial setup when known.
- `piece.upgrade_observed`: supported before/after types at the same location, with shared evidence and interval; unresolved alternatives remain observations rather than falsely precise events.
- `robber.position_observed`: tile/spatial location, observation time and evidence; a supported change can have an uncertain transition interval.
- `turn.inferred`: one provisional boundary per accepted gameplay throw, with the source throw ID and capture-time interval.
- `score.observed` / `score.reported`: distinguish a supported visible observation from a person's optional report.
- `note.added`: optional annotation.
- Session start/stop and capture-health records: recording boundaries are not proof that gameplay began/ended at exactly those moments.

The Catan dice validator accepts two faces from 1 through 6, or a total-only reading from 2 through 12. Compute totals from known faces and reject contradictory payloads. Never reconstruct individual faces from a total. Per-die statistics exclude total-only observations.

Start with explicit session start/stop as a setup option to evaluate. Automatic game-boundary recognition can reduce setup later; do not mistake a quiet interval for a reliably identified game ending or winner.

## Automatic episode lifecycle

Use ordinary dice in a designated tray. Episode observations should include their capture region and admission evidence. A fresh throw in that region is the working convention for a game roll. Leave ambiguous handling unresolved.

1. Vision detects evidence of a new physical roll episode and supplies a stable episode identity with its capture-time interval.
2. The backend stores observations idempotently. Repeated frames and retries belong to the same episode.
3. Once evidence supports a distinct gameplay throw, admit it and start one inferred turn at the capture time of the throw. Keep an interval if the exact start is unknown. The turn can exist while the dice value is unknown. Setup throws and unresolved episode boundaries do not advance the count.
4. Add readable faces or totals when supported. Leave unreadable values unknown and exclude them from dice-value statistics until resolved.
5. Apply late evidence or an optional pre-publication correction to the same episode. If draft boundaries change, reconcile the timeline and preserve the history of what was revised.
6. Distinct episodes can have identical values. Values alone are never a deduplication key.

Episode identity must survive transport retries and deterministic replay of the same capture. Persist processing state across restarts and reconcile overlapping processing windows before admitting new events. Retries require stable request/message IDs; restarting a detector with fresh random IDs is not by itself adequate duplicate prevention.

Keep inferred turns provisional. Missed or extra throws can change the count. Use stable throw-derived IDs across retries and reconnects, with sequence numbers for display. Associate board changes with an inferred turn only when timing supports it. Dice luck uses eligible dice totals and pre-roll board state directly, so inferred turn labels and unknown active-player identity leave the calculation unchanged.

## Board state and recovery after misses

Maintain board snapshots alongside the event history. A later reliable snapshot can establish current state even if an intermediate movement was missed. Keep observation timestamps per component; an old robber location must not silently remain a current fact after a relevant gap.

When a later view shows a new robber position, record the supported before/after observations and an uncertain change interval where necessary. Do not fabricate exact movement time or unseen intermediate positions. Newly readable board state can resume state-based statistics without pretending the missing history was recovered.

Statistics depending on the robber, pieces or layout must account for unknown intervals. For example, do not treat a formerly observed robber location as certainly valid for every roll during an obscured movement. Expose incomplete modeled production contributions or omit the unsupported contribution.

Use separate retained development footage to measure recognition improvements. Reprocess or correct an ordinary session only before publication while its inputs are available. Leave unresolved gaps visible in the saved results.

## Placement history and board state for statistics

Use one board history per game. Save the starting layout and pieces, then timestamped changes at stable locations, with occasional snapshots to establish the state after gaps. Group a change under an inferred turn when the timing supports it. Each inferred turn starts with an accepted throw and keeps active player identity unknown in the first version.

Keep piece ownership and action attribution separate. For example, when a blue road appears at edge E12 during inferred turn 17, store the edge, time or interval, road type, owner color, and inferred-turn reference. Leave the actor unknown. Color-based histories can be derived from these shared records. Later player-attributed moves can use a separate actor field when evidence supports it.

Publish the board history with any supported inferred-turn labels on board changes. The detailed throw and turn trace is temporary for an ordinary game night. Use capture times and the supported board state immediately before each eligible roll for dice-luck calculations.

Define stable board-space references for tiles, vertices and edges, separate from camera pixel coordinates. Preserve their geometry in a versioned board configuration so later camera realignment does not make an existing placement appear to move.

Store an initial observed state and subsequent supported snapshots/changes. Pieces already present in the first observed layout belong to that baseline; their exact placement time may be unknown. A new snapshot that first reveals a piece supports an appearance within an interval, not necessarily an exact build time.

Reconstruct state using baseline, interpreted changes and observed checkpoints. Checkpoints anchor the current supported state after a gap. Keep unobserved intervals and stale component observations visible to the caller. Do not fill an unknown sequence with imaginary moves to make playback smooth.

Use capture time and observation sequence to associate each roll with its pre-roll board. If several changes occurred under one obstruction, preserve their common interval and unknown internal order. Exclude a roll from the common comparison if an overlapping placement or upgrade leaves any color's production footprint uncertain. The fair-dice expectation depends on that footprint across all possible totals.

Keep recent raw observations and evidence alongside draft events while they are available. Protect human corrections during reprocessing. Start with straightforward state reconstruction from baseline and checkpoints for each roll. The saved board history can support a later board-only replay.

Placement history records color independently of personal identity. A later optional color-to-player mapping can support analysis without changing the original spatial observations. Counts, heatmaps and trends must be derived from records rather than replacing them.

## Proposed interfaces

Route names are planning examples, not implemented APIs.

| Operation | Proposed interface |
| --- | --- |
| Profiles and sessions | `GET /game-profiles`, `POST /sessions`, `GET /sessions/{id}` |
| Session capture status/start/stop | `GET /sessions/{id}/capture-status`, `POST /sessions/{id}/capture-actions` |
| Automatic observations | `POST /sessions/{id}/observations` with stable stream/episode/message references |
| Interpreted events and statistics | `GET /sessions/{id}/events`, `GET /sessions/{id}/stats` |
| Live diagnostics | Incremental session updates with recent throws, inferred turns, board changes, gaps, and processing lag |
| Luck statistics with coverage | `GET /sessions/{id}/stats/luck` including expected, observed-implied, differences, resource contributions and usable-roll counts |
| Evidence timeline / board configuration | `GET /sessions/{id}/timeline`, `GET /sessions/{id}/board` |
| Supported state at time | `GET /sessions/{id}/state?at={capture_time}&analysis={version}` including uncertainty and source references |
| Uncertainty/review queue | `GET /sessions/{id}/unresolved` |
| Optional pre-publication resolution/correction | `POST /sessions/{id}/resolutions`, `POST /events/{id}/revisions` |
| Temporary evidence | `GET /evidence/{id}` while source media is available |
| Structured export | `GET /sessions/{id}/export` returns only published history and statistics for a finalized game-night session |

Mutations carry stable request IDs. Repeating identical requests returns the original result. Return an explicit conflict for conflicting reuse or stale corrections. Reject new corrections and observations once the recap and history are published. Finalization proceeds without requiring review.

## Statistics, confidence and validation

The recap compares dice luck across colors with expected and roll-implied production opportunity, dice totals, and usable sample size. Infer turns for the live timeline and keep them out of the dice-luck formula. More statistics can follow, including resource-specific breakdowns and multi-game analysis.

### Proposed first dice-luck calculation

This is a proposed transparent starting metric, not a user-approved final luck score. Use one base-game profile and version the formula.

For each eligible roll t and color c, define g(c,t,s) as potential production units from that color's recorded settlements/cities if the dice total were s, using the supported board footprint immediately before that roll. Initially ignore robber blocking and bank supply in g so this measures dice favorability separately from other effects. Keep the resource type of each contribution.

For the base-game model, settlement/city weights are 1/2, production follows adjacent terrain numbers, and 7 produces no terrain yield. Use probabilities for totals 2 through 12 of [1,2,3,4,5,6,5,4,3,2,1] / 36 under the explicit two-independent-fair-dice assumption. Rule reference: [official base-game rules and almanac](https://www.catan.com/sites/default/files/2021-06/catan_base_rules_2020_200707.pdf); adapt validation to the actual edition/variant before implementation.

- Expected opportunity E(c) = sum over eligible rolls t of sum over totals s of P(s) * g(c,t,s).
- Roll-implied opportunity O(c) = sum over the same rolls t of g(c,t,observed_total_t).
- Dice-luck difference L(c) = O(c) - E(c).

Show E, O, L and the sample size together. L compares the rolls to that color's recorded footprint rather than rewarding a color merely for owning more productive buildings. This is a descriptive benchmark conditional on the observed board path, not a causal separation of skill and luck or a claim about overall player quality.

Start with raw differences. A relative difference can follow if clearly labelled and suppressed when expectation is zero or too small to be meaningful. Do not present raw differences as a calibrated probability, significance level or universal luck ranking; a normalized comparison needs its own variance model and validation.

For cross-color comparison, use a common set of rolls whose dice and relevant footprints are supported for every included color. If one color's yield is unknown for a roll, exclude it from that common comparison. Resource detail or individual views may use other subsets only with explicit denominators. Missing events may bias the sample: call the result luck on the captured eligible rolls, not measured luck for unobserved play.

Calculate robber-blocked opportunity separately where its pre-roll location is known. A robber move caused by an observed 7 applies afterward, not retroactively. Keep uncertainty from overlapping changes and rolls. Subtracting observed blocking from potential opportunity gives a modeled unblocked yield, not proof of actual cards drawn; bank shortages and unobserved actions remain outside this model. A robber-adjusted expectation could be added as a separately labelled metric later.

Validation fixtures must include a known fixed layout, equal distributions with different footprints, favorable/unfavorable rolls, multiple buildings touching one hex, a new settlement, a city upgrade, a robber change, unknown change timing, omitted rolls and duplicated observations. Recompute expected and observed values over the same eligible set after any correction.

Display observed, modeled and optionally reported facts separately. For example, observed dice and board state may support modeled production opportunities under stated assumptions; they do not reveal exact hidden hands or trades.

State the denominator behind coverage. Ground truth is available in labelled evaluation recordings; during live use, undetected events may be unknowable. Do not present an internal detector score or an estimated gap count as measured live accuracy.

Validate that repeated readings of one throw produce one inferred turn and two distinct throws with equal results produce two. Exercise unreadable values, capture gaps, late evidence, and reconnects. Verify that live diagnostics distinguish delayed and dropped observations, that changing only turn labels leaves dice luck unchanged, and that the published recap reloads after temporary evidence is cleared. Use development fixtures to test deterministic reprocessing.

## Deferred

Cloud accounts, a universal rules engine and exact hidden-state reconstruction. Broader automatic Catan tracking remains a product goal, introduced as its observation sources become reliable. Adding a second game requires game-specific validation and inference, not only another label in the UI.
