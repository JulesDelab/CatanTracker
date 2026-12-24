# Local detector weights

YOLO26n is the bundled detector configuration. Put a trusted YOLO26n checkpoint at `yolo26n/weights/yolo26n.pt` in this folder. The visualizer discovers local `.pt` files on startup and offers them under **Processing options** when the detector dependencies are installed. Inference checks that the checkpoint uses the fixed seven Catan classes in the documented order. [Class mapping](../../labeling/ANNOTATION.md) · [Benchmark configuration](../defaults/models/experiment.json)

Portable datasets freeze their own class IDs. Use checkpoints with a subset or different order of classes in the training workflow. Loading them in the visualizer requires an adapter that reads the exported class mapping. MobileNet and grid CNN checkpoints also use the separate training workflow. [Portable datasets](../../labeling/README.md#portable-datasets) · [Training workflow](../../training/README.md#export-and-train)
