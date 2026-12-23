# Catan Vision visualizer

This guide covers the current interface. The [five-tab plan](PLAN.md) describes the proposed workflows and build order.

## Open the visualizer

Open [Images](http://127.0.0.1:8765/image) on the computer running Catan Vision. The same site includes [Video Processing](http://127.0.0.1:8765/video), [Pipelines](http://127.0.0.1:8765/algorithms) and [Dataset](http://127.0.0.1:8765/dataset).

If the page won't load, start the local server. In an editor with Python run configurations, choose **Module**, enter `vision.visualizer`, select the project's `.venv` interpreter and set the working directory to the repository root. Choose **Run**, leave it running and open the address above. If a different port is configured, use the address shown by the server. See [developer setup](#developer-setup) for the terminal alternative.

Use **Images** for a quick sequence and **Video Processing** for recordings. Open **Pipelines** to inspect recognition evidence. Only photos you explicitly add to **Dataset** become catalog examples.

## Image Processing

1. **Board Setup** opens first. Choose three or four players and a clear PNG or JPEG before placements. Include the full blue frame and all 19 land tiles with tokens in place. Each photo can be up to 20 MiB and 16 megapixels. Check the grid and numbers. Preview an alternate orientation if offered. Stop here for a layout check or choose **Accept Board Setup**.
2. **Opening Complete** takes a separate photo after every player has placed two settlements and two roads. Review the detected colors and choose **Accept Opening Complete**.
3. **In Play** accepts one or more photos in selection order. Capture times remain unknown. Use **View sequence** to inspect any result, **Inspect pipeline** for step previews or **Rerun play photos** to rebuild from the accepted opening.

For angled photos, choose **Processing options → Photo Game · Relative colors** before Setup. **Top-down** shows the rectified grid. Switch to **Overlay** to check the original perspective. In Play can use a compatible local checkpoint.

Select a phase to revisit it. Choose another photo or use **Rerun photo** with the selected pipeline. Accepting a new Setup clears the opening and marks later readings for rerun. Select **Opening Complete** to rerun its previous photo, accept it, then rerun the play photos. Replacing only the opening also invalidates the play readings.

**New sequence** or a server restart clears temporary inspections. To retain an example, choose **Copy to Dataset**, open or create a catalog, choose the physical game and select **Add this photo**. This copies the original and its applicable accepted references. **Close result** only hides the preview.

### Check board and tray framing

In **Pipelines → Edit pipelines → Open pipeline library**, choose **Automatic Snapshot**. Enable **Locate board** and **Locate tray**. Give the copy a new ID and name, then choose **Save version or duplicate**. In **Video Processing → Manual inspection**, select that pipeline in **Processing options** and run a full frame. Check the outlines against the blue border and red tray. Tray detection only checks framing.

## Pipelines

Follow **Inspect pipeline** from Images or **Open in Pipelines** from Video. Alternatively, use **Inspect a result → Choose result**. Select a thumbnail to inspect a step.

- Setup shows board location and the hex layout. Relative colors adds rectification and terrain groups.
- Opening shows SIFT matches, alignment, foreground and occlusion, the measured palette, masks and detections.
- In Play shows registration, visibility, masks, optional detector boxes, detections and the tracked board. On rejection, check the match filters and alignment reason. The previous board retains its original observation time.

**Run provenance and raw evidence** shows the options and result details. Historical runs show the evidence available at the time.

Choose **Compare runs** and select a **Board Setup**, its **Opening Complete** result, and an **In Play** result from that pair. The comparison holds the frame, board reference and opening palette constant and varies the foreground threshold. Use the shared stage selector to inspect both sides. For accuracy counts, enter all visible roads, settlements and cities independently by board location and class, one per line (for example `E02 road`). Both runs are saved with their options and review results. The [grid CNN and YOLO comparison](../PLAN.md#grid-based-classification-vs-yolo) is a separate planned experiment.

Choose **Edit pipelines**, open the pipeline library, and select a pipeline to edit its supported options. Keep its ID to save a new version, or enter a new ID to duplicate it. A checkpoint binding can use a local checkpoint registered at launch. Choose **Try filters** to open the source and reference controls. Supply a source and choose or sample a color for a color mask. Change masks require a reference. Save output PNGs or reopen named experiments from the filter library. Reset clears the selected inputs, sampled color, experiment and previews.

## Video Processing

Enter the local recording path and its source offset in seconds. Open the recording, choose three or four players, and select **Start replay here** from a point before any opening pieces are placed. The replay checks frames in recording order. It accepts a readable board grid and terrain, tries number templates on each numbered tile, and leaves unsupported readings unknown. It then confirms player colors from repeated same-color settlement-and-road pairs. When the expected colors are confirmed and their measured ranges are distinct, it fixes the palette and updates the board from subsequent frames. A color can be confirmed before its second starting settlement is visible. Building type remains unknown wherever the available size or detector evidence is insufficient.

By default, automatic replay uses a small bank of circle-centered digit masks labeled on the 2026 championship development clip. Template scores and margins remain visible in **Read hex layout**. Manual inspections can leave the numbers unknown without a configured bank. See the [recording checklist](../PLAN.md#fresh-recording-acceptance) for physical tests.

**Replay timing** defaults to one check every five recording seconds and two sightings of the same pair to confirm its color. Use real-time pacing to observe lag or accelerated replay to evaluate the same scheduled frames as quickly as processing allows. The server runs the replay while the page is away, and the current tab can reattach on reload. The replay saves its two accepted markers for Dataset and Pipelines and keeps its latest sampled result available for inspection. **Manual inspection** provides single-frame and range tools and lets you choose and review replacement markers.

Results carry the recording hash, frame index, source offset, estimated time and processing latency. On **Alignment unavailable**, the latest accepted board keeps its original timestamp. The diagnostics show occluded locations and their previous supported times. A backward seek can use prior observations from the current reference revision up to the requested frame. A newly supported robber tile bounds the change between the last old sighting and first new sighting.

## Dataset

Choose **Open catalog** for an existing catalog or **Create catalog** for a new one. Leave **Local catalog path** blank for the default. Under **Add board images**, choose **New game**, enter a game name and select one or more PNG or JPEG files from that physical game. Choose **Add images**. Use the existing game for later batches from the same table session. Include a clear pre-placement photo for location reviews. The first photo is selected for review. Each image may contain up to 16 megapixels and 20 MiB.

The folder shown below the picker contains numbered photos and [labels.csv](../dataset/README.md#board-photos-and-csv). Save reviews in the tab to update the CSV. If a spreadsheet has locked it, close the file and choose **Refresh CSV**. Repeating a batch skips exact duplicates in the same game. A failed batch keeps the photos already added.

For video, **Copy frame to Dataset** carries over the recording and frame index. Expand **Add a recording frame** to choose or attach a registered recording. Register the physical game source first if needed, then copy the full frame or enter crop bounds.

Select a clear empty board frame and **Preview as Board Setup**, then inspect and accept the grid. For automatic YOLO proposals, repeat with **Preview as Opening Complete** after all opening placements. Use **Reuse Image markers** for the same game or **Reuse Video markers** for the handed-off recording. Accepted references are stored for that catalog source.

### Number tokens

1. Choose **Number tokens · OCR & MobileNet** under **Annotation workflow**. Accept Board Setup for the source. Opening Complete is optional. Check that each ring is on its tile.
2. Click a ring or choose a tile ID. Inspect the enlarged crop and select the entire printed value. Use **No token** for the desert, **Occluded** for hidden values and **Unknown** for unreadable ones. These three labels stay out of training. **Next unreviewed** skips labeled sites.
3. Approve **Image suitability**, enter a reviewer and choose **Save reviewed locations**. Token revisions are independent of robber labels on the same tile. Replacing Setup keeps the old reviews in history.
4. Repeat on a different physical game. Include all ten values in training. [Export for Colab](#export-for-colab) once to train MobileNet and compare with templates and fixed OCR on those same validation sites.

### Grid CNN

1. Choose **Grid CNN · Board locations** under **Annotation workflow**. Board Setup alone is sufficient. Select a frame from the same source and check that the rings align. A failed alignment blocks labeling. Cropped images only show sites with a complete crop.
2. Choose **Intersections**, **Edges** or **Tiles**. Click a ring or select a location ID to inspect the magnified crop. Edges rotate to horizontal. Label the center location, even if the crop includes a neighboring piece. Enter the piece color if known.
3. Use **Empty** or **No robber** only for verified negatives. **Unknown** and **Occluded** record uncertainty. **Clear label** returns a site to unreviewed. **Next unreviewed** advances within the selected location type.
4. Approve **Image suitability**, enter a reviewer and choose **Save reviewed locations**. Partial reviews are supported. A replacement Board Setup starts a separate review for that source. Earlier labels remain in history and are excluded from current exports.
5. Under **Export dataset**, name a new version and choose **Export selected model**. The [grid export](../dataset/README.md#grid-cnn-export) requires usable crops from independent training and validation games. To compare readers, use the same reviewed frames and splits for both workflows. Switching to YOLO keeps its boxes separate from the grid labels.

### YOLO

Select a frame and model, then **Generate proposals**. Recognition supplies draft road and supported building boxes based on current-frame evidence. Select a pending box to accept, change class, drag or resize it with a corner handle, or reject it. Draw missing boxes manually, approve image suitability and save a reviewed revision. The revision links back to its original proposals and counts accepted, corrected, rejected, and manual boxes. You can still draw or import YOLO boxes directly, view checkpoint suggestions, and mark a genuine negative as **Reviewed empty**. Export a named version after reviewing independent training and validation games. Use **Import external edit** for an edited workspace file or **Import as new revision** for a revision from another annotation set. Check the [box classes](../dataset/ANNOTATION.md) before saving.

### Export for Colab

Under **Export dataset**, choose **Percentage of games** and set **Train (%)** and **Split seed**. An 80% split with five eligible games assigns four to training and one to validation. Keep the same seed and reviewed games for comparisons. **Keep catalog assignments** preserves existing train and validation groups. Test games always stay separate. You can change the percentage and seed in the generated notebook before training without relabeling or exporting again.

Open **Export dataset**, enter a new version, leave **Prepare Google Colab notebook and ZIP** selected and choose **Export selected model**. Repeat for each workflow. The result shows both local paths and any missing crop classes. A skipped head needs more approved examples and a new export. No data is uploaded automatically. The YOLO ZIP includes the reviewed images, which may show the surrounding table. Check the export before sharing it with Colab.

Follow the [training guide](../training/README.md#google-colab) to run each notebook and save its checkpoint. The local visualizer continues using its existing readers during these experiments.

## Step 1 verification

Use the [vision test command](../pipelines/README.md#developer-verification) from the repository root. For a browser check, process Setup, opening and two play photos. Inspect each phase in Pipelines. Replace Setup, verify that In Play is unavailable, then rerun the opening and both play photos without uploading them again. Confirm the order and unknown capture times. Copy an example to a test catalog, start a new sequence and check that the copied example still aligns.

When adding a reader, update the phase mapping, thumbnails and detailed previews in [trace.js](static/trace.js). Use the saved run's options and evidence so duplicated pipelines and older runs remain inspectable.

## Developer setup

The server uses the root environment with Pillow, NumPy and OpenCV including SIFT. The following is an optional terminal alternative to the editor's Run action, from the repository root.

```powershell
& .\.venv\Scripts\python.exe -B -m vision.visualizer
```

The server listens on loopback. The default workspace `vision/runs/visualizer/` stores saved video and comparison results, Dataset references and filter settings. Active Images runs use a separate temporary directory. Startup options `--workspace`, `--catalog`, `--definitions` and `--port` change paths or port.

The server discovers trusted local YOLO weights under `vision/models/*/weights/*.pt` at startup. Use `--weights` for another local detector path. A compatible runtime is required. Use `--number-templates` to supply a custom digit bank. See [template support and missing controls](../PLAN.md#visualizer-gaps) for how the number and building readers differ.
