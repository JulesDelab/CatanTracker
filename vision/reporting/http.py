"""Serialize raw recognition masks for the historical inspector response."""

from base64 import b64encode
from io import BytesIO


def png_url(image):
    from PIL import Image

    preview = image.copy()
    preview.thumbnail((720, 720), Image.Resampling.NEAREST)
    buffer = BytesIO()
    preview.save(buffer, format="PNG")
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")


def preview_result(run):
    result = dict(run.result)
    for key, value in run.evidence.items():
        result[key] = ({color: png_url(mask) for color, mask in value.items()}
                       if key == "masks" else png_url(value))
    return result
