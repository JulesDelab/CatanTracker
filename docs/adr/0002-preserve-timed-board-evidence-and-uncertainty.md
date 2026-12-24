# ADR 0002 · Preserve timed board evidence and uncertainty

**Status** · Accepted

## Context

Camera movement changes pixel coordinates while the board locations remain the same. Hands and capture loss can hide a placement, an upgrade or robber movement. A later clear view may establish the current board while leaving the time of the change uncertain.

## Decision

Report the starting terrain and printed numbers, visible piece types and colors, and robber position at stable tile, intersection and edge IDs. Keep observations on the capture timeline with visibility, uncertainty and evidence references. Retain original observations during processing and use stable identities for retries.

A later supported sighting can update current state. Preserve the preceding gap and the uncertainty about changes within it.

## Consequences

The vision output needs to distinguish current evidence from last-seen state. A hidden upgrade can remain bounded by its sightings even after the city is visible. Capture-time intervals and reference revisions let a downstream consumer associate only supported states with earlier events.

## Sources

[Shared observations and uncertainty](../../AGENTS.md#integrate-through-shared-examples) · [Vision board pipeline](../../vision/PLAN.md#board-pipeline) · [Video inspection](../../vision/visualizer/README.md#video-processing)
