"""Project the base-game hex grid onto the visible land outline."""

from collections import Counter
from math import sqrt

import numpy as np
from PIL import Image, ImageFilter

from ..geometry import CORNER_OFFSETS, board_grid
from ..pixels import components


GRID_SCALE = np.array([sqrt(3) / 2, 0.5])


def board_units(points):
    """Use regular hexagons of side length one, centered on the middle tile."""
    return (np.asarray(points) - (0, 6)) * GRID_SCALE


def grid_probes():
    edges = Counter()
    for _, (x, y) in board_grid()[0]:
        corners = [(x + dx, y + dy) for dx, dy in CORNER_OFFSETS]
        edges.update(tuple(sorted(pair)) for pair in zip(corners, corners[1:] + corners[:1]))
    outer = board_units([edge for edge, count in edges.items() if count == 1])
    inner = board_units([edge for edge, count in edges.items() if count == 2])
    first, last = outer.transpose(1, 0, 2)
    midpoints = (first + last) / 2
    dx, dy = (last - first).T
    outward = np.column_stack((-dy, dx))
    outward *= np.sign(np.sum(outward * midpoints, axis=1, keepdims=True))
    along = first[:, None, :] + (last - first)[:, None, :] * np.array([.16, .38, .62, .84])[None, :, None]
    probes = along[:, :, None, :] + outward[:, None, None, :] * np.array([-.32, -.11, .11, .32])[None, None, :, None]
    first, last = inner.transpose(1, 0, 2)
    dx, dy = (last - first).T
    normal = np.column_stack((-dy, dx))
    along = first[:, None, :] + (last - first)[:, None, :] * np.linspace(.22, .78, 7)[None, :, None]
    seams = along[:, :, None, :] + normal[:, None, None, :] * np.array([-.25, -.17, 0, .17, .25])[None, None, :, None]
    return outer.reshape(-1, 2), probes, seams


OUTLINE, PROBES, SEAMS = grid_probes()


def foreground(image):
    """Remove blue water and any flat background visible in the crop corners."""
    rgb = np.asarray(image, dtype=np.int16)
    red, green, blue = rgb.transpose(2, 0, 1)
    land = (blue < red + 15) | (blue < green + 7)
    height, width = land.shape
    n = max(2, round(min(width, height) * .045))
    for y in (0, height - n):
        for x in (0, width - n):
            corner = rgb[y:y + n, x:x + n]
            center = np.median(corner, axis=(0, 1))
            scatter = np.percentile(np.max(np.abs(corner - center), axis=-1), 80)
            if scatter <= 16:
                land &= np.max(np.abs(rgb - center), axis=-1) > max(15, 2 * scatter)

    mask = Image.fromarray(land.astype(np.uint8) * 255)
    mask = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    bounds, area = max(components(mask.tobytes(), width, height), key=lambda item: item[1],
                       default=((0, 0, 0, 0), 0))
    if area < width * height * .12 or min(bounds[2] - bounds[0], bounds[3] - bounds[1]) < 48:
        return None, bounds
    return np.asarray(mask.filter(ImageFilter.GaussianBlur(.9)), dtype=float) / 255, bounds


def rotate(points, angle):
    x, y = np.moveaxis(points, -1, 0)
    cosine, sine = np.cos(angle), np.sin(angle)
    return np.stack((x * cosine - y * sine, x * sine + y * cosine), axis=-1)


def project(points, parameters):
    angle, sx, sy, shear, tx, ty, px, py = parameters
    x, y = np.moveaxis(rotate(points, angle), -1, 0)
    perspective = 1 + x * px + y * py
    return np.stack((tx + (x * sx + y * shear) / perspective, ty + y * sy / perspective), axis=-1)


def interpolate(mask, points):
    x, y = np.moveaxis(points, -1, 0)
    height, width = mask.shape
    outside = (x < 0) | (x > width - 1) | (y < 0) | (y > height - 1)
    x, y = np.clip(x, 0, width - 1.0001), np.clip(y, 0, height - 1.0001)
    x0, y0 = x.astype(int), y.astype(int)
    dx, dy = x - x0, y - y0
    value = ((1 - dx) * ((1 - dy) * mask[y0, x0] + dy * mask[y0 + 1, x0])
             + dx * ((1 - dy) * mask[y0, x0 + 1] + dy * mask[y0 + 1, x0 + 1]))
    return np.where(outside, 0, value)


def agreement(mask, parameters):
    samples = interpolate(mask, project(PROBES, parameters))
    inside, outside = samples[..., :2], samples[..., 2:]
    return float(np.mean((inside - outside[..., ::-1]) @ (.45, .55)))


def refine(score_for, initial, steps):
    parameters = initial.copy()
    score = score_for(parameters)
    unit = min(initial[1:3])
    steps = np.asarray(steps) * (1, unit, unit, unit, unit, unit, 1, 1)
    for _ in range(4):
        for _ in range(3):
            improved = False
            for index, step in enumerate(steps):
                for direction in (-1, 1):
                    candidate = parameters.copy()
                    candidate[index] += direction * step
                    if (not .68 <= candidate[1] / candidate[2] <= 1.48
                            or abs(candidate[3]) > .28 * unit or max(abs(candidate[6:])) > .055):
                        continue
                    value = score_for(candidate)
                    if value > score:
                        parameters, score = candidate, value
                        improved = True
            if not improved:
                break
        steps *= .5
    return parameters, score


def fit_seams(image, outline):
    """Use the printed tile seams to separate the grid from a decorative coast."""
    pixels = np.asarray(image.filter(ImageFilter.GaussianBlur(.9)), dtype=float)
    unit = min(outline[1:3])

    def score_for(parameters):
        if (np.max(np.abs(parameters[1:6] - outline[1:6])) > unit * .38
                or abs(parameters[0] - outline[0]) > .13):
            return 0.
        coordinates = np.rint(project(SEAMS, parameters)).astype(int)
        x, y = np.moveaxis(coordinates, -1, 0)
        if x.min() < 0 or x.max() >= image.width or y.min() < 0 or y.max() >= image.height:
            return 0.
        stripes = np.median(pixels[y, x], axis=1)
        center = stripes[:, 2]
        left = np.mean(stripes[:, :2], axis=1)
        right = np.mean(stripes[:, 3:], axis=1)
        left_distance = np.linalg.norm(center - left, axis=1)
        right_distance = np.linalg.norm(center - right, axis=1)
        return float(np.minimum(np.minimum(left_distance, right_distance), 60).mean())

    trials = []
    for sx in (.88, .92, .96, 1):
        for sy in (.88, .92, .96, 1):
            candidate = outline.copy()
            candidate[1:3] *= (sx, sy)
            trials.append(candidate)
    initial = max(trials, key=score_for)
    parameters, score = refine(score_for, initial, (.026, .032, .032, .028, .13, .13, .006, .006))
    return parameters if score >= max(16, score_for(outline) + 2) else outline


def fit_from_seeds(mask, seeds):
    def score_for(parameters):
        return agreement(mask, parameters)

    candidates = sorted(seeds, key=score_for, reverse=True)
    steps = (.055, .035, .035, .055, .18, .18, .009, .009)
    return max((refine(score_for, seed, steps) for seed in candidates[:3]),
               key=lambda result: result[1], default=(None, 0.))


def smaller_seeds(size, center):
    """Allow cards and broadcast graphics to extend the foreground bounds."""
    for angle in np.deg2rad(np.arange(-30, 30, 10)):
        extent = np.ptp(rotate(OUTLINE, angle), axis=0)
        for sx in (.90, 1):
            for sy in (.86, .94, 1):
                scale = size / extent * (sx, sy)
                if not .68 <= scale[0] / scale[1] <= 1.48:
                    continue
                for dx in (-.05, 0, .05):
                    for dy in (-.08, -.03, 0, .05):
                        origin = center + size * (dx, dy)
                        yield np.array([angle, *scale, 0, *origin, 0, 0])


def fits_crop(parameters, size):
    outline = project(OUTLINE, parameters)
    tolerance = min(parameters[1:3]) * .12
    return np.all(outline >= -tolerance) and np.all(outline <= np.array(size) - 1 + tolerance)


def finish_grid(image, outline, score):
    if score < .68:
        return None
    # A tight crop can cut into the printed coast while showing all land hexes.
    refined = fit_seams(image, outline)
    if fits_crop(refined, image.size):
        return refined
    return outline if fits_crop(outline, image.size) else None


def fit_outline(image):
    mask, (left, top, right, bottom) = foreground(image)
    if mask is None:
        return None, 0.
    size = np.array([right - left, bottom - top])
    center = (np.array([left + right, top + bottom]) - 1) / 2
    seeds = []
    for angle in np.deg2rad(np.arange(-30, 30, 5)):
        rotated = rotate(OUTLINE, angle)
        for px in (-.035, 0, .035):
            for py in (-.035, 0, .035):
                warped = rotated / (1 + rotated @ (px, py))[:, None]
                scale = size / np.ptp(warped, axis=0)
                if not .68 <= scale[0] / scale[1] <= 1.48:
                    continue
                origin = center - scale * (warped.min(axis=0) + warped.max(axis=0)) / 2
                seeds.append(np.array([angle, *scale, 0, *origin, px, py]))
    outline, score = fit_from_seeds(mask, seeds)
    parameters = finish_grid(image, outline, score)
    if parameters is None:
        outline, fallback_score = fit_from_seeds(mask, smaller_seeds(size, center))
        parameters = finish_grid(image, outline, fallback_score)
        if parameters is None:
            return None, max(score, fallback_score)
        score = fallback_score
    # The bare footprint has six equivalent orientations. Use the one whose
    # rows are closest to horizontal, with the first row toward the top.
    parameters[0] = (parameters[0] + np.pi / 6) % (np.pi / 3) - np.pi / 6
    return parameters, score
