# ADR 0001 · Report distinct throw episodes and face readings

**Status** · Accepted

## Context

A camera can provide evidence that a throw happened even when the settled faces are unreadable. Stationary dice may appear in many consecutive frames. Two separate throws can produce the same faces, so a per-frame face reading or a change in total is insufficient to identify a throw.

## Decision

Report evidence of a distinct throw separately from its face readings. Assign one episode identity across frames for a supported throw, and assign a fresh identity to a second throw even if the values match. Keep unreadable faces and ambiguous boundaries unknown.

## Consequences

The observation consumer can count a supported throw while its value remains unknown. Retries carry the same episode identity and capture interval. Test repeated equal throws, resting dice, hand occlusions and capture loss. Score episode detection separately from face recognition.

## Sources

[Tracker purpose](../../AGENTS.md#purpose) · [Dice-tray pipeline](../../vision/PLAN.md#dice-tray-pipeline) · [Vision evaluation](../../vision/PLAN.md#evaluation-and-acceptance-criteria)
