# Single-frame vision check

Run the still-image board pipeline with Pillow and NumPy. It finds the board, projects the base-game grid, reads the terrain, and looks for roads, buildings, and the robber on that grid.

```powershell
python vision/snapshot.py --image frame.png --output vision/runs/frame.json
```

The JSON includes `board_layout` and `board_snapshot`. The sibling HTML overlay shows the projected hexes, robber candidate, and any pieces supported by a learned player palette. Use `--read-pieces` when supplying `--board LEFT TOP RIGHT BOTTOM` or explicitly choosing `--locate-board`. Add `--locate-tray` to look for the red dice tray in the same still. Printed numbers and building types without additional evidence stay unknown.

## Region checks

Use `--locate-board --locate-tray` on an uncropped overhead PNG or JPEG with Pillow installed. The finder looks for the blue water border surrounding the tile center and for a compact red tray outside the board. A tray with a visible red rim can be found when it is empty. For the championship footage the board finder can also locate the tile center against the blue table. See the [uncropped board fixtures](fixtures/championship-2025/README.md).

```powershell
python vision/snapshot.py --image frame.png --locate-board --locate-tray --output vision/runs/frame.json
```

The report includes one box per found region under `zones`. A missed region is absent, and the locator reports board and tray misses independently. In Python, `vision.frame.locator.locate_regions(image_bytes)` returns the frame size and `board` and `tray` boxes, using `None` for a miss.

Add `--calibration` to turn a matched board into a game snapshot with the calibrated tile layout and a robber estimate. Add `--player-colors` for colored placement candidates. This mode uses Pillow and NumPy. It aligns the current board with a reference specific to that physical board arrangement. [Championship game snapshot example](fixtures/championship-2025/README.md#read-the-game-state)

For learned object detection across the whole image, set `--board` to the full image extent and supply a local Catan-trained checkpoint with `--weights`.

Use an unscaled overhead camera frame that includes the whole board and tray. The boxes use `left top right bottom` in pixels from the top-left of the original frame. The right and bottom bounds are exclusive. For a manual comparison, supply two non-overlapping rectangles.

Run from the project root and replace the example coordinates with the bounds for your frame.

```powershell
python vision/snapshot.py --image frame.png --board 50 40 880 690 --tray 920 240 1250 620 --output vision/runs/frame-manual.json
```

Open the sibling HTML report for crop outlines and a frame-bounds check. Its JSON leaves object detections unset.

Add `--weights PATH_TO_CATAN_CHECKPOINT.pt` to run the lab's local detector. It requires an existing Ultralytics, PyTorch and OpenCV runtime and a checkpoint with the [Catan class mapping](dataset/ANNOTATION.md). The command loads the model once and runs it on each native crop with the appropriate classes. Both outputs show boxes in full-frame coordinates with their unreviewed class and score. CPU is the default. Use `--device 0` on a compatible CUDA runtime.

Compare the overlay with the physical scene. Count correct, missed and wrong objects. Check if a person can read the pips and number tokens and distinguish pieces from the original pixels. Box localization comes first. Stable tile, edge and intersection IDs, terrain, player colors, printed values and throw timing need additional readers or calibration.

## Automatic hex attribution

Give the reader a PNG or JPEG with all 19 land hexes and their outer edges in a near-overhead view. The command finds the board in a full frame and also accepts an existing crop. Some visible border or table around the tiles helps distinguish the land outline.

```powershell
python vision/snapshot.py --image board-crop.png --read-hexes --output vision/runs/hex-layout.json
```

Open the sibling HTML file to see each projected hex and terrain label on the crop. Pass `--board LEFT TOP RIGHT BOTTOM` to use a specific region. In Python, call `vision.board.layout.terrain.read_hex_layout(image_bytes)` with crop bytes or pass a full frame and its crop bounds.

The report's `board_layout` contains tile IDs, centers, six-corner polygons, edges, and intersections in input image pixels. Possible terrain labels are fields, forest, pasture, hills, mountains, and desert. With fewer than four agreeing regions, `terrain` is null. The `supporting_sectors` count ranges from zero to six. If the outline fit fails, `status` is `alignment_failed` and the tile list is empty. An accepted fit uses the five rows nearest horizontal to assign IDs from top to bottom and left to right. For stable IDs across views of the same game, keep the crop orientation consistent.

The reader chooses a color palette from the terrain samples across the board, then classifies individual hexes. The physical checks cover three 2025 World Championship stills and four 2026 US National Championship stills. The pregame number setup below reads printed numbers.

## Pregame number setup

Capture at least three uncropped overhead stills after laying out the tiles and tokens and before placing the robber or player pieces. Keep the camera fixed and the board clear. The setup tool uses Pillow and NumPy. In this workspace the bundled Python has both.

```powershell
$visionPython = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
$setupInputs = 'vision/samples/logitech-setup'
$setupRun = 'vision/runs/setup'
```

Use the [calibration fixture shape](fixtures/championship-2025/board-calibration.json) to describe your own board's reference image, bounds, 19 tile centers and terrain in row order. Record numbers as `null` for a geometry-only file. The reference image and setup must have the same physical layout. When framing changes, `--locate-board` can find the blue-bordered board. With fixed framing the command uses the saved bounds.

For a new physical set, label at least one clear example of each printed number on a development capture. Give each label by tile ID and rotate the token upright if necessary. A label such as `{"T11":{"number":8,"upright_degrees":90}}` describes one tile in a larger label file. Keep the template capture separate from the capture used to evaluate the reader.

```powershell
& $visionPython vision/setup_board.py templates --geometry "$setupInputs/geometry.json" --frame "$setupInputs/template.png" --labels "$setupInputs/template-labels.json" --output "$setupRun/templates.json"
& $visionPython vision/setup_board.py resolve --geometry "$setupInputs/geometry.json" --templates "$setupRun/templates.json" --frame "$setupInputs/setup-1.png" --frame "$setupInputs/setup-2.png" --frame "$setupInputs/setup-3.png" --output "$setupRun/calibration.json"
```

The resolver compares rotated digit shapes and checks the dots beneath the digit. It assigns all 18 tokens together using the exact base-game inventory. A confident agreement across three distinct frames locks the map and saves an empty-board image beside `calibration.json`. Duplicate captures do not count toward agreement.

If the resolver prints `needs_review` and exits with code 2, open `calibration.proposal.html`. It lists proposed numbers, the highest-ranked alternatives, and tiles to check. Pass more clear frames by repeating `--frame`. For a one-time confirmation, copy `calibration.proposal.json` to a separate file, check and if needed correct every entry in `numbers`, and rerun with the same frame set plus `--confirm PATH_TO_COPY.json`. The setup ID and exact token counts are checked. A tentative retry preserves the previous locked calibration.

## Learn player colors from the opening

Use the locked calibration above and keep the same camera framing. Once all players have placed two settlements and their two roads, capture a clear frame of the full board. The reader uses the empty-board reference to find the new pieces and measures each color on both settlements and both matching roads. Set the player count to `3` or `4` so the reader can tell when the opening is complete.

```powershell
& $visionPython vision/snapshot.py --image opening.png --board 50 40 880 690 --calibration "$setupRun/calibration.json" --learn-player-colors 4 --player-colors "$setupRun/players.json" --output "$setupRun/opening.json"
& $visionPython vision/snapshot.py --image play.png --board 50 40 880 690 --calibration "$setupRun/calibration.json" --player-colors "$setupRun/players.json" --history-frame previous.png --output "$setupRun/play.json"
```

Use the current frame's board bounds for `--board`. `player_color_status` is `awaiting_opening` until all pairs and their colors are supported and `locked` afterward. Retry with a clearer opening frame if the status stays pending. Each game needs its own palette path. The saved file is bound to the locked board calibration and reused as-is during play. Base-game blue, orange, red, and white are supported. Unresolved samples leave locations unknown.

Each optional `--history-frame` supplies an earlier view of the same game. The snapshot uses the empty edge under each road to check for a matching color and shape. A matching earlier frame corroborates a road that is visible in the current frame.

The local inspector can learn and reuse the same palette across uploads. [Inspector setup](visualizer/README.md)

## Distinguish cities from settlements

After a building has been located at an intersection, the snapshot can assign its type from a physical silhouette template or a Catan detector box. The report lists cities, settlements and untyped buildings separately. A close silhouette match, a clipped piece or conflicting type evidence can leave the building untyped. A visually reviewed type remains authoritative in the reviewed report.

For the local template route, place one known settlement and one known city on clear intersections. Start with one of each in the same capture and add more examples at different orientations or in different colors. Use full-resolution frames from the same physical Catan set and camera view. Leave space around the pieces in the template frames so their outlines can be isolated. Record each sample in a JSON file alongside the source images. `frame_xy` is the building center in image pixels. `tile_width` is the typical horizontal distance between neighboring tile centers in that same image.

```json
{
  "schema_version": 1,
  "samples": [
    {"image": "pieces.png", "type": "settlement", "color": "blue", "frame_xy": [360, 210], "tile_width": 64},
    {"image": "pieces.png", "type": "city", "color": "orange", "frame_xy": [620, 410], "tile_width": 64}
  ]
}
```

Use your measured coordinates and add `--building-templates PATH_TO_TEMPLATES.json` to a snapshot command that reads pieces. Use samples of the participating colors captured in the same lighting as the opening palette. The target frame may use a different scale as long as its board can be aligned. The current championship images do not include trusted type labels for a template bank.

For the learned route, add `--weights PATH_TO_CATAN_CHECKPOINT.pt` to the still-image board command. The model's existing city and settlement classes can label colored building candidates when a sufficiently confident box maps to a single intersection. If both routes are enabled, conflicting types stay unresolved. In JSON, `type_evidence` records the source of a supported type.

## Refresh replay outputs

```powershell
& $visionPython vision/refresh_championship.py
```

This stages all four championship reports with `--legacy-piece-colors` to reproduce the historical development baseline. It checks their board and robber results before replacing the previous managed set. Generated files are ignored under `vision/runs/`. The manifest records the pipeline and report versions. JSON reports include input hashes. The refresh removes superseded managed outputs for this replay and keeps source fixtures and unrelated files.

## Proposed live split

The [vision plan](README.md#first-implementation-from-one-camera) defines the proposed board and dice-tray pipelines, how they share capture timing, and when to use a model as a second pass. The commands above exercise the still-image parts of that plan.
