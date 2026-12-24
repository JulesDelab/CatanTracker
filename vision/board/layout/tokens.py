"""Local, rotation-tolerant reading of printed number tokens."""

from ...paths import DEFAULTS_ROOT
from ..pixels import components


NUMBERS = (2, 3, 4, 5, 6, 8, 9, 10, 11, 12)
INVENTORY = tuple(1 if number in (2, 12) else 2 for number in NUMBERS)
SIDE = 48
DEFAULT_REPLAY_TEMPLATES = DEFAULTS_ROOT / "calibration" / "replay-number-templates.json"


class NormalizedTemplates(dict):
    """Number masks made from circle-centered and scaled token crops."""


def token_patch(image, center, tile_width):
    from PIL import Image

    radius = max(5, round(tile_width * 0.23))
    x, y = (round(float(value)) for value in center)
    if x < radius or y < radius or x + radius >= image.shape[1] or y + radius >= image.shape[0]:
        return None
    patch = image[y-radius:y+radius+1, x-radius:x+radius+1].astype("uint8")
    return Image.fromarray(patch).convert("L").resize((SIDE, SIDE), Image.Resampling.BILINEAR)


def centered_token_patch(image, center, tile_width):
    """Find the printed disk near the projected tile center before reading the token."""
    import cv2
    import numpy as np
    from PIL import Image

    x, y = map(round, center)
    radius = max(6, round(tile_width * .36))
    if not (radius <= x < image.shape[1] - radius and radius <= y < image.shape[0] - radius):
        return None
    crop = image[y-radius:y+radius+1, x-radius:x+radius+1].astype(np.uint8)
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    circles = cv2.HoughCircles(cv2.GaussianBlur(gray, (5, 5), 1.1), cv2.HOUGH_GRADIENT, 1, radius / 2,
                               param1=70, param2=19, minRadius=max(3, round(tile_width * .11)),
                               maxRadius=max(4, round(tile_width * .19)))
    if circles is None:
        return None
    cx, cy, disk_radius = min(circles[0], key=lambda circle: (circle[0]-radius)**2 + (circle[1]-radius)**2)
    cx, cy, span = round(float(cx)), round(float(cy)), round(float(disk_radius) * 1.33)
    if not (span <= cx < gray.shape[1] - span and span <= cy < gray.shape[0] - span):
        return None
    patch = gray[cy-span:cy+span+1, cx-span:cx+span+1]
    return Image.fromarray(patch).resize((SIDE, SIDE), Image.Resampling.BILINEAR)


def ink_mask(patch, *, low_percentile=10):
    import numpy as np

    gray = np.asarray(patch, dtype=np.int16)
    y, x = np.ogrid[:SIDE, :SIDE]
    disk = (x - (SIDE - 1) / 2) ** 2 + (y - (SIDE - 1) / 2) ** 2 <= 13 ** 2
    values = gray[disk]
    paper = float(np.percentile(values, 80))
    contrast = paper - np.percentile(values, low_percentile)
    sharpness = max(abs(np.diff(gray, axis=1))[disk[:, :-1]].max(),
                    abs(np.diff(gray, axis=0))[disk[:-1, :]].max())
    if (values >= 250).mean() > 0.15 or contrast < 28 or sharpness < 18:
        return None
    return ((gray < paper - max(23, contrast * 0.40)) & disk).astype("uint8")


def pip_count(mask):
    """Count small, separate marks below an upright digit."""
    marks = []
    for (left, top, right, bottom), area in components(mask.tobytes(), SIDE, SIDE):
        if 0 < right-left <= 5 and 0 < bottom-top <= 5 and 3 <= area <= 17 and 25 <= top <= 35:
            marks.append((left, top))
    for _, top in marks:
        row = sum(abs(other - top) <= 1 for _, other in marks)
        if 1 <= row <= 5 and row == len(marks):
            return row
    return None


def score_token(patch, templates):
    import numpy as np
    from PIL import Image

    low_percentile = 5 if isinstance(templates, NormalizedTemplates) else 10
    mask = ink_mask(patch, low_percentile=low_percentile) if patch is not None else None
    if mask is None:
        return None
    raw = Image.fromarray(mask * 255)
    rotated = [np.asarray(raw.rotate(angle, resample=Image.Resampling.NEAREST)) > 0
               for angle in range(0, 360, 10)]
    digits = np.array(rotated)[:, 12:28, 12:36]
    dots = [pip_count(mask.astype("uint8")) for mask in rotated]
    scores = []
    for number in NUMBERS:
        best = 0.0
        for template in templates[number]:
            upright = template[12:28, 12:36]
            overlap = (digits & upright).sum(axis=(1, 2))
            similarity = 2 * overlap / np.maximum(1, digits.sum(axis=(1, 2)) + upright.sum())
            expected = 6 - abs(7 - number)
            pip_bonus = np.array([0 if count is None else 0.13 if count == expected else -0.13 for count in dots])
            best = max(best, float((similarity + pip_bonus).max()))
        scores.append(round(best * 1000))
    return tuple(scores)


def read_tile_number(image, tile, tile_width, templates):
    """Return local template evidence and publish a value only for a clear match."""
    if tile["terrain"] == "desert":
        return {"number_status": "not_applicable"}
    if templates is None:
        return {"number_status": "templates_required"}
    crop = centered_token_patch if isinstance(templates, NormalizedTemplates) else token_patch
    scores = score_token(crop(image, tile["frame_xy"], tile_width), templates)
    if scores is None:
        return {"number_status": "unreadable"}
    (best, number), (second, _) = sorted(zip(scores, NUMBERS), key=lambda item: (-item[0], item[1]))[:2]
    margin = best - second
    result = {"number_status": "ambiguous", "number_match": {"candidate": number, "score": best, "margin": margin}}
    # A standalone read has neither the inventory nor another frame to corroborate it.
    if best >= 800 and margin >= 150:
        result.update(number=number, number_status="recognized", number_source="single_photo_template")
    return result
