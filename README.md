# Catan Tracker

**Who got lucky with the dice?** In physical Catan, the same roll can be great for one color and useless for another. Catan Tracker aims to compare what the rolls offered each color with what fair dice would have offered, using the settlements and cities on the board at the time.

The current prototype is a **local vision visualizer** for photos and recordings of base Catan. Live camera capture, dice recognition, and the postgame recap are planned.

## What you can try

- **Images** reads a board setup, learns player colors from the opening placements, and shows roads, buildings, and the robber in later photos.
- **Video Processing** replays a local recording and updates a board map as it samples frames. Start the replay before opening placements.
- **Pipelines** shows the grid, alignment, visibility, and detection evidence so you can inspect a missed reading.
- **Dataset** lets you review labels and export training examples for Colab.

The visualizer reports unknown readings when the view or detection evidence is insufficient.

## Run locally

With Python 3.10 or newer, run these commands from the repository root in an activated virtual environment.

```sh
python -m pip install -r requirements.txt
python -m vision.visualizer
```

Open [Images](http://127.0.0.1:8765/image) and upload a clear board photo taken before placements, with the full blue frame and number tokens visible. The [visualizer guide](vision/visualizer/README.md) walks through the rest.

## Project docs

- [Vision guide](vision/README.md) for recognition, known limits, and training.
- [Vision plan](vision/PLAN.md) for reader evaluation, throw detection, and live capture.
- [Visualizer plan](vision/visualizer/PLAN.md) for synchronized board playback and live camera inspection.
- [Project plan](docs/project-plan.md) and [repository layout](docs/architecture.md) for the tabletop trial, dice-luck metric, and component responsibilities.
- [Vision architecture decision records](docs/adr/README.md) for how vision represents board and dice observations.
