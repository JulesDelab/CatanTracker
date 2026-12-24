# Vision data

The [local visualizer](../visualizer/README.md) and [training tools](../training/README.md) use this directory. The default paths are resolved from the Vision package, so launching from a different directory uses the same library.

| Folder | What belongs here |
| --- | --- |
| `defaults/` | Versioned pipeline definitions, the bundled number template bank, and the YOLO26n manifest and benchmark configuration |
| `images/` | Individual development photos, the screenshot log, and images imported into the filter editor |
| `recordings/` | Development recordings used for replay and frame sampling |
| `datasets/<name>/` | Portable images, review history, and exports under `exports/<workflow>/<version>/` |
| `models/<model>/weights/` | Trusted local detector checkpoints |
| `settings/` | Saved pipeline versions, filter presets, and local training settings |
| `runs/` | Saved visualizer results and training outputs |
| `tmp/` | Temporary image sequence evidence |
| `labeling/` | The standalone catalog and workspace used by the batch CLI |

Git tracks the small bundled defaults and source documentation. Imported media, datasets, checkpoints, settings, and generated results stay local. Move a portable dataset as a whole folder so its labels, images and adopted references remain available together.
