"""Register reframed board photos against the same printed terrain."""

import numpy as np

from .geometry import BoardTransform


def fit_transform(source, target):
    """Fit a homography in normalized coordinates for numerical stability."""
    def normalize(points):
        center = points.mean(axis=0)
        scale = np.linalg.norm(points - center, axis=1).mean()
        return np.array([[1 / scale, 0, -center[0] / scale],
                         [0, 1 / scale, -center[1] / scale], [0, 0, 1]])

    original, current = normalize(source), normalize(target)
    x, y = BoardTransform(original)(source).T
    u, v = BoardTransform(current)(target).T
    zero, one = np.zeros(len(x)), np.ones(len(x))
    rows = np.stack((np.stack((x, y, one, zero, zero, zero, -u * x, -u * y), axis=1),
                     np.stack((zero, zero, zero, x, y, one, -v * x, -v * y), axis=1)), axis=1)
    coefficients, _, rank, _ = np.linalg.lstsq(rows.reshape(-1, 8), np.column_stack((u, v)).ravel(), rcond=None)
    if rank < 8:
        return None
    matrix = np.append(coefficients, 1).reshape(3, 3)
    return BoardTransform(np.linalg.solve(current, matrix @ original))


def sample_patches(image, points):
    x, y = np.moveaxis(np.rint(points).astype(int), -1, 0)
    h, w = image.shape[:2]
    valid = ((x >= 0) & (x < w) & (y >= 0) & (y < h)).all(axis=-1)
    pixels = image[y.clip(0, h - 1), x.clip(0, w - 1)].astype(np.float32)
    return pixels, valid


def match_terrain(image, reference, centers, width, initial):
    # Match small patches across each tile, away from tokens and player pieces.
    angles = np.arange(8) * np.pi / 4
    ring = np.column_stack((np.cos(angles), np.sin(angles))) * width * .28
    anchors = (centers[:, None, :] + ring).reshape(-1, 2)
    offsets = np.stack(np.meshgrid(np.linspace(-.055, .055, 7), np.linspace(-.055, .055, 7)),
                       axis=-1).reshape(-1, 2) * width
    patches = anchors[:, None, :] + offsets
    original, visible = sample_patches(reference, patches)
    features = original - original.mean(axis=1, keepdims=True)
    contrast = np.linalg.norm(features, axis=(1, 2))
    predicted = initial(patches)
    matches, indices = [], []
    step = max(1, round(width * .015))
    search = np.arange(-9, 10) * step
    shifts = np.stack(np.meshgrid(search, search), axis=-1).reshape(-1, 2)
    fine = np.stack(np.meshgrid(np.arange(-step + 1, step), np.arange(-step + 1, step)),
                    axis=-1).reshape(-1, 2)

    for index in np.flatnonzero(visible & (contrast >= 65)):
        def best_shift(choices):
            values, valid = sample_patches(image, predicted[index] + choices[:, None, :])
            values -= values.mean(axis=1, keepdims=True)
            norms = np.linalg.norm(values, axis=(1, 2))
            scores = np.sum(values * features[index], axis=(1, 2)) / np.maximum(norms * contrast[index], 1)
            scores[~valid] = -1
            best = scores.argmax()
            return choices[best], scores[best]

        shift, _ = best_shift(shifts)
        shift, score = best_shift(shift + fine)
        if score >= .78:
            indices.append(index)
            matches.append(initial(anchors[index]) + shift)

    return anchors[indices], np.asarray(matches), np.asarray(indices, dtype=int) // len(ring)


def register_board(image, reference, centers, current_centers, width):
    """Use the outline as a starting point and require agreement from terrain patches."""
    initial = fit_transform(centers, current_centers)
    if initial is None:
        return None, None
    source, target, tiles = match_terrain(image, reference, centers, width, initial)
    if len(source) < 12:
        return None, None

    # Some local matches land on a nearby repeated pattern or a moved token.
    # Keep the projective fit with the largest consensus across the board.
    tolerance = max(2, width * .022)
    random = np.random.default_rng(0)
    best = np.zeros(len(source), dtype=bool)
    for _ in range(120):
        indices = random.choice(len(source), 4, replace=False)
        if len(set(tiles[indices])) < 4:
            continue
        candidate = fit_transform(source[indices], target[indices])
        if candidate is not None:
            inliers = np.linalg.norm(candidate(source) - target, axis=1) <= tolerance
            if inliers.sum() > best.sum():
                best = inliers
    if best.sum() < 12 or len(set(tiles[best])) < 8:
        return None, None
    transform = fit_transform(source[best], target[best])
    if transform is None or np.any(np.linalg.norm(transform(centers) - current_centers, axis=1) > width * .28):
        return None, None
    return transform, float(np.mean(np.linalg.norm(transform(source[best]) - target[best], axis=1)))
