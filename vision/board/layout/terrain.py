"""Read terrain from a setup crop without a saved board calibration."""

from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

from ..geometry import BoardTransform, board_grid, grid_geometry
from .outline import GRID_SCALE, board_units, fit_outline, rotate


TERRAINS = ("fields", "forest", "pasture", "hills", "mountains", "desert")
# Compare profiles across the board. A muted brick sector can be close to
# warm sand, and a cool grain sector can be close to warm pasture.
PALETTES = (
    {   # Warm, saturated print
        "fields": ((197, 157, 82), (210, 168, 66), (230, 200, 70)),
        "forest": ((95, 111, 74), (73, 112, 75), (46, 91, 53)),
        "pasture": ((160, 165, 94), (130, 160, 78), (127, 174, 68)),
        "hills": ((169, 114, 76), (169, 89, 57), (195, 102, 64)),
        "mountains": ((116, 108, 102), (112, 117, 124), (154, 150, 143)),
        "desert": ((190, 166, 118), (203, 180, 143), (219, 194, 151)),
    },
    {   # Cool, pale print
        "fields": ((193, 187, 107), (177, 164, 96), (204, 201, 124)),
        "forest": ((118, 153, 125), (98, 145, 120), (139, 172, 136)),
        "pasture": ((178, 197, 138), (176, 193, 143), (174, 198, 130)),
        "hills": ((181, 156, 123), (171, 140, 113), (189, 172, 127)),
        "mountains": ((146, 154, 159), (129, 139, 148), (167, 175, 174)),
        "desert": ((191, 194, 167), (196, 200, 174), (204, 206, 182)),
    },
    {   # Muted print with purple mountains and olive forest
        "fields": ((190, 145, 73), (219, 184, 94), (219, 194, 119)),
        "forest": ((98, 102, 68), (129, 136, 105), (154, 157, 123)),
        "pasture": ((127, 159, 71), (149, 174, 81), (160, 185, 101)),
        "hills": ((153, 104, 67), (173, 121, 75), (190, 135, 90)),
        "mountains": ((129, 114, 118), (157, 144, 145), (193, 177, 150)),
        "desert": ((202, 177, 126), (211, 185, 137), (226, 202, 151)),
    },
)


def color_features(rgb):
    red, green, blue = np.moveaxis(rgb, -1, 0)
    brightness = np.max(rgb, axis=-1)
    divisor = np.maximum(brightness, 1)
    return np.stack(((red - green) / divisor, (green - blue) / divisor, brightness / 425), axis=-1)


PALETTE_FEATURES = color_features(np.array([[palette[terrain] for terrain in TERRAINS] for palette in PALETTES],
                                          dtype=float))
SECTOR_ANGLES = np.deg2rad(np.arange(0, 360, 60)[:, None, None] + np.linspace(-21, 21, 7)[None, None, :])
SECTOR_POINTS = (np.stack((np.cos(SECTOR_ANGLES), np.sin(SECTOR_ANGLES)), axis=-1)
                 * np.linspace(.41, .70, 7)[None, :, None, None])


def sample_colors(pixels, centers, transform, points=SECTOR_POINTS):
    samples = board_units(centers)[:, None, None, None, :] + points
    x, y = np.moveaxis(np.rint(transform(samples / GRID_SCALE + (0, 6))).astype(int), -1, 0)
    height, width = pixels.shape[:2]
    visible = np.all((x >= 0) & (x < width) & (y >= 0) & (y < height), axis=(2, 3))
    rgb = np.median(pixels[np.clip(y, 0, height - 1), np.clip(x, 0, width - 1)], axis=(2, 3))
    return rgb, visible


def color_distances(rgb, usable):
    # Compare the nearest color exemplar of each terrain in each profile.
    features = color_features(rgb)
    differences = features[None, :, :, None, None, :] - PALETTE_FEATURES[:, None, None, :, :, :]
    distances = np.linalg.norm(differences, axis=-1).min(axis=-1)
    nearest = distances.min(axis=-1)
    # A covered tile or stray piece contributes at most one tile's worth
    # of bounded error. Choose one profile for all tiles in the image.
    profile = np.minimum(nearest[:, usable], .15).sum(axis=1).argmin()
    return distances[profile]


def read_color(distance, readable):
    order = np.argsort(distance, axis=1)
    first, second = order[:, 0], order[:, 1]
    rows = np.arange(len(distance))
    best = distance[rows, first]
    readable = readable & (best <= .15) & (distance[rows, second] - best >= .026)
    votes = np.bincount(first[readable], minlength=len(TERRAINS))
    count = int(votes.max())
    terrain = TERRAINS[votes.argmax()] if count >= 4 else None
    return {"terrain": terrain, "terrain_status": "recognized" if terrain else "unknown",
            "supporting_sectors": count}


def outline_transform(image, result, orientation, refine_corners):
    left, top, right, bottom = result["frame_xyxy"]
    crop = image.crop((left, top, right, bottom))
    crop.thumbnail((384, 384), Image.Resampling.LANCZOS)
    scale = np.array([(right - left) / crop.width, (bottom - top) / crop.height])
    parameters, score = fit_outline(crop)
    result["outline_agreement"] = round(score, 3)
    if parameters is None:
        return None

    angle, sx, sy, shear, tx, ty, px, py = parameters
    # Convert the outline's rotated, centered coordinates to the canonical grid.
    # The alternate is one of the other five equivalent rotations of the same footprint.
    choices = abs(angle) >= np.deg2rad(24)
    if orientation and not choices:
        raise ValueError("The alternate orientation is available when the Setup rows are nearly tied.")
    if orientation:
        angle += -np.pi / 3 if angle > 0 else np.pi / 3
    linear = rotate(np.eye(2), angle).T @ np.diag(GRID_SCALE)
    centered = np.column_stack((linear, -linear @ (0, 6)))
    denominator = np.array([px, py]) @ centered + (0, 0, 1)
    matrix = np.stack(((sx * centered[0] + shear * centered[1] + tx * denominator) * scale[0]
                       + (left + (scale[0] - 1) / 2) * denominator,
                       (sy * centered[1] + ty * denominator) * scale[1]
                       + (top + (scale[1] - 1) / 2) * denominator,
                       denominator))
    transform = BoardTransform(matrix)
    refined = 0
    if refine_corners:
        from ..registration import corner_refinement, valid_projection

        transform, refined = corner_refinement(np.asarray(image), transform)
        unit = np.linalg.norm(transform((2, 6)) - transform((0, 6)))
        if not valid_projection(transform, unit, image.height, image.width, full=True):
            return None
    result.update(alternate_orientation_available=bool(choices), refined_corners=refined)
    return transform


def read_hex_layout(image_bytes, bounds=None, *, orientation=0, refine_corners=False,
                    relative_colors=False, evidence=None):
    """Read a full board and return all geometry in EXIF-oriented input pixels."""
    with Image.open(BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    left, top, right, bottom = bounds if bounds is not None else (0, 0, *image.size)
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("The board crop extends outside the image")
    if type(orientation) is not int or orientation not in (0, 1):
        raise ValueError("Choose the recommended or alternate Setup orientation.")
    result = {"status": "alignment_failed", "frame_xyxy": [left, top, right, bottom], "tiles": []}
    pixels = np.asarray(image)
    fit = None
    if relative_colors:
        from .rectify import TOP_DOWN, fit_frame, rectify
        from .relative import GROUP_POINTS, group_colors

        fit = fit_frame(pixels, result["frame_xyxy"], orientation)
    if fit:
        transform, choices, supported = fit
        result.update(alternate_orientation_available=choices, supported_seams=supported)
    else:
        transform = outline_transform(image, result, orientation, refine_corners)
        if transform is None:
            return result
    grid, _, _ = board_grid()
    tiles, intersections, lines = grid_geometry(transform)
    centers = [center for _, center in grid]
    if relative_colors:
        warped = rectify(pixels, transform)
        rgb, visible = sample_colors(warped, centers, TOP_DOWN, GROUP_POINTS)
        readings, result["color_groups"] = group_colors(rgb, visible)
        result["grid_to_top_down"] = TOP_DOWN.matrix.tolist()
        if isinstance(evidence, dict):
            evidence["top_down"] = Image.fromarray(warped)
    else:
        rgb, visible = sample_colors(pixels, centers, transform)
        usable = visible & (rgb.max(axis=-1) >= 55)
        readings = [read_color(d, u) for d, u in zip(color_distances(rgb, usable), usable)]
    for (tile_id, _), reading in zip(grid, readings):
        result["tiles"].append({"id": tile_id, **tiles[tile_id], **reading})
    result.update(status="aligned", intersections=intersections, edges=lines, grid_to_frame=transform.matrix.tolist(),
                  orientation=orientation)
    return result
