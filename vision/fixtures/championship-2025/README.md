# CATAN World Championship 2025 full screenshots

These are three unedited 1265 × 712 browser screenshots of paused 720p playback. The input includes the whole visible scene, including the players, table, and broadcast graphics. The board shifts from the center of the picture to an inset on the right.

| Full screenshot | Source time | What to inspect |
| --- | --- | --- |
| [full-00h50m35s.jpg](full-00h50m35s.jpg) | [50:35](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=3035s) | Early placements on the centered board. |
| [full-01h16m23s.jpg](full-01h16m23s.jpg) | [1:16:23](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=4583s) | Smaller board in the right-hand inset, with two other views on the left. |
| [full-01h41m36s.jpg](full-01h41m36s.jpg) | [1:41:36](https://www.youtube.com/watch?v=rBDWzpjFyjs&t=6096s) | More pieces on the board, with cards and loose pieces around it. |

## Find the board automatically

Open PowerShell in the Catan project root. These commands use the copy of Pillow already installed in this machine's bundled Python. If your usual `python` has Pillow, you can use it in its place.

```powershell
$visionPython = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
$fixtures = 'vision/fixtures/championship-2025'
$runs = 'vision/runs/championship-2025'
& $visionPython vision/snapshot.py --image "$fixtures/full-00h50m35s.jpg" --locate-board --output "$runs/located-early.json"
& $visionPython vision/snapshot.py --image "$fixtures/full-01h16m23s.jpg" --locate-board --output "$runs/located-mid.json"
& $visionPython vision/snapshot.py --image "$fixtures/full-01h41m36s.jpg" --locate-board --output "$runs/located-late.json"
Invoke-Item "$runs/located-mid.html"
```

The command searches the screenshot pixels for a warm-colored region with the board's proportions and blue tabletop visible around its corners. `board_located` means the overlay shows an automatically found rectangle. In the midgame frame the result is `[676, 149, 1015, 466]` in full-image pixels. `board_not_found` means the locator returned no supported rectangle. This baseline is tuned to the championship broadcast's colors and locates the whole board as one region.

## Read the game state

Use the bundled Python variables from above. `--calibration` aligns the full screenshot to the reviewed layout for this game and assigns stable tile, edge and intersection IDs. The terrain types and readable numbers come from that one-time calibration. These captures use `--legacy-piece-colors` to replay the previous detector benchmark. For a new game, use the [opening color setup](../../SNAPSHOT.md#learn-player-colors-from-the-opening).

```powershell
& $visionPython vision/snapshot.py --image "$fixtures/full-01h16m23s.jpg" --locate-board --calibration "$fixtures/board-calibration.json" --legacy-piece-colors --output "$runs/game-mid.json"
Invoke-Item "$runs/game-mid.html"
```

The overlay opens with a zoomed, numbered board. Use **Show full frame** to see the uncropped source. The JSON includes `board_snapshot` with tile numbers and terrain, the robber tile ID, candidate roads and buildings, and coverage. The color reader can miss pieces or propose extra ones. A building's type remains unknown when the image cannot distinguish settlement from city. Unlisted locations and white pieces are unresolved with this reader.

The visually reviewed midgame result contains 19 terrain tiles, 15 legible number tokens, three unreadable tokens, and one desert without a token. The robber is on `T35`, the rightmost pasture with number 5. The review marks 12 visible colored roads and 11 visible colored buildings. The aligned-edge recheck finds 9 of those roads, up from 7, with no extra road candidates in this frame. The building reader finds all 11 reviewed locations and one additional unconfirmed orange candidate. These screenshots show gameplay and use the legacy calibration. The empty-edge comparison needs a [pregame setup capture](../../SNAPSHOT.md#pregame-number-setup).

```powershell
& $visionPython vision/snapshot.py --image "$fixtures/full-01h16m23s.jpg" --locate-board --calibration "$fixtures/board-calibration.json" --legacy-piece-colors --review "$fixtures/mid-review.json" --output "$runs/game-mid-reviewed.json"
Invoke-Item "$runs/game-mid-reviewed.html"
```

The review applies only to the exact midgame image, checked by a SHA-256 hash. Its output retains the automatic candidates under `automatic_observations`. Omit `--review` when reading the other screenshots. The same calibration supports all three views of this game.

Run `vision/refresh_championship.py` with the bundled Python to refresh the managed reports and road comparison together. It verifies all four snapshots before replacing the previous results.

## Run the detector on a full screenshot

Individual object boxes require Ultralytics, PyTorch, OpenCV, and a local `.pt` checkpoint trained on the lab's Catan classes. `--board 0 0 1265 712` gives that model the whole image. Running this manual-region command without `--weights` produces `preview_only`. [Catan class definitions](../../dataset/ANNOTATION.md)

```powershell
$weights = 'C:/path/to/catan-best.pt'
python vision/snapshot.py --image "$fixtures/full-01h16m23s.jpg" --board 0 0 1265 712 --weights "$weights" --output "$runs/full-mid-detections.json"
Invoke-Item "$runs/full-mid-detections.html"
```

Check whether the model finds pieces and tiles on the board and count missed and incorrect boxes. Flag detections on cards, graphics, and loose pieces off the board when judging usefulness for the tracker. The output consists of object boxes in full-image coordinates. Assigning pieces to stable tile, edge or intersection IDs requires grid calibration.

To compare against a tighter crop, use the board bounds from the locator as the `--board` rectangle on the same full image. This gives objects more pixels at a fixed model input size and lets you compare missed or extra detections without saving another copy of the frame.

These are same-game visual checks. Their lab source is `catan-world-2025`. If they are imported into the dataset, keep them in that source's train split.
