"""Pixel operations shared by the board readers."""

from io import BytesIO


def image_pixels(data):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(BytesIO(data)) as image:
        return np.asarray(ImageOps.exif_transpose(image).convert("RGB"), dtype=np.int16)


def gaussian_blur(pixels, radius, sigma):
    """Apply the same separable Gaussian kernel to each color channel."""
    import numpy as np

    offsets = np.arange(-radius, radius + 1, dtype=np.float32)
    weights = np.exp(-0.5 * (offsets / sigma)**2)
    weights /= weights.sum()
    result = pixels.astype(np.float32)
    for axis in (0, 1):
        rows = np.moveaxis(result, axis, 0)
        padded = np.pad(rows, ((radius, radius), (0, 0), (0, 0)), mode="reflect")
        result = np.moveaxis(sum(weight * padded[i:i + len(rows)] for i, weight in enumerate(weights)), 0, axis)
    return np.rint(result).astype(np.int16)


def sample_patch(image, point, radius):
    x, y = (round(float(value)) for value in point)
    return image[max(y - radius, 0):y + radius + 1, max(x - radius, 0):x + radius + 1]


def components(mask, width, height):
    """Yield a bounding box and pixel count for each connected region."""
    pending = bytearray(mask)
    for start, active in enumerate(pending):
        if not active:
            continue
        pending[start] = 0
        pixels = [start]
        top, left = divmod(start, width)
        right, bottom = left, top
        for index in pixels:
            y, x = divmod(index, width)
            left, top = min(left, x), min(top, y)
            right, bottom = max(right, x), max(bottom, y)
            neighbors = (
                index - 1 if x > 0 else index,
                index + 1 if x + 1 < width else index,
                index - width if y > 0 else index,
                index + width if y + 1 < height else index,
            )
            for neighbor in neighbors:
                if pending[neighbor]:
                    pending[neighbor] = 0
                    pixels.append(neighbor)
        yield (left, top, right + 1, bottom + 1), len(pixels)
