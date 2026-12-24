"""Classify visible buildings at calibrated intersections."""

from math import dist

from ..pixels import components


BUILDING_TYPES = ("settlement", "city")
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


def type_buildings(buildings, intersections, tile_width, detections=()):
    detected = detector_types(detections, intersections, tile_width)
    for piece in buildings:
        if kind := detected.get(piece["vertex_id"]):
            piece["type"] = kind
            piece["type_evidence"] = ["object_detector"]
