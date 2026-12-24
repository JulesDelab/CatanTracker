"""Validate frame zones and run optional local object detection on their crops."""


def boxes_overlap(first, second):
    return (max(first[0], second[0]) < min(first[2], second[2])
            and max(first[1], second[1]) < min(first[3], second[3]))


def check_zones(zones, frame_size=None):
    for name, (left, top, right, bottom) in zones.items():
        if not (0 <= left < right and 0 <= top < bottom):
            raise ValueError(f"{name} must have positive area inside the frame")
        if frame_size and (right > frame_size[0] or bottom > frame_size[1]):
            raise ValueError(f"{name} extends outside the {frame_size[0]} x {frame_size[1]} frame")
    if "board" not in zones or "tray" not in zones:
        return
    if boxes_overlap(zones["board"], zones["tray"]):
        raise ValueError("The board and tray crops overlap")


def detect_crop(frame, box, model, class_ids, **options):
    left, top, right, bottom = box
    result = model.predict(frame[top:bottom, left:right].copy(), classes=class_ids, **options)[0]
    offset = (left, top, left, top)
    return [
        {"class": model.names[int(class_id)], "confidence": confidence,
         "frame_xyxy": [value + origin for value, origin in zip(coords, offset)]}
        for coords, confidence, class_id in zip(result.boxes.xyxy.cpu().tolist(),
                                                result.boxes.conf.cpu().tolist(),
                                                result.boxes.cls.cpu().tolist())
    ]


def detect(args, image_bytes, zones, report):
    # Reuse the lab's local-only model loader, including its download guards.
    from ..labeling.catalog import CLASSES, sha256
    from ..training.runtime import load_model

    weights = args.weights.resolve(strict=True)
    model, _, ultralytics = load_model(weights, args.device, 4)
    if model.names != dict(enumerate(CLASSES)):
        raise ValueError("The snapshot requires a checkpoint trained with the lab's Catan classes")

    import cv2
    import numpy as np

    frame = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Could not decode the frame")
    height, width = frame.shape[:2]
    check_zones(zones, (width, height))
    options = dict(imgsz=args.size, device=args.device, conf=args.confidence,
                   rect=False, half=False, save=False, verbose=False)
    dice_id = CLASSES.index("die")
    classes = {"board": [index for index in range(len(CLASSES)) if index != dice_id],
               "tray": [dice_id]}
    for name, box in zones.items():
        report["zones"][name]["detections"] = detect_crop(frame, box, model, classes[name], **options)
    report.update(status="detections_unreviewed", frame_size=[width, height],
                  weights=str(weights), weights_sha256=sha256(weights),
                  ultralytics=ultralytics.__version__, image_size=args.size, device=args.device,
                  confidence_threshold=args.confidence)
