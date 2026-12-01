"""Classify visible buildings at calibrated intersections."""

import json
from math import dist, isfinite

from ..pixels import components


BUILDING_TYPES = ("settlement", "city")
SIDE = 48


def template_spec(path):
    document = json.loads(path.read_text(encoding="utf-8"))
    samples = document["samples"]
    if document.get("schema_version") != 1 or not isinstance(samples, list) or not samples:
        raise ValueError("Building templates need schema_version 1 and labeled samples")
    return samples


def template_inputs(path):
    return [path, *(path.parent / sample["image"] for sample in template_spec(path))]


def silhouette(mask, center, tile_width):
    """Isolate a piece near the intersection and preserve its board-relative size."""
    import numpy as np
    from PIL import Image

    radius = max(4, round(tile_width * 0.21))
    x, y = (round(value) for value in center)
    if x < radius or y < radius or x + radius >= mask.shape[1] or y + radius >= mask.shape[0]:
        return None
    patch = mask[y-radius:y+radius+1, x-radius:x+radius+1]
    height, width = patch.shape
    # This local flood fill identifies individual colored regions. Use the
    # bounding box of the closest supported region to reject clipped pieces.
    regions = []
    for (left, top, right, bottom), area in components(patch.tobytes(), width, height):
        cx, cy = (left + right - 1) / 2, (top + bottom - 1) / 2
        distance = dist((cx, cy), (radius, radius))
        if area >= max(5, tile_width * tile_width * 0.007) and distance <= radius * 0.5:
            regions.append((distance, -area, left, top, right, bottom))
    if not regions:
        return None
    _, _, left, top, right, bottom = min(regions)
    if left == 0 or top == 0 or right == width or bottom == height:
        return None
    piece = patch[top:bottom, left:right]
    centered = np.zeros_like(patch)
    row, col = (height - piece.shape[0]) // 2, (width - piece.shape[1]) // 2
    centered[row:row+piece.shape[0], col:col+piece.shape[1]] = piece
    image = Image.fromarray(centered.astype("uint8") * 255)
    return image.resize((SIDE, SIDE), Image.Resampling.NEAREST)


def load_templates(path, read_pixels, make_masks):
    import numpy as np

    templates = {kind: [] for kind in BUILDING_TYPES}
    frames = {}
    for sample in template_spec(path):
        kind, color = sample["type"], sample["color"]
        center, width = sample["frame_xy"], sample["tile_width"]
        if (kind not in templates or len(center) != 2 or not all(isfinite(value) for value in center)
                or not isfinite(width) or width < 15):
            raise ValueError("Use a settlement or city label, a valid image center and a tile width of at least 15 pixels")
        source = path.parent / sample["image"]
        if source not in frames:
            frames[source] = make_masks(read_pixels(source.read_bytes()))
        if color not in frames[source]:
            raise ValueError(f"Unsupported building template color {color}")
        piece = silhouette(frames[source][color], center, width)
        if piece is None:
            raise ValueError(f"Could not isolate the labeled {kind} at {center} in {source.name}")
        templates[kind].append(np.asarray(piece) > 0)
    if not all(templates.values()):
        raise ValueError("Provide at least one readable template for each building type")
    return templates


def match_silhouette(piece, templates):
    import numpy as np
    from PIL import Image

    if piece is None:
        return None
    spins = np.array([np.asarray(piece.rotate(degrees, resample=Image.Resampling.NEAREST)) > 0
                      for degrees in range(0, 360, 15)])
    scores = []
    for kind, examples in templates.items():
        score = max(float(((spins & example).sum(axis=(1, 2)) /
                           np.maximum(1, (spins | example).sum(axis=(1, 2)))).max())
                    for example in examples)
        scores.append((score, kind))
    (best, kind), (second, _) = sorted(scores, reverse=True)
    return kind if best >= 0.58 and best - second >= 0.14 else None


def building_box(mask, center, tile_width):
    """Measure the long and short sides of a building box relative to a hex."""
    import numpy as np
    from PIL import Image

    radius = max(4, round(tile_width * .24))
    x, y = (round(value) for value in center)
    if x < radius or y < radius or x + radius >= mask.shape[1] or y + radius >= mask.shape[0]:
        return None
    patch = mask[y-radius:y+radius+1, x-radius:x+radius+1]
    if tile_width > 192:
        side = 2 * round(radius * 160 / tile_width) + 1
        tile_width *= side / len(patch)
        patch = np.asarray(Image.fromarray(patch).resize((side, side), Image.Resampling.NEAREST))
        radius = side // 2

    # Open with a disk wider than the road so thin attachments leave the box.
    trim = max(1, round(tile_width * .038))
    disk = []
    for dy in range(-trim, trim + 1):
        reach = round((trim*trim - dy*dy)**.5)
        disk.extend((dx, dy) for dx in range(-reach, reach + 1))

    def apply_disk(pixels, fill, combine):
        side = len(pixels)
        padded = np.pad(pixels, trim, constant_values=fill)
        result = np.full(pixels.shape, fill)
        for dx, dy in disk:
            x, y = trim + dx, trim + dy
            combine(result, padded[y:y+side, x:x+side], out=result)
        return result

    opened = apply_disk(apply_disk(patch, True, np.logical_and), False, np.logical_or)
    regions = []
    for (left, top, right, bottom), area in components(opened.tobytes(), len(opened), len(opened)):
        middle = ((left + right - 1) / 2, (top + bottom - 1) / 2)
        distance = dist(middle, (radius, radius))
        if area >= max(5, tile_width**2 * .006) and distance <= tile_width * .13:
            regions.append((distance, -area, left, top, right, bottom))
    if not regions:
        return None
    _, _, left, top, right, bottom = min(regions)
    if left == 0 or top == 0 or right == len(opened) or bottom == len(opened):
        return None

    # Use the smallest rotated box so a turned settlement does not look larger.
    points = np.argwhere(opened[top:bottom, left:right])
    angles = np.deg2rad(np.arange(0, 90, 5))
    sine, cosine = np.sin(angles), np.cos(angles)
    widths = np.ptp(points @ np.array([cosine, sine]), axis=0)
    heights = np.ptp(points @ np.array([-sine, cosine]), axis=0)
    best = np.argmin(widths * heights)
    return tuple(round(float(side / tile_width), 4) for side in sorted((widths[best], heights[best]), reverse=True))


def learn_settlement_sizes(buildings, masks, tile_width):
    sizes = {}
    for color, mask in masks.items():
        pieces = [piece for piece in buildings if piece["color"] == color]
        if len(pieces) != 2:
            continue
        for piece in pieces:
            piece.update(type="settlement", type_evidence=["opening_placement"])
        boxes = [building_box(mask, piece["frame_xy"], tile_width) for piece in pieces]
        if all(boxes):
            first, last = sorted(box[0] for box in boxes)
            if last <= first * 1.25:
                sizes[color] = boxes
    return sizes


def type_by_building_size(buildings, masks, tile_width, settlement_sizes):
    for piece in buildings:
        color = piece["color"]
        if color not in settlement_sizes:
            continue
        box = building_box(masks[color], piece["frame_xy"], tile_width)
        if box is None:
            continue
        length, depth = box
        lengths, depths = zip(*settlement_sizes[color])
        smallest, largest = min(lengths), max(lengths)
        if depth < min(depths) * .80 or depth > max(depths) * 1.65:
            continue
        if smallest * .78 <= length <= largest * 1.12:
            kind = "settlement"
        elif largest * 1.25 <= length <= largest * 1.85:
            kind = "city"
        else:
            continue
        if piece["type"] is None or piece["type"] == kind:
            piece["type"] = kind
            piece.setdefault("type_evidence", []).append("building_size")
        else:
            piece["type"] = None
            piece.pop("type_evidence", None)


def detector_types(detections, intersections, tile_width):
    """Match detector types to vertices without transferring a box to a nearby site."""
    proposals = {}
    for detection in detections:
        kind, confidence = detection["class"], detection["confidence"]
        if kind not in BUILDING_TYPES or confidence < 0.50:
            continue
        left, top, right, bottom = detection["frame_xyxy"]
        if not (0 < right-left <= tile_width * 0.55 and 0 < bottom-top <= tile_width * 0.55):
            continue
        center = ((left+right)/2, (top+bottom)/2)
        nearest = sorted((dist(center, point), vertex) for vertex, point in intersections.items())[:2]
        if len(nearest) < 2:
            continue
        (gap, vertex), (next_gap, _) = nearest
        if gap <= tile_width * 0.19 and next_gap - gap >= tile_width * 0.07:
            proposals.setdefault(vertex, set()).add(kind)
    return {vertex: next(iter(kinds)) for vertex, kinds in proposals.items() if len(kinds) == 1}


def type_buildings(buildings, intersections, tile_width, detections=(), masks=None, templates=None):
    detected = detector_types(detections, intersections, tile_width)
    for piece in buildings:
        inferred = detected.get(piece["vertex_id"])
        shape = None
        if templates is not None and piece["color"] in masks:
            outline = silhouette(masks[piece["color"]], piece["frame_xy"], tile_width)
            shape = match_silhouette(outline, templates)
        if inferred and shape and inferred != shape:
            continue
        if inferred or shape:
            piece["type"] = inferred or shape
            piece["type_evidence"] = (["object_detector"] if inferred else []) + (["silhouette"] if shape else [])
