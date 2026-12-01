# Catan Vision visualizer

Start the server from the project root with a local Python that already has Pillow, NumPy and OpenCV. This checkout has a working interpreter in the original environment directory.

```powershell
& .\vision\lab\.venv\Scripts\python.exe -B -m vision.visualizer
```

Open [Catan Vision](http://127.0.0.1:8765/image). The server listens on loopback and keeps development results, their exact input stills, masks and filter settings in `vision/runs/visualizer/`. Set `--workspace`, `--catalog` or `--definitions` to use a separate development workspace.

## Image Processing

Choose a phase and a saved pipeline, then select one or more PNG or JPEG files. The uploader accepts up to 20 MiB and 16 megapixels per image. Standalone runs can read terrain and tentative blue, red and orange pieces without a game reference.

For a game, select three or four players and start a new batch. Process a clear overhead **Setup** photo with the tiles and number tokens in place. Accept one aligned reference, process a separate **Start** photo after every player places two settlements and two roads, then accept a successful Start. Gameplay attempts use that reference and palette. Replacing the reference clears the accepted Start and marks dependent results for replay. Saved attempts and evidence stay available after restart. The active game batch resets when the server restarts.

To check the national fixture sequence, inspect and accept Setup and Start, then inspect Gameplay 1 and 2. Start should report eight buildings, eight roads and four locked colors. The robber should appear on T51, T12 and T23 in order.

## Algorithms

Open a saved result from either processing page. **Find board** shows the actual crop and available locator masks. **Read hex layout** shows tile and number evidence. **Read pieces** shows placement candidates, masks and detector boxes when available. Open **Run provenance and raw evidence** for the definition version, implementation fingerprint, input identities, alignment and unknowns.

Select a pipeline and edit supported options. Keep its ID to save a new version, or enter a new ID to duplicate it. A checkpoint binding can use a local checkpoint registered at launch. The **Experimental filters** section has separate source and reference inputs. Click a photo to sample a pixel, save filtered images or masks as PNGs, and reopen named experiments from the menu.

## Video Processing

Enter the full local recording path and its source offset in seconds. The page starts on decoded frame zero. Seek or step through the clip, mark Setup and Start for a photo game, and run one frame or an inclusive range. Reads before Setup and between the explicit Setup and Start frames use a standalone preview. The persisted result includes the frame index, recording hash, timing estimate and phase markers. Index divided by FPS is an estimate for variable-frame-rate footage. Die-face reading, throw episodes and timed moves are unavailable.

## Dataset

On Video Processing, select **Copy frame to Dataset** to carry over the recording and frame index. Register the physical game and recording, then copy the full frame or enter crop bounds. Choose a model, approve image suitability, and draw or import YOLO boxes. Select **Reviewed empty** to approve a genuine negative. The page shows revisions, foreign revisions available for deliberate import, and any detector suggestions. Export a named version after reviewing images from independent training and validation games. The [catalog guide](../dataset/README.md) lists the same CLI operations.

## Optional local inputs

Use `--number-templates` with a local token template file to see candidate, score and margin. The multi-frame proposal, confirmation and lock workflow stays in [pregame setup](../SNAPSHOT.md#pregame-number-setup). Use `--calibration` to offer a locked file calibration, and `--calibration` with `--player-colors` to offer a saved opening palette with it. Use `--weights` to register an existing trusted Catan-trained checkpoint. The photo detector runs on the board crop in a separate process. The [snapshot CLI](../SNAPSHOT.md) also supports isolated board and tray detection.
