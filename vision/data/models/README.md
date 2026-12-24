# Local detector weights

Put a trusted checkpoint at `<model>/weights/<model>.pt` in this folder. The visualizer discovers compatible local YOLO files on startup and lists them under **Processing options**. The [benchmark configuration](../defaults/models/experiment.json) uses the same folder.

The [bundled model manifests](../defaults/models/) define the fixed label mapping for standalone catalog experiments. A portable dataset saves its own class IDs and [versioned exports](../../labeling/README.md#portable-datasets). Grid and number-token checkpoints use the separate [crop training workflow](../../training/README.md#google-colab).
