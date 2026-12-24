# Catan Vision visualizer

This guide covers the current interface and local verification. The [implementation plan](PLAN.md) tracks remaining UI work, including synchronized historical playback and the live Gameplay workspace. Recognition and capture tasks live in the [vision plan](../PLAN.md).

## Open the visualizer

Open [Images](http://127.0.0.1:8765/image) on the computer running Catan Vision. The same site includes [Video Processing](http://127.0.0.1:8765/video), [Pipelines](http://127.0.0.1:8765/algorithms) and [Dataset](http://127.0.0.1:8765/dataset).

If the page won't load, start the local server. In an editor with Python run configurations, choose **Module**, enter `vision.visualizer`, select the project's `.venv` interpreter and set the working directory to the repository root. Choose **Run**, leave it running and open the address above. If a different port is configured, use the address shown by the server. See [developer setup](#developer-setup) for the terminal alternative.

Use **Images** for a quick sequence and **Video Processing** for recordings. Open **Pipelines** to inspect recognition evidence. Add photos or copied frames to **Dataset** to review them for training.

## Developer entry points

| Change | Start in |
| --- | --- |
| Replay processing and state | [replay.py](replay.py) and [studio.py](studio.py) |
| HTTP endpoints | [routes](routes/__init__.py) and [server.py](server.py) |
| Video seeking and polling | [app.js](web/shared/app.js) |
| Board rendering | [viewer.js](web/shared/viewer.js) and [canvas.js](web/shared/canvas.js) |
| Pipeline previews | [trace.js](web/pipelines/trace.js) |
| Dataset review | [Dataset UI](web/datasets/dataset.js) and [dataset routes](routes/datasets.py) |

Use the [implementation plan](PLAN.md#implementation-order) for task order and acceptance checks. The commands below run existing checks from the repository root.

```powershell
& .\.venv\Scripts\python.exe -B -m unittest vision.tests.test_visualizer
& .\.venv\Scripts\python.exe -B -m unittest vision.tests.test_portable_dataset
```

The HTTP checks require loopback socket access. Use generated fixtures for software checks and the [fresh recording checklist](../PLAN.md#fresh-recording-acceptance) for physical acceptance.

## Image Processing

1. **Board Setup** opens first. Choose three or four players and a clear PNG or JPEG before placements. Include the full blue frame and all 19 land tiles with tokens in place. Each photo can be up to 20 MiB and 16 megapixels. Check the grid and numbers. Preview an alternate orientation if offered. Stop here for a layout check or choose **Accept Board Setup**.
2. **Opening Complete** takes a separate photo after every player has placed two settlements and two roads. Review the detected colors and choose **Accept Opening Complete**.
3. **In Play** accepts one or more photos in selection order. Capture times remain unknown. Use **View sequence** to inspect any result, **Inspect pipeline** for step previews or **Rerun play photos** to rebuild from the accepted opening.

For angled photos, choose **Processing options → Photo Game · Relative colors** before Setup. **Top-down** shows the rectified grid. Switch to **Overlay** to check the original perspective. In Play can use a compatible local checkpoint.

Select a phase to revisit it. Choose another photo or use **Rerun photo** with the selected pipeline. Accepting a new Setup clears the opening and marks later readings for rerun. Select **Opening Complete** to rerun its previous photo, accept it, then rerun the play photos. Replacing only the opening also invalidates the play readings.

**New sequence** or a server restart clears temporary inspections. To retain an example, choose **Copy to Dataset**, open or create a dataset, choose a board setup for numbers or a game for pieces, and select **Add this photo**. This copies the original and its applicable accepted references. **Close result** only hides the preview.

### Check board and tray framing

In **Pipelines → Edit pipelines → Open pipeline library**, choose **Standalone Photo**. Set **Preset** to **find**, choose **auto** for the board region and enable **Find tray**. Give the copy a new ID and name, then choose **Save version or duplicate**. In **Video Processing → Manual inspection**, select that pipeline in **Processing options** and run a full frame. Check the outlines against the blue border and red tray. Tray detection only checks framing.

## Pipelines

Follow **Inspect pipeline** from Images or **Open in Pipelines** from Video. Alternatively, use **Inspect a result → Choose result**. Select a thumbnail to inspect a step.

- Setup shows board location and the hex layout. Relative colors adds rectification and terrain groups.
- Opening shows SIFT matches, alignment, foreground and occlusion, the measured palette, masks and detections.
- In Play shows registration, visibility, masks, optional detector boxes, detections and the tracked board. On rejection, check the match filters and alignment reason. The previous board retains its original observation time.

**Run provenance and raw evidence** shows the options and result details. Historical runs show the evidence available at the time.

Choose **Compare runs** and select a **Board Setup**, its **Opening Complete** result, and an **In Play** result from that pair. The comparison holds the frame, board reference and opening palette constant and varies the foreground threshold. Use the shared stage selector to inspect both sides. For accuracy counts, enter all visible roads, settlements and cities independently by board location and class, one per line (for example `E02 road`). Both runs are saved with their options and review results. The [grid CNN and YOLO comparison](../PLAN.md#grid-based-classification-vs-yolo) is a separate planned experiment.

Choose **Edit pipelines**, open the pipeline library, and select a pipeline to edit its supported options. Keep its ID to save a new version, or enter a new ID to duplicate it. A checkpoint binding can use a local checkpoint registered at launch. Choose **Try filters** to open the source and reference controls. Supply a source and choose or sample a color for a color mask. Change masks require a reference. Save output PNGs or reopen named experiments from the filter library. Reset clears the selected inputs, sampled color, experiment and previews.

## Video Processing

Enter the local recording path and its source offset in seconds. Open the recording, choose three or four players, and select **Start replay here** from a point before any opening pieces are placed. Replay checks frames in recording order. It accepts a usable Setup grid and reference image while individual terrain and number readings can remain unknown. It then confirms player colors from repeated same-color settlement-and-road pairs. When the expected colors are confirmed and their measured ranges are distinct, it fixes the palette and updates the board from subsequent frames. The opening marker records when the palette first locks, which can be before all starting pieces are visible. Building type stays unknown when size or detector evidence is insufficient.

By default, automatic replay uses a small bank of circle-centered digit masks labeled on the 2026 championship development clip. Template scores and margins remain visible in **Read hex layout**. Manual inspections can leave the numbers unknown without a configured bank. See the [recording checklist](../PLAN.md#fresh-recording-acceptance) for physical tests.

**Replay timing** defaults to one check every five recording seconds and two sightings of the same pair to confirm its color. Use real-time pacing to observe lag or accelerated replay to evaluate the same scheduled frames as quickly as processing allows. The server runs the replay while the page is away, and the current tab can reattach on reload. The replay saves its two accepted markers for Dataset and Pipelines and keeps its latest sampled result available for inspection. **Manual inspection** provides single-frame and range tools and lets you choose and review replacement markers.

Results carry the recording hash, frame index, source offset, estimated time and processing latency. On **Alignment unavailable**, the latest accepted board keeps its original timestamp. The diagnostics show occluded locations and their previous supported times. The seek control previews the source frame. In **Manual inspection**, **Run frame** reconstructs context from earlier observations in the current reference revision. Automatic replay shows the latest sampled result. Synchronized historical playback is planned. A newly supported robber tile bounds a change between the last old sighting and the first new sighting. [Playback plan](PLAN.md#implementation-order)

## Dataset

Choose a **Saved dataset** from the dropdown and click **Open dataset**. The visualizer finds datasets in `vision/data/datasets/`. To start a new one, click **Create dataset**, give it a name and choose targets from the Catan dictionary. Pick a compatible format and any attributes, then narrow their allowed values as needed. **Create and open** saves the dataset under that name. For example, select **Settlements** and **Cities** to get bounding boxes or intersection crops. Enable **Player color** to record ownership. For a 6 versus 9 comparison, select **Number tokens**, switch to token crops and keep only those printed values.

**Open dataset** restores the saved choices, class IDs and review history. To bring an existing dataset into the dropdown, close it, copy the [entire folder](../labeling/README.md#portable-datasets) into `vision/data/datasets/`, and reload the page.

Under **Add board images**, number-token datasets use **New board setup** and a setup name; add photos from that layout to the same setup. Piece datasets use **New game** and a game name; add later photos from the same session to that game. Choose **Add images**. Include a clear pre-placement photo for location reviews. The first photo is selected for review. Each image may contain up to 16 megapixels and 20 MiB.

Portable datasets keep numbered photos in `images/` and [labels.csv](../labeling/README.md#board-photos-and-csv) at the dataset root. Save reviews in the tab to update the CSV. If a spreadsheet has locked it, close the file and choose **Refresh CSV**. Repeating a batch skips exact duplicates in the same setup or game. A failed batch keeps the photos already added.

For video, **Copy frame to Dataset** carries over the recording and frame index. Expand **Add a recording frame** to choose or attach a registered recording. Register the physical game source first if needed, then copy the full frame or enter crop bounds.

Select a clear empty board frame and **Preview as Board Setup**, then inspect and accept the grid. For piece suggestions, repeat with **Preview as Opening Complete** after all opening placements. Number datasets can use **Reuse Image Setup** without an opening; piece datasets offer the corresponding marker controls. The dataset saves accepted references for each source.

**Generate proposals** supplies editable piece boxes. With only location assistance, assign a class to each box you keep. For intersection or edge crops, choose **Suggest piece labels** to get optional type or color hints. **Next suggestion** moves to another draft. Confirm or correct each reading before saving. Missing detections leave sites unreviewed. Use **Out of scope** for an excluded value, such as an 8 in the 6 versus 9 dataset. Only verified empty sites are negatives.

### Number tokens

1. Create a dataset with **Number tokens** and select token crops. Add photos under a board setup, accept its Board Setup reference and check that each ring is on its tile. Opening Complete and player count are not needed.
2. Click a ring or choose a tile ID. Inspect the enlarged crop and select the entire printed value. Use **No token** for the desert, **Occluded** for hidden values and **Unknown** for unreadable ones. These three labels stay out of training. **Next unreviewed** skips labeled sites.
3. Approve **Image suitability**, enter a reviewer and choose **Save reviewed locations**. Token revisions are independent of robber labels on the same tile. Replacing Setup keeps the old reviews in history.
4. Repeat with a different board setup. Include all selected values in training. [Export for Colab](#export-for-colab) to train MobileNet and compare with templates on those same validation sites.

### Grid CNN

1. Create a dataset with intersection, edge or tile crops. Accept Board Setup and select a frame from the same source. Check that the rings align. Cropped images show sites with a complete crop.
2. Click a ring or select a location ID to inspect the magnified crop. Edges rotate to horizontal. Label the center location, even if the crop includes a neighboring piece. Enter the piece color if enabled and known.
3. Use **Empty** or **No robber** only for verified negatives. **Unknown** and **Occluded** record uncertainty. **Clear label** returns a site to unreviewed. **Next unreviewed** advances within the selected location type.
4. Approve **Image suitability**, enter a reviewer and choose **Save reviewed locations**. Partial reviews are supported. A replacement Board Setup starts a separate review for that source. Earlier labels remain in history and are excluded from current exports.
5. Under **Export dataset**, name a new version and choose **Export dataset**. The [grid export](../labeling/README.md#grid-cnn-export) includes reviewed crops; the notebook splits games for training and validation.

### YOLO26n

Create a dataset with bounding boxes and select a frame. If you enabled assistance, choose **Generate proposals** to draft supported road and building boxes. Select a pending box to accept, change class, drag or resize it with a corner handle, or reject it. Draw missing boxes manually, approve image suitability and save a reviewed revision. The revision links to the original proposals and counts accepted, corrected, rejected and manual boxes. Mark a genuine negative as **Reviewed empty**. Export a named version after reviewing games.

### Export for Colab

Under **Export dataset**, enter a version and choose **Export dataset ZIP**. The ZIP includes all approved, reviewed examples; the visualizer does not assign a training or validation split. The number notebook needs at least two accepted board setups to split; the piece notebooks need at least two games.

Open the appropriate [reusable notebook](../training/README.md#training-from-dataset) in Colab, choose the training percentage and split seed there, and upload the ZIP when prompted. Keep final test games in a separate dataset. The ZIP may contain photos of the surrounding table, so review it before sharing.

## Step 1 verification

Use the [vision test command](../pipelines/README.md#developer-verification) from the repository root. For a browser check, process Setup, opening and two play photos. Inspect each phase in Pipelines. Replace Setup, verify that In Play is unavailable, then rerun the opening and both play photos. Confirm the order and unknown capture times. Copy an example to a test dataset, start a new sequence and check that the copied example still aligns.

When adding a reader, update the phase mapping, thumbnails and detailed previews in [trace.js](web/pipelines/trace.js). Use the saved run's options and evidence so duplicated pipelines and older runs remain inspectable.

## Step 2 verification

Run the portable dataset test under [developer entry points](#developer-entry-points). It exercises the running HTTP server with generated boards, including a copied folder in a fresh workspace after extending and reordering the picker dictionary. It checks class IDs, game grouping, saved proposal evidence, reviewed copies, excluded sites, token subsets and versioned exports.

In the browser, create a settlements and cities folder and try each format in a separate folder. Check that boxes have only those two classes. With type suggestions off, each proposed box needs a manual class. With intersection crops, check for 54 locations on a full board and no road or token controls. Save a revision, copy the whole folder and open the copy to inspect its original suggestions and game assignments.

## Developer setup

The server uses the root environment with Pillow, NumPy and OpenCV including SIFT. The following is an optional terminal alternative to the editor's Run action, from the repository root.

```powershell
& .\.venv\Scripts\python.exe -B -m vision.visualizer
```

The server listens on loopback. Saved video and comparison results go in `vision/data/runs/visualizer/`. The default workspace keeps filter uploads under `vision/data/images/`, presets under `vision/data/settings/filters/`, and active Images runs under `vision/data/tmp/`. Dataset folders hold their adopted references. Startup options `--workspace`, `--definitions` and `--port` change paths or port.

The server discovers local YOLO weights under `vision/data/models/*/weights/*.pt` at startup. Use `--weights` for another trusted checkpoint path. Inference requires the detector dependencies and the fixed seven-class Catan mapping. Use `--number-templates` to supply a custom digit bank. [Checkpoint compatibility](../data/models/README.md) · [Optional reader controls](../PLAN.md#visualizer-gaps)
