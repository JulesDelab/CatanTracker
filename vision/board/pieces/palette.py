"""Learn the player masks from a clear frame of completed opening placements."""

from hashlib import sha256
from ..pixels import gaussian_blur
from .reader import colored_pieces


PLAYER_COLORS = ("blue", "red", "orange", "purple", "white")
PLAYER_COUNTS = (3, 4)


def color_features(rgb):
    import numpy as np

    pixels = np.asarray(rgb, dtype=np.float32)
    red, green, blue = np.moveaxis(pixels, -1, 0)
    return np.stack((red - green, green - blue, (red + green + blue) / 6), axis=-1)


def color_ranges(rgb, *, strict_neutrals=False):
    """Recognize piece hues before fitting the measured player palette."""
    import numpy as np

    r, g, b = np.moveaxis(np.asarray(rgb, dtype=np.int16), -1, 0)
    low, high = np.minimum(np.minimum(r, g), b), np.maximum(np.maximum(r, g), b)
    # Reframing can leave neutral print in the foreground along tile seams.
    white = (low >= 158) & (high - low <= 12) if strict_neutrals else (low >= 125) & (high - low <= 32)
    purple = (b - r >= 15) & (b - g >= 15) & (g - r < 18) & ~white
    return {
        "blue": (b - r >= 15) & (b - g >= 7) & ~purple & ~white,
        "purple": purple,
        "red": (r - g >= 35) & (r - b >= 42) & (g - b <= 17),
        "orange": (r - g >= 21) & (g - b >= 27),
        "white": white,
    }


def valid_measured_color(color, rgb):
    # Earlier palettes grouped some purples under blue.
    ranges = color_ranges(rgb)
    return ranges[color] or (color == "blue" and ranges["purple"])


def aligned_board_pixels(image, reference, transform, intersections, tile_width):
    """Map the empty reference onto the current board crop."""
    import numpy as np

    points = np.array(list(intersections.values()))
    padding = round(tile_width * 0.20)
    left, top = np.maximum(0, np.floor(points.min(axis=0)).astype(int) - padding)
    right, bottom = np.minimum(image.shape[:2][::-1], np.ceil(points.max(axis=0)).astype(int) + padding + 1)
    region = np.s_[top:bottom, left:right]
    import cv2

    to_crop = np.array([[1, 0, -left], [0, 1, -top], [0, 0, 1]])
    matrix = to_crop @ transform.matrix
    size = int(right - left), int(bottom - top)
    baseline = cv2.warpPerspective(reference.astype(np.float32), matrix, size).round().astype(image.dtype)
    valid = cv2.warpPerspective(np.full(reference.shape[:2], 255, np.uint8), matrix, size) == 255
    return region, baseline, valid


def lighting_offset(target, baseline, valid):
    import numpy as np

    samples = (target[::4, ::4] - baseline[::4, ::4])[valid[::4, ::4]]
    return np.median(samples, axis=0) if len(samples) else 0


def foreground_pixels(target, baseline, valid, tile_width, *, allow_tile_shift=False):
    import numpy as np

    delta = target - baseline
    lighting = lighting_offset(target, baseline, valid)
    changed = valid & (np.max(np.abs(delta - lighting), axis=2) >= 28)
    # Adjacent tiles can move slightly between otherwise registered photos.
    # Suppress seam edges that still match nearby reference pixels.
    if allow_tile_shift:
        step = max(1, round(tile_width * .03))
        corrected = target - np.rint(lighting).astype(np.int16)
        for dy, dx in ((-step, 0), (step, 0), (0, -step), (0, step)):
            rows = slice(max(0, -dy), len(target) - max(0, dy))
            cols = slice(max(0, -dx), target.shape[1] - max(0, dx))
            ref_rows = slice(max(0, dy), len(target) - max(0, -dy))
            ref_cols = slice(max(0, dx), target.shape[1] - max(0, -dx))
            different = np.max(np.abs(corrected[rows, cols] - baseline[ref_rows, ref_cols]), axis=2) >= 28
            changed[rows, cols] &= different | ~valid[ref_rows, ref_cols]
    return changed


def smoothed_difference(target, baseline, valid, tile_width):
    """Blur both aligned images before measuring change."""
    import numpy as np

    # Match a 25 × 25 kernel and sigma 3.5 at a 160 px hex width.
    scale = tile_width / 160
    radius = max(1, round(12 * scale))
    target = gaussian_blur(target, radius, 3.5 * scale)
    baseline = gaussian_blur(baseline, radius, 3.5 * scale)
    if not valid.all():
        # Exclude pixels whose kernel would include an unmapped reference pixel.
        for axis in (0, 1):
            padding = [(0, 0), (0, 0)]
            padding[axis] = (radius, radius)
            padded = np.pad(valid, padding, mode="reflect")
            valid = np.lib.stride_tricks.sliding_window_view(padded, 2 * radius + 1, axis).all(axis=-1)
    lighting = lighting_offset(target, baseline, valid)
    difference = np.max(np.abs(target - baseline - lighting), axis=2)
    return target, np.where(valid, difference, 0)


def measure_color(name, samples):
    import numpy as np

    rgb = np.median([np.median(sample, axis=0) for sample in samples], axis=0).round().astype(int)
    center = color_features(rgb)
    variation = max(float(np.quantile(np.linalg.norm(color_features(sample) - center, axis=1), .80))
                    for sample in samples)
    if variation > 32 or not valid_measured_color(name, rgb.tolist()):
        return None
    return {"rgb": rgb.tolist(), "radius": round(max(16, variation + 8), 2)}


def learn_colors(image, foreground, intersections, lines, width, players, *, strict_neutrals=False, evidence=None,
                 seen=None, confirmation_frames=2):
    import numpy as np

    region, changed = foreground
    masks = {}
    for color, possible in color_ranges(image[region], strict_neutrals=strict_neutrals).items():
        mask = np.zeros(image.shape[:2], dtype=bool)
        mask[region] = changed & possible
        masks[color] = mask
    samples = {}
    buildings, roads = colored_pieces(image, masks, intersections, lines, width, samples=samples)
    if evidence is not None:
        evidence.update(buildings=len(buildings), roads=len(roads), expected=2 * players)
    if seen is not None:
        by_vertex = {piece["vertex_id"]: piece["color"] for piece in buildings}
        for road in roads:
            endpoints = set(road["vertex_ids"]) & by_vertex.keys()
            if len(endpoints) != 1:
                continue
            vertex, = endpoints
            edge, color = road["edge_id"], road["color"]
            if by_vertex[vertex] == color and (entry := measure_color(color, (samples[vertex], samples[edge]))):
                key = f"{vertex}/{edge}"
                previous = seen.get(key, {})
                count = previous["count"] + 1 if previous.get("color") == color else 1
                seen[key] = {"color": color, "count": count, "measurement": entry}
        confirmed = {}
        for entry in sorted(seen.values(), key=lambda item: item["count"]):
            if entry["count"] >= confirmation_frames:
                confirmed[entry["color"]] = entry["measurement"]
        evidence["confirmed_colors"] = sorted(confirmed)
        evidence["expected_colors"] = players
        return confirmed if len(confirmed) == players and separated(confirmed) else None
    if len(buildings) != 2 * players or len(roads) != 2 * players:
        return None

    by_vertex = {piece["vertex_id"]: piece["color"] for piece in buildings}
    if any(set(line["vertex_ids"]) <= by_vertex.keys() for line in lines.values()):
        return None

    paired = {}
    for road in roads:
        endpoints = set(road["vertex_ids"]) & by_vertex.keys()
        if len(endpoints) != 1:
            return None
        vertex = endpoints.pop()
        edge = road["edge_id"]
        if vertex in paired or road["color"] != by_vertex[vertex]:
            return None
        paired[vertex] = edge

    colors = {}
    for name in sorted(set(by_vertex.values())):
        vertices = [vertex for vertex, color in by_vertex.items() if color == name]
        if len(vertices) != 2:
            return None
        measurements = [samples[location] for vertex in vertices for location in (vertex, paired[vertex])]
        entry = measure_color(name, measurements)
        if entry is None:
            return None
        colors[name] = entry
    return colors if separated(colors) else None


def opening_palette(colors, reference_digest, image_bytes):
    return {"schema_version": 2, "reference_revision": reference_digest,
            "opening_frame_sha256": sha256(image_bytes).hexdigest(), "colors": colors}


def separated(colors):
    import numpy as np

    entries = list(colors.values())
    centers = [color_features(entry["rgb"]) for entry in entries]
    return all(np.linalg.norm(centers[i] - centers[j]) > (a["radius"] + b["radius"] + 4)
               for i, a in enumerate(entries) for j, b in enumerate(entries[:i]))


def validate_palette(palette, reference_digest):
    if (not isinstance(palette, dict) or palette.get("schema_version") != 2
            or palette.get("reference_revision") != reference_digest):
        raise ValueError("The player palette belongs to a different Setup reference")
    colors = palette.get("colors")
    if not isinstance(colors, dict) or len(colors) not in PLAYER_COUNTS or set(colors) - set(PLAYER_COLORS):
        raise ValueError("The player palette needs measured colors for three or four players")
    for color, entry in colors.items():
        rgb = entry.get("rgb") if isinstance(entry, dict) else None
        radius = entry.get("radius") if isinstance(entry, dict) else None
        if (not isinstance(rgb, list) or len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb)
                or not valid_measured_color(color, rgb) or type(radius) not in (int, float) or not 16 <= radius <= 40):
            raise ValueError(f"Invalid measured color for {color}")
    if not separated(colors):
        raise ValueError("The measured player colors overlap")


def piece_masks(image, colors, foreground=None):
    import numpy as np

    if not colors:
        return {}
    region, changed = foreground if foreground is not None else (np.s_[:, :], True)
    pixels = color_features(image[region])
    masks = {}
    for name, entry in colors.items():
        difference = pixels - color_features(entry["rgb"])
        mask = np.zeros(image.shape[:2], dtype=bool)
        mask[region] = changed & (np.einsum("ijk,ijk->ij", difference, difference) <= entry["radius"] ** 2)
        masks[name] = mask
    return masks
