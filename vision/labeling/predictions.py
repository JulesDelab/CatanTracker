"""Store detector suggestions separately from reviewed training labels."""

import json
import re

from ..reporting.artifacts import write_json
from .assets import image_id, model_config, selected_image, workspace_for


def prediction_folder(db, frame_id, model):
    model_config(model)
    return workspace_for(db) / model / "predictions" / image_id(frame_id)


def save_predictions(db, frame_id, model, report):
    folder = prediction_folder(db, frame_id, model)
    image = selected_image(db, frame_id)
    if image is None or image["sha256"] != report["image_sha256"]:
        raise ValueError("Select this exact image in the model workspace before recording suggestions.")
    checkpoint = report["weights_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", checkpoint):
        raise ValueError("Prediction suggestions require the checkpoint's SHA-256.")
    path = folder / f"{checkpoint}.json"
    write_json(path, report)
    return path


def predictions(db, frame_id, model):
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(prediction_folder(db, frame_id, model).glob("*.json"))]
