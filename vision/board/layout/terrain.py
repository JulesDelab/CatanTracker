"""Read terrain from a setup crop without a saved board calibration."""

from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

from ..geometry import CORNER_OFFSETS, board_grid, image_geometry, pixel_point
from .outline import board_units, fit_outline, project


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


def sample_colors(pixels, centers, parameters):
    samples = board_units(centers)[:, None, None, None, :] + SECTOR_POINTS
    x, y = np.moveaxis(np.rint(project(samples, parameters)).astype(int), -1, 0)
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


def read_hex_layout(image_bytes, bounds=None):
    """Return a projected grid and color readings in EXIF-oriented input pixels.

    The input is an overhead crop containing all 19 land hexes and some
    visible separation from the surrounding area. A supplied bounds can
    select that crop out of a larger image.
    """
    with Image.open(BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    left, top, right, bottom = bounds if bounds is not None else (0, 0, *image.size)
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("The board crop extends outside the image")
    crop = image.crop((left, top, right, bottom))
    crop.thumbnail((384, 384), Image.Resampling.LANCZOS)
    scale = np.array([(right - left) / crop.width, (bottom - top) / crop.height])
    parameters, score = fit_outline(crop)
    result = {"status": "alignment_failed", "frame_xyxy": [left, top, right, bottom],
              "outline_agreement": round(score, 3), "tiles": []}
    if parameters is None:
        return result

    def frame_points(points):
        return (project(board_units(points), parameters) + .5) * scale - .5 + (left, top)

    grid, vertices, edges = board_grid()
    intersections, lines = image_geometry(frame_points, vertices, edges)
    rgb, visible = sample_colors(np.asarray(crop), [center for _, center in grid], parameters)
    usable = visible & (rgb.max(axis=-1) >= 55)
    distances = color_distances(rgb, usable)
    for (tile_id, (x, y)), distance, readable in zip(grid, distances, usable):
        corners = [(x + dx, y + dy) for dx, dy in CORNER_OFFSETS]
        result["tiles"].append({"id": tile_id, "frame_xy": pixel_point(frame_points((x, y))),
                                "frame_polygon": [pixel_point(point) for point in frame_points(corners)],
                                **read_color(distance, readable)})
    result.update(status="aligned", intersections=intersections, edges=lines)
    return result
