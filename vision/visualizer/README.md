# Catan Tracker Vision Pipeline Inspector

Run from the project root with a local Python that has Pillow and NumPy. The bundled workspace Python includes both.

```powershell
$visionPython = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
& $visionPython -B -m vision.visualizer
```

Open the [local inspector](http://127.0.0.1:8765) and use a PNG or JPEG up to 20 MiB and 16 megapixels. **Inspect a photo** locates the board and reads terrain, the robber, and blue, red, and orange piece candidates. Use a full frame or a crop showing the entire board. Images are processed on your computer. Use `--port` to run another inspector on a separate port.

1. **Find board** shows the full image with the detected board bounds, plus the crop and locator mask.
2. **Read hex layout** shows the projected grid and terrain as a board map or photo overlay. **Tile match** is the number of agreeing color samples out of six. Each sample comes from a wedge of artwork between the center token and the edges. Four wedges must support the same terrain label. Outline agreement measures how well the whole grid fits the board.
3. **Read pieces** shows the robber tile, the palette status, and any road and building candidates with their player-color masks. Single-photo pieces are tentative. An orange stripe needs a nearby orange piece as supporting evidence because the printed artwork can look similar. Game setup can learn colors including white. Unknown building types and unlisted locations stay unknown.

In **Read hex layout** and **Read pieces**, switch the input preview between **Full image** and **Board crop**.

The rebuilt **Map** marks terrain with 🌾 for fields, 🌲 for forest, 🐑 for pasture, 🧱 for hills, 🏔️ for mountains, and 🏜️ for desert. Use **Tile values** to show or hide number tokens. Unknown numbers appear as question marks.

To read numbers from standalone and setup photos, launch with `--number-templates PATH_TO_TEMPLATES_JSON`. Build the file from labeled development photos of the same token print using [pregame number setup](../SNAPSHOT.md#pregame-number-setup). **Number match** shows a digit-shape and pip score and its lead over the second choice. A weak or close result keeps the value unknown and shows its tentative reading. These scores and the tile vote counts are heuristic evidence. The separate pregame resolver can use multiple clear frames and the base-game token inventory to lock a calibration.

## Inspect a game's player colors

1. Choose **3** or **4** under **Players** and select **Start game**.
2. Select **Upload setup photo** and provide a clear overhead view of the full board. Keep the tiles and number tokens in place and the robber and player pieces off the board. Open **Setup reference photo** to view the accepted photo.
3. Select **Upload opening photo** after every player has placed two settlements and two roads. Use a separate overhead image of the same board. The inspector can align a changed crop or zoom when enough of the original tile artwork is visible. It locks the colors once it can verify all the pairs and explains what to retry if it cannot.
4. Use **Upload gameplay photo** whenever you want to inspect the board. **Read pieces** shows the road and building candidates, robber location, and learned masks. Uploads are optional and reuse the same colors.

The game inspector smooths both aligned photos before measuring changes. It uses a 25 × 25 Gaussian kernel with sigma 3.5 px at a 160 px hex width and scales both settings with the board. Player colors are sampled from the original pixels. The robber reader looks for a compact gray change inside a tile and reports **Unknown** when the evidence is ambiguous.

The inspector also measures each player's two opening settlements. In gameplay it trims narrow road pixels, measures the building's rotated bounding box relative to a hex, and compares the size with those opening settlements. A clearly longer footprint supports a city. Ambiguous sizes stay unknown.

The running local server keeps one game in memory across browser refreshes. **Start new game** clears the previous reference and palette, and stopping the server ends the active browser game. Readable setup values and their match evidence carry over to aligned views of that game.

If you already have a [locked calibration with number tokens](../SNAPSHOT.md#pregame-number-setup), the standalone photo inspector also supports loading its saved palette at launch.

```powershell
& $visionPython -B -m vision.visualizer --calibration vision/runs/setup/calibration.json --player-colors vision/runs/setup/players.json
```

The optional **Local board detector** becomes available when the launching interpreter has the local vision runtime and a trusted `.pt` checkpoint is present in `vision/lab/models/` or supplied with `--weights`. It runs on the board crop and can supply evidence for building types. The piece diagnostics show the checkpoint's boxes and confidence scores. Inference reuses the [lab's local-only runtime](../lab/README.md).

```powershell
python -B -m vision.visualizer --weights "C:/path/to/catan-best.pt"
```

For a smoke check without a palette, choose [the midgame fixture](../fixtures/championship-2025/full-01h16m23s.jpg). Verify that 19 terrain tiles are recognized, then open **Read pieces** and check the robber candidate on `T35`. Both **Map** and **Overlay** use the results from the upload.
