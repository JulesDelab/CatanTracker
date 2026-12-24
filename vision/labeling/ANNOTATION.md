# Annotation contract v1

Use the class IDs stored in `dataset.json` when reviewing [YOLO boxes in Dataset](../visualizer/README.md#yolo26n) on board and dice-tray images. The table defines the object classes and lists the fixed IDs used by the standalone catalog CLI. Keep printed numbers, die faces, terrain types and player colors separate from box class labels when evaluating value readers.

| ID | Class | Label |
| --- | --- | --- |
| 0 | die | Each physical die in the chosen game-view region, independently |
| 1 | settlement | A visible settlement, independently of its owner/color |
| 2 | city | A visible city, independently of its owner/color |
| 3 | road | Each visible road piece; axis-aligned boxes in this pilot |
| 4 | robber | The visible robber piece |
| 5 | number_token | Each visible numbered terrain token; the number itself is not the class |
| 6 | terrain_hex | Each physical terrain hex, including desert; not resource cards or UI graphics |

Use `class_id center_x center_y width height`, normalized to the exact saved image dimensions. Class IDs start at zero. Each line has exactly five values; prediction confidences are not ground-truth fields. Boxes must have positive area and remain within the image. Label every identifiable instance of all enabled classes in a reviewed image. Use tight axis-aligned boxes around the full object where its extent is supported.

Images with ambiguous identity or insufficiently known object extent should stay unlabelled or be rejected from supervised export rather than receive guessed/partial ground truth. Overlap between a token/robber/building and a terrain box is allowed. A city replacing a settlement is labelled as a city in the current image; the temporal upgrade needs separate clip annotations later.

First inspect and approve the image, recording readability, cropping and any broadcast overlays in the review notes. Do not use digital-board renderings as evidence of physical recognition. Mark camera cuts, replays and interviews as unsuitable where relevant. Never treat a displayed broadcast dice result as direct observation of the dice.

Import only labels that were visually checked against the exact image. Choose **Reviewed empty** only after checking that no objects are present. The optional batch importer uses `--allow-empty` for the same decision. Unreviewed images provide no evidence of absence. Re-importing a corrected file records a new revision and leaves the earlier one in the catalog.

Keep every crop, angle, replay and reupload of a physical game in the same group/split. Record new local camera games independently so a final local test remains untouched. Setup-specific fine-tuning uses training images; validation guides model selection; test data is reserved for final assessment.

Frame sampling times are approximate. Exact roll events, dice faces, uncertain event boundaries, pre-roll board state, upgrades and robber timing need separate annotations on continuous footage. They are not evaluated by object mAP. See the [integration checks](../PLAN.md#board-and-dice-integration-checks).
