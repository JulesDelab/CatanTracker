"""Translate supported current-frame piece evidence into editable image boxes."""

import cv2
import numpy as np

from ..board.snapshot import projected_tile_width


def supported_bounds(mask, start, end, radius, trim=0):
    first, last = np.asarray(start), np.asarray(end)
    delta = last - first
    first, last = first + trim * delta, last - trim * delta
    left, top = np.maximum(0, np.floor(np.minimum(first, last) - radius).astype(int))
    right, bottom = np.minimum(mask.shape[::-1], np.ceil(np.maximum(first, last) + radius + 1).astype(int))
    if left >= right or top >= bottom:
        return None
    yy, xx = np.indices((bottom - top, right - left))
    offsets = np.stack((xx + left, yy + top), axis=-1) - first
    span = last - first
    if np.any(span):
        fraction = np.clip((offsets @ span) / (span @ span), 0, 1)
        offsets = offsets - fraction[..., None] * span
    nearby = (np.sum(offsets ** 2, axis=-1) <= radius ** 2) & mask[top:bottom, left:right]
    count, _, stats, _ = cv2.connectedComponentsWithStats(nearby.astype("uint8"))
    if count < 2:
        return None
    areas = stats[1:, cv2.CC_STAT_AREA]
    largest = int(areas.argmax()) + 1
    if stats[largest, cv2.CC_STAT_AREA] < max(3, .25 * radius):
        return None
    x, y, width, height = stats[largest, :4].tolist()
    return [int(left) + x, int(top) + y, int(left) + x + width, int(top) + y + height]


def piece_boxes(run, crop, classes, *, opening=False, config=None):
    board = run.result["board"]
    masks = {color: np.asarray(mask, dtype=bool) for color, mask in run.evidence["masks"].items()}
    bounds = run.result["zones"]["board"]
    origin = np.asarray(bounds[:2])
    width = projected_tile_width(run.result["hex_layout"]["edges"])
    proposals = []
    for piece in (*board["roads"], *board["buildings"]):
        color = piece["color"]
        kind = piece["type"]
        if "edge_id" in piece:
            identity = piece["edge_id"]
            first, last = np.asarray(piece["frame_endpoints"]) - origin
            radius, trim = width * .11, .12
        else:
            identity = piece["vertex_id"]
            kind = "settlement" if opening else kind
            first = last = np.asarray(piece["frame_xy"]) - origin
            radius, trim = width * .20, 0
        unclear = config and kind is None and "vertex_id" in piece and {"settlement", "city"}.intersection(classes)
        if (kind not in classes and not unclear) or color not in masks:
            continue
        box = supported_bounds(masks[color], first, last, radius, trim)
        if box is None:
            continue
        left, top, right, bottom = (value + bounds[i % 2] for i, value in enumerate(box))
        if not (crop[0] <= left < right <= crop[2] and crop[1] <= top < bottom <= crop[3]):
            continue
        local = [left - crop[0], top - crop[1], right - crop[0], bottom - crop[1]]
        w, h = crop[2] - crop[0], crop[3] - crop[1]
        attributes = {}
        if config:
            if identity in config["attributes"].get("location", []):
                attributes["location"] = identity
            if "color" in config["suggest"] and color in config["attributes"].get("color", []):
                attributes["color"] = color
            if "type" not in config["suggest"]:
                kind = None
        row = [classes.index(kind) if kind else None, (local[0] + local[2]) / (2 * w), (local[1] + local[3]) / (2 * h),
               (local[2] - local[0]) / w, (local[3] - local[1]) / h]
        details = {"attributes": attributes} if config else {"color": color}
        proposals.append({"id": identity, "class": kind, "yolo": row, "xyxy": local, **details})
    return proposals
