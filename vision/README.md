# Catan Vision

Use the [local visualizer](http://127.0.0.1:8765/image) to inspect photos, replay recordings and prepare training data for a physical base-game board. If the page is unavailable, [start the local server](visualizer/README.md#open-the-visualizer) from your editor.

## Start with a board

In **Images**, start with a clear Board Setup PNG or JPEG with the full blue border and all 19 land tiles visible. Check **Find board** and **Read hex layout**. If the grid misses the tile corners, try a clearer view or the relative-colors pipeline before trusting piece locations.

| To do this | Open |
| --- | --- |
| Track one game across photos | [Images](visualizer/README.md#image-processing). Accept **Board Setup** before placements, then **Opening Complete** after all starting pieces. Add **In Play** photos in order. |
| Follow a local recording | [Video Processing](visualizer/README.md#video-processing). Open the recording and choose **Start replay here** before placements. |
| Investigate a missed reading | [Pipelines](visualizer/README.md#pipelines). Inspect a result, compare thresholds or try a filter. |
| Prepare training examples | [Dataset](visualizer/README.md#dataset). Add board photos, review locations or boxes, then export a ZIP. The number notebook splits by board setup; the piece notebooks split by game. |

## What works today

The game reader fits a grid to Setup and gives each tile, edge and intersection a stable ID. It aligns later frames directly to Setup, learns player colors from opening pieces and checks visible sites for roads, buildings and the robber. It uses terrain colors, number templates where available, and shape and size evidence. A compatible local detector can help distinguish settlements from cities.

**Unknown** means the reader lacks evidence. A covered site may still show an earlier observation with its original time. A single photo has its own grid and cannot establish when a change happened.

## Limits

- Glare, blur, occlusion and steep camera angles can prevent alignment or leave numbers and building types unreadable. Automatic replay uses a small development template bank. Accuracy on the intended tabletop camera is unverified.
- The visualizer inspects saved media. It can locate a tray, but it does not read settled dice, count throws or run a live game.
- Dataset exports training examples. Training runs separately, and the visualizer does not run trained grid CNNs or score them against YOLO.

## Repository layout

- `images.py` and `recordings.py` handle media input. `pipelines/regions.py` locates the board and tray.
- `board/` and `pipelines/` implement recognition. `labeling/` and `training/` handle review and model evaluation.
- `visualizer/` contains the local server, HTTP routes, and browser UI. The [data directory](data/README.md) holds its inputs, saved settings, and outputs.
- `tests/` contains the vision checks and reference fixtures.

## Guides

- [Visualizer walkthrough](visualizer/README.md) and [saved pipelines](pipelines/README.md)
- [Numbered photos and CSV](labeling/README.md#board-photos-and-csv), [YOLO labels](labeling/ANNOTATION.md), [model files](data/models/README.md) and [training](training/README.md)
- [Screenshot log and naming](data/images/README.md) and [2025 prototype review](tests/fixtures/championship-2025/PROTOTYPE_REPORT.md)
- [Implementation plan and evaluation](PLAN.md)
