"""Second-pass road evidence on aligned edges and empty-board references."""


def connected_colors(line, buildings, roads):
    """Find same-color attachment opportunities without crossing opposing buildings."""
    by_vertex = {piece["vertex_id"]: piece["color"] for piece in buildings}
    colors = set()
    for vertex in line["vertex_ids"]:
        occupant = by_vertex.get(vertex)
        if occupant is not None:
            colors.add(occupant)
        else:
            colors.update(road["color"] for road in roads if vertex in road["vertex_ids"])
    return colors


def road_samples(line, width):
    import numpy as np

    start, finish = np.array(line["frame_endpoints"])
    direction = finish - start
    cross = np.array([-direction[1], direction[0]]) / np.linalg.norm(direction)
    center = (start + finish) / 2
    along = center + np.linspace(-0.26, 0.26, 13)[:, None] * direction
    tracks = np.array([-0.09, -0.025, 0, 0.025, 0.09]) * width
    return along[:, None, :] + tracks[None, :, None] * cross


def recheck_edge(image, masks, line, width, colors, empty=None):
    import numpy as np

    if not colors:
        return None
    points = road_samples(line, width)
    start, finish = np.array(line["frame_endpoints"])
    direction = (finish - start) / np.linalg.norm(finish - start)
    cross = np.array([-direction[1], direction[0]])
    along, across = np.meshgrid(np.arange(-0.10, 0.101, 0.025), np.arange(-0.09, 0.091, 0.025))
    shifts = (along.ravel()[:, None] * direction + across.ravel()[:, None] * cross) * width
    x, y = np.rint(points[None] + shifts[:, None, None, :]).astype(int).transpose(3, 0, 1, 2)
    valid = ((x >= 0) & (x < image.shape[1]) & (y >= 0) & (y < image.shape[0])).all(axis=(1, 2))
    if not valid.any():
        return None
    x, y = x[valid], y[valid]

    difference = None
    if empty is not None:
        reference, reference_line, reference_width = empty
        ref_x, ref_y = np.rint(road_samples(reference_line, reference_width)).astype(int).transpose(2, 0, 1)
        if ref_x.min() < 0 or ref_y.min() < 0 or ref_x.max() >= reference.shape[1] or ref_y.max() >= reference.shape[0]:
            return None
        before = reference[ref_y, ref_x]
        pixels = image[y, x]
        # Subtract the local shift in illumination estimated from the outer lanes.
        # Take the median over the strip so a changed tile or one specular spot contributes less.
        delta = (pixels - before).astype(float)
        lighting = np.median(delta[:, :, [0, 4], :], axis=(1, 2))
        difference = np.abs(delta[:, :, 1:4, :] - lighting[:, None, None, :]).mean(axis=3)

    supported = []
    for color in sorted(colors):
        if color not in masks:
            continue
        hits = masks[color][y, x]
        middle = hits[:, :, 1:4].mean(axis=2)
        flanks = hits[:, :, [0, 4]].mean(axis=(1, 2))
        # A road must span both halves of the center strip and stand out from its sides.
        span = np.minimum(middle[:, :6].mean(axis=1), middle[:, 7:].mean(axis=1))
        stripe = middle.mean(axis=1) - flanks
        if difference is None:
            # Printed brick and grain resemble orange pieces, so orange needs
            # stronger separation from the adjacent lanes in this fallback.
            minimum = {"blue": (0.30, 0.27), "red": (0.45, 0.38), "orange": (0.72, 0.72)}
            reach, contrast = minimum[color]
            qualified = (span >= reach) & (stripe >= contrast)
        else:
            foreground = (difference >= 21).mean(axis=2)
            changed = np.minimum(foreground[:, :6].mean(axis=1), foreground[:, 7:].mean(axis=1))
            qualified = (span >= 0.38) & (stripe >= 0.21) & (changed >= 0.45)
        if qualified.any():
            supported.append(color)
    return supported[0] if len(supported) == 1 else None


def recheck_roads(image, masks, lines, width, buildings, roads, empty=None):
    present = {road["edge_id"]: road["color"] for road in roads}
    extra = []
    for edge_id, line in lines.items():
        if empty is None and edge_id in present:
            continue
        colors = connected_colors(line, buildings, roads)
        if edge_id in present:
            colors.add(present[edge_id])
        baseline = None if empty is None else (empty[0], empty[1][edge_id], empty[2])
        color = recheck_edge(image, masks, line, width, colors, baseline)
        if color is not None:
            extra.append({"edge_id": edge_id, **line, "type": "road", "color": color,
                          "status": "candidate", "evidence": "empty_edge" if empty else "aligned_strip"})
    return extra


def reliable_history(roads, history):
    """Use earlier frames to corroborate placement, never to fill a covered current edge."""
    seen = set(history)
    return [{**road, "corroborated": (road["edge_id"], road["color"]) in seen}
            for road in sorted(roads, key=lambda road: road["edge_id"])]
