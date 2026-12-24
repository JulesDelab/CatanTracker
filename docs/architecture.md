# Repository layout

| Directory | Responsibility |
| --- | --- |
| [vision/](../vision/README.md) | Recognize boards and pieces, review labels, and train or compare models |
| [vision/visualizer/](../vision/visualizer/README.md) | Serve the local Images, Video Processing, Pipelines, and Dataset pages |
| [vision/data/](../vision/data/README.md) | Store visualizer media, bundled resources, datasets, models, settings, and run results |
| [hardware/](../hardware/README.md) | Capture timestamped camera frames and report capture health |
| [backend/](../backend/README.md) | Interpret live observations and publish board history and dice-luck statistics |
| [frontend/](../frontend/README.md) | Set up the table, observe live status, and read the game recap |

The development visualizer calls the same recognition pipelines that the live tracker will use. Its server, browser files, and tests live inside Vision. The [project plan](../README.md#data-flow) defines the handoff from camera frames to observations, derived events, and the game recap.
