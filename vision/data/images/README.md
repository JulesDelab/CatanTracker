# Vision fixtures

## Screenshot titles

```text
<Phase> | <Video title> | <Game name or ID> | <Video timestamp>
```

| Phase | When to use it | Filename prefix |
| --- | --- | --- |
| Board Setup | The tiles and number tokens are down, before opening placements. | `board-setup` |
| Opening Complete | The frame shows the completed opening layout. Frames around the first throw can serve as opening references while those placements are intact. | `opening-complete` |
| In Play | During play, including the lead-in to the first throw. | `in-play` |

For example, the three titles for one game could be written as follows.

```text
Board Setup | CATAN US National Championship 2026 | game-00h30m29s | 00:30:29
Opening Complete | CATAN US National Championship 2026 | game-00h30m29s | 00:48:02
In Play | CATAN US National Championship 2026 | game-00h30m29s | 01:21:28
```

## Files and log

Save screenshots under `<video>/<game>/<phase-prefix>-<timestamp>.<ext>`, using the timestamp from the video. For example, `us-national-champ-2026/game-00h30m29s/opening-complete-00h48m02s.png`. Include milliseconds when multiple captures share a second, as in `in-play-06h13m58.357s.png`.

Add the title, relative file path, source video title, and video timestamp to the [screenshot log](screenshots.json). Include a source link when available. The screenshot files stay local.

## 2025 final

The screenshot log records the paths, SHA-256 hashes and source timestamps for the three local JPEGs under `championship-2025/final/`.
