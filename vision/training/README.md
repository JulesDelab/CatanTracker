# Training from Dataset

Use the visualizer to review data and export a dataset ZIP. Training runs in Google Colab, not on the local computer. The three reusable notebooks are ready to upload, in this order:

1. [MobileNetV3-Small for printed numbers](notebooks/01-number-mobilenet.ipynb): use a Number tokens dataset and compare validation readings with the existing template reader.
2. [Custom CNN for pieces](notebooks/02-piece-cnn.ipynb): use a Grid CNN dataset with reviewed board-location crops.
3. [YOLO26n for pieces](notebooks/03-piece-yolo26n.ipynb): use a bounding-box dataset with the selected classes.

## Export and train

1. In [Dataset → Export dataset](../visualizer/README.md#export-for-colab), name a version and export the ZIP. It contains all approved, reviewed examples for the selected dataset, including examples previously marked as test. It retains anonymous game groups, board-setup groups for number crops, selected labels, and hashes. The visualizer does not split the dataset or upload it. Unreviewed and unknown locations are not supervised labels.
2. Open the appropriate reusable `.ipynb` in [Google Colab](https://colab.research.google.com/), choose a GPU runtime if available, and set `TRAIN_PERCENT`, `SPLIT_SEED`, and `EPOCHS` in the first code cell. Run the cells and upload the dataset ZIP when prompted. The notebook checks the dataset type and asset hashes.
3. The number notebook splits by accepted board setup; the piece notebooks split by physical game. All examples within a group stay together. At least two setups or games, respectively, are required. The same groups and seed reproduce the same split. Save the results ZIP before closing Colab; it includes the dataset ZIP hash, group assignments, `best.pt`, and validation results.

The notebooks do not automatically reserve an independent test set. Keep final evaluation games in a separate dataset and do not include them in the training ZIP. Review all images before sharing: the YOLO ZIP can include the surrounding table. The ZIP omits reviewer names, notes and local paths.

The number notebook fetches ImageNet weights; the YOLO26n notebook installs Ultralytics and fetches pretrained weights. For crop models, the best epoch maximizes mean recall across represented validation classes before thresholding. Inspect `validation.json` for class counts, per-crop results and correct, incorrect and unknown counts. The initial crop cutoff is 0.65; tune it on validation games only. Evaluate YOLO on the same board locations as the CNN rather than comparing box metrics directly with crop accuracy. Follow the [board evaluation](../PLAN.md#grid-based-classification-vs-yolo).

The vision suite checks ZIP packaging, notebook startup and notebook syntax. The visualizer can use a trusted local YOLO checkpoint with the fixed seven-class Catan mapping. Keep subset and reordered YOLO checkpoints, MobileNet checkpoints and grid CNN checkpoints in the training workflow until the corresponding runtime support exists. [Developer verification](../pipelines/README.md#developer-verification) · [Local detector weights](../data/models/README.md)
