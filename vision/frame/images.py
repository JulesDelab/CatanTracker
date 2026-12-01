"""Validation and decoding metadata for development stills."""
from io import BytesIO

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 16_000_000


def image_size(data):
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as exc:
        raise RuntimeError("Pillow is required. Start the visualizer with the project's vision Python.") from exc

    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Choose an image with at most 16 megapixels.")
            frame = ImageOps.exif_transpose(source)
            frame.load()
            return list(frame.size)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise ValueError("Choose a readable PNG or JPEG image under 16 megapixels.") from exc


