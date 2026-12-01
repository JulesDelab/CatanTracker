# Vision lab migration

The local development tools now use the [four-page visualizer](../visualizer/README.md), [saved Python pipelines](../pipelines/README.md), [model workspace](../models/README.md), [dataset catalog](../dataset/README.md) and [offline training commands](../training/README.md).

The documented `lab.py`, `vision_runtime.py` and `python -m vision.lab.filter_playground` launchers forward to the new implementations. The existing local Python environment can still launch all commands. Model files previously supplied in the legacy location remain usable. Existing catalog labels migrate to the `legacy-catan-v1` annotation set and can be deliberately imported into a model.
