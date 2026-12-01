"""Local, rotation-tolerant reading of printed number tokens."""

from ..pixels import components


NUMBERS = (2, 3, 4, 5, 6, 8, 9, 10, 11, 12)
INVENTORY = tuple(1 if number in (2, 12) else 2 for number in NUMBERS)
SIDE = 48


def token_patch(image, center, tile_width):
    from PIL import Image

    radius = max(5, round(tile_width * 0.23))
    x, y = (round(float(value)) for value in center)
    if x < radius or y < radius or x + radius >= image.shape[1] or y + radius >= image.shape[0]:
        return None
    patch = image[y-radius:y+radius+1, x-radius:x+radius+1].astype("uint8")
    return Image.fromarray(patch).convert("L").resize((SIDE, SIDE), Image.Resampling.BILINEAR)


def ink_mask(patch):
    import numpy as np

    gray = np.asarray(patch, dtype=np.int16)
    y, x = np.ogrid[:SIDE, :SIDE]
    disk = (x - (SIDE - 1) / 2) ** 2 + (y - (SIDE - 1) / 2) ** 2 <= 13 ** 2
    values = gray[disk]
    paper = float(np.percentile(values, 80))
    contrast = paper - np.percentile(values, 10)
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

    mask = ink_mask(patch) if patch is not None else None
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
    scores = score_token(token_patch(image, tile["frame_xy"], tile_width), templates)
    if scores is None:
        return {"number_status": "unreadable"}
    (best, number), (second, _) = sorted(zip(scores, NUMBERS), key=lambda item: (-item[0], item[1]))[:2]
    margin = best - second
    result = {"number_status": "ambiguous", "number_match": {"candidate": number, "score": best, "margin": margin}}
    # A standalone read has neither the inventory nor another frame to corroborate it.
    if best >= 800 and margin >= 150:
        result.update(number=number, number_status="recognized", number_source="single_photo_template")
    return result
