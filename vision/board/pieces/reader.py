"""Find colored player pieces and the robber at projected board locations."""

from ..geometry import pixel_point
from ..pixels import sample_patch


def dark_blue_mask(red, green, blue):
    return (red < 93) & (green < 92) & (blue > red + 5) & (blue > green - 4)


def legacy_piece_masks(image):
    r, g, b = image.transpose(2, 0, 1)
    return {
        "blue": dark_blue_mask(r, g, b),
        "red": (r > 106) & (r - g > 35) & (r - b > 31) & (g < 120) & (b > g - 23),
        "orange": (r > 148) & (r - g > 49) & (g - b > 28) & (b < 100),
    }


def single_photo_piece_masks(image):
    """Isolate saturated pieces that can stand out without an empty-board reference."""
    red, green, blue = image.transpose(2, 0, 1)
    vivid_blue = (blue - red > 24) & (blue - green > 9) & (green < 160) & (red < 120)
    return {
        "blue": vivid_blue | dark_blue_mask(red, green, blue),
        "red": (red - green > 47) & (red - blue > 45) & (green < 128) & (blue > green - 42),
        "orange": (red - green > 50) & (green - blue > 49) & (red > 166) & (blue < 108),
    }


def colored_pieces(image, masks, intersections, lines, width, *, samples=None, legacy=False, single_photo=False):
    import numpy as np

    if not masks:
        return [], []
    search = max(2, round(width * (0.10 if single_photo else 0.085)))
    radius_ratio = 0.072 if legacy else 0.065
    radius = max(2, round(width * (0.043 if single_photo else radius_ratio)))
    offsets = np.arange(-search, search + 1)
    dx, dy = np.meshgrid(offsets, offsets)
    vertex_offsets = np.column_stack([dx.ravel(), dy.ravel()])
    if single_photo:
        distances = np.linalg.norm(vertex_offsets, axis=1)
        vertex_offsets = vertex_offsets[distances <= search]
        # Favor a patch near the intersection over a similarly colored patch on the tile.
        offset_penalty = distances[distances <= search] * (0.30 / search)
    else:
        offset_penalty = 0

    if samples is not None:
        vertex_offsets = vertex_offsets[np.argsort((vertex_offsets ** 2).sum(axis=1), kind="stable")]

    buildings = []
    for vertex_id, point in intersections.items():
        center = np.array(point)
        supported = []
        for color, mask in masks.items():
            patches = [sample_patch(mask, probe, radius) for probe in center + vertex_offsets]
            coverage = np.array([float(patch.mean()) if patch.size else 0 for patch in patches])
            scores = np.where(coverage >= 0.72, coverage - offset_penalty, 0)
            index = int(np.argmax(scores))
            if scores[index] > 0:
                supported.append((scores[index], color, index, patches[index]))
        supported.sort(reverse=True, key=lambda hit: hit[0])
        distinct = single_photo and len(supported) > 1 and supported[0][0] - supported[1][0] >= 0.12
        if len(supported) == 1 or (legacy and supported) or distinct:
            _, color, index, patch = supported[0]
            buildings.append({"vertex_id": vertex_id, "type": None, "color": color,
                              "frame_xy": pixel_point(center), "status": "candidate"})
            if samples is not None:
                samples[vertex_id] = sample_patch(image, center + vertex_offsets[index], radius)[patch]

    roads = []
    orange_vertices = {piece["vertex_id"] for piece in buildings if piece["color"] == "orange"}
    thresholds = {"blue": 0.55, "red": 0.65, "orange": 0.75}
    for edge_id, line in lines.items():
        first, last = np.array(line["frame_endpoints"])
        center = np.array(line["frame_xy"])
        direction = last - first
        across = np.array([-direction[1], direction[0]]) / np.linalg.norm(direction)
        length = np.linspace(-0.23, 0.23, 9)
        strip = center + length[:, None] * direction
        spacing = max(4, round(width * 0.075))
        tracks = np.array([-spacing, 0, spacing])
        probes = strip[:, None, :] + tracks[None, :, None] * across
        probes = probes[None, :, :, :] + vertex_offsets[:, None, None, :]
        x, y = np.rint(probes).astype(int).transpose(3, 0, 1, 2)
        x = x.clip(0, image.shape[1] - 1)
        y = y.clip(0, image.shape[0] - 1)
        supported = []
        for name, mask in masks.items():
            # Orange artwork can look like a stripe near a seam. In a single photo
            # require the stripe to meet a candidate orange building.
            if single_photo and name == "orange" and orange_vertices.isdisjoint(line["vertex_ids"]):
                continue
            lanes = mask[y, x].mean(axis=1)
            # A road occupies a narrow stripe with a different color on each side.
            contrast = lanes[:, 1] - np.maximum(lanes[:, 0], lanes[:, 2])
            index = int(np.argmax(contrast))
            if contrast[index] >= (thresholds[name] if legacy else 0.55):
                supported.append((name, index))
        if len(supported) == 1:
            color, index = supported[0]
            roads.append({"edge_id": edge_id, **line, "type": "road", "color": color, "status": "candidate"})
            if samples is not None:
                rows, cols = y[index, :, 1], x[index, :, 1]
                samples[edge_id] = image[rows, cols][masks[color][rows, cols]]
    return buildings, roads


def read_robber(image, tiles, centers, radius):
    candidates = []
    for tile, center in zip(tiles, centers):
        patch = sample_patch(image, center, radius)
        if patch.size:
            dark_gray = (patch.max(axis=2) < 151) & (patch.max(axis=2) - patch.min(axis=2) < 48)
            candidates.append((float(dark_gray.mean()), tile["id"], pixel_point(center)))
    candidates.sort(reverse=True)
    if len(candidates) >= 2 and candidates[0][0] >= 0.19 and candidates[0][0] - candidates[1][0] >= 0.08:
        _, tile_id, center = candidates[0]
        return {"status": "candidate", "tile_id": tile_id, "frame_xy": center}
    return {"status": "unknown", "tile_id": None}


def circular_offsets(inner, outer, step):
    import numpy as np

    offsets = np.arange(-int(outer / step), int(outer / step) + 1) * step
    x, y = np.meshgrid(offsets, offsets)
    distance = x*x + y*y
    keep = (distance >= inner*inner) & (distance <= outer*outer)
    return np.column_stack((x[keep], y[keep]))


def read_aligned_robber(pixels, changed, tiles, origin, width):
    """Find a compact gray change in the interior of a tile."""
    import numpy as np

    red, green, blue = pixels.transpose(2, 0, 1)
    gray = ((red >= 70) & (pixels.max(axis=2) <= 195) & (np.ptp(pixels, axis=2) <= 35)
            & (green >= red - 4) & (blue >= green - 6))
    foreground = gray & changed
    probes = circular_offsets(0, width * .40, max(1, round(width * .022)))
    step = max(1, round(width * .012))
    core = circular_offsets(0, width * .075, step)
    ring = circular_offsets(width * .10, width * .175, step)
    if not ring.size:
        return {"status": "unknown", "tile_id": None}
    pad = int(width * .175)
    bounds = np.array(pixels.shape[:2][::-1]) - pad
    candidates = []
    for tile in tiles:
        points = np.rint(tile["frame_xy"]).astype(int) - origin + probes
        points = points[((points >= pad) & (points < bounds)).all(axis=1)]
        if not len(points):
            continue
        x, y = (points[:, None] + core).transpose(2, 0, 1)
        coverage = foreground[y, x].mean(axis=1)
        # Exposed ore can match the robber color across a wide area. Prefer
        # a dense center surrounded by pixels that look different.
        x, y = (points[:, None] + ring).transpose(2, 0, 1)
        scores = coverage - .55 * gray[y, x].mean(axis=1)
        best = scores.argmax()
        candidates.append((float(scores[best]), tile["id"], pixel_point(points[best] + origin)))
    candidates.sort(reverse=True)
    if len(candidates) >= 2 and candidates[0][0] >= .55 and candidates[0][0] - candidates[1][0] >= .12:
        _, tile_id, point = candidates[0]
        return {"status": "candidate", "tile_id": tile_id, "frame_xy": point}
    return {"status": "unknown", "tile_id": None}
